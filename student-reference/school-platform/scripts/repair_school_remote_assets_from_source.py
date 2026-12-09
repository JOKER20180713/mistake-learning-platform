# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from batch_denoise_answer_images import (
    IMAGE_EXTENSIONS,
    _format_for_path,
    _save_image,
    denoise_answer_image,
)


TARGET_ROOT = Path(r"reference-input\学校试卷")
SOURCE_ROOT = Path(__import__("os").environ["PRIVATE_ASSET_SOURCE_DIR"])
FAILURE_REPORT = Path(r"reference-input\school_paper_guard_failures.json")
RESULT_PATH = Path(r"reference-input\school_remote_asset_repair_result.json")
STAGE_ROOT = Path(r"reference-input\_remote_asset_stage_work")
THRESHOLD = 238
COLOR_DELTA_THRESHOLD = 25
MIN_ASSET_SIZE = 0
MIN_ANSWER_IMAGE_SIZE = 1000
REMOTE_RE = re.compile(r"^(?:https?:)?//|^data:", re.I)


def is_remote(value: Any) -> bool:
    return bool(REMOTE_RE.search(str(value or "").strip()))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def target_remote_papers() -> list[dict[str, Any]]:
    report = read_json(FAILURE_REPORT)
    out = []
    for paper in report.get("failures") or []:
        issues = [
            issue for issue in (paper.get("asset_issues") or [])
            if str(issue.get("type") or "").endswith("_remote_url")
        ]
        if issues:
            out.append({
                "subject": paper.get("subject", ""),
                "title": paper.get("title", ""),
                "url": paper.get("url", ""),
                "paper_json": paper.get("paper_json", ""),
                "remote_issue_count": len(issues),
            })
    return out


def source_candidates(targets: list[dict[str, Any]]) -> dict[str, list[Path]]:
    tokens = []
    for item in targets:
        match = re.search(r"/(\d+p\d+)\.html", str(item.get("url") or ""))
        if match:
            tokens.append(re.escape(match.group(1)))
    if not tokens:
        return {}

    result = subprocess.run(
        ["rg", "-l", "--no-messages", "-g", "paper.json", "|".join(sorted(set(tokens))), str(SOURCE_ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    by_url: dict[str, list[Path]] = {}
    for line in result.stdout.splitlines():
        path = Path(line.strip())
        if not path.is_file():
            continue
        try:
            url = str(read_json(path).get("url") or "").strip()
        except Exception:
            continue
        if url:
            by_url.setdefault(url, []).append(path)
    return by_url


def unit_map(data: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for record in data.get("records") or []:
        if not isinstance(record, dict):
            continue
        record_qid = str(record.get("qid") or "")
        out[(record_qid, "")] = record
        for sub in record.get("sub_questions") or []:
            if isinstance(sub, dict):
                out[(record_qid, str(sub.get("qid") or ""))] = sub
    return out


def find_index_item(items: Any, wanted: dict[str, Any], index: int) -> dict[str, Any] | None:
    if not isinstance(items, list):
        return None
    placeholder = str(wanted.get("placeholder") or "")
    if placeholder:
        for item in items:
            if isinstance(item, dict) and str(item.get("placeholder") or "") == placeholder:
                return item
    return items[index] if index < len(items) and isinstance(items[index], dict) else None


def find_answer_item(items: Any, wanted: Any, index: int) -> Any:
    if not isinstance(items, list):
        return None
    key = str(wanted.get("key") or "") if isinstance(wanted, dict) else ""
    if key:
        for item in items:
            if isinstance(item, dict) and str(item.get("key") or "") == key:
                return item
    return items[index] if index < len(items) else None


def local_path_from_item(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("path") or item.get("value") or item.get("rel_path") or item.get("src") or "").strip()
    return str(item or "").strip()


def plan_replacements(target: dict[str, Any], source: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    target_units = unit_map(target)
    source_units = unit_map(source)
    replacements: list[dict[str, Any]] = []
    errors: list[str] = []

    for unit_key, target_unit in target_units.items():
        source_unit = source_units.get(unit_key)
        if source_unit is None:
            if any(is_remote(value) for value in (target_unit.get("images_map") or {}).values()):
                errors.append(f"源题目不存在: record_qid={unit_key[0]} sub_qid={unit_key[1]}")
            continue

        target_map = target_unit.get("images_map")
        source_map = source_unit.get("images_map")
        if isinstance(target_map, dict):
            for key, value in target_map.items():
                if not is_remote(value):
                    continue
                source_value = source_map.get(key) if isinstance(source_map, dict) else None
                source_rel = str(source_value or "").strip()
                if not source_rel or is_remote(source_rel):
                    errors.append(f"源 images_map 仍非本地: qid={unit_key} part={key}")
                else:
                    replacements.append({"container": target_map, "key": key, "source_rel": source_rel, "kind": "asset"})

        target_index = target_unit.get("images_index")
        source_index = source_unit.get("images_index")
        if isinstance(target_index, list):
            for index, item in enumerate(target_index):
                if not isinstance(item, dict):
                    continue
                current = local_path_from_item(item)
                if not is_remote(current):
                    continue
                source_item = find_index_item(source_index, item, index)
                source_rel = local_path_from_item(source_item)
                if not source_rel or is_remote(source_rel):
                    errors.append(f"源 images_index 仍非本地: qid={unit_key} part={item.get('placeholder') or index}")
                else:
                    field = next((name for name in ("path", "value", "rel_path", "src") if name in item), "path")
                    replacements.append({"container": item, "key": field, "source_rel": source_rel, "kind": "asset"})

        target_answers = target_unit.get("answer_images")
        source_answers = source_unit.get("answer_images")
        if isinstance(target_answers, list):
            for index, item in enumerate(target_answers):
                current = local_path_from_item(item)
                if not is_remote(current):
                    continue
                source_item = find_answer_item(source_answers, item, index)
                source_rel = local_path_from_item(source_item)
                if not source_rel or is_remote(source_rel):
                    errors.append(f"源 answer_images 仍非本地: qid={unit_key} item={index}")
                else:
                    if isinstance(item, dict):
                        replacements.append({"container": item, "key": "path", "source_rel": source_rel, "kind": "answer"})
                    else:
                        replacements.append({"container": target_answers, "key": index, "source_rel": source_rel, "kind": "answer"})

    return replacements, errors


def safe_source_asset(source_dir: Path, relative: str, min_size: int) -> tuple[Path | None, str]:
    normalized = relative.replace("\\", os.sep).replace("/", os.sep)
    candidate = (source_dir / normalized).resolve()
    try:
        candidate.relative_to(source_dir.resolve())
    except ValueError:
        return None, f"源路径越界: {relative}"
    if not candidate.is_file():
        return None, f"源文件不存在: {candidate}"
    size = candidate.stat().st_size
    if size < min_size:
        return None, f"源文件过小: {candidate} ({size} bytes < {min_size})"
    return candidate, ""


def stage_assets(
    replacements: list[dict[str, Any]], source_dir: Path, temp_dir: Path
) -> tuple[dict[str, Path], int, int, list[str]]:
    staged: dict[str, Path] = {}
    denoised = 0
    copied_raw = 0
    errors: list[str] = []
    kinds_by_rel: dict[str, set[str]] = {}
    for item in replacements:
        kinds_by_rel.setdefault(item["source_rel"], set()).add(item["kind"])

    for source_rel, kinds in kinds_by_rel.items():
        min_size = MIN_ANSWER_IMAGE_SIZE if "answer" in kinds else MIN_ASSET_SIZE
        source_path, error = safe_source_asset(source_dir, source_rel, min_size)
        if error or source_path is None:
            errors.append(error)
            continue
        normalized = Path(source_rel.replace("\\", os.sep).replace("/", os.sep))
        stage_path = temp_dir / normalized
        stage_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if source_path.suffix.lower() in IMAGE_EXTENSIONS:
                image = denoise_answer_image(source_path, THRESHOLD, COLOR_DELTA_THRESHOLD)
                _save_image(image, stage_path, _format_for_path(stage_path))
                denoised += 1
            else:
                shutil.copy2(source_path, stage_path)
                copied_raw += 1
            staged[source_rel] = stage_path
        except Exception as exc:
            errors.append(f"源图片无法完整解码或降噪失败: {source_path} :: {exc}")
    return staged, denoised, copied_raw, errors


def repair_paper(target_info: dict[str, Any], candidates: list[Path], stamp: str) -> dict[str, Any]:
    target_json = Path(target_info["paper_json"])
    base = {**target_info, "source_candidates": [str(path) for path in candidates]}
    if not target_json.is_file():
        return {**base, "status": "incomplete", "reason": "目标 paper.json 不存在"}
    if not candidates:
        return {**base, "status": "incomplete", "reason": "K盘未找到相同 URL 的源试卷"}

    attempt_errors: list[str] = []
    for source_json in candidates:
        try:
            target = read_json(target_json)
            source = read_json(source_json)
            replacements, errors = plan_replacements(target, source)
            if errors:
                attempt_errors.append(f"{source_json}: " + " | ".join(errors))
                continue
            if not replacements:
                attempt_errors.append(f"{source_json}: 没有找到可替换的远程资源字段")
                continue

            stage_dir = STAGE_ROOT / f"run_{stamp}" / f"{target_json.parent.name}_{len(attempt_errors)}"
            stage_dir.mkdir(parents=True, exist_ok=True)
            staged, denoised, copied_raw, stage_errors = stage_assets(
                replacements, source_json.parent, stage_dir
            )
            if stage_errors:
                attempt_errors.append(f"{source_json}: " + " | ".join(stage_errors))
                continue

            backup_json = target_json.with_name(f"paper.json.before_remote_asset_repair_{stamp}.bak")
            shutil.copy2(target_json, backup_json)
            asset_backup_root = target_json.parent / f".remote_asset_backup_{stamp}"
            committed = 0
            for source_rel, stage_path in staged.items():
                relative = Path(source_rel.replace("\\", os.sep).replace("/", os.sep))
                destination = target_json.parent / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    backup_asset = asset_backup_root / relative
                    backup_asset.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destination, backup_asset)
                os.replace(stage_path, destination)
                committed += 1

            for replacement in replacements:
                replacement["container"][replacement["key"]] = replacement["source_rel"]
            temp_json = target_json.with_name(f"paper.__remote_repair_{os.getpid()}.json")
            temp_json.write_text(json.dumps(target, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp_json, target_json)

            return {
                **base,
                "status": "repaired",
                "source_json": str(source_json),
                "replacements": len(replacements),
                "unique_assets_written": committed,
                "denoised_assets": denoised,
                "raw_non_raster_assets": copied_raw,
                "paper_json_backup": str(backup_json),
                "reason": "",
            }
        except Exception as exc:
            attempt_errors.append(f"{source_json}: {exc}")

    return {**base, "status": "incomplete", "reason": " || ".join(attempt_errors)}


def main() -> int:
    targets = target_remote_papers()
    candidates_by_url = source_candidates(targets)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results = []
    for index, target in enumerate(targets, start=1):
        result = repair_paper(target, candidates_by_url.get(target["url"], []), stamp)
        results.append(result)
        print(
            f"progress={index}/{len(targets)} status={result['status']} "
            f"subject={target['subject']} title={target['title']}",
            flush=True,
        )

    payload = {
        "target_root": str(TARGET_ROOT),
        "source_root": str(SOURCE_ROOT),
        "threshold": THRESHOLD,
        "color_delta_threshold": COLOR_DELTA_THRESHOLD,
        "target_papers": len(targets),
        "repaired_papers": sum(1 for item in results if item["status"] == "repaired"),
        "incomplete_papers": sum(1 for item in results if item["status"] == "incomplete"),
        "results": results,
    }
    RESULT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"repaired_papers={payload['repaired_papers']}")
    print(f"incomplete_papers={payload['incomplete_papers']}")
    print(f"result={RESULT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
