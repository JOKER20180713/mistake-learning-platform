# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from repair_school_remote_assets_from_source import (
    FAILURE_REPORT,
    RESULT_PATH as REMOTE_RESULT_PATH,
    SOURCE_ROOT,
    STAGE_ROOT,
    TARGET_ROOT,
    MIN_ANSWER_IMAGE_SIZE,
    is_remote,
    local_path_from_item,
    read_json,
    safe_source_asset,
    source_candidates,
    stage_assets,
    unit_map,
)

import sys

sys.path.insert(0, __import__("os").environ["PRIVATE_TOOL_SOURCE_DIR"])
from crawler.paper_quality_guard import decide_paper_registry_status  # noqa: E402


RESULT_PATH = Path(r"reference-input\school_asset_shortage_repair_result.json")
WORKERS = 4


def asset_failed_targets() -> list[dict[str, Any]]:
    report = read_json(FAILURE_REPORT)
    out = []
    for paper in report.get("failures") or []:
        issues = paper.get("asset_issues") or []
        if not issues:
            continue
        out.append({
            "subject": paper.get("subject", ""),
            "title": paper.get("title", ""),
            "url": paper.get("url", ""),
            "paper_json": paper.get("paper_json", ""),
            "original_asset_issue_count": len(issues),
        })
    return out


def cached_source_candidates(targets: list[dict[str, Any]]) -> dict[str, list[Path]]:
    """Reuse the previous URL-to-source index when every target is covered."""
    if not RESULT_PATH.is_file():
        return {}
    try:
        previous = read_json(RESULT_PATH)
    except Exception:
        return {}
    by_url: dict[str, list[Path]] = {}
    for item in previous.get("results") or []:
        url = str(item.get("url") or "").strip()
        paths = [Path(value) for value in item.get("source_candidates") or []]
        paths = [path for path in paths if path.is_file()]
        if url and paths:
            by_url[url] = paths
    wanted = {str(item.get("url") or "").strip() for item in targets}
    return by_url if wanted and wanted.issubset(by_url) else {}


def current_asset_report(path: Path) -> dict[str, Any]:
    data = read_json(path)
    data["output_dir"] = str(path.parent)
    return decide_paper_registry_status(data).get("asset_report") or {}


def path_ok(path_text: Any, root: Path, *, answer: bool) -> bool:
    text = str(path_text or "").strip()
    if not text or is_remote(text):
        return False
    candidate = Path(text.replace("\\", os.sep).replace("/", os.sep))
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        if not candidate.is_file():
            return False
        return not answer or candidate.stat().st_size >= MIN_ANSWER_IMAGE_SIZE
    except OSError:
        return False


def matching_index_item(items: Any, wanted: dict[str, Any], index: int) -> dict[str, Any] | None:
    if not isinstance(items, list):
        return None
    placeholder = str(wanted.get("placeholder") or "")
    if placeholder:
        for item in items:
            if isinstance(item, dict) and str(item.get("placeholder") or "") == placeholder:
                return item
    return items[index] if index < len(items) and isinstance(items[index], dict) else None


def matching_answer_item(items: Any, wanted: Any, index: int) -> Any:
    if not isinstance(items, list):
        return None
    key = str(wanted.get("key") or "") if isinstance(wanted, dict) else ""
    if key:
        for item in items:
            if isinstance(item, dict) and str(item.get("key") or "") == key:
                return item
    return items[index] if index < len(items) else None


def source_answer_refs(items: Any) -> tuple[list[dict[str, Any]], list[str]]:
    refs: list[dict[str, Any]] = []
    errors: list[str] = []
    if not isinstance(items, list) or not items:
        return refs, ["源 answer_images 缺失或为空"]
    for index, item in enumerate(items):
        rel = local_path_from_item(item)
        if not rel or is_remote(rel):
            errors.append(f"源 answer_images 仍非本地: item={index}")
        else:
            refs.append({"source_rel": rel, "kind": "answer"})
    return refs, errors


def unit_needs_repair(unit_key: tuple[str, str], unit: dict[str, Any], target_dir: Path) -> bool:
    images_map = unit.get("images_map")
    if isinstance(images_map, dict):
        if any(not path_ok(value, target_dir, answer=False) for value in images_map.values()):
            return True

    images_index = unit.get("images_index")
    if isinstance(images_index, list):
        for item in images_index:
            if isinstance(item, dict) and not path_ok(local_path_from_item(item), target_dir, answer=False):
                return True

    # The guard always validates record-level answer_images. For sub-questions it
    # validates the field only when the field is explicitly present.
    check_answers = unit_key[1] == "" or "answer_images" in unit
    if check_answers:
        answers = unit.get("answer_images")
        if not isinstance(answers, list) or not answers:
            return True
        if any(not path_ok(local_path_from_item(item), target_dir, answer=True) for item in answers):
            return True

    return False


def plan_shortage_repair(
    target: dict[str, Any], source: dict[str, Any], target_dir: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    target_units = unit_map(target)
    source_units = unit_map(source)
    replacements: list[dict[str, Any]] = []
    asset_refs: list[dict[str, Any]] = []
    errors: list[str] = []

    for unit_key, target_unit in target_units.items():
        if not unit_needs_repair(unit_key, target_unit, target_dir):
            continue

        source_unit = source_units.get(unit_key)
        if source_unit is None:
            errors.append(f"源题目不存在: record_qid={unit_key[0]} sub_qid={unit_key[1]}")
            continue

        target_map = target_unit.get("images_map")
        source_map = source_unit.get("images_map")
        if isinstance(target_map, dict):
            for key, value in target_map.items():
                if path_ok(value, target_dir, answer=False):
                    continue
                source_rel = str(source_map.get(key) if isinstance(source_map, dict) else "").strip()
                if not source_rel or is_remote(source_rel):
                    errors.append(f"源 images_map 不可用: qid={unit_key} part={key}")
                else:
                    replacements.append({"container": target_map, "key": key, "value": source_rel})
                    asset_refs.append({"source_rel": source_rel, "kind": "asset"})

        target_index = target_unit.get("images_index")
        source_index = source_unit.get("images_index")
        if isinstance(target_index, list):
            for index, item in enumerate(target_index):
                if not isinstance(item, dict):
                    continue
                current = local_path_from_item(item)
                if path_ok(current, target_dir, answer=False):
                    continue
                source_item = matching_index_item(source_index, item, index)
                source_rel = local_path_from_item(source_item)
                if not source_rel or is_remote(source_rel):
                    errors.append(f"源 images_index 不可用: qid={unit_key} part={item.get('placeholder') or index}")
                else:
                    field = next((name for name in ("path", "value", "rel_path", "src") if name in item), "path")
                    replacements.append({"container": item, "key": field, "value": source_rel})
                    asset_refs.append({"source_rel": source_rel, "kind": "asset"})

        check_answers = unit_key[1] == "" or "answer_images" in target_unit
        if check_answers:
            target_answers = target_unit.get("answer_images")
            source_answers = source_unit.get("answer_images")
            if not isinstance(target_answers, list) or not target_answers:
                refs, answer_errors = source_answer_refs(source_answers)
                if answer_errors:
                    errors.extend(f"qid={unit_key} {error}" for error in answer_errors)
                else:
                    replacements.append({
                        "container": target_unit,
                        "key": "answer_images",
                        "value": copy.deepcopy(source_answers),
                    })
                    asset_refs.extend(refs)
            else:
                for index, item in enumerate(target_answers):
                    current = local_path_from_item(item)
                    if path_ok(current, target_dir, answer=True):
                        continue
                    source_item = matching_answer_item(source_answers, item, index)
                    source_rel = local_path_from_item(source_item)
                    if not source_rel or is_remote(source_rel):
                        errors.append(f"源 answer_images 不可用: qid={unit_key} item={index}")
                    elif isinstance(item, dict):
                        replacements.append({"container": item, "key": "path", "value": source_rel})
                        asset_refs.append({"source_rel": source_rel, "kind": "answer"})
                    else:
                        replacements.append({"container": target_answers, "key": index, "value": source_rel})
                        asset_refs.append({"source_rel": source_rel, "kind": "answer"})

    return replacements, asset_refs, errors


def repair_one(target_info: dict[str, Any], candidates: list[Path], stamp: str) -> dict[str, Any]:
    target_json = Path(target_info["paper_json"])
    base = {**target_info, "source_candidates": [str(path) for path in candidates]}
    if not target_json.is_file():
        return {**base, "status": "incomplete", "reason": "目标 paper.json 不存在"}

    before_report = current_asset_report(target_json)
    if before_report.get("ok"):
        return {**base, "status": "already_complete", "reason": "", "remaining_asset_issues": 0}
    if not candidates:
        return {**base, "status": "incomplete", "reason": "K盘未找到相同 URL 的源试卷"}

    attempt_errors: list[str] = []
    for candidate_index, source_json in enumerate(candidates):
        try:
            target = read_json(target_json)
            source = read_json(source_json)
            replacements, asset_refs, errors = plan_shortage_repair(target, source, target_json.parent)
            if errors:
                attempt_errors.append(f"{source_json}: " + " | ".join(errors))
                continue
            if not replacements:
                attempt_errors.append(f"{source_json}: 未生成任何修复项")
                continue

            stage_dir = STAGE_ROOT / f"shortage_{stamp}" / f"{target_json.parent.name}_{candidate_index}"
            stage_dir.mkdir(parents=True, exist_ok=True)
            staged, denoised, copied_raw, stage_errors = stage_assets(asset_refs, source_json.parent, stage_dir)
            if stage_errors:
                attempt_errors.append(f"{source_json}: " + " | ".join(stage_errors))
                continue

            backup_json = target_json.with_name(f"paper.json.before_asset_shortage_repair_{stamp}.bak")
            shutil.copy2(target_json, backup_json)
            backup_root = target_json.parent / f".asset_shortage_backup_{stamp}"
            written_paths: list[str] = []
            for source_rel, stage_path in staged.items():
                relative = Path(source_rel.replace("\\", os.sep).replace("/", os.sep))
                destination = target_json.parent / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    backup = backup_root / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destination, backup)
                os.replace(stage_path, destination)
                written_paths.append(str(destination))

            for replacement in replacements:
                replacement["container"][replacement["key"]] = replacement["value"]
            temp_json = target_json.with_name(f"paper.__asset_repair_{os.getpid()}.json")
            temp_json.write_text(json.dumps(target, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp_json, target_json)

            after_report = current_asset_report(target_json)
            remaining = len(after_report.get("issues") or [])
            return {
                **base,
                "status": "repaired" if after_report.get("ok") else "validation_failed",
                "source_json": str(source_json),
                "replacements": len(replacements),
                "unique_assets_written": len(written_paths),
                "denoised_assets": denoised,
                "raw_non_raster_assets": copied_raw,
                "paper_json_backup": str(backup_json),
                "remaining_asset_issues": remaining,
                "reason": "" if after_report.get("ok") else json.dumps(after_report.get("issues") or [], ensure_ascii=False),
            }
        except Exception as exc:
            attempt_errors.append(f"{source_json}: {exc}")

    return {
        **base,
        "status": "incomplete",
        "remaining_asset_issues": len(before_report.get("issues") or []),
        "reason": " || ".join(attempt_errors),
    }


def main() -> int:
    targets = asset_failed_targets()
    candidates_by_url = cached_source_candidates(targets)
    if candidates_by_url:
        print(f"Reusing cached K-drive URL index: {len(candidates_by_url)} URLs", flush=True)
    else:
        candidates_by_url = source_candidates(targets)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results: list[dict[str, Any]] = []

    with ProcessPoolExecutor(max_workers=WORKERS) as executor:
        future_map = {
            executor.submit(repair_one, target, candidates_by_url.get(target["url"], []), stamp): target
            for target in targets
        }
        done = 0
        for future in as_completed(future_map):
            result = future.result()
            results.append(result)
            done += 1
            if done % 10 == 0 or done == len(targets):
                print(f"progress={done}/{len(targets)}", flush=True)

    results.sort(key=lambda item: (item["subject"], item["paper_json"]))
    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    payload = {
        "target_root": str(TARGET_ROOT),
        "source_root": str(SOURCE_ROOT),
        "workers": WORKERS,
        "target_papers": len(targets),
        "status_counts": counts,
        "results": results,
    }
    RESULT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False))
    print(f"result={RESULT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
