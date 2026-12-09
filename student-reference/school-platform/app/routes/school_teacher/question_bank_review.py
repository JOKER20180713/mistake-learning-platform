# -*- coding: utf-8 -*-
from __future__ import annotations

import atexit
import base64
import hashlib
import html as html_lib
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import requests
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, send_file
from PIL import Image, UnidentifiedImageError

from app.db import (
    allocate_question_qids,
    allocate_tmp_qids,
    ensure_question_bank_question_core_schema,
    ensure_question_qid_recycle_tables,
    ensure_question_upload_staging_tables,
    get_db,
    release_tmp_qids,
)
from app.services.user_upload_cache import USER_UPLOAD_ROOT, finalize_completed_cache
from app.services.formal_question_canonical import canonical_source_values, row_value
from app.services.codex_upload_processor import (
    _output_summary,
    _replace_legacy_math_delimiters,
    create_job,
    latest_job,
    launch_job,
    prepare_job_resume,
    reopen_accepted_job_for_processing,
)
from app.routes.authadmins import current_platform_admin, ensure_platform_admin_tables
from app.routes.school_teacher.question_bank import (
    _ensure_tables,
    _find_standard_page_jsons,
    _standard_record_normalized_text,
    _standard_staging_payload,
    _stage_standard_folder_import,
)
bp = Blueprint("school_teacher_question_bank_review", __name__)

SIMILARITY_POLICY_VERSION = "original-dedup-v2-choice-hard"

_question_vector_process: subprocess.Popen | None = None
_question_vector_process_lock = threading.Lock()


def _build_question_document(*args, **kwargs):
    """Load the heavy scipy-backed vector package only for similarity work."""
    from app.algorithms.similarity.formal_dedup import build_formal_question_document

    return build_formal_question_document(*args, **kwargs)


def _question_vector_python() -> str:
    """Use the CUDA Python for vector search, not the CPU-only web venv."""
    configured = str(os.getenv("QUESTION_VECTOR_PYTHON") or "").strip()
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            raise RuntimeError(f"question_vector_python_not_found:{path}")
        return str(path)
    # On Windows, sys.base_prefix points at the interpreter that created the
    # venv.  This project intentionally keeps the lightweight Flask venv on a
    # CPU torch build while the base interpreter owns torch+cu126.
    base_python = Path(sys.base_prefix) / ("python.exe" if os.name == "nt" else "bin/python")
    return str(base_python) if base_python.is_file() else sys.executable


def _ensure_question_vector_service(url: str) -> None:
    """Start the dedicated multi-vector service on demand, never the legacy index."""
    global _question_vector_process
    health_url = url.rsplit("/v1/", 1)[0] + "/health"
    local = requests.Session()
    local.trust_env = False
    try:
        if local.get(health_url, timeout=0.8).ok:
            return
    except requests.RequestException:
        pass
    with _question_vector_process_lock:
        try:
            if local.get(health_url, timeout=0.8).ok:
                return
        except requests.RequestException:
            pass
        if _question_vector_process is None or _question_vector_process.poll() is not None:
            project_root = Path(__file__).resolve().parents[3]
            _question_vector_process = subprocess.Popen(
                [_question_vector_python(), "-m", "uvicorn", "question_vector.service:app", "--host", "127.0.0.1", "--port", "7002", "--no-access-log"],
                cwd=str(project_root), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            process = _question_vector_process
            atexit.register(lambda: process.poll() is None and process.terminate())
        # Importing the local ML stack from the J: volume can take several
        # minutes on a cold Windows start. A 30-second deadline falsely marked
        # the service unavailable while uvicorn was still importing normally.
        deadline = time.time() + 300
        while time.time() < deadline:
            if _question_vector_process.poll() is not None:
                raise RuntimeError("similarity_vector_service_start_failed")
            try:
                if local.get(health_url, timeout=1).ok:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.4)
        raise RuntimeError("similarity_vector_service_start_timeout")

TERMINAL_ITEM_STATUSES = {"confirmed", "discarded"}
SUBJECT_IDS = {
    "语文": 81,
    "数学": 82,
    "英语": 83,
    "物理": 84,
    "化学": 85,
    "生物": 86,
    "政治": 87,
    "历史": 88,
    "地理": 89,
}

FORMAL_HIERARCHY_CATEGORIES = (
    ("chapter_practice", "章节练习", "教材、章节、小节与专题练习"),
    ("school_paper", "学校试卷", "按学科查看学校试卷及其题目"),
    ("gaokao_real", "高考真题", "按学科、年份和试卷查看真题"),
    ("user_upload", "用户上传", "区分学生、老师与学校层级"),
    ("ai_generated", "AI生成", "查看 AI 生成的试卷、专题与题目"),
    ("premium_album", "精品专辑", "递归查看专辑、子专辑与专题"),
)

FORMAL_HIERARCHY_SCOPE_LABELS = {
    "student": "学生上传",
    "teacher": "老师上传",
    "school": "学校上传",
}

INTAKE_SOURCE_CATEGORIES = {
    "chapter_practice": {"label": "章节练习", "paper_kind": "practice_paper", "root_name": "章节练习", "json_name": "questions.json"},
    "school_paper": {"label": "学校试卷", "paper_kind": "school_exam_paper", "root_name": "学校试卷", "json_name": "paper.json"},
    "gaokao_real": {"label": "高考真题", "paper_kind": "exam_paper", "root_name": "高考真题", "json_name": "paper.json"},
    "premium_album": {"label": "精品专辑", "paper_kind": "practice_paper", "root_name": "精品专辑", "json_name": "page.json"},
}


def _intake_source_category(value: Any) -> str:
    category = str(value or "school_paper").strip()
    return category if category in INTAKE_SOURCE_CATEGORIES else ""


def _intake_paper_kind(category: str) -> str:
    return str(INTAKE_SOURCE_CATEGORIES.get(category, {}).get("paper_kind") or "school_exam_paper")


def _current_reviewer() -> dict[str, Any] | None:
    return current_platform_admin()


def _positive_int(value: Any, default: int, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except Exception:
        number = default
    number = max(1, number)
    return min(number, maximum) if maximum else number


def _json_object(value: Any) -> dict[str, Any]:
    try:
        data = json.loads(str(value or "{}"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _json_list(value: Any) -> list[Any]:
    try:
        data = json.loads(str(value or "[]"))
        return data if isinstance(data, list) else []
    except (TypeError, ValueError, json.JSONDecodeError):
        return []


def _json_array(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _intake_root(category: str) -> Path:
    metadata = INTAKE_SOURCE_CATEGORIES[category]
    configured = {
        "chapter_practice": os.getenv("CHAPTER_PRACTICE_ROOT"),
        "school_paper": os.getenv("SCHOOL_PAPER_ROOT") or os.getenv("REAL_PAPER_ROOT") or os.getenv("PAPER_ROOT"),
        "gaokao_real": os.getenv("GAOKAO_REAL_ROOT"),
        "premium_album": os.getenv("PREMIUM_ALBUM_ROOT"),
    }.get(category)
    return Path(configured).resolve() if configured else (Path(__file__).resolve().parents[4] / metadata["root_name"]).resolve()


def _paper_root() -> Path:
    return _intake_root("school_paper")


def _safe_intake_json(category: str, relative_path: str) -> Path | None:
    root = _intake_root(category)
    expected_name = str(INTAKE_SOURCE_CATEGORIES[category]["json_name"])
    candidate = (root / str(relative_path or "")).resolve()
    if candidate.is_dir():
        candidate = candidate / expected_name
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() and candidate.name.lower() == expected_name else None


def _safe_intake_folder(category: str, relative_path: str) -> Path | None:
    root = _intake_root(category)
    candidate = (root / str(relative_path or "")).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_dir() else None


def _safe_paper_json(relative_path: str) -> Path | None:
    return _safe_intake_json("school_paper", relative_path)


def _paper_subject(subject_dir: str) -> str:
    return subject_dir.split("_", 1)[1].strip() if "_" in subject_dir else subject_dir


def _paper_identity(subject_dir: str, folder_name: str) -> str:
    match = re.match(r"(paper_\d+)", folder_name)
    if not match:
        raise ValueError("invalid_paper_folder")
    return f"{subject_dir}::{match.group(1)}"


def _paper_title(folder_name: str) -> str:
    return folder_name.split("__", 1)[1].strip() if "__" in folder_name else folder_name


def _read_intake_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _intake_records(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("records", "questions", "items"):
            value = data.get(key)
            if isinstance(value, list):
                return value
    return []


def _intake_subject_name(root: Path, json_path: Path) -> tuple[str, str]:
    first = json_path.relative_to(root).parts[0]
    subject = _paper_subject(first)
    if subject.startswith("高中") and subject.endswith("专辑"):
        subject = subject[2:-2]
    return first, subject


def _intake_identity(category: str, root: Path, json_path: Path) -> str:
    if category in {"school_paper", "gaokao_real"}:
        try:
            legacy_identity = _paper_identity(json_path.parent.parent.name, json_path.parent.name)
            # Keep existing school-paper identities stable, while ensuring a
            # gaokao paper with the same subject/paper number cannot collide.
            return legacy_identity if category == "school_paper" else f"{category}::{legacy_identity}"
        except ValueError:
            pass
    relative = json_path.relative_to(root).as_posix()
    digest = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:24]
    return f"{category}::{digest}"


def _intake_title(category: str, json_path: Path, data: Any) -> str:
    if category in {"school_paper", "gaokao_real"}:
        return _paper_title(json_path.parent.name)
    if isinstance(data, dict):
        declared = str(data.get("title") or data.get("name") or "").strip()
        if declared:
            return declared
    return json_path.parent.name


def _intake_source_url(data: Any) -> str:
    return str(data.get("url") or data.get("source_url") or "").strip() if isinstance(data, dict) else ""


def _intake_json_paths(category: str, root: Path) -> list[Path]:
    expected_name = str(INTAKE_SOURCE_CATEGORIES[category]["json_name"])
    if category == "school_paper":
        paths = []
        for subject_path in root.iterdir():
            if not subject_path.is_dir():
                continue
            paths.extend(folder / expected_name for folder in subject_path.iterdir() if folder.is_dir() and (folder / expected_name).is_file())
        return sorted(paths, key=lambda path: str(path).lower())
    return sorted(
        (path for path in root.rglob(expected_name) if path.is_file() and not any(part.startswith(".") for part in path.relative_to(root).parts)),
        key=lambda path: str(path).lower(),
    )


def _complete_intake_paper_ids(db, paper_ids: list[str] | set[str]) -> set[str]:
    """Return complete papers among only the caller's current catalog slice.

    Completion still requires every active staging item to be confirmed and
    formalized.  The previous implementation aggregated the entire staging and
    paper-question tables on every catalog read and every fast-import request;
    that became a multi-second/full-database scan once the formal bank grew.
    """
    targets = list(dict.fromkeys(str(paper_id) for paper_id in paper_ids if paper_id))
    if not targets:
        return set()

    completed: set[str] = set()
    # Stay below SQLite's parameter limit while keeping every query indexable by
    # the requested paper_id/upload_id instead of rebuilding a global summary.
    for offset in range(0, len(targets), 400):
        chunk = targets[offset:offset + 400]
        placeholders = ",".join("?" for _ in chunk)
        batches = db.execute(
            f"""
            SELECT b.upload_id, b.paper_id, b.expected_item_count
              FROM question_bank_upload_batches b
              JOIN question_bank_papers p
                ON p.paper_id=b.paper_id AND p.upload_id=b.upload_id
             WHERE b.paper_id IN ({placeholders})
               AND b.status='confirmed' AND b.expected_item_count>0
            """,
            chunk,
        ).fetchall()
        if not batches:
            continue

        upload_ids = [str(row["upload_id"]) for row in batches]
        upload_placeholders = ",".join("?" for _ in upload_ids)
        item_counts = {
            str(row["upload_id"]): row
            for row in db.execute(
                f"""
                SELECT upload_id,
                       COUNT(*) AS total,
                       SUM(CASE WHEN status='confirmed' THEN 1 ELSE 0 END) AS confirmed,
                       SUM(CASE WHEN COALESCE(formal_qid, '')<>'' THEN 1 ELSE 0 END) AS formalized
                  FROM question_bank_upload_staging_items INDEXED BY idx_qb_upload_staging_upload
                 WHERE upload_id IN ({upload_placeholders})
                   AND COALESCE(review_action, '')<>'source_record_superseded'
                 GROUP BY upload_id
                """,
                upload_ids,
            ).fetchall()
        }
        batch_paper_ids = [str(row["paper_id"]) for row in batches]
        paper_placeholders = ",".join("?" for _ in batch_paper_ids)
        linked_ids = {
            str(row["paper_id"])
            for row in db.execute(
                f"SELECT DISTINCT paper_id FROM question_bank_paper_questions WHERE paper_id IN ({paper_placeholders})",
                batch_paper_ids,
            ).fetchall()
            if row["paper_id"]
        }
        for batch in batches:
            paper_id = str(batch["paper_id"])
            if paper_id not in linked_ids:
                continue
            counts = item_counts.get(str(batch["upload_id"]))
            if counts is None:
                completed.add(paper_id)
                continue
            expected = int(batch["expected_item_count"])
            if (
                int(counts["total"] or 0) == expected
                and int(counts["confirmed"] or 0) == expected
                and int(counts["formalized"] or 0) == expected
            ):
                completed.add(paper_id)
    return completed


def _intake_catalog_states(db, category: str, root: Path, source_paths: list[Path]) -> dict[str, str]:
    """Return every source file's catalog state without per-file SQL queries."""
    identities = {
        source_json.relative_to(root).as_posix(): _intake_identity(category, root, source_json)
        for source_json in source_paths
    }
    imported_ids = _complete_intake_paper_ids(db, set(identities.values()))
    batched_ids: set[str] = set()
    target_ids = list(dict.fromkeys(identities.values()))
    for offset in range(0, len(target_ids), 400):
        chunk = target_ids[offset:offset + 400]
        placeholders = ",".join("?" for _ in chunk)
        batched_ids.update(
            str(row["paper_id"])
            for row in db.execute(
                f"SELECT DISTINCT paper_id FROM question_bank_upload_batches WHERE paper_id IN ({placeholders})",
                chunk,
            ).fetchall()
            if row["paper_id"]
        )
    states: dict[str, str] = {}
    for source_json in source_paths:
        relative_path = source_json.relative_to(root).as_posix()
        paper_id = identities[relative_path]
        states[relative_path] = (
            "imported" if paper_id in imported_ids else ("batched" if paper_id in batched_ids else "available")
        )
    return states


def _expand_intake_selections(
    category: str,
    payload: dict[str, Any],
    *,
    db=None,
    allowed_states: set[str] | None = None,
) -> tuple[list[str], str]:
    """Resolve hierarchy nodes and return one caller-requested processing slice."""
    root = _intake_root(category)
    selections = payload.get("selections")
    if selections is None:
        relative_paths = payload.get("relative_paths") or []
        if not isinstance(relative_paths, list):
            return [], "invalid_selections"
        selections = [{"type": "material", "path": path} for path in relative_paths]
    if not isinstance(selections, list) or not selections:
        return [], "one_to_two_hundred_papers_required"

    source_paths: list[Path] | None = None
    resolved: dict[str, None] = {}
    resolved_sources: dict[str, Path] = {}
    for selection in selections:
        if not isinstance(selection, dict):
            return [], "invalid_selections"
        node_type = str(selection.get("type") or "material")
        relative_path = str(selection.get("path") or "")
        if node_type == "material":
            source_json = _safe_intake_json(category, relative_path)
            if not source_json:
                return [], "source_material_not_found"
            resolved_path = source_json.relative_to(root).as_posix()
            resolved[resolved_path] = None
            resolved_sources[resolved_path] = source_json
        elif node_type == "folder":
            folder = _safe_intake_folder(category, relative_path)
            if not folder:
                return [], "source_folder_not_found"
            if source_paths is None:
                source_paths = _intake_json_paths(category, root)
            for source_json in source_paths:
                try:
                    source_json.relative_to(folder)
                except ValueError:
                    continue
                resolved_path = source_json.relative_to(root).as_posix()
                resolved[resolved_path] = None
                resolved_sources[resolved_path] = source_json
        else:
            return [], "invalid_selection_type"
    if allowed_states is not None:
        if db is None:
            raise ValueError("db is required when filtering intake states")
        catalog_states = _intake_catalog_states(db, category, root, list(resolved_sources.values()))
        resolved = {
            relative_path: None
            for relative_path in resolved
            if catalog_states.get(relative_path) in allowed_states
        }
    if not resolved:
        if allowed_states is not None:
            return [], "no_actionable_materials"
        return [], "one_to_two_hundred_papers_required"
    if len(resolved) > 20000:
        return [], "selection_exceeds_twenty_thousand_papers"

    values = list(resolved)
    try:
        offset = max(0, int(payload.get("selection_offset", 0)))
        limit = int(payload.get("selection_limit", 200))
    except (TypeError, ValueError):
        return [], "invalid_selection_slice"
    if limit < 1 or limit > 200:
        return [], "invalid_selection_slice"
    sliced = values[offset:offset + limit]
    if not sliced:
        return [], "selection_slice_is_empty"
    return sliced, ""


def _record_own_content(record: dict[str, Any]) -> str:
    """Return one record's own stem without duplicating equivalent fields."""
    return str(
        record.get("stem_html_tex")
        or record.get("stem_html")
        or record.get("question_content")
        or record.get("text")
        or record.get("stem_text")
        or ""
    ).strip()


def _record_content_parts(record: dict[str, Any]) -> list[str]:
    """Collect parent and nested sub-question stems in source order.

    Chinese paper JSON commonly uses an empty parent ``stem_html`` for
    dictation, composition and other grouped questions, while placing the real
    question text in ``sub_questions``.  The formal table stores only hashes
    and payload references, but ingestion still needs the complete effective
    text to validate and hash the question.
    """
    parts: list[str] = []
    own_content = _record_own_content(record)
    if own_content:
        parts.append(own_content)
    sub_questions = record.get("sub_questions")
    if isinstance(sub_questions, list):
        for sub_question in sub_questions:
            if isinstance(sub_question, dict):
                parts.extend(_record_content_parts(sub_question))
            elif sub_question is not None and str(sub_question).strip():
                parts.append(str(sub_question).strip())
    return parts


def _record_content(record: dict[str, Any]) -> str:
    return "\n".join(_record_content_parts(record))


def _normalized_content_text(content: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(content or ""))).strip()


def _normalized_record_text(record: dict[str, Any]) -> str:
    return _normalized_content_text(_record_content(record))


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _staging_question_record(parsed: dict[str, Any]) -> dict[str, Any]:
    """Flatten the staging wrapper into the actual structured question."""
    raw_record = parsed.get("raw_record") if isinstance(parsed.get("raw_record"), dict) else {}
    content_record = parsed.get("content") if isinstance(parsed.get("content"), dict) else {}
    record = {**raw_record, **content_record}
    for key in ("subject_id", "question_type", "qtype", "type_label", "block_type"):
        if key not in record and parsed.get(key) not in (None, ""):
            record[key] = parsed.get(key)
    return record


def _staging_similarity_content(parsed: dict[str, Any], fallback: str = "") -> str:
    return _record_content(_staging_question_record(parsed)) or str(fallback or "").strip()


def _similarity_query_hash(content: Any) -> str:
    normalized = _normalized_content_text(content)
    return _content_hash(f"{SIMILARITY_POLICY_VERSION}\n{normalized}") if normalized else ""


def _reviewer_name(db, reviewer: dict[str, Any]) -> str:
    ensure_platform_admin_tables(db)
    row = db.execute("SELECT name FROM platform_admin_accounts WHERE id=?", (int(reviewer["uid"]),)).fetchone()
    return str(row["name"] if row and row["name"] else reviewer.get("name") or reviewer["uid"])


def _batch_payload(row) -> dict[str, Any]:
    data = dict(row)
    for key in ("item_count", "pending_count", "confirmed_count", "discarded_count"):
        data[key] = int(data.get(key) or 0)
    data["uploader"] = data.get("uploader_name") or (
        f'{data.get("owner_type") or "unknown"}:{data.get("owner_id")}'
        if data.get("owner_id") is not None
        else (data.get("owner_type") or "unknown")
    )
    return data


def _batch_row(db, upload_id: str):
    return db.execute(
        """
        SELECT b.*,
               CASE
                 WHEN b.owner_type='teacher' THEN MAX(tp.name)
                 WHEN b.owner_type='platform_admin' THEN MAX(pa.name)
               END AS uploader_name,
               COUNT(i.id) AS item_count,
               SUM(CASE WHEN i.status NOT IN ('confirmed', 'discarded') THEN 1 ELSE 0 END) AS pending_count,
               SUM(CASE WHEN i.status='confirmed' THEN 1 ELSE 0 END) AS confirmed_count,
               SUM(CASE WHEN i.status='discarded' THEN 1 ELSE 0 END) AS discarded_count
        FROM question_bank_upload_batches b
        LEFT JOIN question_bank_upload_staging_items i ON i.upload_id=b.upload_id
        LEFT JOIN teacher_profiles tp
          ON b.owner_type='teacher' AND CAST(tp.id AS TEXT)=CAST(b.owner_id AS TEXT)
        LEFT JOIN platform_admin_accounts pa
          ON b.owner_type='platform_admin' AND CAST(pa.id AS TEXT)=CAST(b.owner_id AS TEXT)
        WHERE b.upload_id=?
        GROUP BY b.upload_id
        """,
        (upload_id,),
    ).fetchone()


def _answer_image_evidence(
    parsed: dict[str, Any], paper_id: Any, source_path: Any, inline_data: bool = False,
) -> list[dict[str, Any]]:
    """Build review-safe URLs and byte hashes for answer-content images.

    Some paper JSON files do not declare ``answer_images`` even though the files
    exist beside ``paper.json``.  Treat ``<qid>_ans_image_<n>.<ext>`` in the
    paper's ``answer_images`` directory as the authoritative fallback index.
    """
    records: list[dict[str, Any]] = []
    qid_groups: list[tuple[str, str]] = []

    def collect(record: dict[str, Any], group_label: str) -> None:
        qid = str(record.get("qid") or "").strip()
        if qid:
            qid_groups.append((qid, group_label))
        images = record.get("answer_images")
        if isinstance(images, list):
            for index, image in enumerate(images, 1):
                if not isinstance(image, dict):
                    continue
                raw_path = str(image.get("path") or "").strip().replace("\\", "/").lstrip("/")
                if not raw_path or ".." in Path(raw_path).parts:
                    continue
                records.append({
                    "key": str(image.get("key") or f"answer_{index}"),
                    "path": raw_path,
                    "group_label": group_label,
                })
        sub_questions = record.get("sub_questions")
        if isinstance(sub_questions, list):
            for index, sub_question in enumerate(sub_questions, 1):
                if isinstance(sub_question, dict):
                    label = str(sub_question.get("no") or sub_question.get("qid") or f"{group_label}.{index}")
                    collect(sub_question, label)

    collect(parsed, str(parsed.get("question_no") or parsed.get("qno") or parsed.get("qid") or "1"))
    paper_key = str(paper_id or parsed.get("paper_id") or "").strip()
    raw_source = str(source_path or "").strip()
    source = Path(raw_source) if raw_source else None
    base_dir = source.parent if source and source.suffix.lower() == ".json" else source

    # Merge files found by qid with explicitly declared metadata.  Directory
    # discovery is deliberately limited to the current paper and known image
    # extensions, and preserves question traversal/image-number order.
    if base_dir:
        answer_dir = base_dir / "answer_images"
        try:
            indexed_files: dict[str, list[tuple[int, Path]]] = {}
            filename_pattern = re.compile(
                r"^(.+)_ans_image_(\d+)\.(png|jpe?g|webp|bmp|gif)$", re.IGNORECASE,
            )
            if answer_dir.is_dir():
                for candidate in answer_dir.iterdir():
                    if not candidate.is_file():
                        continue
                    match = filename_pattern.match(candidate.name)
                    if not match:
                        continue
                    indexed_files.setdefault(match.group(1), []).append((int(match.group(2)), candidate))

            known_paths = {str(record["path"]).replace("\\", "/").casefold() for record in records}
            known_filenames = {Path(str(record["path"])).name.casefold() for record in records}
            seen_qids: set[str] = set()
            for qid, group_label in qid_groups:
                if qid in seen_qids:
                    continue
                seen_qids.add(qid)
                for image_number, candidate in sorted(
                    indexed_files.get(qid, []), key=lambda item: (item[0], item[1].name.casefold()),
                ):
                    relative_path = f"answer_images/{candidate.name}"
                    normalized_path = relative_path.casefold()
                    normalized_filename = candidate.name.casefold()
                    if normalized_path in known_paths or normalized_filename in known_filenames:
                        continue
                    known_paths.add(normalized_path)
                    known_filenames.add(normalized_filename)
                    records.append({
                        "key": f"{qid}_answer_{image_number:02d}",
                        "path": relative_path,
                        "group_label": group_label,
                    })
        except OSError:
            # Explicit JSON metadata can still be used if the directory is
            # temporarily unavailable (for example while a network disk wakes).
            pass

    for record in records:
        digest = ""
        local_exists = False
        inline_src = ""
        if base_dir:
            try:
                base = base_dir.resolve()
                candidate = (base / record["path"]).resolve()
                candidate.relative_to(base)
                if candidate.is_file():
                    raw = candidate.read_bytes()
                    digest = hashlib.sha256(raw).hexdigest()
                    local_exists = True
                    if inline_data:
                        mime_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
                        inline_src = f"data:{mime_type};base64,{base64.b64encode(raw).decode('ascii')}"
            except (OSError, ValueError):
                pass
        proxy_src = (
            f"/api/real-papers/{quote(paper_key, safe='')}/assets/{quote(record['path'], safe='/')}"
            if paper_key else ""
        )
        record["src"] = inline_src or proxy_src
        record["proxy_src"] = proxy_src
        record["resource_hash"] = digest or hashlib.sha256(record["path"].encode("utf-8")).hexdigest()
        record["short_hash"] = record["resource_hash"][:12]
        record["local_exists"] = local_exists
    return records


def _item_payload(row, inline_answer_images: bool = False) -> dict[str, Any]:
    data = dict(row)
    parsed = _json_object(data.pop("payload_json", None))
    if inline_answer_images:
        _attach_question_image_preview(parsed, data.get("source_path"))
    data["parsed_content"] = parsed
    data["option_hashes"] = _option_hashes(parsed)
    data["answer_image_evidence"] = _answer_image_evidence(
        parsed, data.get("paper_id"), data.get("source_path"), inline_data=inline_answer_images
    )
    return data


def _attach_question_image_preview(parsed: dict[str, Any], source_path: Any) -> None:
    """Expose legacy question_images through the shared preview image contract.

    Hash-review details already inline answer images because staging sources are
    not necessarily registered as real-paper folders.  Question images need the
    same treatment; otherwise their generic /real-papers asset URL can be a 404.
    """
    raw_source = str(source_path or "").strip()
    source = Path(raw_source) if raw_source else None
    base_dir = source.parent if source and source.suffix.lower() == ".json" else source
    raw_images = parsed.get("question_images")
    if not isinstance(raw_images, dict) or not raw_images:
        return

    existing_map = parsed.get("images_map")
    existing_index = parsed.get("images_index")
    images_map = dict(existing_map) if isinstance(existing_map, dict) else {}
    images_index = list(existing_index) if isinstance(existing_index, list) else []
    indexed_placeholders = {
        str(item.get("placeholder") or "").strip()
        for item in images_index
        if isinstance(item, dict)
    }
    for key, value in raw_images.items():
        path = str(
            value.get("path") or value.get("src") or value.get("url") or ""
            if isinstance(value, dict) else value or ""
        ).strip()
        if not path:
            continue
        placeholder = str(key).strip()
        if not placeholder.startswith("[["):
            placeholder = f"[[{placeholder}]]"
        src = path
        if base_dir and not re.match(r"^(?:https?:|data:|/)", path, re.IGNORECASE):
            try:
                base = base_dir.resolve()
                candidate = (base / path).resolve()
                candidate.relative_to(base)
                if candidate.is_file():
                    mime_type = (
                        "image/svg+xml"
                        if candidate.suffix.lower() == ".svg"
                        else mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
                    )
                    src = f"data:{mime_type};base64,{base64.b64encode(candidate.read_bytes()).decode('ascii')}"
            except (OSError, ValueError):
                pass
        images_map[placeholder] = src
        if placeholder not in indexed_placeholders:
            images_index.append({
                "placeholder": placeholder,
                "path": path,
                "src": src,
                "type": "formula" if "formula" in path.lower() else "image",
                "part": "stem",
            })
            indexed_placeholders.add(placeholder)
    parsed["images_map"] = images_map
    parsed["images_index"] = images_index


def _option_hashes(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """Hash option semantics independent of A/B/C/D position.

    Formula/image placeholders are replaced with their actual resource identity,
    so moving the same formula from option A to B keeps the same option hash.
    Options nested in Chinese ``sub_questions`` are included as well.
    """
    groups: list[tuple[str, dict[str, Any], list[Any]]] = []

    def collect(record: dict[str, Any], fallback_group: str) -> None:
        options = record.get("options")
        if isinstance(options, list) and options:
            group_label = str(
                record.get("no")
                or record.get("question_no")
                or record.get("qno")
                or record.get("qid")
                or fallback_group
            ).strip()
            groups.append((group_label, record, options))
        sub_questions = record.get("sub_questions")
        if isinstance(sub_questions, list):
            for index, sub_question in enumerate(sub_questions, 1):
                if isinstance(sub_question, dict):
                    collect(sub_question, f"{fallback_group}.{index}")

    collect(parsed, "1")
    if not groups:
        return []

    results: list[dict[str, Any]] = []
    multiple_groups = len(groups) > 1
    for group_label, record, options in groups:
        asset_map: dict[str, dict[str, Any]] = {}
        for asset in record.get("images_index") or []:
            if not isinstance(asset, dict):
                continue
            placeholder = str(asset.get("placeholder") or "").strip()
            if placeholder:
                asset_map[placeholder] = asset

        for index, option in enumerate(options):
            option_data = option if isinstance(option, dict) else {"text": option}
            raw_label = str(option_data.get("label") or chr(65 + index)).strip().upper()
            display_label = f"{group_label}-{raw_label}" if multiple_groups else raw_label
            raw = str(option_data.get("html") or option_data.get("text") or "")
            text = html_lib.unescape(re.sub(r"<[^>]+>", " ", raw))
            text = re.sub(r"\s+", " ", text).strip()
            if raw_label and text[: len(raw_label)].upper() == raw_label:
                text = text[len(raw_label):].lstrip(" \t.．、:：)）(（·-—Ł®")

            used_assets: list[dict[str, str]] = []
            canonical = text
            for placeholder in re.findall(r"\[\[[^\]]+\]\]", text):
                asset = asset_map.get(placeholder) or {}
                identity = str(asset.get("src") or asset.get("path") or placeholder).strip()
                asset_type = str(asset.get("type") or "asset").strip().lower()
                resource_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
                canonical = canonical.replace(placeholder, f"[[{asset_type}:{resource_hash}]]")
                used_assets.append({
                    "placeholder": placeholder,
                    "type": asset_type,
                    "src": str(asset.get("src") or ""),
                    "resource_hash": resource_hash,
                })
            canonical = re.sub(r"\s+", " ", canonical).strip()
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            results.append({
                "index": len(results),
                "label": display_label or chr(65 + index),
                "raw_label": raw_label or chr(65 + index),
                "group_label": group_label,
                "text": text,
                "canonical": canonical,
                "hash": digest,
                "short_hash": digest[:12],
                "assets": used_assets,
            })
    return results


def _option_hash_signature(parsed: dict[str, Any]) -> tuple[str, ...]:
    """Return an order-independent, duplicate-preserving option signature."""
    return tuple(sorted(str(option["hash"]) for option in _option_hashes(parsed)))


def _formal_payload_item(db, qid: str, payload_uri: Any = None):
    """Fetch the exact payload pointer; never substitute a later equivalent item."""
    uri = str(payload_uri or "").strip()
    if uri.startswith("staging://"):
        reference = uri[len("staging://"):]
        if "/" in reference:
            upload_id, tmp_qid = reference.rsplit("/", 1)
            item = db.execute(
                "SELECT * FROM question_bank_upload_staging_items WHERE upload_id=? AND tmp_qid=? LIMIT 1",
                (upload_id, tmp_qid),
            ).fetchone()
            if item:
                return item
    return None


def _formal_qid_for_vector_hit(db, source_qid: Any) -> str:
    value = str(source_qid or "").strip()
    if not value:
        return ""
    direct = db.execute(
        "SELECT qid FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1", (value,)
    ).fetchone()
    if direct:
        return str(direct["qid"])
    mapped = db.execute(
        """
        SELECT q.qid
          FROM question_bank_source_qid_mappings m
          JOIN question_bank_questions q ON q.qid=m.qid AND q.status='active'
         WHERE m.source_qid=? LIMIT 1
        """,
        (value,),
    ).fetchone()
    return str(mapped["qid"]) if mapped else ""


def _similar_candidate_payload(db, qid: str, score: float, source: str) -> dict[str, Any]:
    formal = db.execute(
        """
        SELECT qid, payload_uri, content_hash,
               canonical_paper_id, canonical_source_qid
          FROM question_bank_questions
         WHERE qid=? AND status='active' LIMIT 1
        """,
        (qid,),
    ).fetchone()
    if not formal:
        return {}
    item = _formal_payload_item(db, qid, formal["payload_uri"])
    papers = [
        dict(row) for row in db.execute(
            """
            SELECT p.paper_id, p.paper_title, p.subject_name, p.json_path,
                   p.source_category, p.paper_kind, pq.question_order
              FROM question_bank_paper_questions pq
              JOIN question_bank_papers p ON p.paper_id=pq.paper_id
              JOIN question_bank_questions q ON q.id=pq.question_id
             WHERE q.qid=? ORDER BY p.created_at DESC, pq.question_order
            """,
            (qid,),
        ).fetchall()
    ]
    resolved = _resolve_canonical_formal_project_record(formal, papers)
    if resolved:
        # Formal candidates are rendered from their managed project JSON.  The
        # preview helper also converts legacy q_formula/o_formula resources to
        # the shared images_map contract and embeds the exact local asset.
        parsed = dict(resolved["payload"])
        _attach_question_image_preview(parsed, resolved["source_json"])
    else:
        parsed = _json_object(item["payload_json"]) if item else {}
        if parsed and parsed.get("paper_id"):
            parsed.setdefault(
                "assets_base",
                f"/api/real-papers/{quote(str(parsed.get('paper_id') or ''), safe='')}/assets/",
            )
    return {
        "qid": qid,
        "score": round(max(0.0, min(float(score), 1.0)), 6),
        "source": source,
        "content_hash": str(formal["content_hash"] or ""),
        "parsed_content": parsed,
        "normalized_text": _normalized_record_text(parsed) if parsed else str(item["normalized_text"] or "") if item else "",
    }


def _vector_similar_candidates(
    db, query_text: str, query_hash: str, limit: int = 5,
    question_document: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    # Formal-bank duplicate review uses the dedicated multi-vector service.
    # Never fall back to the legacy knowledge-point retriever on port 7001.
    retriever_url = str(
        current_app.config.get("QUESTION_VECTOR_SEARCH_URL")
        or os.getenv("QUESTION_VECTOR_SEARCH_URL")
        or "http://127.0.0.1:7002/v1/search"
    )
    try:
        _ensure_question_vector_service(retriever_url)
        response = requests.post(
            retriever_url,
            json={
                "architecture_version": "question-multivector-v1",
                "question": question_document or {"core_text": query_text},
                "top_k": max(30, limit * 8),
                "include_payload": False,
            },
            timeout=600,
        )
        response.raise_for_status()
        result = response.json() if response.content else {}
    except Exception as exc:
        raise RuntimeError("similarity_vector_service_unavailable") from exc
    if result.get("ok") is False:
        raise RuntimeError("similarity_vector_search_failed")
    hits = result.get("results") or result.get("similar_questions") or []
    return _candidate_payloads_from_vector_hits(db, hits, query_hash, limit)


def _candidate_payloads_from_vector_hits(
    db, hits: list[Any], query_hash: str, limit: int = 5,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        qid = _formal_qid_for_vector_hit(db, hit.get("qid") or hit.get("question_id"))
        if not qid or qid in seen:
            continue
        formal_hash_row = db.execute(
            "SELECT content_hash FROM question_bank_questions WHERE qid=? AND status='active'",
            (qid,),
        ).fetchone()
        exact_hash = bool(formal_hash_row and str(formal_hash_row["content_hash"] or "") == query_hash)
        payload = _similar_candidate_payload(
            db, qid, 1.0 if exact_hash else float(hit.get("score") or 0),
            "exact_hash" if exact_hash else "vector",
        )
        if payload:
            candidates.append(payload)
            seen.add(qid)
        if len(candidates) >= limit:
            break
    return candidates


def _vector_similar_candidates_batch(
    db, requests_payload: list[dict[str, Any]], limit: int = 5,
) -> dict[str, list[dict[str, Any]]]:
    """Submit a whole page to 7002 and map all Top-5 hits in one response."""
    if not requests_payload:
        return {}
    retriever_url = str(
        current_app.config.get("QUESTION_VECTOR_SEARCH_URL")
        or os.getenv("QUESTION_VECTOR_SEARCH_URL")
        or "http://127.0.0.1:7002/v1/search"
    )
    batch_url = retriever_url.rsplit("/v1/", 1)[0] + "/v1/search-batch"
    try:
        _ensure_question_vector_service(retriever_url)
        response = requests.post(
            batch_url,
            json={
                "architecture_version": "question-multivector-v1",
                "questions": [item["document"] for item in requests_payload],
                "top_k": max(5, limit),
                "include_payload": False,
            },
            timeout=1800,
        )
        response.raise_for_status()
        result = response.json() if response.content else {}
    except Exception as exc:
        raise RuntimeError("similarity_vector_service_unavailable") from exc
    if result.get("ok") is False:
        raise RuntimeError("similarity_vector_search_failed")
    response_items = {
        str(item.get("qid") or ""): item.get("results") or []
        for item in result.get("items") or [] if isinstance(item, dict)
    }
    return {
        str(item["tmp_qid"]): _candidate_payloads_from_vector_hits(
            db,
            response_items.get(str(item["tmp_qid"]), []),
            str(item["content_hash"]),
            limit,
        )
        for item in requests_payload
    }


def _cross_qid_hash_review_candidate(
    db, source_qid: str, content_hash: str, parsed: dict[str, Any],
) -> str | None:
    """Choose a same-stem candidate that still requires human comparison.

    When both sides have structured options, unequal option multisets prove
    that they are different questions even if their generic stems are equal.
    Candidates with missing option data remain reviewable to avoid false
    automatic splits.  Reordered options compare equal by construction.
    """
    if not source_qid or not content_hash:
        return None
    incoming_signature = _option_hash_signature(parsed)
    candidates = db.execute(
        """
        SELECT q.qid, q.payload_uri
          FROM question_bank_questions q
         WHERE q.content_hash=? AND q.status='active'
         ORDER BY q.id
        """,
        (content_hash,),
    ).fetchall()
    if not candidates:
        return None
    if not incoming_signature:
        return str(candidates[0]["qid"])

    unknown_candidate: str | None = None
    for candidate in candidates:
        candidate_qid = str(candidate["qid"])
        item = _formal_payload_item(db, candidate_qid, candidate["payload_uri"])
        candidate_signature = _option_hash_signature(
            _json_object(item["payload_json"]) if item else {},
        )
        if not candidate_signature:
            unknown_candidate = unknown_candidate or candidate_qid
        elif candidate_signature == incoming_signature:
            return candidate_qid

    # Every fully inspectable candidate has different options.  If one formal
    # question has no recoverable options, keep the conservative manual review.
    return unknown_candidate


def _refresh_batch_status(db, upload_id: str, reviewer_id: int, reviewer_name: str) -> str:
    counts = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status='confirmed' THEN 1 ELSE 0 END) AS confirmed,
               SUM(CASE WHEN status='discarded' THEN 1 ELSE 0 END) AS discarded
        FROM question_bank_upload_staging_items
        WHERE upload_id=? AND COALESCE(review_action, '')<>'source_record_superseded'
        """,
        (upload_id,),
    ).fetchone()
    total = int(counts["total"] or 0)
    confirmed = int(counts["confirmed"] or 0)
    discarded = int(counts["discarded"] or 0)
    reviewed = confirmed + discarded
    expected_row = db.execute(
        "SELECT expected_item_count FROM question_bank_upload_batches WHERE upload_id=?",
        (upload_id,),
    ).fetchone()
    expected = (
        int(expected_row["expected_item_count"])
        if expected_row and expected_row["expected_item_count"] is not None
        else None
    )
    source_complete = expected is None or total == expected
    if source_complete and total and confirmed == total:
        status = "confirmed"
    elif source_complete and total and discarded == total:
        status = "discarded"
    elif source_complete and total and reviewed == total:
        status = "completed"
    elif reviewed:
        status = "reviewing"
    else:
        status = "parsed"
    db.execute(
        """
        UPDATE question_bank_upload_batches
           SET status=?, reviewed_by_id=?, reviewed_by_name=?,
               reviewed_at=CASE WHEN ? IN ('confirmed','discarded','completed') THEN datetime('now') ELSE reviewed_at END,
               updated_at=datetime('now')
         WHERE upload_id=?
        """,
        (status, reviewer_id, reviewer_name, status, upload_id),
    )
    return status


def _finalize_upload_cache_after_commit(db, upload_id: str) -> dict[str, Any]:
    try:
        return finalize_completed_cache(db, upload_id)
    except Exception as exc:
        current_app.logger.exception("finalize upload cache failed for %s", upload_id)
        db.execute(
            "UPDATE question_bank_upload_batches SET cache_cleanup_error=?, updated_at=datetime('now') WHERE upload_id=?",
            (str(exc)[:500], upload_id),
        )
        db.commit()
        return {"cleaned": False, "reason": "finalize_failed"}


def _reconcile_intake_batch_with_source(
    db,
    *,
    upload_id: str,
    paper_id: str,
    records: list[Any],
    source_category: str,
    paper_kind: str,
    paper_json: Path,
    root: Path,
    title: str,
    subject_id: int | None,
    subject_name: str,
    source_url: str,
) -> int:
    """Restore source records omitted from an existing partial batch.

    A rollback may retain a batch row and only the staging items required by
    hash-review history. Reusing that batch must compare it with the current
    source JSON instead of treating the batch row as proof of completeness.
    """
    expected_keys = {
        (position, _record_source_qid(raw if isinstance(raw, dict) else {"text": str(raw)}))
        for position, raw in enumerate(records, 1)
    }
    kept_keys: set[tuple[int, str]] = set()
    superseded_ids: list[int] = []
    for row in db.execute(
        "SELECT id, item_order, source_qid FROM question_bank_upload_staging_items WHERE upload_id=? ORDER BY id",
        (upload_id,),
    ).fetchall():
        key = (int(row["item_order"] or 0), str(row["source_qid"] or "").strip())
        if key in expected_keys and key not in kept_keys:
            kept_keys.add(key)
        else:
            superseded_ids.append(int(row["id"]))
    if superseded_ids:
        db.executemany(
            """
            UPDATE question_bank_upload_staging_items
               SET review_action='source_record_superseded',
                   review_note='源 JSON 已不存在该位置/qid，退出当前批次完整性统计',
                   updated_at=datetime('now')
             WHERE id=?
            """,
            [(item_id,) for item_id in superseded_ids],
        )
    missing: list[tuple[int, dict[str, Any]]] = []
    for position, raw_record in enumerate(records, 1):
        record = raw_record if isinstance(raw_record, dict) else {"text": str(raw_record)}
        source_qid = _record_source_qid(record)
        if (position, source_qid) not in kept_keys:
            missing.append((position, record))

    db.execute(
        """
        UPDATE question_bank_upload_batches
           SET expected_item_count=?, source_path=?, source_category=?, paper_kind=?,
               paper_title=?, subject_id=?, subject_name=?, source_url=?,
               status=CASE
                   WHEN ? > 0 AND status IN ('confirmed','completed','discarded') THEN 'reviewing'
                   ELSE status
               END,
               updated_at=datetime('now')
         WHERE upload_id=?
        """,
        (
            len(records), str(paper_json), source_category, paper_kind, title,
            subject_id, subject_name, source_url, len(missing), upload_id,
        ),
    )

    # A restored confirmed staging row is not complete if its paper placement
    # disappeared. Reopen only those rows so fast approval can recreate the
    # source/paper association without allocating another formal qid.
    db.execute(
        """
        UPDATE question_bank_upload_staging_items AS i
           SET status='parsed', updated_at=datetime('now')
         WHERE i.upload_id=? AND i.status='confirmed'
           AND EXISTS (
               SELECT 1
                 FROM question_bank_source_qid_mappings m
                 JOIN question_bank_questions q ON q.qid=m.qid AND q.status='active'
                WHERE m.source_qid=i.source_qid
           )
           AND NOT EXISTS (
               SELECT 1
                 FROM question_bank_source_qid_mappings m
                 JOIN question_bank_paper_questions pq ON pq.paper_id=? AND pq.qid=m.qid
                WHERE m.source_qid=i.source_qid
           )
        """,
        (upload_id, paper_id),
    )

    if not missing:
        return 0
    tmp_qids = allocate_tmp_qids(db, len(missing))
    for tmp_qid, (position, record) in zip(tmp_qids, missing):
        normalized = _normalized_record_text(record)
        digest = _content_hash(normalized)
        source_qid = _record_source_qid(record)
        matched = _mapped_formal_question(db, source_qid)
        if not matched:
            candidate_qid = _cross_qid_hash_review_candidate(db, source_qid, digest, record)
            matched = {"qid": candidate_qid} if candidate_qid else None
        parsed = dict(record)
        parsed.update({
            "tmp_qid": tmp_qid,
            "paper_id": paper_id,
            "paper_title": title,
            "subject_id": subject_id,
            "subject_name": subject_name,
            "source_url": source_url,
            "source_category": source_category,
            "paper_kind": paper_kind,
            "source_json_path": paper_json.relative_to(root).as_posix(),
        })
        db.execute(
            """
            INSERT INTO question_bank_upload_staging_items (
                upload_id, tmp_qid, item_order, source_qid, content_hash, normalized_text,
                payload_json, status, matched_qid, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'parsed', ?, datetime('now'), datetime('now'))
            """,
            (
                upload_id, tmp_qid, position, source_qid, digest, normalized,
                json.dumps(parsed, ensure_ascii=False), str(matched["qid"]) if matched else None,
            ),
        )
    return len(missing)


def _owner_fields(db, batch) -> tuple[str, int | None, int | None, int | None]:
    scope = str(batch["bank_scope"] or "teacher")
    owner_type = str(batch["owner_type"] or "")
    owner_id = batch["owner_id"]
    if scope == "school":
        if owner_type == "school" and owner_id is not None:
            return scope, int(owner_id), None, None
        if owner_type == "teacher" and owner_id is not None:
            row = db.execute("SELECT school_id FROM teacher_profiles WHERE id=?", (int(owner_id),)).fetchone()
            if row and row["school_id"] is not None:
                return scope, int(row["school_id"]), None, None
    if scope == "student" and owner_type == "student" and owner_id is not None:
        return scope, None, None, int(owner_id)
    if scope == "teacher" and owner_type == "teacher" and owner_id is not None:
        return scope, None, int(owner_id), None
    return "system", None, None, None


def _fallback_catalog_id(db, table: str, requested: Any) -> int:
    try:
        value = int(requested)
        if db.execute(f"SELECT 1 FROM {table} WHERE id=?", (value,)).fetchone():
            return value
    except Exception:
        pass
    row = db.execute(f"SELECT id FROM {table} ORDER BY id LIMIT 1").fetchone()
    if not row:
        raise ValueError(f"{table}_empty")
    return int(row["id"])


def _source_values(batch, parsed: dict[str, Any]) -> tuple[Any, Any]:
    page = parsed.get("page_no")
    try:
        page = int(page) if page is not None else None
    except Exception:
        page = None
    return page, str(parsed.get("block_id") or "") or None


def _record_source_qid(parsed: dict[str, Any]) -> str:
    # School/exam JSON uses ``qid`` while the chapter-practice downloader uses
    # ``question_id``.  They are both upstream source identifiers and must be
    # treated identically throughout staging, hash review and formal lookup.
    for key in ("qid", "question_id"):
        value = parsed.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _resolve_formal_project_record(papers: list[dict[str, Any]], source_qids: set[str]) -> dict[str, Any] | None:
    """Read a formal question from this project's managed source folders.

    The staging payload is an audit snapshot and may have been created on a
    different drive.  Formal review must prefer the current project copy so
    stems, options and image paths always match the folders configured by
    ``_intake_root``.
    """
    wanted = {str(value).strip() for value in source_qids if str(value).strip()}
    for paper in papers:
        category = _intake_source_category(paper.get("source_category"))
        relative_path = str(paper.get("json_path") or "").strip()
        if not category or not relative_path:
            continue
        source_json = _safe_intake_json(category, relative_path)
        if not source_json:
            continue
        try:
            source_bytes = source_json.read_bytes()
            document = json.loads(source_bytes.decode("utf-8-sig"))
            records = _intake_records(document)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        try:
            question_order = int(paper.get("question_order") or 0)
        except (TypeError, ValueError):
            question_order = 0
        for record_index, raw in enumerate(records):
            if not isinstance(raw, dict):
                continue
            source_qid = _record_source_qid(raw)
            source_qid_match = bool(wanted and source_qid in wanted)
            # Older chapter-practice rows were imported before ``question_id``
            # was recognised, so they have no source-qid mapping.  Their
            # permanent paper placement still records the exact 1-based JSON
            # position and is a safe project-file-only fallback.
            order_match = bool(not wanted and question_order > 0 and record_index + 1 == question_order)
            if not source_qid_match and not order_match:
                continue
            parsed = dict(raw)
            parsed.update({
                "paper_id": paper.get("paper_id"),
                "paper_title": paper.get("paper_title"),
                "paper_kind": paper.get("paper_kind"),
                "subject_name": paper.get("subject_name"),
                "source_category": category,
                "source_json_path": source_json.relative_to(_intake_root(category)).as_posix(),
                "assets_base": f"/api/real-papers/{quote(str(paper.get('paper_id') or ''), safe='')}/assets/",
            })
            return {
                "payload": parsed,
                "source_json": source_json,
                "source_revision": hashlib.sha256(source_bytes).hexdigest(),
                "record_index": record_index,
                "document": document,
                "paper": paper,
                "source_qid": source_qid,
            }
    return None


def _resolve_canonical_formal_project_record(
    question: Any,
    papers: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve one persisted formal source only; never scan equivalent occurrences."""
    canonical_paper_id = str(row_value(question, "canonical_paper_id") or "").strip()
    canonical_source_qid = str(row_value(question, "canonical_source_qid") or "").strip()
    if not canonical_paper_id or not canonical_source_qid:
        return None
    exact_papers = [
        paper
        for paper in papers
        if str(paper.get("paper_id") or "").strip() == canonical_paper_id
    ]
    if len(exact_papers) != 1:
        return None
    return _resolve_formal_project_record(exact_papers, {canonical_source_qid})


def _formal_project_payload(papers: list[dict[str, Any]], source_qids: set[str]) -> dict[str, Any] | None:
    resolved = _resolve_formal_project_record(papers, source_qids)
    return dict(resolved["payload"]) if resolved else None


def _formal_project_source_payload(resolved: dict[str, Any]) -> dict[str, Any]:
    paper = resolved["paper"]
    return {
        "source_category": str(paper.get("source_category") or ""),
        "json_path": str(resolved["source_json"].relative_to(_intake_root(str(paper.get("source_category") or ""))).as_posix()),
        "source_qid": str(resolved.get("source_qid") or ""),
        "paper_id": str(paper.get("paper_id") or ""),
        "paper_title": str(paper.get("paper_title") or ""),
        "revision": str(resolved.get("source_revision") or ""),
    }


def _preferred_record_key(record: dict[str, Any], keys: tuple[str, ...], fallback: str) -> str:
    for key in keys:
        if key in record and record.get(key) not in (None, ""):
            return key
    for key in keys:
        if key in record:
            return key
    return fallback


def _updated_option(original: Any, value: str, index: int) -> Any:
    if not isinstance(original, dict):
        return value
    result = dict(original)
    key = _preferred_record_key(result, ("html_tex", "html", "text", "content", "value"), "html")
    result[key] = value
    result.setdefault("label", chr(65 + index))
    return result


def _update_formal_record(record: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    updated = dict(record)
    stem_key = _preferred_record_key(updated, ("stem_html_tex", "stem_html", "question_content", "text", "stem_text"), "stem_html")
    answer_key = _preferred_record_key(updated, ("answer_html_tex", "answer_html", "answer_text", "answer"), "answer_html")
    analysis_key = _preferred_record_key(updated, ("analysis_html_tex", "analysis_html", "analysis", "explanation"), "analysis_html")
    updated[stem_key] = str(changes.get("stem_html") or "")
    if not updated.get("answer_images"):
        updated[answer_key] = str(changes.get("answer_html") or "")
    updated[analysis_key] = str(changes.get("analysis_html") or "")
    original_options = updated.get("options") if isinstance(updated.get("options"), list) else []
    updated["options"] = [
        _updated_option(original_options[index] if index < len(original_options) else None, str(value or ""), index)
        for index, value in enumerate(changes.get("options") or [])
    ]
    return updated


def _atomic_write_json(path: Path, document: Any) -> str:
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary_name = handle.name
            json.dump(document, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
        return hashlib.sha256(path.read_bytes()).hexdigest()
    finally:
        if temporary_name:
            temporary_path = Path(temporary_name)
            if temporary_path.exists():
                temporary_path.unlink()


def _mapped_formal_question(db, source_qid: str):
    if not source_qid:
        return None
    return db.execute(
        """
        SELECT q.id, q.qid
        FROM question_bank_source_qid_mappings m
        JOIN question_bank_questions q ON q.qid=m.qid
        WHERE m.source_qid=? AND q.status='active'
        LIMIT 1
        """,
        (source_qid,),
    ).fetchone()


def _store_source_qid_mapping(
    db, source_qid: str, formal_qid: str, upload_id: str, tmp_qid: str,
    reviewer_id: int, reviewer_name: str,
) -> None:
    if not source_qid:
        return
    db.execute(
        """
        INSERT INTO question_bank_source_qid_mappings (
            source_qid, qid, first_upload_id, first_tmp_qid,
            created_by_id, created_by_name, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(source_qid) DO NOTHING
        """,
        (source_qid, formal_qid, upload_id, tmp_qid, reviewer_id, reviewer_name),
    )
    mapped = db.execute(
        "SELECT qid FROM question_bank_source_qid_mappings WHERE source_qid=?",
        (source_qid,),
    ).fetchone()
    if not mapped or str(mapped["qid"]) != formal_qid:
        raise ValueError(f"source_qid_mapping_conflict:{source_qid}")


def _store_question_source_metadata(
    db, row, parsed: dict[str, Any], formal_qid: str,
    reviewer_id: int, reviewer_name: str,
) -> None:
    """Store the current canonical question's upload/source metadata."""
    source_qid = str(row["source_qid"] or _record_source_qid(parsed)).strip()
    page, block_id = _source_values(row, parsed)
    db.execute(
        """
        INSERT INTO question_bank_question_sources (
            qid, upload_id, tmp_qid, source_qid, source_filename, source_mime, source_path,
            source_page, source_block_id, owner_type, owner_id, bank_scope,
            created_by_id, created_by_name, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(upload_id, tmp_qid) DO UPDATE SET
            qid=excluded.qid, source_qid=excluded.source_qid,
            source_filename=excluded.source_filename, source_mime=excluded.source_mime,
            source_path=excluded.source_path, source_page=excluded.source_page,
            source_block_id=excluded.source_block_id, owner_type=excluded.owner_type,
            owner_id=excluded.owner_id, bank_scope=excluded.bank_scope,
            created_by_id=excluded.created_by_id,
            created_by_name=excluded.created_by_name, created_at=datetime('now')
        """,
        (
            formal_qid, row["upload_id"], row["tmp_qid"], source_qid,
            row["source_filename"], row["source_mime"], row["source_path"],
            page, block_id, row["owner_type"], row["owner_id"], row["bank_scope"],
            reviewer_id, reviewer_name,
        ),
    )


def _replace_formal_question_in_place(
    db, *, formal_id: int, formal_qid: str, row, parsed: dict[str, Any],
    content_hash: str, reviewer_id: int, reviewer_name: str,
) -> dict[str, int]:
    """Replace one canonical formal question while preserving its identity.

    Source-qid mappings are equivalence links, not canonical metadata.  They
    intentionally remain attached to the stable formal qid, so every previous
    occurrence now resolves to the replacement content.  Paper placement,
    source provenance and knowledge-point rows are canonical metadata and are
    replaced by the incoming question's metadata.
    """
    old_sources = db.execute(
        """
        SELECT source_qid, upload_id, tmp_qid
          FROM question_bank_question_sources
         WHERE qid=? AND COALESCE(source_qid, '')<>''
        """,
        (formal_qid,),
    ).fetchall()
    for source in old_sources:
        _store_source_qid_mapping(
            db, str(source["source_qid"]), formal_qid,
            str(source["upload_id"]), str(source["tmp_qid"]),
            reviewer_id, reviewer_name,
        )

    payload_uri = f'staging://{row["upload_id"]}/{row["tmp_qid"]}'
    canonical_paper_id, canonical_source_qid = canonical_source_values(parsed, row)
    db.execute(
        """
        UPDATE question_bank_questions
           SET content_hash=?, payload_uri=?,
               vector_uri=?, vector_ref=?,
               canonical_paper_id=?, canonical_source_qid=?,
               updated_at=datetime('now')
         WHERE id=? AND qid=? AND status='active'
        """,
        (
            content_hash, payload_uri,
            f"embedding://question_bank/{formal_qid}", formal_qid,
            canonical_paper_id, canonical_source_qid,
            int(formal_id), formal_qid,
        ),
    )
    if db.execute("SELECT changes()").fetchone()[0] != 1:
        raise ValueError(f"formal_question_replace_failed:{formal_qid}")

    paper_count = int(db.execute(
        "SELECT COUNT(*) FROM question_bank_paper_questions WHERE question_id=?",
        (int(formal_id),),
    ).fetchone()[0])
    source_count = int(db.execute(
        "SELECT COUNT(*) FROM question_bank_question_sources WHERE qid=?",
        (formal_qid,),
    ).fetchone()[0])
    knowledge_count = 0
    has_knowledge_metadata = bool(_table_columns(db, "question_bank_question_knowledge_points"))
    if has_knowledge_metadata:
        knowledge_count = int(db.execute(
            "SELECT COUNT(*) FROM question_bank_question_knowledge_points WHERE question_id=?",
            (int(formal_id),),
        ).fetchone()[0])
    db.execute("DELETE FROM question_bank_paper_questions WHERE question_id=?", (int(formal_id),))
    db.execute("DELETE FROM question_bank_question_sources WHERE qid=?", (formal_qid,))
    if has_knowledge_metadata:
        db.execute(
            "DELETE FROM question_bank_question_knowledge_points WHERE question_id=?",
            (int(formal_id),),
        )
    return {
        "paper_relations_replaced": paper_count,
        "source_metadata_replaced": source_count,
        "knowledge_relations_replaced": knowledge_count,
    }


HASH_REVIEW_BACKFILL_MIGRATION_KEY = "historical_hash_review_cases_v1"


def _review_migration_schema(db) -> str:
    schemas = {str(row[1]) for row in db.execute("PRAGMA database_list").fetchall()}
    return "review" if "review" in schemas else "main"


def _ensure_review_migration_table(db, schema: str) -> None:
    db.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.question_bank_review_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'completed',
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _ensure_hash_review_cases(db) -> None:
    """Backfill review cases for historical cross-qid content-hash merges."""
    ensure_question_upload_staging_tables(db)
    migration_schema = _review_migration_schema(db)
    _ensure_review_migration_table(db, migration_schema)
    if db.execute(
        f"SELECT 1 FROM {migration_schema}.question_bank_review_migrations "
        "WHERE migration_key=? AND status='completed'",
        (HASH_REVIEW_BACKFILL_MIGRATION_KEY,),
    ).fetchone():
        return
    db.execute(
        """
        WITH ranked AS (
            SELECT m.source_qid, m.qid, m.first_upload_id, m.first_tmp_qid,
                   m.created_at, q.content_hash AS formal_content_hash,
                   ROW_NUMBER() OVER (
                       PARTITION BY m.qid
                       ORDER BY
                           CASE
                             WHEN q.payload_uri = 'staging://' || m.first_upload_id || '/' || m.first_tmp_qid
                             THEN 0 ELSE 1
                           END,
                           m.created_at,
                           m.source_qid
                   ) AS source_rank
            FROM question_bank_source_qid_mappings m
            JOIN question_bank_questions q ON q.qid=m.qid
        )
        INSERT OR IGNORE INTO question_bank_hash_review_cases (
            source_qid, candidate_qid, content_hash, status, case_origin,
            first_upload_id, first_tmp_qid, created_at, updated_at
        )
        SELECT r.source_qid, r.qid, r.formal_content_hash,
               'pending', 'historical_merge', r.first_upload_id, r.first_tmp_qid,
               COALESCE(r.created_at, datetime('now')), datetime('now')
        FROM ranked r
        WHERE r.source_rank > 1
        """
    )
    # Early versions used the first occurrence's staging hash. A source qid can
    # have multiple historical representations, so the formal question's hash
    # is the stable grouping key for unresolved historical cases.
    db.execute(
        """
        UPDATE question_bank_hash_review_cases
           SET content_hash=(
                 SELECT q.content_hash FROM question_bank_questions q
                  WHERE q.qid=question_bank_hash_review_cases.candidate_qid
               ),
               updated_at=datetime('now')
         WHERE status='pending' AND case_origin='historical_merge'
           AND EXISTS (
                 SELECT 1 FROM question_bank_questions q
                  WHERE q.qid=question_bank_hash_review_cases.candidate_qid
                    AND q.content_hash IS NOT NULL
               )
        """
    )
    db.execute(
        f"""
        INSERT INTO {migration_schema}.question_bank_review_migrations (
            migration_key, status, detail, completed_at
        ) VALUES (?, 'completed', 'historical cross-qid hash review backfill', datetime('now'))
        ON CONFLICT(migration_key) DO UPDATE SET
            status='completed', detail=excluded.detail, completed_at=excluded.completed_at
        """,
        (HASH_REVIEW_BACKFILL_MIGRATION_KEY,),
    )


def _defer_cross_qid_hash_match(db, row) -> str | None:
    """Return candidate qid when a new source qid needs human hash review."""
    source_qid = str(row["source_qid"] or "").strip()
    content_hash = str(row["content_hash"] or "").strip()
    if not source_qid or not content_hash or _mapped_formal_question(db, source_qid):
        return None
    candidate_qid = _cross_qid_hash_review_candidate(
        db, source_qid, content_hash, _json_object(row["payload_json"]),
    )
    if not candidate_qid:
        return None
    db.execute(
        """
        UPDATE question_bank_upload_staging_items
           SET status='hash_review_required', matched_qid=?,
               review_action='hash_collision_pending', updated_at=datetime('now')
         WHERE id=?
        """,
        (candidate_qid, int(row["id"])),
    )
    db.execute(
        """
        INSERT INTO question_bank_hash_review_cases (
            source_qid, candidate_qid, content_hash, status, case_origin,
            first_upload_id, first_tmp_qid, created_at, updated_at
        ) VALUES (?, ?, ?, 'pending', 'fast_import', ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(source_qid) DO UPDATE SET
            candidate_qid=CASE
                WHEN question_bank_hash_review_cases.status='pending' THEN excluded.candidate_qid
                ELSE question_bank_hash_review_cases.candidate_qid
            END,
            content_hash=COALESCE(question_bank_hash_review_cases.content_hash, excluded.content_hash),
            updated_at=datetime('now')
        """,
        (source_qid, candidate_qid, content_hash, row["upload_id"], row["tmp_qid"]),
    )
    return candidate_qid


def _link_formal_question_to_paper(db, batch, parsed: dict[str, Any], formal_id: int, formal_qid: str) -> None:
    batch_data = dict(batch)
    paper_id = str(batch["paper_id"] or parsed.get("paper_id") or "").strip()
    if not paper_id:
        return
    paper_title = str(batch["paper_title"] or parsed.get("paper_title") or batch["source_filename"] or paper_id)
    subject_id = batch["subject_id"] or parsed.get("subject_id")
    subject_name = str(batch["subject_name"] or parsed.get("subject_name") or "")
    source_url = str(batch["source_url"] or parsed.get("source_url") or "")
    source_json_path = str(parsed.get("source_json_path") or batch["source_path"] or "")
    raw_source_category = str(batch_data.get("source_category") or parsed.get("source_category") or "").strip()
    formal_categories = {category for category, _, _ in FORMAL_HIERARCHY_CATEGORIES}
    source_category = raw_source_category if raw_source_category in formal_categories else "school_paper"
    paper_kind = str(batch_data.get("paper_kind") or parsed.get("paper_kind") or _intake_paper_kind(source_category))
    bank_scope = str(batch_data.get("bank_scope") or "system")
    db.execute(
        """
        INSERT INTO question_bank_papers (
            paper_id, paper_title, subject_id, subject_name, source_url, json_path,
            captured_at, bank_scope, source_category, paper_kind, source_label,
            upload_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(paper_id) DO UPDATE SET
            paper_title=excluded.paper_title, subject_id=excluded.subject_id,
            subject_name=excluded.subject_name, source_url=excluded.source_url,
            json_path=excluded.json_path, source_category=excluded.source_category,
            paper_kind=excluded.paper_kind, upload_id=excluded.upload_id, updated_at=datetime('now')
        """,
        (
            paper_id, paper_title, subject_id, subject_name, source_url, source_json_path,
            str(parsed.get("captured_at") or ""), bank_scope, source_category, paper_kind, paper_title, batch["upload_id"],
        ),
    )
    owner_column = {
        "school": "owner_school_id",
        "teacher": "owner_teacher_id",
        "student": "owner_student_id",
    }.get(str(batch_data.get("owner_type") or ""))
    paper_columns = {str(column[1]) for column in db.execute("PRAGMA table_info(question_bank_papers)").fetchall()}
    if owner_column and owner_column in paper_columns:
        db.execute(
            f"UPDATE question_bank_papers SET {owner_column}=? WHERE paper_id=?",
            (batch_data.get("owner_id"), paper_id),
        )
    try:
        question_order = int(parsed.get("index") or batch["item_order"] or 0)
    except Exception:
        question_order = int(batch["item_order"] or 0)
    db.execute(
        """
        INSERT INTO question_bank_paper_questions (
            paper_id, question_id, question_order, question_no, section, question_type,
            score, source_json_path, source_category, source_ref_id, source_label, qid, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(paper_id, question_id) DO UPDATE SET
            question_order=excluded.question_order, question_no=excluded.question_no,
            section=excluded.section, question_type=excluded.question_type, score=excluded.score,
            source_json_path=excluded.source_json_path, qid=excluded.qid
        """,
        (
            paper_id, int(formal_id), question_order,
            str(parsed.get("question_no") or parsed.get("qno") or question_order),
            str(parsed.get("section") or ""),
            str(parsed.get("qtype") or parsed.get("question_type") or ""),
            parsed.get("score"), source_json_path, source_category, paper_id, paper_title, formal_qid,
        ),
    )
    # Keep the canonical question/knowledge relation in sync at the moment a
    # question enters the formal bank.  AI planning reads this relation rather
    # than reparsing source HTML on every preview request.
    from app.services.formal_question_knowledge import sync_formal_question_knowledge_points
    sync_formal_question_knowledge_points(
        db,
        question_id=int(formal_id),
        qid=formal_qid,
        knowledge_tags=parsed.get("knowledge_tags") or [],
        subject_id=int(subject_id) if subject_id not in (None, "") else None,
    )
    # Every formal paper receives a permanent resource_uid as soon as it is linked,
    # while the paper/question placements receive independent node_uid values.
    from app.routes.school_teacher.question_bank import ensure_paper_resource_identity
    ensure_paper_resource_identity(db, paper_id)


def _delete_unreferenced_formal_question(db, qid: str) -> bool:
    """Delete a superseded provisional formal row when it is truly orphaned."""
    formal_qid = str(qid or "").strip()
    if not re.fullmatch(r"\d{10}", formal_qid):
        return False
    formal = db.execute(
        "SELECT id FROM question_bank_questions WHERE qid=?",
        (formal_qid,),
    ).fetchone()
    if not formal:
        return False
    formal_id = int(formal["id"])
    live_reference_checks = (
        (
            "SELECT 1 FROM question_bank_paper_questions "
            "WHERE question_id=? OR qid=? LIMIT 1",
            (formal_id, formal_qid),
        ),
        (
            "SELECT 1 FROM question_bank_source_qid_mappings WHERE qid=? LIMIT 1",
            (formal_qid,),
        ),
        (
            "SELECT 1 FROM question_bank_question_sources WHERE qid=? LIMIT 1",
            (formal_qid,),
        ),
        (
            "SELECT 1 FROM question_bank_upload_staging_items "
            "WHERE formal_qid=? OR matched_qid=? LIMIT 1",
            (formal_qid, formal_qid),
        ),
        (
            "SELECT 1 FROM question_bank_hash_review_cases "
            "WHERE status='pending' AND (candidate_qid=? OR result_qid=?) LIMIT 1",
            (formal_qid, formal_qid),
        ),
    )
    for sql, params in live_reference_checks:
        if db.execute(sql, params).fetchone():
            return False
    db.execute("DELETE FROM question_bank_questions WHERE id=?", (formal_id,))
    return True


def _fast_approve_staging_row(db, row, reviewer_id: int, reviewer_name: str) -> dict[str, Any]:
    parsed = _json_object(row["payload_json"])
    source_qid = str(row["source_qid"] or _record_source_qid(parsed)).strip()
    formal = _mapped_formal_question(db, source_qid)
    matched_qid = str(row["matched_qid"] or "").strip()
    if not formal and not source_qid and re.fullmatch(r"\d{10}", matched_qid):
        formal = db.execute(
            "SELECT id, qid FROM question_bank_questions WHERE qid=? AND status='active'",
            (matched_qid,),
        ).fetchone()
    if not formal and not source_qid and row["content_hash"]:
        formal = db.execute(
            "SELECT id, qid FROM question_bank_questions WHERE content_hash=? AND status='active' ORDER BY id LIMIT 1",
            (row["content_hash"],),
        ).fetchone()

    created = False
    if formal:
        formal_qid = str(formal["qid"])
        decision = "matched"
    else:
        reviewed_content = _record_content(parsed) or str(row["normalized_text"] or "").strip()
        normalized_text = _normalized_content_text(reviewed_content)
        if not normalized_text:
            raise ValueError(f"question_content_required:{row['tmp_qid']}")
        reviewed_hash = _content_hash(normalized_text)

        # JSON qid is authoritative. Cross-qid hash matches are deferred to the
        # dedicated human-review queue instead of being merged here.
        formal = None
        if not source_qid:
            formal = db.execute(
                "SELECT id, qid FROM question_bank_questions WHERE content_hash=? AND status='active' ORDER BY id LIMIT 1",
                (reviewed_hash,),
            ).fetchone()
        if formal:
            formal_qid = str(formal["qid"])
            decision = "matched"
        else:
            formal_qid = allocate_question_qids(db, 1)[0]
            payload_uri = str(parsed.get("payload_uri") or "").strip() or f'staging://{row["upload_id"]}/{row["tmp_qid"]}'
            vector_uri = str(parsed.get("vector_uri") or "").strip() or f"embedding://question_bank/{formal_qid}"
            vector_ref = str(parsed.get("vector_ref") or "").strip() or formal_qid
            canonical_paper_id, canonical_source_qid = canonical_source_values(parsed, row)
            cur = db.execute(
                """
                INSERT INTO question_bank_questions (
                    qid, content_hash, vector_uri, vector_ref, payload_uri,
                    canonical_paper_id, canonical_source_qid,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'), datetime('now'))
                """,
                (
                    formal_qid, reviewed_hash, vector_uri, vector_ref, payload_uri,
                    canonical_paper_id, canonical_source_qid,
                ),
            )
            formal = {"id": int(cur.lastrowid), "qid": formal_qid}
            created = True
            decision = "new"
        db.execute(
            "UPDATE question_bank_upload_staging_items SET content_hash=?, normalized_text=?, payload_json=?, updated_at=datetime('now') WHERE id=?",
            (reviewed_hash, normalized_text, json.dumps(parsed, ensure_ascii=False), int(row["id"])),
        )

    _store_source_qid_mapping(
        db, source_qid, formal_qid, str(row["upload_id"]), str(row["tmp_qid"]),
        reviewer_id, reviewer_name,
    )
    page, block_id = _source_values(row, parsed)
    db.execute(
        """
        INSERT INTO question_bank_question_sources (
            qid, upload_id, tmp_qid, source_qid, source_filename, source_mime, source_path,
            source_page, source_block_id, owner_type, owner_id, bank_scope,
            created_by_id, created_by_name, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(upload_id, tmp_qid) DO UPDATE SET
            qid=excluded.qid, created_by_id=excluded.created_by_id,
            created_by_name=excluded.created_by_name, created_at=datetime('now')
        """,
        (
            formal_qid, row["upload_id"], row["tmp_qid"], source_qid, row["source_filename"], row["source_mime"],
            row["source_path"], page, block_id, row["owner_type"], row["owner_id"], row["bank_scope"],
            reviewer_id, reviewer_name,
        ),
    )
    _link_formal_question_to_paper(db, row, parsed, int(formal["id"]), formal_qid)
    db.execute(
        """
        UPDATE question_bank_upload_staging_items
           SET status='confirmed', source_qid=?, matched_qid=?, formal_qid=?, review_action=?, review_note=?,
               reviewed_by_id=?, reviewed_by_name=?, reviewed_at=datetime('now'), updated_at=datetime('now')
         WHERE id=?
        """,
        (
            source_qid, formal_qid if decision == "matched" else row["matched_qid"], formal_qid,
            "fast_matched_reference" if decision == "matched" else "fast_created_new",
            "快速录入正式题库", reviewer_id, reviewer_name, int(row["id"]),
        ),
    )
    return {"formal_qid": formal_qid, "created": created}


@bp.get("/school/question-bank-review/batches")
def list_review_batches():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    status = str(request.args.get("status") or "").strip()
    page = _positive_int(request.args.get("page"), 1)
    page_size = _positive_int(request.args.get("page_size"), 30, 100)
    # Legacy quick-import jobs were historically recorded as platform-admin
    # batches.  They are formal-bank provenance, not user-uploaded materials,
    # and must never appear in the upload-review material selector.
    filters: list[str] = ["b.owner_type<>'platform_admin'"]
    params: list[Any] = []
    if status and status != "all":
        filters.append("b.status=?")
        params.append(status)
    where_sql = "WHERE " + " AND ".join(filters) if filters else ""
    total = int(db.execute(f"SELECT COUNT(*) FROM question_bank_upload_batches b {where_sql}", params).fetchone()[0])
    rows = db.execute(
        f"""
        SELECT b.*,
               CASE
                 WHEN b.owner_type='teacher' THEN MAX(tp.name)
                 WHEN b.owner_type='platform_admin' THEN MAX(pa.name)
               END AS uploader_name,
               COUNT(i.id) AS item_count,
               SUM(CASE WHEN i.status NOT IN ('confirmed', 'discarded') THEN 1 ELSE 0 END) AS pending_count,
               SUM(CASE WHEN i.status='confirmed' THEN 1 ELSE 0 END) AS confirmed_count,
               SUM(CASE WHEN i.status='discarded' THEN 1 ELSE 0 END) AS discarded_count
        FROM question_bank_upload_batches b
        LEFT JOIN question_bank_upload_staging_items i ON i.upload_id=b.upload_id
        LEFT JOIN teacher_profiles tp
          ON b.owner_type='teacher' AND CAST(tp.id AS TEXT)=CAST(b.owner_id AS TEXT)
        LEFT JOIN platform_admin_accounts pa
          ON b.owner_type='platform_admin' AND CAST(pa.id AS TEXT)=CAST(b.owner_id AS TEXT)
        {where_sql}
        GROUP BY b.upload_id
        ORDER BY b.created_at DESC, b.upload_id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return jsonify({"ok": True, "data": {"items": [_batch_payload(row) for row in rows], "total": total, "page": page, "page_size": page_size}})


@bp.delete("/school/question-bank-review/batches/<upload_id>")
def delete_review_upload_batch(upload_id: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    if str(batch["owner_type"] or "") == "platform_admin":
        return jsonify({"ok": False, "error": "system_import_batch_cannot_be_deleted_here"}), 403
    active_jobs = int(db.execute(
        "SELECT COUNT(*) FROM question_bank_processing_jobs WHERE upload_id=? AND status IN ('queued','running')",
        (upload_id,),
    ).fetchone()[0])
    if active_jobs:
        return jsonify({"ok": False, "error": "processing_job_is_running"}), 409
    formal_items = int(db.execute(
        """
        SELECT COUNT(*) FROM question_bank_upload_staging_items
         WHERE upload_id=? AND (status='confirmed' OR COALESCE(formal_qid, '')<>'')
        """,
        (upload_id,),
    ).fetchone()[0])
    if formal_items:
        return jsonify({"ok": False, "error": "batch_contains_formal_questions"}), 409
    tmp_qids = [str(row[0]) for row in db.execute(
        "SELECT tmp_qid FROM question_bank_upload_staging_items WHERE upload_id=?",
        (upload_id,),
    ).fetchall()]
    package: Path | None = None
    try:
        package, _ = _safe_cached_batch_paths(batch)
    except ValueError:
        package = None
    try:
        db.execute("DELETE FROM question_bank_hash_review_cases WHERE first_upload_id=?", (upload_id,))
        db.execute("DELETE FROM question_bank_source_qid_mappings WHERE first_upload_id=?", (upload_id,))
        db.execute("DELETE FROM question_bank_question_sources WHERE upload_id=?", (upload_id,))
        db.execute("DELETE FROM question_bank_processing_jobs WHERE upload_id=?", (upload_id,))
        db.execute("DELETE FROM question_bank_upload_staging_items WHERE upload_id=?", (upload_id,))
        release_tmp_qids(db, tmp_qids)
        db.execute("DELETE FROM question_bank_upload_batches WHERE upload_id=?", (upload_id,))
        db.commit()
    except Exception:
        db.rollback()
        raise
    cache_removed = False
    if package and package.is_dir():
        try:
            shutil.rmtree(package)
            cache_removed = True
        except OSError as exc:
            return jsonify({
                "ok": True,
                "data": {"upload_id": upload_id, "deleted_items": len(tmp_qids), "cache_removed": False},
                "warning": f"cache_delete_failed: {exc}",
            })
    return jsonify({"ok": True, "data": {
        "upload_id": upload_id,
        "deleted_items": len(tmp_qids),
        "cache_removed": cache_removed,
    }})


@bp.get("/school/question-bank-review/paper-candidates")
def list_paper_candidates():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    source_category = _intake_source_category(request.args.get("source_category"))
    if not source_category:
        return jsonify({"ok": False, "error": "invalid_source_category"}), 400
    root = _intake_root(source_category)
    if not root.is_dir():
        return jsonify({"ok": False, "error": "source_root_not_found", "path": str(root), "source_category": source_category}), 404
    subject = str(request.args.get("subject") or "").strip()
    keyword = str(request.args.get("q") or "").strip().lower()
    current_folder_path = str(request.args.get("folder") or "").strip().strip("/")
    current_folder = _safe_intake_folder(source_category, current_folder_path)
    if not current_folder:
        return jsonify({"ok": False, "error": "source_folder_not_found"}), 404
    page = _positive_int(request.args.get("page"), 1)
    page_size = _positive_int(request.args.get("page_size"), 20, 200)
    source_paths = _intake_json_paths(source_category, root)
    subject_names = sorted({_intake_subject_name(root, path)[0] for path in source_paths})
    hierarchy_candidates: list[Path] = []
    for source_json in source_paths:
        subject_dir, subject_name = _intake_subject_name(root, source_json)
        if subject and subject_dir != subject:
            continue
        try:
            source_json.relative_to(current_folder)
        except ValueError:
            continue
        hierarchy_candidates.append(source_json)

    candidates: list[Path] = []
    for source_json in hierarchy_candidates:
        if keyword and keyword not in source_json.relative_to(root).as_posix().lower():
            continue
        candidates.append(source_json)

    db = get_db()
    ensure_question_upload_staging_tables(db)
    catalog_states = _intake_catalog_states(db, source_category, root, hierarchy_candidates)

    folder_stats: dict[str, dict[str, Any]] = {}
    direct_candidates: list[Path] = []
    for source_json in candidates:
        relative_to_folder = source_json.relative_to(current_folder)
        parent_parts = relative_to_folder.parent.parts
        if not parent_parts:
            direct_candidates.append(source_json)
            continue
        child_path = current_folder / parent_parts[0]
        child_relative = child_path.relative_to(root).as_posix()
        folder_stats.setdefault(child_relative, {
            "matched": 0, "total": 0, "imported": 0, "batched": 0,
            "remaining_paths": [], "available_paths": [],
        })["matched"] += 1

    # Completion is based on every final material below the child folder,
    # including materials hidden by the current keyword filter.
    for source_json in hierarchy_candidates:
        relative_to_folder = source_json.relative_to(current_folder)
        if not relative_to_folder.parent.parts:
            continue
        child_relative = (current_folder / relative_to_folder.parent.parts[0]).relative_to(root).as_posix()
        stats = folder_stats.get(child_relative)
        if stats is None:
            continue
        stats["total"] += 1
        state = catalog_states[source_json.relative_to(root).as_posix()]
        if state == "imported":
            stats["imported"] += 1
        elif state == "batched":
            stats["batched"] += 1
            stats["remaining_paths"].append(source_json.relative_to(root).as_posix())
        else:
            relative_path = source_json.relative_to(root).as_posix()
            stats["remaining_paths"].append(relative_path)
            stats["available_paths"].append(relative_path)

    folders = [
        {
            "type": "folder",
            "name": Path(path).name,
            "path": path,
            "material_count": stats["total"],
            "matched_material_count": stats["matched"],
            "imported_count": stats["imported"],
            "batched_count": stats["batched"],
            "remaining_count": stats["total"] - stats["imported"],
            "available_count": stats["total"] - stats["imported"] - stats["batched"],
            "remaining_paths": stats["remaining_paths"],
            "available_paths": stats["available_paths"],
            "state": (
                "imported" if stats["total"] > 0 and stats["imported"] == stats["total"]
                else "partial" if stats["imported"] > 0
                else "batched" if stats["batched"] > 0
                else "available"
            ),
        }
        for path, stats in sorted(folder_stats.items(), key=lambda row: row[0].lower())
    ]
    total = len(direct_candidates)
    selected = direct_candidates[(page - 1) * page_size: page * page_size]
    items = []
    missing_project_qids: list[str] = []
    for paper_json in selected:
        try:
            paper_data = _read_intake_json(paper_json)
        except Exception:
            paper_data = None
        subject_dir, subject_name = _intake_subject_name(root, paper_json)
        paper_id = _intake_identity(source_category, root, paper_json)
        source_url = _intake_source_url(paper_data)
        catalog_state = catalog_states[paper_json.relative_to(root).as_posix()]
        existing = catalog_state == "imported"
        active_batch = db.execute(
            "SELECT upload_id, status, source_category FROM question_bank_upload_batches WHERE paper_id=? ORDER BY created_at DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        items.append(
            {
                "relative_path": paper_json.relative_to(root).as_posix(),
                "type": "material",
                "paper_id": paper_id,
                "paper_title": _intake_title(source_category, paper_json, paper_data),
                "subject_dir": subject_dir,
                "subject_name": subject_name,
                "source_url": source_url,
                "question_count": len(_intake_records(paper_data)),
                "state": "imported" if existing else ("batched" if active_batch else "available"),
                "upload_id": str(active_batch["upload_id"]) if active_batch else "",
                "batch_status": str(active_batch["status"]) if active_batch else "",
                "source_category": source_category,
                "source_category_label": INTAKE_SOURCE_CATEGORIES[source_category]["label"],
                "batch_source_category": str(active_batch["source_category"] or "") if active_batch else "",
            }
        )
    return jsonify({"ok": True, "data": {
        "items": items, "folders": folders, "subjects": subject_names,
        "total": total, "descendant_total": len(candidates), "page": page,
        "page_size": page_size, "root": str(root),
        "folder": current_folder_path,
        "breadcrumbs": [
            {"name": part, "path": "/".join(current_folder_path.split("/")[:index + 1])}
            for index, part in enumerate(current_folder_path.split("/") if current_folder_path else [])
        ],
        "source_category": source_category,
        "source_categories": {key: value["label"] for key, value in INTAKE_SOURCE_CATEGORIES.items()},
    }})


@bp.post("/school/question-bank-review/paper-batches")
def create_paper_review_batches():
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    source_category = _intake_source_category(payload.get("source_category"))
    if not source_category:
        return jsonify({"ok": False, "error": "invalid_source_category"}), 400
    paper_kind = _intake_paper_kind(source_category)
    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    db.commit()
    relative_paths, selection_error = _expand_intake_selections(
        source_category, payload, db=db, allowed_states={"available"},
    )
    if selection_error:
        return jsonify({"ok": False, "error": selection_error}), 400
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    try:
        db.execute("BEGIN IMMEDIATE")
        reviewer_id = int(reviewer["uid"])
        for relative_path in relative_paths:
            paper_json = _safe_intake_json(source_category, str(relative_path))
            if not paper_json:
                skipped.append({"relative_path": str(relative_path), "reason": "paper_json_not_found"})
                continue
            root = _intake_root(source_category)
            try:
                paper_id = _intake_identity(source_category, root, paper_json)
                paper_data = _read_intake_json(paper_json)
            except Exception:
                skipped.append({"relative_path": str(relative_path), "reason": "invalid_paper_json"})
                continue
            records = _intake_records(paper_data)
            if not records:
                skipped.append({"relative_path": str(relative_path), "reason": "paper_has_no_questions"})
                continue
            source_url = _intake_source_url(paper_data)
            duplicate = db.execute(
                "SELECT paper_id FROM question_bank_papers WHERE paper_id=? OR (?<>'' AND source_url=?) LIMIT 1",
                (paper_id, source_url, source_url),
            ).fetchone()
            batched = db.execute(
                "SELECT upload_id FROM question_bank_upload_batches WHERE paper_id=? LIMIT 1", (paper_id,)
            ).fetchone()
            if duplicate or batched:
                skipped.append({"relative_path": str(relative_path), "reason": "paper_already_imported_or_batched"})
                continue
            tmp_qids = allocate_tmp_qids(db, len(records))
            upload_id = f"paper_{secrets.token_hex(12)}"
            title = _intake_title(source_category, paper_json, paper_data)
            subject_dir, subject_name = _intake_subject_name(root, paper_json)
            subject_id = SUBJECT_IDS.get(subject_name)
            db.execute(
                """
                INSERT INTO question_bank_upload_batches (
                    upload_id, owner_type, owner_id, bank_scope, source_filename, source_mime,
                    source_path, status, content_type, source_category, paper_kind, paper_id, paper_title,
                    subject_id, subject_name, source_url, expected_item_count, created_at, updated_at
                ) VALUES (?, 'platform_admin', ?, 'system', ?, 'application/json', ?, 'parsed',
                          'paper', ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                """,
                (
                    upload_id, reviewer_id, title, str(paper_json), source_category, paper_kind, paper_id, title,
                    subject_id, subject_name, source_url, len(records),
                ),
            )
            for position, (tmp_qid, raw_record) in enumerate(zip(tmp_qids, records), 1):
                record = raw_record if isinstance(raw_record, dict) else {"text": str(raw_record)}
                normalized = _normalized_record_text(record)
                digest = _content_hash(normalized)
                source_qid = _record_source_qid(record)
                source_mapping = _mapped_formal_question(db, source_qid)
                matched = source_mapping
                if not matched:
                    candidate_qid = _cross_qid_hash_review_candidate(
                        db, source_qid, digest, record,
                    )
                    matched = {"qid": candidate_qid} if candidate_qid else None
                needs_hash_review = bool(source_qid and not source_mapping and matched)
                staging_status = "hash_review_required" if needs_hash_review else "parsed"
                parsed = dict(record)
                parsed["tmp_qid"] = tmp_qid
                parsed["paper_id"] = paper_id
                parsed["paper_title"] = title
                parsed["subject_id"] = subject_id
                parsed["subject_name"] = subject_name
                parsed["source_url"] = source_url
                parsed["source_category"] = source_category
                parsed["paper_kind"] = paper_kind
                parsed["source_json_path"] = paper_json.relative_to(root).as_posix()
                db.execute(
                    """
                    INSERT INTO question_bank_upload_staging_items (
                        upload_id, tmp_qid, item_order, source_qid, content_hash, normalized_text,
                        payload_json, status, matched_qid, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                    """,
                    (
                        upload_id, tmp_qid, position, source_qid, digest, normalized,
                        json.dumps(parsed, ensure_ascii=False), staging_status,
                        str(matched["qid"]) if matched else None,
                    ),
                )
                if needs_hash_review:
                    db.execute(
                        """
                        INSERT INTO question_bank_hash_review_cases (
                            source_qid, candidate_qid, content_hash, status, case_origin,
                            first_upload_id, first_tmp_qid, created_at, updated_at
                        ) VALUES (?, ?, ?, 'pending', 'review_batch', ?, ?, datetime('now'), datetime('now'))
                        ON CONFLICT(source_qid) DO NOTHING
                        """,
                        (source_qid, str(matched["qid"]), digest, upload_id, tmp_qid),
                    )
            created.append({"upload_id": upload_id, "paper_id": paper_id, "paper_title": title, "question_count": len(records)})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify({"ok": True, "data": {"created": created, "skipped": skipped}})


@bp.post("/school/question-bank-review/papers/fast-import")
def fast_import_papers():
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    requested_source_category = _intake_source_category(payload.get("source_category"))
    if not requested_source_category:
        return jsonify({"ok": False, "error": "invalid_source_category"}), 400
    requested_paper_kind = _intake_paper_kind(requested_source_category)
    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    db.commit()
    relative_paths, selection_error = _expand_intake_selections(
        requested_source_category, payload, db=db, allowed_states={"available", "batched"},
    )
    if selection_error:
        return jsonify({"ok": False, "error": selection_error}), 400
    reviewer_id = int(reviewer["uid"])
    reviewer_name = _reviewer_name(db, reviewer)
    completed: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    questions_created = 0
    matched_references = 0
    hash_reviews_required = 0

    for relative_path in relative_paths:
        try:
                paper_source_category = requested_source_category
                # Commit one paper at a time. If the server is stopped during a
                # 200-paper request, earlier completed papers remain durable and
                # the current paper rolls back atomically.
                db.execute("BEGIN IMMEDIATE")
                paper_json = _safe_intake_json(requested_source_category, relative_path)
                if not paper_json:
                    skipped.append({"relative_path": relative_path, "reason": "paper_json_not_found"})
                    db.commit()
                    continue
                root = _intake_root(requested_source_category)
                paper_id = _intake_identity(requested_source_category, root, paper_json)
                paper_data = _read_intake_json(paper_json)
                records = _intake_records(paper_data)
                if not records:
                    skipped.append({"relative_path": relative_path, "reason": "paper_has_no_questions"})
                    db.commit()
                    continue
                source_url = _intake_source_url(paper_data)
                batched = db.execute(
                    "SELECT upload_id, paper_title, source_category, paper_kind FROM question_bank_upload_batches WHERE paper_id=? ORDER BY created_at DESC LIMIT 1",
                    (paper_id,),
                ).fetchone()
                title = _intake_title(requested_source_category, paper_json, paper_data)
                subject_dir, subject_name = _intake_subject_name(root, paper_json)
                subject_id = SUBJECT_IDS.get(subject_name)
                if batched:
                    upload_id = str(batched["upload_id"])
                    title = str(batched["paper_title"] or title)
                    paper_source_category = _intake_source_category(batched["source_category"]) or requested_source_category
                    paper_kind = str(batched["paper_kind"] or _intake_paper_kind(paper_source_category))
                    _reconcile_intake_batch_with_source(
                        db,
                        upload_id=upload_id,
                        paper_id=paper_id,
                        records=records,
                        source_category=paper_source_category,
                        paper_kind=paper_kind,
                        paper_json=paper_json,
                        root=root,
                        title=title,
                        subject_id=subject_id,
                        subject_name=subject_name,
                        source_url=source_url,
                    )
                else:
                    tmp_qids = allocate_tmp_qids(db, len(records))
                    upload_id = f"paper_{secrets.token_hex(12)}"
                    paper_kind = requested_paper_kind
                    db.execute(
                        """
                        INSERT INTO question_bank_upload_batches (
                            upload_id, owner_type, owner_id, bank_scope, source_filename, source_mime,
                            source_path, status, content_type, source_category, paper_kind, paper_id, paper_title,
                            subject_id, subject_name, source_url, expected_item_count, created_at, updated_at
                        ) VALUES (?, 'platform_admin', ?, 'system', ?, 'application/json', ?, 'parsed',
                                  'paper', ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                        """,
                        (
                            upload_id, reviewer_id, title, str(paper_json), paper_source_category, paper_kind, paper_id, title,
                            subject_id, subject_name, source_url, len(records),
                        ),
                    )
                    for position, (tmp_qid, raw_record) in enumerate(zip(tmp_qids, records), 1):
                        record = raw_record if isinstance(raw_record, dict) else {"text": str(raw_record)}
                        normalized = _normalized_record_text(record)
                        digest = _content_hash(normalized)
                        source_qid = _record_source_qid(record)
                        matched = _mapped_formal_question(db, source_qid)
                        if not matched:
                            candidate_qid = _cross_qid_hash_review_candidate(
                                db, source_qid, digest, record,
                            )
                            matched = {"qid": candidate_qid} if candidate_qid else None
                        parsed = dict(record)
                        parsed.update({
                            "tmp_qid": tmp_qid,
                            "paper_id": paper_id,
                            "paper_title": title,
                            "subject_id": subject_id,
                            "subject_name": subject_name,
                            "source_url": source_url,
                            "source_category": paper_source_category,
                            "paper_kind": paper_kind,
                            "source_json_path": paper_json.relative_to(root).as_posix(),
                        })
                        db.execute(
                            """
                            INSERT INTO question_bank_upload_staging_items (
                                upload_id, tmp_qid, item_order, source_qid, content_hash, normalized_text,
                                payload_json, status, matched_qid, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'parsed', ?, datetime('now'), datetime('now'))
                            """,
                            (
                                upload_id, tmp_qid, position, source_qid, digest, normalized,
                                json.dumps(parsed, ensure_ascii=False), str(matched["qid"]) if matched else None,
                            ),
                        )

                rows = db.execute(
                    """
                    SELECT i.*, b.owner_type, b.owner_id, b.bank_scope, b.source_filename,
                           b.source_mime, b.source_path, b.paper_id, b.paper_title,
                           b.subject_id, b.subject_name, b.source_url
                    FROM question_bank_upload_staging_items i
                    JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                    WHERE i.upload_id=? AND i.status NOT IN ('confirmed', 'discarded')
                      AND COALESCE(i.review_action, '')<>'source_record_superseded'
                    ORDER BY i.item_order, i.id
                    """,
                    (upload_id,),
                ).fetchall()
                if not rows:
                    skipped.append({"relative_path": relative_path, "reason": "review_batch_has_no_pending_items"})
                    db.commit()
                    continue
                paper_created = 0
                paper_matched = 0
                paper_hash_reviews = 0
                for row in rows:
                    if _defer_cross_qid_hash_match(db, row):
                        paper_hash_reviews += 1
                        continue
                    result = _fast_approve_staging_row(db, row, reviewer_id, reviewer_name)
                    if result["created"]:
                        paper_created += 1
                    else:
                        paper_matched += 1
                _refresh_batch_status(db, upload_id, reviewer_id, reviewer_name)
                completed.append({
                    "relative_path": relative_path,
                    "upload_id": upload_id,
                    "paper_id": paper_id,
                    "paper_title": title,
                    "question_count": len(rows),
                    "questions_created": paper_created,
                    "matched_references": paper_matched,
                    "hash_reviews_required": paper_hash_reviews,
                })
                questions_created += paper_created
                matched_references += paper_matched
                hash_reviews_required += paper_hash_reviews
                db.commit()
                _finalize_upload_cache_after_commit(db, upload_id)
        except Exception as exc:
            db.rollback()
            failed.append({"relative_path": relative_path, "reason": str(exc)[:240]})

    return jsonify({
        "ok": True,
        "data": {
            "completed": completed,
            "skipped": skipped,
            "failed": failed,
            "papers_imported": len(completed),
            "questions_created": questions_created,
            "matched_references": matched_references,
            "hash_reviews_required": hash_reviews_required,
        },
    })


def _hash_case_staging_rows(db, source_qid: str):
    return db.execute(
        """
        SELECT i.*, b.owner_type, b.owner_id, b.bank_scope, b.source_filename,
               b.source_mime, b.source_path, b.paper_id, b.paper_title,
               b.subject_id, b.subject_name, b.source_url
        FROM question_bank_upload_staging_items i
        JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
        WHERE i.source_qid=?
        ORDER BY i.id
        """,
        (source_qid,),
    ).fetchall()


def _formal_hash_candidates(db, content_hash: str, preferred_qid: str) -> list[dict[str, Any]]:
    """Return active, actually submittable questions in the hash group.

    ``candidate_qid`` is a historical hint and can become stale when a formal
    question is rebuilt with a new content hash.  Including that stale row in
    the picker made the UI offer a choice that the resolve endpoint correctly
    rejected as ``matched_qid_outside_hash_group``.
    """
    formal_rows = db.execute(
        """
        SELECT q.id, q.qid, q.content_hash, q.payload_uri, q.created_at,
               q.canonical_paper_id, q.canonical_source_qid
        FROM question_bank_questions q
        WHERE q.status='active' AND q.content_hash=?
        ORDER BY CASE WHEN q.qid=? THEN 0 ELSE 1 END, q.qid
        """,
        (content_hash, preferred_qid),
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    for formal in formal_rows:
        source_qids = [
            str(row["source_qid"] or "")
            for row in db.execute(
                "SELECT source_qid FROM question_bank_source_qid_mappings WHERE qid=? ORDER BY source_qid",
                (formal["qid"],),
            ).fetchall()
            if str(row["source_qid"] or "")
        ]
        payload_item = _formal_payload_item(db, str(formal["qid"]), formal["payload_uri"])
        paper_columns = _table_columns(db, "question_bank_papers")
        placement_columns = _table_columns(db, "question_bank_paper_questions")
        order_parts: list[str] = []
        if "created_at" in paper_columns:
            order_parts.append("p.created_at DESC")
        if "question_order" in placement_columns:
            order_parts.append("pq.question_order")
        order_sql = " ORDER BY " + ", ".join(order_parts) if order_parts else ""
        papers = [
            dict(row) for row in db.execute(
                f"""
                SELECT p.*, pq.*
                  FROM question_bank_paper_questions pq
                  JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=?
                 {order_sql}
                """,
                (formal["id"],),
            ).fetchall()
        ]
        resolved = _resolve_canonical_formal_project_record(formal, papers)
        if resolved:
            parsed = dict(resolved["payload"])
            source_json = resolved["source_json"]
            paper = resolved["paper"]
            _attach_question_image_preview(parsed, source_json)
            content_source = "project_file"
            project_source = _formal_project_source_payload(resolved)
        else:
            parsed = _json_object(payload_item["payload_json"]) if payload_item else {}
            source_json = None
            paper = next(
                (
                    item for item in papers
                    if str(item.get("paper_id") or "") == str(formal["canonical_paper_id"] or "")
                ),
                {},
            )
            content_source = "staging_payload" if payload_item else "unavailable"
            project_source = None
        candidate_payload = {
            "formal_qid": str(formal["qid"]),
            "content_hash": str(formal["content_hash"] or ""),
            "normalized_text": _normalized_record_text(parsed),
            "parsed_content": parsed,
            "paper_id": str(paper.get("paper_id") or ""),
            "paper_title": str(paper.get("paper_title") or ""),
            "subject_name": str(paper.get("subject_name") or ""),
            "source_path": str(source_json or ""),
            "content_source": content_source,
            "project_source": project_source,
            "option_hashes": _option_hashes(parsed),
            "answer_image_evidence": _answer_image_evidence(
                parsed, paper.get("paper_id"), source_json, inline_data=True,
            ),
        }
        paper_count = int(db.execute(
            """
            SELECT COUNT(DISTINCT p.paper_id)
            FROM question_bank_paper_questions pq
            JOIN question_bank_papers p ON p.paper_id=pq.paper_id
            WHERE pq.question_id=?
            """,
            (formal["id"],),
        ).fetchone()[0])
        candidates.append({
            "qid": str(formal["qid"]),
            "formal_id": int(formal["id"]),
            "content_hash": str(formal["content_hash"] or ""),
            "created_at": formal["created_at"],
            "source_qids": source_qids,
            "source_count": len(source_qids),
            "paper_count": paper_count,
            "hash_review_reopen": _formal_reopen_eligibility(db, formal),
            "payload": candidate_payload,
        })
    return candidates


@bp.get("/school/question-bank-review/hash-review-cases")
def list_hash_review_cases():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    status = str(request.args.get("status") or "pending").strip()
    keyword = str(request.args.get("q") or "").strip()
    page = _positive_int(request.args.get("page"), 1)
    page_size = _positive_int(request.args.get("page_size"), 30, 200)
    filters: list[str] = []
    params: list[Any] = []
    if status and status != "all":
        filters.append("c.status=?")
        params.append(status)
    if keyword:
        like = f"%{keyword}%"
        filters.append(
            "(c.source_qid LIKE ? OR c.candidate_qid LIKE ? OR "
            "EXISTS (SELECT 1 FROM question_bank_upload_batches b "
            "JOIN question_bank_upload_staging_items i ON i.upload_id=b.upload_id "
            "WHERE i.source_qid=c.source_qid AND b.paper_title LIKE ?))"
        )
        params.extend([like, like, like])
    where_sql = "WHERE " + " AND ".join(filters) if filters else ""
    total = int(db.execute(f"SELECT COUNT(*) FROM question_bank_hash_review_cases c {where_sql}", params).fetchone()[0])
    rows = db.execute(
        f"""
        SELECT c.*,
               (SELECT i.normalized_text FROM question_bank_upload_staging_items i
                 WHERE i.source_qid=c.source_qid ORDER BY i.id LIMIT 1) AS incoming_text,
               (SELECT b.paper_title FROM question_bank_upload_staging_items i
                 JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                 WHERE i.source_qid=c.source_qid ORDER BY i.id LIMIT 1) AS incoming_paper,
               (SELECT i.normalized_text FROM question_bank_upload_staging_items i
                 WHERE i.formal_qid=c.candidate_qid AND i.source_qid<>c.source_qid
                 ORDER BY i.id LIMIT 1) AS candidate_text,
               (SELECT COUNT(*) FROM question_bank_upload_staging_items i
                 WHERE i.source_qid=c.source_qid) AS occurrence_count,
               (SELECT COUNT(DISTINCT b.paper_id) FROM question_bank_upload_staging_items i
                 JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                 WHERE i.source_qid=c.source_qid) AS paper_count,
               (SELECT COUNT(*) FROM question_bank_questions q
                 WHERE q.status='active'
                   AND q.content_hash=c.content_hash) AS candidate_count
        FROM question_bank_hash_review_cases c
        {where_sql}
        ORDER BY CASE c.status WHEN 'pending' THEN 0 ELSE 1 END, c.id
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    summary = {"pending": 0, "confirmed_same": 0, "split_new": 0, "all": 0}
    for row in db.execute("SELECT status, COUNT(*) AS n FROM question_bank_hash_review_cases GROUP BY status"):
        summary[str(row["status"])] = int(row["n"])
        summary["all"] += int(row["n"])
    return jsonify({
        "ok": True,
        "data": {
            "items": [dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "summary": summary,
        },
    })


@bp.get("/school/question-bank-review/hash-review-cases/<int:case_id>")
def hash_review_case_detail(case_id: int):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    case = db.execute("SELECT * FROM question_bank_hash_review_cases WHERE id=?", (case_id,)).fetchone()
    if not case:
        return jsonify({"ok": False, "error": "hash_review_case_not_found"}), 404
    incoming_rows = _hash_case_staging_rows(db, str(case["source_qid"]))
    incoming = incoming_rows[0] if incoming_rows else None
    try:
        candidates = _formal_hash_candidates(
            db, str(case["content_hash"] or ""), str(case["candidate_qid"]),
        )
    except FileNotFoundError as exc:
        return jsonify({
            "ok": False,
            "error": "formal_project_source_missing",
            "detail": str(exc),
        }), 409
    related_sources = db.execute(
        """
        SELECT i.upload_id, i.tmp_qid, b.paper_id, b.paper_title, b.source_url,
               i.item_order, i.content_hash
        FROM question_bank_upload_staging_items i
        JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
        WHERE i.source_qid=?
        ORDER BY i.id
        """,
        (case["source_qid"],),
    ).fetchall()
    candidate_qids = db.execute(
        "SELECT source_qid FROM question_bank_source_qid_mappings WHERE qid=? ORDER BY source_qid",
        (case["candidate_qid"],),
    ).fetchall()
    return jsonify({
        "ok": True,
        "data": {
            "case": dict(case),
            "incoming": _item_payload(incoming, inline_answer_images=True) if incoming else None,
            "candidate": candidates[0]["payload"] if candidates else None,
            "candidates": candidates,
            "occurrences": [dict(row) for row in related_sources],
            "candidate_source_qids": [str(row["source_qid"]) for row in candidate_qids],
        },
    })


@bp.post("/school/question-bank-review/hash-review-cases/<int:case_id>/resolve")
def resolve_hash_review_case(case_id: int):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    decision = str(payload.get("decision") or "").strip()
    if decision not in {"same", "new", "replace"}:
        return jsonify({"ok": False, "error": "invalid_hash_review_decision"}), 400
    matched_qid = str(payload.get("matched_qid") or "").strip()
    review_note = str(payload.get("review_note") or "").strip()
    db = get_db()
    # The app startup and list endpoint already create/backfill review cases.
    # Re-running the historical full-table backfill for every single resolve
    # made large review queues progressively slower and is unnecessary once a
    # concrete case id is being resolved.
    reviewer_id = int(reviewer["uid"])
    reviewer_name = _reviewer_name(db, reviewer)
    try:
        db.execute("BEGIN IMMEDIATE")
        case = db.execute("SELECT * FROM question_bank_hash_review_cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            db.rollback()
            return jsonify({"ok": False, "error": "hash_review_case_not_found"}), 404
        if str(case["status"]) != "pending":
            db.rollback()
            return jsonify({"ok": False, "error": "hash_review_case_already_resolved"}), 409
        source_qid = str(case["source_qid"])
        candidate_qid = str(case["candidate_qid"])
        original_candidate = db.execute(
            "SELECT id, qid, content_hash FROM question_bank_questions WHERE qid=? AND status='active'",
            (candidate_qid,),
        ).fetchone()
        if not original_candidate:
            db.rollback()
            return jsonify({"ok": False, "error": "candidate_question_not_found"}), 404
        rows = _hash_case_staging_rows(db, source_qid)
        if not rows:
            db.rollback()
            return jsonify({"ok": False, "error": "hash_review_source_not_found"}), 404
        affected_uploads = {str(row["upload_id"]) for row in rows}

        if decision == "same":
            selected_qid = matched_qid or candidate_qid
            selected_candidate = db.execute(
                "SELECT id, qid, content_hash FROM question_bank_questions WHERE qid=? AND status='active'",
                (selected_qid,),
            ).fetchone()
            if not selected_candidate:
                db.rollback()
                return jsonify({"ok": False, "error": "matched_question_not_found"}), 404
            effective_hash = str(case["content_hash"] or rows[0]["content_hash"] or "")
            if effective_hash and str(selected_candidate["content_hash"] or "") != effective_hash:
                db.rollback()
                return jsonify({"ok": False, "error": "matched_qid_outside_hash_group"}), 400
            mapped = db.execute("SELECT qid FROM question_bank_source_qid_mappings WHERE source_qid=?", (source_qid,)).fetchone()
            previous_qid = str(mapped["qid"]) if mapped else candidate_qid
            db.execute(
                """
                INSERT INTO question_bank_source_qid_mappings (
                    source_qid, qid, first_upload_id, first_tmp_qid,
                    created_by_id, created_by_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                ON CONFLICT(source_qid) DO UPDATE SET
                    qid=excluded.qid, created_by_id=excluded.created_by_id,
                    created_by_name=excluded.created_by_name, updated_at=datetime('now')
                """,
                (
                    source_qid, selected_qid, rows[0]["upload_id"], rows[0]["tmp_qid"],
                    reviewer_id, reviewer_name,
                ),
            )
            affected_papers: set[str] = set()
            for row in rows:
                paper_id = str(row["paper_id"] or "").strip()
                if paper_id:
                    affected_papers.add(paper_id)
                if str(row["status"]) in TERMINAL_ITEM_STATUSES:
                    row_parsed = _json_object(row["payload_json"])
                    db.execute(
                        "UPDATE question_bank_question_sources SET qid=? WHERE source_qid=?",
                        (selected_qid, source_qid),
                    )
                    db.execute(
                        """
                        UPDATE question_bank_upload_staging_items
                           SET status='confirmed', formal_qid=?, matched_qid=?,
                               review_action='hash_confirmed_same', review_note=?,
                               reviewed_by_id=?, reviewed_by_name=?, reviewed_at=datetime('now'),
                               updated_at=datetime('now')
                         WHERE id=?
                        """,
                        (selected_qid, selected_qid, review_note, reviewer_id, reviewer_name, int(row["id"])),
                    )
                    _link_formal_question_to_paper(
                        db, row, row_parsed, int(selected_candidate["id"]), selected_qid,
                    )
                else:
                    _fast_approve_staging_row(db, row, reviewer_id, reviewer_name)
            if previous_qid != selected_qid:
                previous = db.execute(
                    "SELECT id FROM question_bank_questions WHERE qid=?", (previous_qid,),
                ).fetchone()
                if previous:
                    for paper_id in affected_papers:
                        remaining = db.execute(
                            """
                            SELECT 1 FROM question_bank_upload_staging_items i
                            JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                            WHERE b.paper_id=? AND i.formal_qid=? LIMIT 1
                            """,
                            (paper_id, previous_qid),
                        ).fetchone()
                        if not remaining:
                            db.execute(
                                "DELETE FROM question_bank_paper_questions WHERE paper_id=? AND question_id=?",
                                (paper_id, int(previous["id"])),
                            )
                    _delete_unreferenced_formal_question(db, previous_qid)
            result_qid = selected_qid
            case_status = "confirmed_same"
        else:
            representative = rows[0]
            parsed = _json_object(representative["payload_json"])
            replacement_qid = ""
            replaced_metadata: dict[str, int] = {}
            if decision == "replace":
                replacement_qid = matched_qid or candidate_qid
                replacement_candidate = db.execute(
                    "SELECT id, qid, content_hash FROM question_bank_questions WHERE qid=? AND status='active'",
                    (replacement_qid,),
                ).fetchone()
                if not replacement_candidate:
                    db.rollback()
                    return jsonify({"ok": False, "error": "replacement_question_not_found"}), 404
                effective_hash = str(case["content_hash"] or representative["content_hash"] or "")
                if effective_hash and str(replacement_candidate["content_hash"] or "") != effective_hash:
                    db.rollback()
                    return jsonify({"ok": False, "error": "replacement_qid_outside_hash_group"}), 400
                formal_qid = replacement_qid
                formal = {"id": int(replacement_candidate["id"]), "qid": formal_qid}
                replaced_metadata = _replace_formal_question_in_place(
                    db,
                    formal_id=int(formal["id"]), formal_qid=formal_qid,
                    row=representative, parsed=parsed,
                    content_hash=str(representative["content_hash"] or case["content_hash"] or ""),
                    reviewer_id=reviewer_id, reviewer_name=reviewer_name,
                )
            else:
                formal_qid = allocate_question_qids(db, 1)[0]
                payload_uri = f'staging://{representative["upload_id"]}/{representative["tmp_qid"]}'
                canonical_paper_id, canonical_source_qid = canonical_source_values(parsed, representative)
                cur = db.execute(
                    """
                    INSERT INTO question_bank_questions (
                        qid, content_hash, vector_uri, vector_ref, payload_uri,
                        canonical_paper_id, canonical_source_qid,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'), datetime('now'))
                    """,
                    (
                        formal_qid, representative["content_hash"],
                        f"embedding://question_bank/{formal_qid}", formal_qid, payload_uri,
                        canonical_paper_id, canonical_source_qid,
                    ),
                )
                formal = {"id": int(cur.lastrowid), "qid": formal_qid}
            db.execute(
                """
                INSERT INTO question_bank_source_qid_mappings (
                    source_qid, qid, first_upload_id, first_tmp_qid,
                    created_by_id, created_by_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                ON CONFLICT(source_qid) DO UPDATE SET
                    qid=excluded.qid, created_by_id=excluded.created_by_id,
                    created_by_name=excluded.created_by_name, updated_at=datetime('now')
                """,
                (
                    source_qid, formal_qid, representative["upload_id"], representative["tmp_qid"],
                    reviewer_id, reviewer_name,
                ),
            )
            affected_papers: set[str] = set()
            for row in rows:
                paper_id = str(row["paper_id"] or "").strip()
                if paper_id:
                    affected_papers.add(paper_id)
                row_parsed = _json_object(row["payload_json"])
                _store_question_source_metadata(
                    db, row, row_parsed, formal_qid, reviewer_id, reviewer_name,
                )
                db.execute(
                    """
                    UPDATE question_bank_upload_staging_items
                       SET status='confirmed', formal_qid=?, matched_qid=?, review_action=?,
                           review_note=?, reviewed_by_id=?, reviewed_by_name=?,
                           reviewed_at=datetime('now'), updated_at=datetime('now')
                     WHERE id=?
                    """,
                    (
                        formal_qid,
                        replacement_qid or None,
                        "hash_replaced_formal" if decision == "replace" else "hash_split_new",
                        review_note, reviewer_id, reviewer_name, int(row["id"]),
                    ),
                )
                _link_formal_question_to_paper(db, row, row_parsed, formal["id"], formal_qid)
            if decision == "new":
                for paper_id in affected_papers:
                    remaining = db.execute(
                        """
                        SELECT 1 FROM question_bank_upload_staging_items i
                        JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                        WHERE b.paper_id=? AND i.formal_qid=? LIMIT 1
                        """,
                        (paper_id, candidate_qid),
                    ).fetchone()
                    if not remaining:
                        db.execute(
                            "DELETE FROM question_bank_paper_questions WHERE paper_id=? AND question_id=?",
                            (paper_id, int(original_candidate["id"])),
                        )
            result_qid = formal_qid
            case_status = "replaced_formal" if decision == "replace" else "split_new"

        for upload_id in affected_uploads:
            _refresh_batch_status(db, upload_id, reviewer_id, reviewer_name)
        db.execute(
            """
            UPDATE question_bank_hash_review_cases
               SET status=?, result_qid=?, review_note=?, reviewed_by_id=?,
                   reviewed_by_name=?, reviewed_at=datetime('now'), updated_at=datetime('now')
             WHERE id=?
            """,
            (case_status, result_qid, review_note, reviewer_id, reviewer_name, case_id),
        )
        db.commit()
        for upload_id in affected_uploads:
            _finalize_upload_cache_after_commit(db, upload_id)
        return jsonify({"ok": True, "data": {
            "case_id": case_id,
            "status": case_status,
            "formal_qid": result_qid,
            "replaced_qid": replacement_qid if decision == "replace" else None,
            "replaced_metadata": replaced_metadata if decision == "replace" else {},
        }})
    except Exception:
        db.rollback()
        raise


@bp.get("/school/question-bank-review/catalogs")
def review_catalogs():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    subjects = [dict(row) for row in db.execute("SELECT id, name FROM curriculum_subjects ORDER BY id").fetchall()]
    grades = [dict(row) for row in db.execute("SELECT id, name FROM school_org_grades ORDER BY order_num, id").fetchall()]
    return jsonify({"ok": True, "data": {"subjects": subjects, "grades": grades}})


_FORMAL_REOPEN_USAGE_TABLES = (
    "analytics_student_knowledge_question_results",
    "learning_exam_questions",
    "learning_mistake_book_items",
    "learning_practice_book_items",
    "learning_student_paper_mistake_items",
    "learning_student_question_attempts",
    "learning_student_question_pool",
    "question_bank_user_upload_items",
)


def _table_columns(db, table: str) -> set[str]:
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,),
    ).fetchone()
    if not exists:
        return set()
    return {str(row[1]) for row in db.execute(f'PRAGMA table_info("{table}")').fetchall()}


def _formal_question_usage(db, formal_id: int, qid: str) -> dict[str, int]:
    usage: dict[str, int] = {}
    for table in _FORMAL_REOPEN_USAGE_TABLES:
        columns = _table_columns(db, table)
        filters: list[str] = []
        params: list[Any] = []
        if "question_id" in columns:
            filters.append("question_id=?")
            params.append(formal_id)
        if "qid" in columns:
            filters.append("qid=?")
            params.append(qid)
        if not filters:
            continue
        count = int(db.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE ' + " OR ".join(filters), params,
        ).fetchone()[0])
        if count:
            usage[table] = count
    return usage


def _formal_reopen_eligibility(db, question) -> dict[str, Any]:
    qid = str(question["qid"])
    creator_cases = db.execute(
        """
        SELECT * FROM question_bank_hash_review_cases
        WHERE status='split_new' AND result_qid=? ORDER BY id
        """,
        (qid,),
    ).fetchall()
    if len(creator_cases) != 1:
        return {"eligible": False, "reason": "not_hash_split_question"}
    creator = creator_cases[0]
    target_qid = str(creator["candidate_qid"] or "")
    target = db.execute(
        "SELECT id, qid FROM question_bank_questions WHERE qid=? AND status='active'",
        (target_qid,),
    ).fetchone()
    if not target or target_qid == qid:
        return {"eligible": False, "reason": "original_candidate_unavailable"}

    source_qids = {
        str(row[0]) for row in db.execute(
            "SELECT source_qid FROM question_bank_source_qid_mappings WHERE qid=?", (qid,),
        ).fetchall() if row[0]
    }
    source_qids.update(
        str(row[0]) for row in db.execute(
            "SELECT DISTINCT source_qid FROM question_bank_question_sources WHERE qid=?", (qid,),
        ).fetchall() if row[0]
    )
    source_qids.update(
        str(row[0]) for row in db.execute(
            "SELECT DISTINCT source_qid FROM question_bank_upload_staging_items WHERE formal_qid=?", (qid,),
        ).fetchall() if row[0]
    )
    if not source_qids:
        return {"eligible": False, "reason": "formal_question_has_no_sources"}

    placeholders = ",".join("?" for _ in source_qids)
    cases = db.execute(
        f"SELECT * FROM question_bank_hash_review_cases WHERE source_qid IN ({placeholders}) ORDER BY id",
        sorted(source_qids),
    ).fetchall()
    cases_by_source = {str(row["source_qid"]): row for row in cases}
    if any(source_qid not in cases_by_source for source_qid in source_qids):
        return {"eligible": False, "reason": "source_without_hash_review_case"}
    for case in cases:
        result_qid = str(case["result_qid"] or "")
        if str(case["status"]) != "pending" and result_qid != qid:
            return {"eligible": False, "reason": "source_case_points_elsewhere"}

    usage = _formal_question_usage(db, int(question["id"]), qid)
    if usage:
        return {
            "eligible": False,
            "reason": "formal_question_already_in_use",
            "usage": usage,
        }
    return {
        "eligible": True,
        "creator_case_id": int(creator["id"]),
        "target_qid": target_qid,
        "source_qids": sorted(source_qids),
        "case_ids": [int(row["id"]) for row in cases],
        "source_count": len(source_qids),
    }


def _hierarchy_page_args() -> tuple[int, int, int]:
    page = _positive_int(request.args.get("page"), 1)
    page_size = _positive_int(request.args.get("page_size"), 100, 200)
    return page, page_size, (page - 1) * page_size


def _hierarchy_resource_node(row) -> dict[str, Any]:
    data = dict(row)
    child_count = int(data.get("child_count") or 0)
    question_count = int(data.get("question_count") or 0)
    qid = str(data.get("resource_id") or "") if str(data.get("node_kind") or "") == "question" else ""
    is_paper = str(data.get("resource_table") or "") == "question_bank_papers"
    is_premium_topic = is_paper and str(data.get("source_category") or "") == "premium_album"
    node_type = "question" if re.fullmatch(r"\d{10}", qid) else "topic" if is_premium_topic else "resource"
    subtitle = "专题" if is_premium_topic else " · ".join(filter(None, (
        str(data.get("source_label") or ""),
        str(data.get("content_type") or data.get("paper_kind") or ""),
    )))
    return {
        "node_type": node_type,
        "node_id": str(data.get("node_uid") or ""),
        "title": str(data.get("title") or "未命名资源"),
        "subtitle": subtitle,
        "category": str(data.get("source_category") or ""),
        "qid": qid if re.fullmatch(r"\d{10}", qid) else "",
        "child_count": child_count,
        "resource_count": child_count,
        "question_count": question_count,
        "expandable": bool(child_count or is_paper),
        "meta": {
            "node_kind": data.get("node_kind"),
            "node_uid": data.get("node_uid"),
            "resource_uid": data.get("resource_uid"),
            "resource_table": data.get("resource_table"),
            "resource_id": data.get("resource_id"),
            "logical_resource_type": "album_topic" if is_premium_topic else "paper" if is_paper else data.get("content_type"),
            "bank_scope": data.get("bank_scope"),
            "owner_type": data.get("owner_type"),
            "owner_id": data.get("owner_id"),
        },
    }


def _chinese_sequence_number(value: str) -> int:
    digits = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if value.isdigit():
        return int(value)
    if "百" in value:
        head, tail = value.split("百", 1)
        return digits.get(head, 1) * 100 + _chinese_sequence_number(tail) if tail else digits.get(head, 1) * 100
    if "十" in value:
        head, tail = value.split("十", 1)
        return digits.get(head, 1) * 10 + digits.get(tail, 0)
    result = 0
    for char in value:
        result = result * 10 + digits.get(char, 0)
    return result


def _hierarchy_natural_title_key(row) -> tuple[Any, ...]:
    title = str(row["title"] or "").strip()
    node_kind_rank = {"folder": 0, "file": 1, "question": 2}.get(str(row["node_kind"] or ""), 3)
    subject = title.removeprefix("高中").removesuffix("专辑")
    if subject in SUBJECT_IDS:
        semantic = (0, SUBJECT_IDS[subject])
    else:
        book = re.match(r"^(选择性)?必修第([0-9零一二三四五六七八九十百]+)册", title)
        chapter = re.match(r"^第([0-9零一二三四五六七八九十百]+)章", title)
        topic = re.match(r"^专题\s*0*(\d+)", title)
        if book:
            semantic = (1, 1 if book.group(1) else 0, _chinese_sequence_number(book.group(2)))
        elif chapter:
            semantic = (2, _chinese_sequence_number(chapter.group(1)))
        elif topic:
            # Within the same topic number, teaching material precedes drills.
            variant = 0 if "（讲）" in title else 1 if "（练）" in title else 2
            semantic = (3, int(topic.group(1)), variant)
        else:
            tokens = tuple(
                (0, int(part)) if part.isdigit() else (1, part.casefold())
                for part in re.split(r"(\d+)", title)
                if part != ""
            )
            semantic = (4, *tokens)
    return (node_kind_rank, semantic, int(row["sort_order"] or 0), title, str(row["node_uid"] or ""))


def _sorted_hierarchy_rows(rows, offset: int, page_size: int):
    ordered = sorted(rows, key=_hierarchy_natural_title_key)
    return ordered[offset:offset + page_size]


def _with_recursive_hierarchy_question_counts(db, rows):
    """Attach the total question occurrences below every returned resource node."""
    materialized = [dict(row) for row in rows]
    node_uids = [str(row.get("node_uid") or "") for row in materialized if row.get("node_uid")]
    if not node_uids:
        return materialized
    placeholders = ",".join("?" for _ in node_uids)
    counts = {
        str(row["root_uid"]): int(row["question_count"] or 0)
        for row in db.execute(
            f"""
            WITH RECURSIVE descendants(root_uid, node_uid) AS (
                SELECT node_uid, node_uid
                  FROM question_bank_resource_nodes
                 WHERE status='active' AND node_uid IN ({placeholders})
                UNION
                SELECT d.root_uid, child.node_uid
                  FROM descendants d
                  JOIN question_bank_resource_nodes child
                    ON child.parent_node_uid=d.node_uid AND child.status='active'
            )
            SELECT d.root_uid,
                   SUM(
                       CASE
                           WHEN n.resource_table='question_bank_papers' AND n.resource_id IS NOT NULL
                               THEN (SELECT COUNT(*) FROM question_bank_paper_questions pq
                                      WHERE pq.paper_id=CAST(n.resource_id AS TEXT))
                           WHEN n.node_kind='question' THEN 1
                           ELSE 0
                       END
                   ) AS question_count
              FROM descendants d
              JOIN question_bank_resource_nodes n ON n.node_uid=d.node_uid
             GROUP BY d.root_uid
            """,
            node_uids,
        ).fetchall()
    }
    for row in materialized:
        row["question_count"] = counts.get(str(row.get("node_uid") or ""), 0)
    return materialized


def _collapse_premium_topic_wrappers(db, rows):
    """Replace a leaf folder + same-title page node with one logical topic."""
    collapsed = []
    for row in rows:
        data = dict(row)
        if str(data.get("node_kind") or "") != "folder" or int(data.get("child_count") or 0) != 1:
            collapsed.append(row)
            continue
        child = db.execute(
            """
            SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c
                           WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
              FROM question_bank_resource_nodes n
             WHERE n.parent_node_uid=? AND n.status='active'
               AND n.resource_table='question_bank_papers'
             LIMIT 2
            """,
            (data.get("node_uid"),),
        ).fetchall()
        if len(child) == 1 and str(child[0]["title"] or "").strip() == str(data.get("title") or "").strip():
            collapsed.append(child[0])
        else:
            collapsed.append(row)
    return collapsed


def _hierarchy_paper_nodes(db, category: str, subject_name: str, owner_scope: str, owner_id: str, page: int, page_size: int, offset: int):
    filters = ["p.source_category=?"]
    params: list[Any] = [category]
    if category != "user_upload":
        filters.append("COALESCE(p.bank_scope, 'system')='system'")
    if subject_name:
        filters.append("p.subject_name=?")
        params.append(subject_name)
    owner_columns = {"student": "owner_student_id", "teacher": "owner_teacher_id", "school": "owner_school_id"}
    owner_column = owner_columns.get(owner_scope)
    if owner_column and owner_id:
        filters.append(f"p.{owner_column}=?")
        params.append(owner_id)
    where_sql = " AND ".join(filters)
    total = int(db.execute(f"SELECT COUNT(*) FROM question_bank_papers p WHERE {where_sql}", params).fetchone()[0])
    rows = db.execute(
        f"""
        SELECT p.*,
               (SELECT COUNT(*) FROM question_bank_paper_questions pq WHERE pq.paper_id=p.paper_id) AS question_count
          FROM question_bank_papers p
         WHERE {where_sql}
         ORDER BY p.created_at DESC, p.paper_id
         LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()
    items = [{
        "node_type": "paper",
        "node_id": str(row["paper_id"]),
        "title": str(row["paper_title"] or row["paper_id"]),
        "subtitle": " · ".join(filter(None, (str(row["subject_name"] or ""), str(row["source_label"] or "")))),
        "category": category,
        "child_count": int(row["question_count"] or 0),
        "question_count": int(row["question_count"] or 0),
        "expandable": bool(row["question_count"]),
        "meta": {
            "source_url": row["source_url"],
            "paper_kind": row["paper_kind"],
            "node_uid": row["node_uid"],
            "resource_uid": row["resource_uid"],
        },
    } for row in rows]
    return items, total


def _hierarchy_question_nodes(db, paper_id: str, page_size: int, offset: int):
    total = int(db.execute(
        "SELECT COUNT(*) FROM question_bank_paper_questions WHERE paper_id=?", (paper_id,),
    ).fetchone()[0])
    rows = db.execute(
        """
        SELECT q.qid, q.status, pq.question_no, pq.question_order, pq.section,
               pq.question_type, pq.score, i.normalized_text
          FROM question_bank_paper_questions pq
          JOIN question_bank_questions q ON q.id=pq.question_id
          LEFT JOIN question_bank_upload_staging_items i ON i.id=(
              SELECT i2.id FROM question_bank_upload_staging_items i2
               WHERE i2.formal_qid=q.qid ORDER BY i2.reviewed_at DESC, i2.id DESC LIMIT 1
          )
         WHERE pq.paper_id=?
         ORDER BY pq.question_order, pq.question_no, q.qid
         LIMIT ? OFFSET ?
        """,
        (paper_id, page_size, offset),
    ).fetchall()
    items = []
    for row in rows:
        preview = str(row["normalized_text"] or "").strip()
        number = str(row["question_no"] or row["question_order"] or "")
        items.append({
            "node_type": "question",
            "node_id": str(row["qid"]),
            "qid": str(row["qid"]),
            "title": f"第{number}题" if number else f"题目 {row['qid']}",
            "subtitle": preview or str(row["question_type"] or "暂无题干摘要"),
            "child_count": 0,
            "expandable": False,
            "meta": {"question_type": row["question_type"], "section": row["section"], "score": row["score"]},
        })
    return items, total


def _hierarchy_owner_name(db, scope: str, owner_id: Any) -> str:
    table_info = {
        "student": ("student_profiles", "name"),
        "teacher": ("teacher_profiles", "name"),
        "school": ("school_org_schools", "name"),
    }
    table, name_column = table_info.get(scope, ("", ""))
    if not table:
        return str(owner_id)
    row = db.execute(f'SELECT "{name_column}" FROM "{table}" WHERE id=?', (owner_id,)).fetchone()
    return str(row[0] or owner_id) if row else str(owner_id)


def _hierarchy_user_upload_question_count(db, scope: str, owner_id: str = "") -> int:
    node_filters = ["n.status='active'", "n.source_category='user_upload'", "n.owner_type=?"]
    node_params: list[Any] = [scope]
    if owner_id:
        node_filters.append("CAST(n.owner_id AS TEXT)=?")
        node_params.append(owner_id)
    node_count = int(db.execute(
        f"""
        SELECT COALESCE(SUM(
                   CASE
                       WHEN n.resource_table='question_bank_papers' AND n.resource_id IS NOT NULL
                           THEN (SELECT COUNT(*) FROM question_bank_paper_questions pq
                                  WHERE pq.paper_id=CAST(n.resource_id AS TEXT))
                       WHEN n.node_kind='question' THEN 1
                       ELSE 0
                   END
               ), 0)
          FROM question_bank_resource_nodes n
         WHERE {' AND '.join(node_filters)}
        """,
        node_params,
    ).fetchone()[0] or 0)

    owner_column = {"student": "owner_student_id", "teacher": "owner_teacher_id", "school": "owner_school_id"}.get(scope)
    if not owner_column:
        return node_count
    paper_filters = ["p.source_category='user_upload'", f"p.{owner_column} IS NOT NULL"]
    paper_params: list[Any] = []
    if owner_id:
        paper_filters.append(f"CAST(p.{owner_column} AS TEXT)=?")
        paper_params.append(owner_id)
    paper_count = int(db.execute(
        f"""
        SELECT COUNT(*)
          FROM question_bank_paper_questions pq
          JOIN question_bank_papers p ON p.paper_id=pq.paper_id
         WHERE {' AND '.join(paper_filters)}
        """,
        paper_params,
    ).fetchone()[0] or 0)
    return max(node_count, paper_count)


@bp.get("/school/question-bank-review/formal-hierarchy")
def formal_hierarchy_root():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    paper_stats = {
        str(row["source_category"] or ""): {
            "resources": int(row["resource_count"] or 0),
            "questions": int(row["question_count"] or 0),
            "subjects": int(row["subject_count"] or 0),
        }
        for row in db.execute(
            """
            WITH visible_papers AS (
                SELECT paper_id, source_category, subject_name
                  FROM question_bank_papers
                 WHERE source_category='user_upload'
                    OR COALESCE(bank_scope, 'system')='system'
            ),
            paper_totals AS (
                SELECT source_category,
                       COUNT(*) AS resource_count,
                       COUNT(DISTINCT subject_name) AS subject_count
                  FROM visible_papers
                 GROUP BY source_category
            ),
            question_totals AS (
                SELECT p.source_category, COUNT(*) AS question_count
                  FROM question_bank_paper_questions pq
                  JOIN visible_papers p ON p.paper_id=pq.paper_id
                 GROUP BY p.source_category
            )
            SELECT p.source_category, p.resource_count, p.subject_count,
                   COALESCE(q.question_count, 0) AS question_count
              FROM paper_totals p
              LEFT JOIN question_totals q ON q.source_category=p.source_category
            """
        ).fetchall()
    }
    node_stats = {
        str(row["source_category"] or ""): {
            "resources": int(row["resource_count"] or 0),
            "questions": int(row["question_count"] or 0),
            "roots": int(row["root_count"] or 0),
        }
        for row in db.execute(
            """
            SELECT source_category, COUNT(*) AS resource_count,
                   SUM(CASE WHEN node_kind='question' THEN 1 ELSE 0 END) AS question_count,
                   SUM(CASE WHEN parent_node_uid IS NULL OR parent_node_uid='' THEN 1 ELSE 0 END) AS root_count
              FROM question_bank_resource_nodes
             WHERE status='active'
               AND (source_category='user_upload' OR COALESCE(bank_scope, 'system')='system')
             GROUP BY source_category
            """
        ).fetchall()
    }
    items = []
    for category, title, description in FORMAL_HIERARCHY_CATEGORIES:
        papers = paper_stats.get(category, {})
        nodes = node_stats.get(category, {})
        resource_count = max(int(papers.get("resources", 0)), int(nodes.get("resources", 0)))
        question_count = max(int(papers.get("questions", 0)), int(nodes.get("questions", 0)))
        if category == "user_upload":
            child_count = len(FORMAL_HIERARCHY_SCOPE_LABELS)
        else:
            child_count = int(papers.get("subjects", 0)) or int(nodes.get("roots", 0))
        items.append({
            "node_type": "category", "node_id": category, "category": category,
            "title": title, "subtitle": description, "resource_count": resource_count,
            "question_count": question_count, "child_count": child_count,
            "expandable": True,
        })
    return jsonify({"ok": True, "data": {"items": items}})


@bp.get("/school/question-bank-review/formal-hierarchy/children")
def formal_hierarchy_children():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    node_type = str(request.args.get("node_type") or "").strip()
    node_id = str(request.args.get("node_id") or "").strip()
    category = str(request.args.get("category") or node_id or "").strip()
    subject_name = str(request.args.get("subject_name") or "").strip()
    owner_scope = str(request.args.get("owner_scope") or "").strip()
    owner_id = str(request.args.get("owner_id") or "").strip()
    page, page_size, offset = _hierarchy_page_args()
    items: list[dict[str, Any]] = []
    total = 0

    if node_type == "category" and category == "user_upload":
        for scope, title in FORMAL_HIERARCHY_SCOPE_LABELS.items():
            node_count = int(db.execute(
                "SELECT COUNT(*) FROM question_bank_resource_nodes WHERE status='active' AND source_category='user_upload' AND owner_type=?",
                (scope,),
            ).fetchone()[0])
            owner_column = {"student": "owner_student_id", "teacher": "owner_teacher_id", "school": "owner_school_id"}[scope]
            paper_count = int(db.execute(
                f"SELECT COUNT(*) FROM question_bank_papers WHERE source_category='user_upload' AND {owner_column} IS NOT NULL"
            ).fetchone()[0])
            question_count = _hierarchy_user_upload_question_count(db, scope)
            items.append({
                "node_type": "scope", "node_id": scope, "category": category,
                "owner_scope": scope, "title": title,
                "subtitle": f"{max(node_count, paper_count)} 项正式资源",
                "resource_count": max(node_count, paper_count), "child_count": max(node_count, paper_count),
                "question_count": question_count,
                "expandable": True,
            })
        total = len(items)
    elif node_type == "category":
        paper_count = int(db.execute(
            "SELECT COUNT(*) FROM question_bank_papers WHERE source_category=? AND COALESCE(bank_scope, 'system')='system'",
            (category,),
        ).fetchone()[0])
        root_node_count = int(db.execute(
            """
            SELECT COUNT(*) FROM question_bank_resource_nodes
             WHERE status='active' AND source_category=?
               AND COALESCE(bank_scope, 'system')='system'
               AND (parent_node_uid IS NULL OR parent_node_uid='')
            """,
            (category,),
        ).fetchone()[0])
        # Every formal source is defined by its project-directory resource
        # tree.  Grouping papers by subject would discard intermediate book,
        # chapter, section, album and collection folders.
        if root_node_count:
            total = root_node_count
            rows = db.execute(
                """
                SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
                  FROM question_bank_resource_nodes n
                 WHERE n.status='active' AND n.source_category=?
                   AND COALESCE(n.bank_scope, 'system')='system'
                   AND (n.parent_node_uid IS NULL OR n.parent_node_uid='')
                 ORDER BY n.sort_order, n.title, n.node_uid
                """,
                (category,),
            ).fetchall()
            if category == "premium_album":
                rows = _collapse_premium_topic_wrappers(db, rows)
            rows = _sorted_hierarchy_rows(rows, offset, page_size)
            rows = _with_recursive_hierarchy_question_counts(db, rows)
            items = [_hierarchy_resource_node(row) for row in rows]
        elif paper_count:
            rows = db.execute(
                """
                SELECT COALESCE(subject_name, '未标学科') AS subject_name,
                       COUNT(*) AS resource_count,
                       (SELECT COUNT(*) FROM question_bank_paper_questions pq
                         JOIN question_bank_papers p2 ON p2.paper_id=pq.paper_id
                        WHERE p2.source_category=?
                          AND COALESCE(p2.bank_scope, 'system')='system'
                          AND COALESCE(p2.subject_name, '未标学科')=COALESCE(p.subject_name, '未标学科')) AS question_count
                  FROM question_bank_papers p
                 WHERE p.source_category=? AND COALESCE(p.bank_scope, 'system')='system'
                 GROUP BY COALESCE(subject_name, '未标学科') ORDER BY subject_name
                """,
                (category, category),
            ).fetchall()
            items = [{
                "node_type": "subject", "node_id": str(row["subject_name"]), "category": category,
                "subject_name": str(row["subject_name"]), "title": str(row["subject_name"]),
                "subtitle": f"{int(row['resource_count'])} 套资源 · {int(row['question_count'])} 道题",
                "resource_count": int(row["resource_count"]), "question_count": int(row["question_count"]),
                "child_count": int(row["resource_count"]), "expandable": True,
            } for row in rows]
            total = len(items)
        else:
            total = root_node_count
            rows = db.execute(
                """
                SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
                  FROM question_bank_resource_nodes n
                 WHERE n.status='active' AND n.source_category=?
                   AND COALESCE(n.bank_scope, 'system')='system'
                   AND (n.parent_node_uid IS NULL OR n.parent_node_uid='')
                 ORDER BY n.sort_order, n.title, n.node_uid LIMIT ? OFFSET ?
                """,
                (category, page_size, offset),
            ).fetchall()
            rows = _with_recursive_hierarchy_question_counts(db, rows)
            items = [_hierarchy_resource_node(row) for row in rows]
    elif node_type == "subject":
        items, total = _hierarchy_paper_nodes(db, category, subject_name or node_id, "", "", page, page_size, offset)
    elif node_type == "paper":
        items, total = _hierarchy_question_nodes(db, node_id, page_size, offset)
    elif node_type == "scope":
        scope = owner_scope or node_id
        node_rows = db.execute(
            """
            SELECT owner_id, COUNT(*) AS resource_count FROM question_bank_resource_nodes
             WHERE status='active' AND source_category='user_upload' AND owner_type=? AND owner_id IS NOT NULL
             GROUP BY owner_id
            """,
            (scope,),
        ).fetchall()
        owner_counts = {str(row["owner_id"]): int(row["resource_count"]) for row in node_rows}
        owner_column = {"student": "owner_student_id", "teacher": "owner_teacher_id", "school": "owner_school_id"}.get(scope)
        if owner_column:
            for row in db.execute(
                f"SELECT {owner_column} AS owner_id, COUNT(*) AS resource_count FROM question_bank_papers WHERE source_category='user_upload' AND {owner_column} IS NOT NULL GROUP BY {owner_column}"
            ).fetchall():
                key = str(row["owner_id"])
                owner_counts[key] = max(owner_counts.get(key, 0), int(row["resource_count"]))
        items = []
        for key, count in sorted(owner_counts.items(), key=lambda item: _hierarchy_owner_name(db, scope, item[0])):
            items.append({
                "node_type": "owner", "node_id": key, "category": "user_upload", "owner_scope": scope,
                "owner_id": key, "title": _hierarchy_owner_name(db, scope, key),
                "subtitle": f"{count} 项正式资源", "resource_count": count,
                "question_count": _hierarchy_user_upload_question_count(db, scope, key),
                "child_count": count, "expandable": True,
            })
        total = len(items)
    elif node_type == "owner":
        scope = owner_scope
        node_total = int(db.execute(
            "SELECT COUNT(*) FROM question_bank_resource_nodes WHERE status='active' AND source_category='user_upload' AND owner_type=? AND CAST(owner_id AS TEXT)=? AND (parent_node_uid IS NULL OR parent_node_uid='')",
            (scope, owner_id or node_id),
        ).fetchone()[0])
        if node_total:
            rows = db.execute(
                """
                SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
                  FROM question_bank_resource_nodes n
                 WHERE n.status='active' AND n.source_category='user_upload' AND n.owner_type=? AND CAST(n.owner_id AS TEXT)=?
                   AND (n.parent_node_uid IS NULL OR n.parent_node_uid='')
                 ORDER BY n.sort_order, n.created_at LIMIT ? OFFSET ?
                """,
                (scope, owner_id or node_id, page_size, offset),
            ).fetchall()
            rows = _with_recursive_hierarchy_question_counts(db, rows)
            items = [_hierarchy_resource_node(row) for row in rows]
            total = node_total
        else:
            items, total = _hierarchy_paper_nodes(db, "user_upload", "", scope, owner_id or node_id, page, page_size, offset)
    elif node_type in {"resource", "topic"}:
        parent = db.execute("SELECT * FROM question_bank_resource_nodes WHERE node_uid=? AND status='active'", (node_id,)).fetchone()
        if not parent:
            return jsonify({"ok": False, "error": "hierarchy_node_not_found"}), 404
        if (
            str(parent["source_category"] or "") != "user_upload"
            and str(parent["bank_scope"] or "system") != "system"
        ):
            return jsonify({"ok": False, "error": "system_hierarchy_node_not_found"}), 404
        if str(parent["resource_table"] or "") == "question_bank_papers" and parent["resource_id"]:
            items, total = _hierarchy_question_nodes(db, str(parent["resource_id"]), page_size, offset)
        else:
            total = int(db.execute(
                "SELECT COUNT(*) FROM question_bank_resource_nodes WHERE parent_node_uid=? AND status='active'", (node_id,),
            ).fetchone()[0])
            if str(parent["source_category"] or "") == "premium_album":
                rows = db.execute(
                    """
                    SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
                      FROM question_bank_resource_nodes n WHERE n.parent_node_uid=? AND n.status='active'
                    """,
                    (node_id,),
                ).fetchall()
                rows = _collapse_premium_topic_wrappers(db, rows)
                rows = _sorted_hierarchy_rows(rows, offset, page_size)
            else:
                rows = db.execute(
                    """
                    SELECT n.*, (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
                      FROM question_bank_resource_nodes n WHERE n.parent_node_uid=? AND n.status='active'
                     ORDER BY CASE n.node_kind WHEN 'folder' THEN 0 WHEN 'file' THEN 1 ELSE 2 END,
                              n.sort_order, n.title, n.node_uid LIMIT ? OFFSET ?
                    """,
                    (node_id, page_size, offset),
                ).fetchall()
            rows = _with_recursive_hierarchy_question_counts(db, rows)
            items = [_hierarchy_resource_node(row) for row in rows]
    else:
        return jsonify({"ok": False, "error": "invalid_hierarchy_node"}), 400

    return jsonify({
        "ok": True,
        "data": {"items": items, "total": total, "page": page, "page_size": page_size},
    })


@bp.get("/school/question-bank-review/formal-hierarchy/search")
def search_formal_hierarchy():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    keyword = str(request.args.get("q") or "").strip()
    if not keyword:
        return jsonify({"ok": True, "data": {"items": [], "total": 0}})

    limit = _positive_int(request.args.get("limit"), 100, 200)
    like = f"%{keyword}%"
    rows = db.execute(
        """
        SELECT n.*,
               (SELECT COUNT(*)
                  FROM question_bank_resource_nodes c
                 WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
          FROM question_bank_resource_nodes n
         WHERE n.status='active'
           AND n.node_kind!='question'
           AND n.title LIKE ?
           AND (n.source_category='user_upload' OR COALESCE(n.bank_scope, 'system')='system')
         ORDER BY CASE n.node_kind WHEN 'folder' THEN 0 WHEN 'file' THEN 1 ELSE 2 END,
                  n.title, n.node_uid
         LIMIT ?
        """,
        (like, limit),
    ).fetchall()
    rows = _with_recursive_hierarchy_question_counts(db, rows)
    items = [_hierarchy_resource_node(row) for row in rows]
    return jsonify({"ok": True, "data": {"items": items, "total": len(items)}})


@bp.get("/school/question-bank-review/formal-question-revisions")
@bp.get("/school/question-bank-review/formal-questions")
def list_formal_questions():
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    db.commit()

    keyword = str(request.args.get("q") or "").strip()
    subject = str(request.args.get("subject") or "").strip()
    status = str(request.args.get("status") or "active").strip().lower()
    needs_revision = request.path.endswith("/formal-question-revisions") or str(
        request.args.get("needs_revision") or ""
    ).strip().lower() in {"1", "true", "yes"}
    page = _positive_int(request.args.get("page"), 1)
    page_size = _positive_int(request.args.get("page_size"), 20, 200)
    conditions: list[str] = []
    params: list[Any] = []
    if status and status != "all":
        conditions.append("q.status=?")
        params.append(status)
    if subject:
        conditions.append(
            "EXISTS (SELECT 1 FROM question_bank_paper_questions pq "
            "JOIN question_bank_papers p ON p.paper_id=pq.paper_id "
            "WHERE pq.question_id=q.id AND p.subject_name=?)"
        )
        params.append(subject)
    if needs_revision:
        conditions.append("EXISTS (SELECT 1 FROM question_bank_formal_revision_flags rf WHERE rf.qid=q.qid)")
    if keyword:
        like = f"%{keyword}%"
        conditions.append(
            "(q.qid LIKE ? "
            "OR EXISTS (SELECT 1 FROM question_bank_source_qid_mappings m WHERE m.qid=q.qid AND m.source_qid LIKE ?) "
            "OR EXISTS (SELECT 1 FROM question_bank_paper_questions pq JOIN question_bank_papers p ON p.paper_id=pq.paper_id WHERE pq.question_id=q.id AND p.paper_title LIKE ?) "
            "OR EXISTS (SELECT 1 FROM question_bank_upload_staging_items i WHERE i.formal_qid=q.qid AND i.normalized_text LIKE ?))"
        )
        params.extend([like, like, like, like])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total = int(db.execute(f"SELECT COUNT(*) FROM question_bank_questions q {where_sql}", params).fetchone()[0])
    rows = db.execute(
        f"""
        SELECT q.*,
               q.canonical_source_qid AS source_qid,
               (SELECT COUNT(*) FROM question_bank_source_qid_mappings m WHERE m.qid=q.qid) AS source_qid_count,
               (SELECT COUNT(*) FROM question_bank_question_sources s WHERE s.qid=q.qid) AS source_count,
               (SELECT COUNT(*) FROM question_bank_paper_questions pq WHERE pq.question_id=q.id) AS paper_count,
               (SELECT p.paper_title FROM question_bank_paper_questions pq
                 JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=q.id AND p.paper_id=q.canonical_paper_id LIMIT 1) AS paper_title,
               (SELECT p.subject_name FROM question_bank_paper_questions pq
                 JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=q.id AND p.paper_id=q.canonical_paper_id LIMIT 1) AS subject_name,
               q.canonical_paper_id AS paper_id,
               (SELECT p.json_path FROM question_bank_paper_questions pq
                 JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=q.id AND p.paper_id=q.canonical_paper_id LIMIT 1) AS json_path,
               (SELECT p.source_category FROM question_bank_paper_questions pq
                 JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=q.id AND p.paper_id=q.canonical_paper_id LIMIT 1) AS source_category,
               (SELECT p.paper_kind FROM question_bank_paper_questions pq
                 JOIN question_bank_papers p ON p.paper_id=pq.paper_id
                 WHERE pq.question_id=q.id AND p.paper_id=q.canonical_paper_id LIMIT 1) AS paper_kind,
               (SELECT pq.question_order FROM question_bank_paper_questions pq
                 WHERE pq.question_id=q.id AND pq.paper_id=q.canonical_paper_id LIMIT 1) AS question_order,
               (SELECT i.normalized_text FROM question_bank_upload_staging_items i
                 WHERE i.formal_qid=q.qid ORDER BY i.reviewed_at DESC, i.id DESC LIMIT 1) AS normalized_text,
               (SELECT i.payload_json FROM question_bank_upload_staging_items i
                 WHERE i.formal_qid=q.qid ORDER BY i.reviewed_at DESC, i.id DESC LIMIT 1) AS payload_json,
               (SELECT i.reviewed_by_name FROM question_bank_upload_staging_items i
                 WHERE i.formal_qid=q.qid ORDER BY i.reviewed_at DESC, i.id DESC LIMIT 1) AS reviewed_by_name,
               (SELECT i.reviewed_at FROM question_bank_upload_staging_items i
                 WHERE i.formal_qid=q.qid ORDER BY i.reviewed_at DESC, i.id DESC LIMIT 1) AS reviewed_at,
               EXISTS (SELECT 1 FROM question_bank_formal_revision_flags rf WHERE rf.qid=q.qid) AS revision_flagged,
               (SELECT rf.marked_by_name FROM question_bank_formal_revision_flags rf WHERE rf.qid=q.qid) AS revision_marked_by_name,
               (SELECT rf.marked_at FROM question_bank_formal_revision_flags rf WHERE rf.qid=q.qid) AS revision_marked_at
        FROM question_bank_questions q
        {where_sql}
        ORDER BY q.created_at DESC, q.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    items = []
    missing_project_qids: list[str] = []
    for row in rows:
        item = dict(row)
        item.pop("payload_json", None)
        resolved = _resolve_canonical_formal_project_record(item, [item])
        project_payload = dict(resolved["payload"]) if resolved else None
        if project_payload is not None:
            item["content_source"] = "project_file"
            item["normalized_text"] = _normalized_record_text(project_payload)
        else:
            item["content_source"] = "project_file_missing"
            item["normalized_text"] = ""
            missing_project_qids.append(str(item.get("qid") or ""))
        parsed = project_payload or {}
        item["parsed_content"] = {
            key: parsed.get(key)
            for key in (
                "question_no", "qno", "section", "stem_html_tex", "stem_html", "text", "options",
                "answer_html", "answer", "analysis_html", "analysis", "question_type",
                "qtype", "difficulty", "knowledge_tags", "question_id", "question_content",
                "question_images", "answer_images", "type_label", "difficulty_label", "method_label",
            )
            if parsed.get(key) is not None
        }
        items.append(item)

    if missing_project_qids:
        return jsonify({
            "ok": False,
            "error": "formal_project_source_missing",
            "qids": missing_project_qids,
        }), 409

    summary = {
        "questions": int(db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0]),
        "active_questions": int(db.execute("SELECT COUNT(*) FROM question_bank_questions WHERE status='active'").fetchone()[0]),
        "papers": int(db.execute("SELECT COUNT(*) FROM question_bank_papers").fetchone()[0]),
        "sources": int(db.execute("SELECT COUNT(*) FROM question_bank_question_sources").fetchone()[0]),
    }
    subjects = [
        str(row["subject_name"])
        for row in db.execute(
            "SELECT DISTINCT subject_name FROM question_bank_papers WHERE subject_name IS NOT NULL AND subject_name<>'' ORDER BY subject_name"
        ).fetchall()
    ]
    queue_qids = [
        str(row["qid"])
        for row in db.execute(
            f"SELECT q.qid FROM question_bank_questions q {where_sql} ORDER BY q.created_at DESC, q.id DESC",
            params,
        ).fetchall()
    ] if needs_revision else []
    return jsonify({
        "ok": True,
        "data": {
            "items": items, "total": total, "page": page, "page_size": page_size,
            "summary": summary, "subjects": subjects, "queue_qids": queue_qids,
        },
    })


@bp.get("/school/question-bank-review/formal-questions/<qid>")
def formal_question_detail(qid: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if not re.fullmatch(r"\d{10}", qid):
        return jsonify({"ok": False, "error": "invalid_formal_qid"}), 400
    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    question = db.execute("SELECT * FROM question_bank_questions WHERE qid=?", (qid,)).fetchone()
    if not question:
        return jsonify({"ok": False, "error": "formal_question_not_found"}), 404
    latest = db.execute(
        """
        SELECT payload_json, normalized_text, reviewed_by_name, reviewed_at, review_action
        FROM question_bank_upload_staging_items
        WHERE formal_qid=? ORDER BY reviewed_at DESC, id DESC LIMIT 1
        """,
        (qid,),
    ).fetchone()
    mappings = [
        dict(row) for row in db.execute(
            "SELECT source_qid, first_upload_id, created_by_name, created_at FROM question_bank_source_qid_mappings WHERE qid=? ORDER BY created_at, source_qid",
            (qid,),
        ).fetchall()
    ]
    sources = [
        dict(row) for row in db.execute(
            """
            SELECT source_qid, upload_id, tmp_qid, source_filename, source_path,
                   source_page, source_block_id, owner_type, bank_scope,
                   created_by_name, created_at
            FROM question_bank_question_sources WHERE qid=? ORDER BY created_at DESC, id DESC
            """,
            (qid,),
        ).fetchall()
    ]
    papers = [
        dict(row) for row in db.execute(
            """
            SELECT p.paper_id, p.paper_title, p.subject_name, p.source_url, p.json_path,
                   p.source_category, p.paper_kind,
                   pq.question_no, pq.question_order, pq.section, pq.question_type, pq.score
            FROM question_bank_paper_questions pq
            JOIN question_bank_papers p ON p.paper_id=pq.paper_id
            JOIN question_bank_questions q ON q.id=pq.question_id
            WHERE q.qid=? ORDER BY p.created_at DESC, pq.question_order
            """,
            (qid,),
        ).fetchall()
    ]
    detail = dict(question)
    resolved = _resolve_canonical_formal_project_record(question, papers)
    if not resolved:
        return jsonify({
            "ok": False,
            "error": "formal_project_source_missing",
            "qid": qid,
        }), 409
    detail["parsed_content"] = resolved["payload"]
    detail["project_source"] = _formal_project_source_payload(resolved)
    detail["content_source"] = "project_file"
    detail["normalized_text"] = _normalized_record_text(resolved["payload"])
    detail["content_hash"] = _content_hash(detail["normalized_text"])
    detail["reviewed_by_name"] = latest["reviewed_by_name"] if latest else None
    detail["reviewed_at"] = latest["reviewed_at"] if latest else None
    detail["review_action"] = latest["review_action"] if latest else None
    detail["source_qids"] = mappings
    detail["sources"] = sources
    detail["papers"] = papers
    detail["hash_review_reopen"] = _formal_reopen_eligibility(db, question)
    revision_flag = db.execute(
        "SELECT marked_by_name, marked_at FROM question_bank_formal_revision_flags WHERE qid=?",
        (qid,),
    ).fetchone()
    detail["revision_flagged"] = bool(revision_flag)
    detail["revision_marked_by_name"] = revision_flag["marked_by_name"] if revision_flag else None
    detail["revision_marked_at"] = revision_flag["marked_at"] if revision_flag else None
    return jsonify({"ok": True, "data": detail})


@bp.put("/school/question-bank-review/formal-questions/<qid>/revision-flag")
def update_formal_question_revision_flag(qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if not re.fullmatch(r"\d{10}", qid):
        return jsonify({"ok": False, "error": "invalid_formal_qid"}), 400
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get("marked"), bool):
        return jsonify({"ok": False, "error": "revision_flag_value_required"}), 400

    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    if not db.execute("SELECT 1 FROM question_bank_questions WHERE qid=?", (qid,)).fetchone():
        return jsonify({"ok": False, "error": "formal_question_not_found"}), 404
    if payload["marked"]:
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)
        db.execute(
            """
            INSERT INTO question_bank_formal_revision_flags (qid, marked_by_id, marked_by_name)
            VALUES (?, ?, ?)
            ON CONFLICT(qid) DO UPDATE SET
                marked_by_id=excluded.marked_by_id,
                marked_by_name=excluded.marked_by_name,
                updated_at=CURRENT_TIMESTAMP
            """,
            (qid, reviewer_id, reviewer_name),
        )
    else:
        db.execute("DELETE FROM question_bank_formal_revision_flags WHERE qid=?", (qid,))
    db.commit()
    return jsonify({"ok": True, "data": {"qid": qid, "revision_flagged": payload["marked"]}})


@bp.put("/school/question-bank-review/formal-questions/<qid>/content")
def update_formal_question_content(qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if not re.fullmatch(r"\d{10}", qid):
        return jsonify({"ok": False, "error": "invalid_formal_qid"}), 400
    changes = request.get_json(silent=True) or {}
    revision = str(changes.get("revision") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", revision):
        return jsonify({"ok": False, "error": "source_revision_required"}), 400
    stem_html = changes.get("stem_html")
    options = changes.get("options")
    answer_html = changes.get("answer_html")
    analysis_html = changes.get("analysis_html")
    if not isinstance(stem_html, str) or not _normalized_content_text(stem_html):
        return jsonify({"ok": False, "error": "formal_stem_required"}), 400
    if not isinstance(options, list) or len(options) > 50 or any(not isinstance(value, str) for value in options):
        return jsonify({"ok": False, "error": "formal_options_invalid"}), 400
    if not isinstance(answer_html, str) or not isinstance(analysis_html, str):
        return jsonify({"ok": False, "error": "formal_content_invalid"}), 400
    if max(len(stem_html), len(answer_html), len(analysis_html), *(len(value) for value in options), 0) > 500_000:
        return jsonify({"ok": False, "error": "formal_content_too_large"}), 413

    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    question = db.execute("SELECT * FROM question_bank_questions WHERE qid=? AND status='active'", (qid,)).fetchone()
    if not question:
        return jsonify({"ok": False, "error": "formal_question_not_found"}), 404
    mappings = [
        dict(row) for row in db.execute(
            "SELECT source_qid FROM question_bank_source_qid_mappings WHERE qid=? ORDER BY created_at, source_qid", (qid,),
        ).fetchall()
    ]
    sources = [
        dict(row) for row in db.execute(
            "SELECT DISTINCT source_qid FROM question_bank_question_sources WHERE qid=? ORDER BY source_qid", (qid,),
        ).fetchall()
    ]
    papers = [
        dict(row) for row in db.execute(
            """
            SELECT p.paper_id, p.paper_title, p.subject_name, p.source_url, p.json_path,
                   p.source_category, p.paper_kind
            FROM question_bank_paper_questions pq
            JOIN question_bank_papers p ON p.paper_id=pq.paper_id
            JOIN question_bank_questions q ON q.id=pq.question_id
            WHERE q.qid=? ORDER BY p.created_at DESC, pq.question_order
            """,
            (qid,),
        ).fetchall()
    ]
    resolved = _resolve_canonical_formal_project_record(question, papers)
    if not resolved:
        return jsonify({"ok": False, "error": "formal_project_source_missing", "qid": qid}), 409
    source_json = resolved["source_json"]
    try:
        current_revision = hashlib.sha256(source_json.read_bytes()).hexdigest()
    except OSError:
        return jsonify({"ok": False, "error": "formal_project_source_missing", "qid": qid}), 409
    if current_revision != revision or resolved["source_revision"] != revision:
        return jsonify({
            "ok": False,
            "error": "formal_project_source_changed",
            "current_revision": current_revision,
        }), 409

    records = _intake_records(resolved["document"])
    record_index = int(resolved["record_index"])
    if record_index < 0 or record_index >= len(records):
        return jsonify({"ok": False, "error": "formal_project_source_missing", "qid": qid}), 409
    updated_record = _update_formal_record(records[record_index], {
        "stem_html": stem_html,
        "options": options,
        "answer_html": answer_html,
        "analysis_html": analysis_html,
    })
    normalized = _normalized_record_text(updated_record)
    if not normalized:
        return jsonify({"ok": False, "error": "formal_stem_required"}), 400
    records[record_index] = updated_record
    try:
        next_revision = _atomic_write_json(source_json, resolved["document"])
    except OSError:
        return jsonify({"ok": False, "error": "formal_project_source_write_failed"}), 500

    digest = _content_hash(normalized)
    db.execute(
        "UPDATE question_bank_questions SET content_hash=?, updated_at=datetime('now') WHERE qid=?",
        (digest, qid),
    )
    db.execute(
        """
        UPDATE question_bank_upload_staging_items
           SET content_hash=?, normalized_text=?, updated_at=datetime('now')
         WHERE id=(SELECT id FROM question_bank_upload_staging_items WHERE formal_qid=? ORDER BY reviewed_at DESC, id DESC LIMIT 1)
        """,
        (digest, normalized, qid),
    )
    db.execute("DELETE FROM question_bank_formal_revision_flags WHERE qid=?", (qid,))
    db.commit()
    refreshed_question = db.execute(
        "SELECT * FROM question_bank_questions WHERE qid=? AND status='active'",
        (qid,),
    ).fetchone()
    refreshed = _resolve_canonical_formal_project_record(refreshed_question, papers)
    return jsonify({
        "ok": True,
        "data": {
            "qid": qid,
            "parsed_content": refreshed["payload"] if refreshed else updated_record,
            "project_source": _formal_project_source_payload(refreshed) if refreshed else {
                **_formal_project_source_payload(resolved), "revision": next_revision,
            },
            "content_hash": digest,
            "normalized_text": normalized,
            "revision_flagged": False,
            "updated_by_name": _reviewer_name(db, reviewer),
        },
    })


@bp.post("/school/question-bank-review/formal-questions/<qid>/reopen-hash-review")
def reopen_formal_question_hash_review(qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if not re.fullmatch(r"\d{10}", qid):
        return jsonify({"ok": False, "error": "invalid_formal_qid"}), 400
    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason") or "正式题存在疑问，移回内容哈希审核").strip()[:500]
    db = get_db()
    ensure_question_bank_question_core_schema(db)
    ensure_question_upload_staging_tables(db)
    ensure_question_qid_recycle_tables(db)
    db.commit()
    reviewer_id = int(reviewer["uid"])
    reviewer_name = _reviewer_name(db, reviewer)
    try:
        db.execute("BEGIN IMMEDIATE")
        question = db.execute(
            "SELECT * FROM question_bank_questions WHERE qid=? AND status='active'", (qid,),
        ).fetchone()
        if not question:
            db.rollback()
            return jsonify({"ok": False, "error": "formal_question_not_found"}), 404
        eligibility = _formal_reopen_eligibility(db, question)
        if not eligibility.get("eligible"):
            db.rollback()
            return jsonify({
                "ok": False,
                "error": "formal_question_not_reopenable",
                "reason": eligibility.get("reason"),
                "usage": eligibility.get("usage") or {},
            }), 409

        target_qid = str(eligibility["target_qid"])
        target = db.execute(
            "SELECT id, qid FROM question_bank_questions WHERE qid=? AND status='active'",
            (target_qid,),
        ).fetchone()
        source_qids = list(eligibility["source_qids"])
        case_ids = list(eligibility["case_ids"])
        affected_uploads: set[str] = set()
        for source_qid in source_qids:
            rows = _hash_case_staging_rows(db, source_qid)
            for row in rows:
                affected_uploads.add(str(row["upload_id"]))

        placeholders = ",".join("?" for _ in source_qids)
        db.execute(
            f"DELETE FROM question_bank_source_qid_mappings WHERE source_qid IN ({placeholders})",
            source_qids,
        )
        pending_reference = f"pending_hash_review:{int(eligibility['creator_case_id'])}"
        db.execute(
            f"UPDATE question_bank_question_sources SET qid=? WHERE source_qid IN ({placeholders})",
            [pending_reference, *source_qids],
        )
        db.execute(
            f"""
            UPDATE question_bank_upload_staging_items
               SET status='hash_review_required', formal_qid=NULL, matched_qid=NULL,
                   review_action='hash_reopened',
                   review_note=?, reviewed_by_id=?, reviewed_by_name=?,
                   reviewed_at=datetime('now'), updated_at=datetime('now')
             WHERE source_qid IN ({placeholders})
            """,
            [reason, reviewer_id, reviewer_name, *source_qids],
        )

        case_placeholders = ",".join("?" for _ in case_ids)
        db.execute(
            f"""
            UPDATE question_bank_hash_review_cases
               SET status='pending', candidate_qid=?, result_qid=NULL,
                   review_note=?, reviewed_by_id=NULL, reviewed_by_name=NULL,
                   reviewed_at=NULL, updated_at=datetime('now')
             WHERE id IN ({case_placeholders})
            """,
            [target_qid, f"正式题 {qid} 已撤销转正：{reason}", *case_ids],
        )
        db.execute(
            "DELETE FROM question_bank_paper_questions WHERE question_id=?",
            (int(question["id"]),),
        )
        # Knowledge-point rows are derived metadata created during formalization,
        # not learner usage. They must follow the question when a hash-split
        # decision is withdrawn; real attempts/exams remain protected by the
        # usage checks above.
        knowledge_columns = _table_columns(db, "question_bank_question_knowledge_points")
        if knowledge_columns:
            filters: list[str] = []
            parameters: list[Any] = []
            if "question_id" in knowledge_columns:
                filters.append("question_id=?")
                parameters.append(int(question["id"]))
            if "qid" in knowledge_columns:
                filters.append("qid=?")
                parameters.append(qid)
            if filters:
                db.execute(
                    'DELETE FROM "question_bank_question_knowledge_points" WHERE ' + " OR ".join(filters),
                    parameters,
                )
        db.execute("DELETE FROM question_bank_questions WHERE id=?", (int(question["id"]),))
        db.execute(
            """
            INSERT INTO question_bank_recycled_qids (
                qid, status, recycled_from_question_id, source_case_id, reason,
                recycled_by_id, recycled_by_name, recycled_at, allocated_at
            ) VALUES (?, 'available', ?, ?, ?, ?, ?, datetime('now'), NULL)
            ON CONFLICT(qid) DO UPDATE SET
                status='available', recycled_from_question_id=excluded.recycled_from_question_id,
                source_case_id=excluded.source_case_id, reason=excluded.reason,
                recycled_by_id=excluded.recycled_by_id,
                recycled_by_name=excluded.recycled_by_name,
                recycled_at=datetime('now'), allocated_at=NULL
            """,
            (
                qid, int(question["id"]), int(eligibility["creator_case_id"]), reason,
                reviewer_id, reviewer_name,
            ),
        )
        db.execute(
            """
            INSERT INTO question_bank_hash_review_reopen_events (
                recycled_qid, target_qid, creator_case_id,
                reopened_case_ids_json, source_qids_json, reason,
                reopened_by_id, reopened_by_name, reopened_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                qid, target_qid, int(eligibility["creator_case_id"]),
                json.dumps(case_ids), json.dumps(source_qids, ensure_ascii=False), reason,
                reviewer_id, reviewer_name,
            ),
        )
        for upload_id in affected_uploads:
            _refresh_batch_status(db, upload_id, reviewer_id, reviewer_name)
        db.commit()
        for upload_id in affected_uploads:
            _finalize_upload_cache_after_commit(db, upload_id)
        return jsonify({
            "ok": True,
            "data": {
                "recycled_qid": qid,
                "suggested_qid": target_qid,
                "reopened_case_count": len(case_ids),
                "source_count": len(source_qids),
            },
        })
    except Exception:
        db.rollback()
        raise


@bp.get("/school/question-bank-review/batches/<upload_id>/items")
def list_review_items(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    status = str(request.args.get("status") or "").strip()
    params: list[Any] = [upload_id]
    status_sql = ""
    if status and status != "all":
        status_sql = " AND status=?"
        params.append(status)
    rows = db.execute(
        f"SELECT * FROM question_bank_upload_staging_items WHERE upload_id=?{status_sql} ORDER BY item_order, id",
        params,
    ).fetchall()
    items = [_item_payload(row) for row in rows]
    output_text = str(batch["processing_output_path"] or "").strip()
    output_root = Path(output_text).resolve() if output_text else None
    if output_root and output_root.is_dir():
        for item in items:
            parsed = item.get("parsed_content") or {}
            page_text = str(parsed.get("page_json") or "").strip()
            if not page_text:
                continue
            try:
                page_path = Path(page_text).resolve()
                relative_dir = page_path.parent.relative_to(output_root).as_posix().strip("/")
            except (OSError, ValueError):
                continue
            base = f"/api/school/question-bank-review/batches/{quote(upload_id, safe='')}/processed-assets/"
            if relative_dir:
                base += "/".join(quote(part, safe="") for part in relative_dir.split("/")) + "/"
            parsed["assets_base"] = base
    return jsonify({"ok": True, "data": {"batch": _batch_payload(batch), "items": items}})


def _safe_cached_batch_paths(batch) -> tuple[Path, Path]:
    cache_text = str(batch["cache_path"] or "").strip()
    source_text = str(batch["source_path"] or "").strip()
    if not cache_text or not source_text:
        raise ValueError("upload_cache_missing")
    package = Path(cache_text).resolve()
    source = Path(source_text).resolve()
    if USER_UPLOAD_ROOT not in package.parents or package not in source.parents:
        raise ValueError("unsafe_upload_cache_path")
    if not package.is_dir() or not source.exists():
        raise ValueError("upload_cache_missing")
    return package, source


def _processing_file_rows(root: Path, limit: int = 2000) -> list[dict[str, Any]]:
    if root.is_file():
        return [{"path": root.name, "name": root.name, "size": int(root.stat().st_size), "extension": root.suffix.lower()}]
    if not root.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted((item for item in root.rglob("*") if item.is_file()), key=lambda item: item.as_posix().lower()):
        rows.append({
            "path": path.relative_to(root).as_posix(),
            "name": path.name,
            "size": int(path.stat().st_size),
            "extension": path.suffix.lower(),
        })
        if len(rows) >= limit:
            break
    return rows


def _review_output_root(batch) -> Path:
    output_text = str(batch["processing_output_path"] or "").strip()
    if not output_text:
        raise ValueError("processing_output_missing")
    output = Path(output_text).resolve()
    package, _ = _safe_cached_batch_paths(batch)
    if package not in output.parents or not output.is_dir():
        raise ValueError("unsafe_processing_output_path")
    return output


def _completed_review_jobs(db, upload_id: str, batch) -> list[dict[str, Any]]:
    package, _ = _safe_cached_batch_paths(batch)
    rows = db.execute(
        """
        SELECT job_id, status, output_path, input_path, workspace_path, selected_files_json, created_at
          FROM question_bank_processing_jobs
         WHERE upload_id=? AND status IN ('completed','accepted') AND output_path IS NOT NULL
         ORDER BY created_at ASC, job_id ASC
        """,
        (upload_id,),
    ).fetchall()
    jobs: list[dict[str, Any]] = []
    for row in rows:
        output = Path(str(row["output_path"] or "")).resolve()
        if not output.is_dir() or package not in output.parents:
            continue
        jobs.append({
            "job_id": str(row["job_id"]),
            "status": str(row["status"]),
            "output": output,
            "input_path": str(row["input_path"] or ""),
            "workspace_path": str(row["workspace_path"] or ""),
            "selected_files": [str(value).replace("\\", "/").strip("/") for value in _json_list(row["selected_files_json"])],
        })
    return jobs


def _review_page_path(db, upload_id: str, batch, selector: str = "") -> tuple[Path, Path, str, dict[str, Any]]:
    jobs = _completed_review_jobs(db, upload_id, batch)
    if not jobs:
        raise ValueError("processing_output_missing")
    requested_job_id = ""
    relative_path = selector
    if "::" in selector:
        requested_job_id, relative_path = selector.split("::", 1)
    candidates = [job for job in jobs if not requested_job_id or job["job_id"] == requested_job_id]
    if not candidates:
        raise ValueError("processed_job_not_found")
    candidates = list(reversed(candidates))
    for job in candidates:
        output = job["output"]
        if relative_path:
            page_path = (output / relative_path).resolve()
            try:
                page_path.relative_to(output)
            except ValueError:
                continue
            page_paths = [page_path]
        else:
            page_paths = _find_standard_page_jsons(output)
        for page_path in page_paths:
            page_path = page_path.resolve()
            if page_path.name.lower() == "page.json" and page_path.is_file():
                relative = page_path.relative_to(output).as_posix()
                return output, page_path, f"{job['job_id']}::{relative}", job
    raise ValueError("processed_page_json_not_found")


def _selected_original_document(db, upload_id: str, batch, job_id: str = "", page_relative: str = "") -> Path:
    package, source = _safe_cached_batch_paths(batch)
    job = None
    if job_id:
        row = db.execute(
            "SELECT * FROM question_bank_processing_jobs WHERE upload_id=? AND job_id=? LIMIT 1",
            (upload_id, job_id),
        ).fetchone()
        if row:
            job = dict(row)
            job["selected_files"] = _json_list(row["selected_files_json"])
    if not job:
        job = latest_job(db, upload_id)
    if job:
        input_text = str(job.get("input_path") or "").strip()
        input_root = Path(input_text).resolve() if input_text else None
        selected = [str(value or "").replace("\\", "/").strip("/") for value in job.get("selected_files") or []]
        if input_root and input_root.is_dir():
            document_candidates: list[tuple[int, Path]] = []
            page_parts = set(Path(page_relative).parts)
            for relative in selected:
                candidate = (input_root / relative).resolve()
                try:
                    candidate.relative_to(input_root)
                except ValueError:
                    continue
                if candidate.is_file() and candidate.suffix.lower() in {".pdf", ".doc", ".docx"}:
                    score = sum(1 for part in Path(relative).parts if part in page_parts)
                    if candidate.stem and candidate.stem in page_relative:
                        score += 20
                    document_candidates.append((score, candidate))
            if document_candidates:
                return max(document_candidates, key=lambda item: item[0])[1]
    candidates = [source] if source.is_file() else sorted(
        (path for path in source.rglob("*") if path.is_file() and not path.name.startswith("~$") and path.suffix.lower() in {".pdf", ".doc", ".docx"}),
        key=lambda path: path.as_posix().lower(),
    )
    if not candidates:
        raise ValueError("original_document_not_found")
    candidate = candidates[0].resolve()
    if package not in candidate.parents:
        raise ValueError("unsafe_original_document_path")
    return candidate


_WORD_VECTOR_DATA_RE = re.compile(
    r"data:image/(?:x-)?(?:wmf|emf);base64,([A-Za-z0-9+/=]+)",
    flags=re.IGNORECASE,
)


def _browserize_word_vector_images(html_text: str) -> str:
    """Convert Word's embedded WMF/EMF assets to browser-readable PNG data URIs."""
    converted: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        encoded = match.group(1)
        digest = hashlib.sha256(encoded.encode("ascii")).hexdigest()
        if digest in converted:
            return converted[digest]
        try:
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(BytesIO(raw)) as image:
                try:
                    image.load(dpi=192)
                except TypeError:
                    image.load()
                rendered = image.convert("RGBA")
                buffer = BytesIO()
                rendered.save(buffer, format="PNG", optimize=True)
            value = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        except (OSError, ValueError, UnidentifiedImageError):
            return match.group(0)
        converted[digest] = value
        return value

    return _WORD_VECTOR_DATA_RE.sub(replace, html_text)


def _word_html_preview(source: Path, workspace: Path) -> Path:
    preview_dir = workspace / "document_preview"
    preview_dir.mkdir(parents=True, exist_ok=True)
    # Bump the cache namespace whenever browser-compatibility conversion changes;
    # older previews may still contain WMF data URIs that Chromium cannot render.
    digest = hashlib.sha256(f"word-preview-v3:{source}:{source.stat().st_mtime_ns}:{source.stat().st_size}".encode("utf-8")).hexdigest()[:16]
    target = preview_dir / f"{digest}.html"
    if target.is_file():
        return target
    pandoc = shutil.which("pandoc")
    if not pandoc:
        raise ValueError("word_preview_converter_unavailable")
    temporary = target.with_suffix(".tmp.html")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [pandoc, str(source), "--from=docx", "--to=html5", "--standalone", "--embed-resources", "--mathml", "--output", str(temporary)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        creationflags=creation_flags,
    )
    if result.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        raise ValueError("word_preview_conversion_failed")
    html_text = _browserize_word_vector_images(temporary.read_text(encoding="utf-8"))
    style = """<style>
html{background:#e9eef4}body{box-sizing:border-box;width:min(920px,calc(100% - 32px));min-height:1100px;margin:18px auto;padding:64px 72px;color:#1f2937;background:#fff;box-shadow:0 2px 14px rgba(31,45,61,.16);font-family:'Times New Roman','SimSun',serif;font-size:16px;line-height:1.9}img{max-width:100%;height:auto}table{max-width:100%;border-collapse:collapse}td,th{padding:4px 6px;border:1px solid #777}math{font-size:1.02em}@media(max-width:700px){body{width:100%;margin:0;padding:28px 22px;box-shadow:none}}
</style>"""
    html_text = html_text.replace("</head>", f"{style}</head>", 1) if "</head>" in html_text else style + html_text
    temporary.write_text(html_text, encoding="utf-8")
    os.replace(temporary, target)
    return target


def _word_pdf_preview(source: Path, workspace: Path) -> Path:
    """Render Word through the installed office engine so formulas and layout stay exact."""
    preview_dir = workspace / "document_preview"
    preview_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(
        f"word-pdf-v4-wps-html-edge:{source}:{source.stat().st_mtime_ns}:{source.stat().st_size}".encode("utf-8")
    ).hexdigest()[:16]
    target = preview_dir / f"{digest}.pdf"
    if target.is_file() and target.stat().st_size > 0:
        return target
    script = Path(__file__).resolve().parents[3] / "scripts" / "convert_word_to_pdf.ps1"
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell or not script.is_file():
        raise ValueError("word_pdf_converter_unavailable")
    temporary = target.with_suffix(".tmp.pdf")
    temporary.unlink(missing_ok=True)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [
            powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(script), "-SourcePath", str(source), "-TargetPath", str(temporary),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        creationflags=creation_flags,
    )
    if result.returncode != 0 or not temporary.is_file() or temporary.stat().st_size <= 0:
        temporary.unlink(missing_ok=True)
        raise ValueError("word_pdf_conversion_failed")
    os.replace(temporary, target)
    return target


def _page_review_payload(db, upload_id: str, batch, relative_path: str = "") -> dict[str, Any]:
    output, page_path, page_selector, selected_job = _review_page_path(db, upload_id, batch, relative_path)
    page_document = json.loads(page_path.read_text(encoding="utf-8-sig"))
    if not isinstance(page_document, dict):
        raise ValueError("invalid_page_json")
    relative = page_path.relative_to(output).as_posix()
    relative_dir = page_path.parent.relative_to(output).as_posix().strip("/")
    job_id = str(selected_job["job_id"])
    assets_base = f"/api/school/question-bank-review/batches/{quote(upload_id, safe='')}/processed-assets/{quote(job_id, safe='')}/"
    if relative_dir:
        assets_base += "/".join(quote(part, safe="") for part in relative_dir.split("/")) + "/"
    original = _selected_original_document(
        db, upload_id, batch, job_id=job_id,
        page_relative=page_path.relative_to(output).as_posix(),
    )
    record_qids = [
        str(record.get("qid") or "").strip()
        for record in page_document.get("records", [])
        if isinstance(record, dict) and str(record.get("qid") or "").strip()
    ]
    status_by_qid: dict[str, str] = {}
    if record_qids:
        placeholders = ",".join("?" for _ in record_qids)
        rows = db.execute(
            f"SELECT tmp_qid, status FROM question_bank_upload_staging_items WHERE upload_id=? AND tmp_qid IN ({placeholders})",
            (upload_id, *record_qids),
        ).fetchall()
        status_by_qid = {str(row["tmp_qid"]): str(row["status"] or "") for row in rows}
    content_review_complete = bool(record_qids) and all(
        status_by_qid.get(qid) in {"reviewing", "hash_review_required", "confirmed", "discarded"}
        for qid in record_qids
    )
    page_files = []
    for job in _completed_review_jobs(db, upload_id, batch):
        for candidate in _find_standard_page_jsons(job["output"]):
            candidate_relative = candidate.resolve().relative_to(job["output"]).as_posix()
            selector = f"{job['job_id']}::{candidate_relative}"
            page_files.append({
                "path": selector,
                "segments": candidate_relative.split("/"),
                # The selector represents the processed page hierarchy.  The
                # original DOCX name belongs to the CLI job and made this
                # control repeat the same album title two or three times.
                "label": " / ".join(candidate_relative.split("/")),
                "job_id": job["job_id"],
                "processed_input_files": job["selected_files"],
            })
    return {
        "page_json": page_selector,
        "page_files": page_files,
        "review_state": {
            "content_review_complete": content_review_complete,
            "stage": "similarity_pending" if content_review_complete else "content_review",
        },
        "page": page_document,
        "assets_base": assets_base,
        "original_document": {
            "name": original.name,
            "kind": "pdf" if original.suffix.lower() == ".pdf" else "word",
            "preview_kind": "pdf",
            "url": f"/api/school/question-bank-review/batches/{quote(upload_id, safe='')}/original-preview?job_id={quote(job_id, safe='')}&page_json={quote(relative, safe='')}",
        },
    }


@bp.get("/school/question-bank-review/batches/<upload_id>/processing")
def get_upload_processing(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        _, source = _safe_cached_batch_paths(batch)
        originals = _processing_file_rows(source)
    except ValueError:
        originals = []
    job = latest_job(db, upload_id)
    processed_input_paths: set[str] = set()
    file_statuses: dict[str, str] = {}
    file_status_priority = {"needs_revision": 1, "processing": 2, "processed": 3}
    status_names = {
        "failed": "needs_revision",
        "interrupted": "needs_revision",
        "queued": "processing",
        "running": "processing",
        "completed": "processed",
        "accepted": "processed",
    }
    processing_jobs = db.execute(
        """
        SELECT status, selected_files_json
          FROM question_bank_processing_jobs
         WHERE upload_id=?
           AND status IN ('queued','running','completed','accepted','failed','interrupted')
         ORDER BY created_at ASC, job_id ASC
        """,
        (upload_id,),
    ).fetchall()
    for processing_job in processing_jobs:
        file_status = status_names.get(str(processing_job["status"] or ""))
        if not file_status:
            continue
        for value in _json_list(processing_job["selected_files_json"]):
            path = str(value).replace("\\", "/").strip("/")
            if not path:
                continue
            current = file_statuses.get(path)
            if not current or file_status_priority[file_status] > file_status_priority[current]:
                file_statuses[path] = file_status
    processed_input_paths.update(
        path for path, file_status in file_statuses.items() if file_status == "processed"
    )
    processed: list[dict[str, Any]] = []
    # Interrupted/failed jobs can leave large partial output trees on a synced
    # drive. Walking those trees on every status refresh blocks the endpoint
    # without producing reviewable output. Only completed output is presented.
    if job and str(job.get("status") or "") in {"completed", "accepted"} and str(job.get("output_path") or ""):
        processed = _processing_file_rows(Path(job["output_path"]).resolve())
    return jsonify({
        "ok": True,
        "data": {
            "batch": _batch_payload(batch),
            "job": job,
            "original_files": originals,
            "processed_files": processed,
            "processed_input_paths": sorted(processed_input_paths),
            "file_statuses": file_statuses,
        },
    })


@bp.get("/school/question-bank-review/batches/<upload_id>/page-review")
def get_upload_page_review(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        data = _page_review_payload(db, upload_id, batch, str(request.args.get("page_json") or "").strip())
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "data": data})


@bp.get("/school/question-bank-review/batches/<upload_id>/similarity-review")
def get_upload_similarity_review(upload_id: str):
    """Return one page of temporary questions and their persisted Top-5 candidates."""
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    ensure_question_bank_question_core_schema(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        output, page_path, page_selector, _ = _review_page_path(
            db, upload_id, batch, str(request.args.get("page_json") or "").strip()
        )
        document = json.loads(page_path.read_text(encoding="utf-8-sig"))
        records = document.get("records") if isinstance(document, dict) else None
        if not isinstance(records, list):
            raise ValueError("invalid_page_json")
        ordered_qids = [
            str(record.get("qid") or "").strip()
            for record in records
            if isinstance(record, dict) and str(record.get("qid") or "").strip()
        ]
        if not ordered_qids:
            raise ValueError("page_has_no_questions")
        placeholders = ",".join("?" for _ in ordered_qids)
        rows = db.execute(
            f"""
            SELECT i.*, b.source_path, b.paper_id
              FROM question_bank_upload_staging_items i
              JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
             WHERE i.upload_id=? AND i.tmp_qid IN ({placeholders})
            """,
            (upload_id, *ordered_qids),
        ).fetchall()
        row_by_qid = {str(row["tmp_qid"]): row for row in rows}
        items: list[dict[str, Any]] = []
        for position, qid in enumerate(ordered_qids, start=1):
            row = row_by_qid.get(qid)
            if not row:
                continue
            item = _item_payload(row)
            parsed = item.get("parsed_content") or {}
            content = _staging_similarity_content(parsed, str(item.get("normalized_text") or ""))
            query_hash = _similarity_query_hash(content)
            stored = _json_array(row["similarity_candidates_json"])
            candidates: list[dict[str, Any]] = []
            for candidate in stored[:5]:
                if not isinstance(candidate, dict):
                    continue
                candidate_payload = _similar_candidate_payload(
                    db,
                    str(candidate.get("qid") or ""),
                    float(candidate.get("score") or 0),
                    str(candidate.get("source") or "vector"),
                )
                if candidate_payload:
                    candidates.append(candidate_payload)
            vector_ready = bool(
                row["similarity_checked_at"]
                and query_hash
                and str(row["similarity_query_hash"] or "") == query_hash
            )
            item.update({
                "item_order": int(item.get("item_order") or position),
                "vector_ready": vector_ready,
                "candidates": candidates if vector_ready else [],
                "similarity_decision": str(row["similarity_decision"] or ""),
            })
            items.append(item)
        return jsonify({
            "ok": True,
            "data": {
                "page_json": page_selector,
                "items": items,
                "summary": {
                    "total": len(items),
                    "ready": sum(1 for item in items if item["vector_ready"]),
                    "confirmed": sum(1 for item in items if item.get("status") == "confirmed"),
                },
            },
        })
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.post("/school/question-bank-review/batches/<upload_id>/page-review/complete")
def complete_upload_page_content_review(upload_id: str):
    """Finish visual/content review without creating or linking any formal question."""
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        output, page_path, page_selector, _ = _review_page_path(
            db, upload_id, batch, str(payload.get("page_json") or "").strip()
        )
        document = json.loads(page_path.read_text(encoding="utf-8-sig"))
        records = document.get("records") if isinstance(document, dict) else None
        if not isinstance(records, list):
            raise ValueError("invalid_page_json")
        qids = [
            str(record.get("qid") or "").strip()
            for record in records
            if isinstance(record, dict) and str(record.get("qid") or "").strip()
        ]
        if not qids:
            raise ValueError("page_has_no_questions")
        placeholders = ",".join("?" for _ in qids)
        existing = db.execute(
            f"SELECT tmp_qid FROM question_bank_upload_staging_items WHERE upload_id=? AND tmp_qid IN ({placeholders})",
            (upload_id, *qids),
        ).fetchall()
        if len(existing) != len(set(qids)):
            raise ValueError("page_staging_items_incomplete")
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)
        db.execute(
            f"""
            UPDATE question_bank_upload_staging_items
               SET status='reviewing', review_action='content_reviewed_pending_similarity',
                   reviewed_by_id=?, reviewed_by_name=?, reviewed_at=datetime('now'),
                   similarity_query_hash=NULL, similarity_candidates_json=NULL,
                   similarity_checked_at=NULL, similarity_decision=NULL,
                   updated_at=datetime('now')
             WHERE upload_id=? AND tmp_qid IN ({placeholders})
               AND status NOT IN ('hash_review_required', 'confirmed', 'discarded')
            """,
            (reviewer_id, reviewer_name, upload_id, *qids),
        )
        db.commit()
        data = _page_review_payload(db, upload_id, batch, page_selector)
        data["content_reviewed_by_name"] = reviewer_name
        return jsonify({"ok": True, "data": data})
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        db.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.get("/school/question-bank-review/batches/<upload_id>/original-preview")
def serve_upload_original_preview(upload_id: str):
    # This endpoint is embedded in an iframe, which cannot attach the admin
    # bearer token. Upload ids are unguessable and every resolved path remains
    # constrained to the user's upload package.
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        source = _selected_original_document(
            db, upload_id, batch,
            job_id=str(request.args.get("job_id") or "").strip(),
            page_relative=str(request.args.get("page_json") or "").strip(),
        )
        if source.suffix.lower() == ".pdf":
            return send_file(source, mimetype="application/pdf", conditional=True, max_age=3600)
        if source.suffix.lower() != ".docx":
            raise ValueError("legacy_word_preview_not_supported")
        job = latest_job(db, upload_id)
        workspace_text = str((job or {}).get("workspace_path") or "").strip()
        package, _ = _safe_cached_batch_paths(batch)
        workspace = Path(workspace_text).resolve() if workspace_text else package
        if workspace != package and package not in workspace.parents:
            raise ValueError("unsafe_processing_workspace")
        preview = _word_pdf_preview(source, workspace)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return send_file(preview, mimetype="application/pdf", conditional=True, max_age=3600)


def _merge_page_record_content(record: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    """Merge the four user-editable question fields without exposing record metadata."""
    required = {"stem", "options", "answer", "analysis"}
    if not required.issubset(value):
        raise ValueError("question_content_fields_required")
    if not all(isinstance(value[key], str) for key in {"stem", "answer", "analysis"}):
        raise ValueError("invalid_question_content")
    incoming_options = value.get("options")
    if not isinstance(incoming_options, list):
        raise ValueError("invalid_question_options")

    updated = dict(record)
    stem = _replace_legacy_math_delimiters(value["stem"])
    answer = _replace_legacy_math_delimiters(value["answer"])
    analysis = _replace_legacy_math_delimiters(value["analysis"])
    updated["stem_html"] = stem
    for alias in ("stem_html_tex", "stem_text", "text", "question_content", "html"):
        if alias in updated:
            updated[alias] = stem

    old_options = record.get("options") if isinstance(record.get("options"), list) else []
    old_by_label = {
        str(option.get("label") or "").strip().upper(): option
        for option in old_options if isinstance(option, dict) and str(option.get("label") or "").strip()
    }
    merged_options: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for index, incoming in enumerate(incoming_options):
        if not isinstance(incoming, dict):
            raise ValueError("invalid_question_option")
        label = str(incoming.get("label") or "").strip()
        content = incoming.get("content")
        if not label or not isinstance(content, str):
            raise ValueError("invalid_question_option")
        label_key = label.upper()
        if label_key in seen_labels:
            raise ValueError("duplicate_question_option_label")
        seen_labels.add(label_key)
        old_option = old_by_label.get(label_key)
        if old_option is None and index < len(old_options) and isinstance(old_options[index], dict):
            old_option = old_options[index]
        option = dict(old_option or {})
        normalized_content = _replace_legacy_math_delimiters(content)
        option["label"] = label
        option["html"] = normalized_content
        for alias in ("html_tex", "text", "content", "value", "text_html"):
            if alias in option:
                option[alias] = normalized_content
        merged_options.append(option)
    updated["options"] = merged_options

    for key in ("answer", "answer_text", "answer_html"):
        updated[key] = answer
    if "answer_html_tex" in updated:
        updated["answer_html_tex"] = answer
    for key in ("analysis", "analysis_html"):
        updated[key] = analysis
    for alias in ("analysis_html_tex", "explanation"):
        if alias in updated:
            updated[alias] = analysis
    return updated


@bp.put("/school/question-bank-review/batches/<upload_id>/page-review")
def update_upload_page_review_block(upload_id: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    block_type = str(payload.get("block_type") or "").strip().lower()
    block_value = payload.get("value")
    if block_type not in {"page", "group", "record", "record_content"} or not isinstance(block_value, dict):
        return jsonify({"ok": False, "error": "invalid_page_review_block"}), 400
    try:
        block_index = int(payload.get("block_index") or 0)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_page_review_block_index"}), 400

    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    original_bytes = b""
    page_path: Path | None = None
    try:
        output, page_path, page_selector, _ = _review_page_path(
            db, upload_id, batch, str(payload.get("page_json") or "").strip()
        )
        original_bytes = page_path.read_bytes()
        document = json.loads(original_bytes.decode("utf-8-sig"))
        if not isinstance(document, dict):
            raise ValueError("invalid_page_json")

        if block_type == "page":
            protected = {"records", "groups"}
            if protected.intersection(block_value):
                raise ValueError("page_block_cannot_replace_records_or_groups")
            records = document.get("records")
            groups = document.get("groups")
            document = {**block_value, "groups": groups, "records": records}
        elif block_type == "group":
            groups = document.get("groups")
            if not isinstance(groups, list) or block_index < 0 or block_index >= len(groups):
                raise ValueError("page_group_not_found")
            groups[block_index] = block_value
        else:
            records = document.get("records")
            if not isinstance(records, list) or block_index < 0 or block_index >= len(records):
                raise ValueError("page_record_not_found")
            old_record = records[block_index] if isinstance(records[block_index], dict) else {}
            original_qid = str(old_record.get("qid") or "").strip()
            replacement_qid = str(block_value.get("qid") or "").strip()
            if not original_qid or (block_type == "record" and replacement_qid != original_qid):
                raise ValueError("temporary_qid_cannot_change")
            staging = db.execute(
                "SELECT * FROM question_bank_upload_staging_items WHERE upload_id=? AND tmp_qid=? LIMIT 1",
                (upload_id, original_qid),
            ).fetchone()
            if not staging:
                raise ValueError("staging_item_not_found")
            if str(staging["status"] or "") in TERMINAL_ITEM_STATUSES:
                raise ValueError("item_already_reviewed")
            records[block_index] = (
                _merge_page_record_content(old_record, block_value)
                if block_type == "record_content"
                else block_value
            )

        _atomic_write_json(page_path, document)
        summary = _output_summary(output)
        validation_errors = [
            *summary.get("invalid_pages", []), *summary.get("invalid_records", []),
            *summary.get("duplicate_qids", []), *summary.get("missing_assets", []),
        ]
        if validation_errors:
            raise ValueError("page_json_validation_failed:" + " | ".join(str(value) for value in validation_errors[:8]))

        if block_type in {"record", "record_content"}:
            record = document["records"][block_index]
            existing_payload = _json_object(staging["payload_json"])
            normalized_text = _standard_record_normalized_text(record)
            source_ref_id = f"{page_path.resolve()}#{block_index + 1}"
            updated_payload = _standard_staging_payload(
                record=record,
                page_path=page_path,
                page_data=document,
                root_dir=output,
                source_ref_id=source_ref_id,
                original_qid=str(record["qid"]),
                bank_scope=str(batch["bank_scope"] or existing_payload.get("bank_scope") or "teacher"),
                owner_type=str(batch["owner_type"] or existing_payload.get("owner_type") or "teacher"),
                owner_id=int(batch["owner_id"]),
                subject_id=int(existing_payload.get("subject_id") or batch["subject_id"] or 82),
                grade_id=int(existing_payload.get("grade_id") or 1),
                title=str(existing_payload.get("title") or f"第{block_index + 1}题"),
                paper_id=str(existing_payload.get("paper_id") or batch["paper_id"] or f"USER-{upload_id}"),
            )
            db.execute(
                """
                UPDATE question_bank_upload_staging_items
                   SET content_hash=?, normalized_text=?, payload_json=?, status='parsed',
                       review_action=NULL, reviewed_by_id=NULL, reviewed_by_name=NULL, reviewed_at=NULL,
                       similarity_query_hash=NULL, similarity_candidates_json=NULL,
                       similarity_checked_at=NULL, similarity_decision=NULL,
                       updated_at=datetime('now')
                 WHERE id=?
                """,
                (
                    _content_hash(normalized_text), normalized_text,
                    json.dumps(updated_payload, ensure_ascii=False), int(staging["id"]),
                ),
            )
        elif block_type in {"page", "group"}:
            affected_qids = [
                str(record.get("qid") or "").strip()
                for record in document.get("records", [])
                if isinstance(record, dict) and str(record.get("qid") or "").strip()
            ]
            if affected_qids:
                placeholders = ",".join("?" for _ in affected_qids)
                db.execute(
                    f"""
                    UPDATE question_bank_upload_staging_items
                       SET status='parsed', review_action=NULL,
                           reviewed_by_id=NULL, reviewed_by_name=NULL, reviewed_at=NULL,
                           similarity_query_hash=NULL, similarity_candidates_json=NULL,
                           similarity_checked_at=NULL, similarity_decision=NULL,
                           updated_at=datetime('now')
                     WHERE upload_id=? AND tmp_qid IN ({placeholders})
                       AND status NOT IN ('hash_review_required', 'confirmed', 'discarded')
                    """,
                    (upload_id, *affected_qids),
                )
        db.commit()
        data = _page_review_payload(db, upload_id, batch, page_selector)
        data["updated_block"] = {"type": block_type, "index": block_index}
        data["updated_by_name"] = _reviewer_name(db, reviewer)
        return jsonify({"ok": True, "data": data})
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        db.rollback()
        if page_path is not None and original_bytes:
            try:
                page_path.write_bytes(original_bytes)
            except OSError:
                pass
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.post("/school/question-bank-review/batches/<upload_id>/processing/codex")
def start_upload_codex_processing(upload_id: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    payload = request.get_json(silent=True) or {}
    selected_files = payload.get("selected_files")
    if not isinstance(selected_files, list) or not selected_files:
        return jsonify({"ok": False, "error": "processing_files_required"}), 400
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        package, source = _safe_cached_batch_paths(batch)
        completed_rows = db.execute(
            """
            SELECT selected_files_json
              FROM question_bank_processing_jobs
             WHERE upload_id=? AND status IN ('completed','accepted')
            """,
            (upload_id,),
        ).fetchall()
        already_processed: set[str] = set()
        for row in completed_rows:
            already_processed.update(
                str(value).replace("\\", "/").strip("/")
                for value in _json_list(row["selected_files_json"])
                if str(value).strip()
            )
        selected_files = [
            str(value).replace("\\", "/").strip("/")
            for value in selected_files
            if str(value).strip()
            and str(value).replace("\\", "/").strip("/") not in already_processed
        ]
        if not selected_files:
            return jsonify({"ok": False, "error": "all_selected_files_already_processed"}), 409
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)
        job = create_job(
            db, upload_id=upload_id, package=package, source=source,
            reviewer_id=reviewer_id, reviewer_name=reviewer_name,
            selected_files=selected_files,
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409 if str(exc) == "processing_job_already_running" else 400
    launch_job(current_app.config["SQLITE_PATH"], job["job_id"])
    return jsonify({"ok": True, "data": job}), 202


@bp.post("/school/question-bank-review/batches/<upload_id>/processing/resume")
def resume_upload_codex_processing(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        job = prepare_job_resume(db, upload_id)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    launch_job(current_app.config["SQLITE_PATH"], job["job_id"])
    return jsonify({"ok": True, "data": job}), 202


@bp.post("/school/question-bank-review/batches/<upload_id>/processing/reopen")
def reopen_upload_codex_processing(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    try:
        job = reopen_accepted_job_for_processing(db, upload_id)
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        db.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 409
    return jsonify({"ok": True, "data": job})


@bp.post("/school/question-bank-review/batches/<upload_id>/processing/accept")
def accept_upload_processing(upload_id: str):
    if not _current_reviewer():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    jobs = _completed_review_jobs(db, upload_id, batch)
    if not jobs:
        return jsonify({"ok": False, "error": "processing_not_completed"}), 409
    try:
        package, _ = _safe_cached_batch_paths(batch)
        has_staged_items = bool(db.execute(
            "SELECT 1 FROM question_bank_upload_staging_items WHERE upload_id=? LIMIT 1",
            (upload_id,),
        ).fetchone())
        # Legacy batches predate per-job acceptance. Their current output is
        # already represented by the existing staging rows, so mark that job
        # accepted before appending newer CLI results.
        if has_staged_items and not any(job["status"] == "accepted" for job in jobs):
            current_output = str(batch["processing_output_path"] or "").strip()
            legacy_job = next((job for job in reversed(jobs) if str(job["output"]) == str(Path(current_output).resolve())), None) if current_output else None
            if legacy_job:
                db.execute(
                    "UPDATE question_bank_processing_jobs SET status='accepted', updated_at=datetime('now') WHERE job_id=?",
                    (legacy_job["job_id"],),
                )
                legacy_job["status"] = "accepted"
                db.commit()
        pending_jobs = [job for job in jobs if job["status"] == "completed"]
        data = None
        for completed_job in pending_jobs:
            output = completed_job["output"]
            page_jsons = _find_standard_page_jsons(output)
            if not page_jsons:
                continue
            data = _stage_standard_folder_import(
                db, root=output, page_jsons=page_jsons,
                bank_scope=str(batch["bank_scope"] or "teacher"),
                owner_type=str(batch["owner_type"] or "teacher"),
                owner_id=int(batch["owner_id"]),
                subject_id=int(batch["subject_id"] or 82), grade_id=1,
                title=str(batch["paper_title"] or batch["source_filename"] or output.name),
                upload_id=upload_id, cache_path=package, existing_batch=True,
                replace_pending_items=not has_staged_items,
                append_pending_items=has_staged_items,
            )
            has_staged_items = True
            db.execute(
                "UPDATE question_bank_processing_jobs SET status='accepted', updated_at=datetime('now') WHERE job_id=?",
                (completed_job["job_id"],),
            )
            db.commit()
        if data is None and not has_staged_items:
            raise ValueError("processed_page_json_not_found")
        if data is None:
            data = {"upload_id": upload_id, "already_accepted": True}
    except ValueError as exc:
        db.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "data": data})


@bp.get("/school/question-bank-review/batches/<upload_id>/processed-assets/<path:asset_path>")
def serve_processed_upload_asset(upload_id: str, asset_path: str):
    # Question previews request image URLs directly and cannot attach the admin
    # Authorization header. The unguessable upload id only locates validated
    # processor output; paths are still constrained below that job directory.
    db = get_db()
    ensure_question_upload_staging_tables(db)
    batch = _batch_row(db, upload_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_batch_not_found"}), 404
    path_parts = asset_path.replace("\\", "/").split("/", 1)
    requested_job_id = path_parts[0] if len(path_parts) > 1 else ""
    relative_asset = path_parts[1] if len(path_parts) > 1 else asset_path
    jobs = _completed_review_jobs(db, upload_id, batch)
    selected_job = next((job for job in jobs if job["job_id"] == requested_job_id), None)
    if selected_job:
        output = selected_job["output"]
    else:
        output_text = str(batch["processing_output_path"] or "").strip()
        if not output_text:
            return jsonify({"ok": False, "error": "processing_output_missing"}), 404
        output = Path(output_text).resolve()
        relative_asset = asset_path
    target = (output / relative_asset).resolve()
    try:
        target.relative_to(output)
    except ValueError:
        return jsonify({"ok": False, "error": "invalid_asset_path"}), 400
    if not target.is_file() or target.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
        return jsonify({"ok": False, "error": "asset_not_found"}), 404
    return send_file(target, conditional=True, max_age=3600)


@bp.post("/school/question-bank-review/batches/<upload_id>/similar-candidates")
def find_review_items_similar_candidates_batch(upload_id: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    requested = [item for item in payload.get("items") or [] if isinstance(item, dict)]
    requested = requested[:100]
    tmp_qids = [str(item.get("tmp_qid") or "").strip() for item in requested]
    tmp_qids = [qid for qid in tmp_qids if qid]
    if not tmp_qids:
        return jsonify({"ok": False, "error": "staging_items_required"}), 400
    submitted = {
        str(item.get("tmp_qid") or "").strip(): str(item.get("content") or "").strip()
        for item in requested
    }
    db = get_db()
    ensure_question_upload_staging_tables(db)
    ensure_question_bank_question_core_schema(db)
    placeholders = ",".join("?" for _ in tmp_qids)
    rows = db.execute(
        f"""
        SELECT i.*, b.processing_status, b.source_category
          FROM question_bank_upload_staging_items i
          JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
         WHERE i.upload_id=? AND i.tmp_qid IN ({placeholders})
        """,
        (upload_id, *tmp_qids),
    ).fetchall()
    prepared: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    row_by_qid = {str(row["tmp_qid"]): row for row in rows}
    for tmp_qid in tmp_qids:
        row = row_by_qid.get(tmp_qid)
        if not row:
            errors[tmp_qid] = "staging_item_not_found"
            continue
        if str(row["status"]) in TERMINAL_ITEM_STATUSES:
            errors[tmp_qid] = "item_already_reviewed"
            continue
        if str(row["processing_status"] or "") == "accepted" and str(row["status"] or "") != "reviewing":
            errors[tmp_qid] = "content_review_required"
            continue
        parsed = _json_object(row["payload_json"])
        content = submitted.get(tmp_qid) or _staging_similarity_content(parsed, str(row["normalized_text"] or ""))
        normalized = _normalized_content_text(content)
        if not normalized:
            errors[tmp_qid] = "question_content_required"
            continue
        query_payload = _staging_question_record(parsed)
        if submitted.get(tmp_qid):
            query_payload["stem_html"] = submitted[tmp_qid]
        try:
            document = _build_question_document(query_payload, qid=tmp_qid).to_dict()
        except ValueError as exc:
            errors[tmp_qid] = str(exc)
            continue
        prepared.append({
            "tmp_qid": tmp_qid,
            "row": row,
            "document": document,
            "content_hash": _content_hash(normalized),
            "query_hash": _similarity_query_hash(normalized),
        })
    try:
        candidate_map = _vector_similar_candidates_batch(db, prepared, limit=5)
    except RuntimeError as exc:
        return jsonify({
            "ok": False, "error": str(exc),
            "data": {"required": True, "provider": "vector_database", "ready": False},
        }), 503
    response_items: list[dict[str, Any]] = []
    for item in prepared:
        tmp_qid = str(item["tmp_qid"])
        candidates = candidate_map.get(tmp_qid, [])
        if not candidates:
            errors[tmp_qid] = "no_formal_vector_candidates"
            continue
        stored_candidates = [
            {
                "qid": str(candidate.get("qid") or ""),
                "score": float(candidate.get("score") or 0),
                "source": str(candidate.get("source") or "vector"),
                "content_hash": str(candidate.get("content_hash") or ""),
            }
            for candidate in candidates
        ]
        db.execute(
            """
            UPDATE question_bank_upload_staging_items
               SET similarity_query_hash=?, similarity_candidates_json=?,
                   similarity_checked_at=datetime('now'), similarity_decision=NULL,
                   updated_at=datetime('now')
             WHERE id=?
            """,
            (item["query_hash"], json.dumps(stored_candidates, ensure_ascii=False), int(item["row"]["id"])),
        )
        response_items.append({"tmp_qid": tmp_qid, "candidates": candidates, "vector_ready": True})
    db.commit()
    return jsonify({
        "ok": True,
        "data": {
            "provider": "vector_database",
            "requested": len(tmp_qids),
            "completed": len(response_items),
            "candidate_count": sum(len(item["candidates"]) for item in response_items),
            "items": response_items,
            "errors": errors,
        },
    })


@bp.post("/school/question-bank-review/items/<tmp_qid>/similar-candidates")
def find_review_item_similar_candidates(tmp_qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    db = get_db()
    ensure_question_upload_staging_tables(db)
    ensure_question_bank_question_core_schema(db)
    row = db.execute(
        """
        SELECT i.*, b.processing_status, b.source_category
          FROM question_bank_upload_staging_items i
          JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
         WHERE i.tmp_qid=? LIMIT 1
        """,
        (tmp_qid,),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "staging_item_not_found"}), 404
    if str(row["status"]) in TERMINAL_ITEM_STATUSES:
        return jsonify({"ok": False, "error": "item_already_reviewed"}), 409
    if str(row["processing_status"] or "") == "accepted" and str(row["status"] or "") != "reviewing":
        return jsonify({"ok": False, "error": "content_review_required"}), 409
    parsed = _json_object(row["payload_json"])
    submitted_content = str(payload.get("content") or "").strip()
    content = submitted_content or _staging_similarity_content(parsed, str(row["normalized_text"] or ""))
    normalized = _normalized_content_text(content)
    if not normalized:
        return jsonify({"ok": False, "error": "question_content_required"}), 400
    content_hash = _content_hash(normalized)
    query_hash = _similarity_query_hash(normalized)
    query_payload = _staging_question_record(parsed)
    if submitted_content:
        query_payload["stem_html"] = submitted_content
    try:
        query_document = _build_question_document(query_payload, qid=tmp_qid).to_dict()
        candidates = _vector_similar_candidates(
            db, normalized, content_hash, limit=5, question_document=query_document,
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({
            "ok": False,
            "error": str(exc),
            "data": {"required": True, "provider": "vector_database", "ready": False},
        }), 503
    if not candidates and int(db.execute(
        "SELECT COUNT(*) FROM question_bank_questions WHERE status='active'"
    ).fetchone()[0]) > 0:
        return jsonify({
            "ok": False,
            "error": "no_formal_vector_candidates",
            "data": {"required": True, "provider": "vector_database", "ready": True},
        }), 409
    stored_candidates = [
        {
            "qid": str(candidate.get("qid") or ""),
            "score": float(candidate.get("score") or 0),
            "source": str(candidate.get("source") or "vector"),
            "content_hash": str(candidate.get("content_hash") or ""),
        }
        for candidate in candidates
    ]
    db.execute(
        """
        UPDATE question_bank_upload_staging_items
           SET similarity_query_hash=?, similarity_candidates_json=?,
               similarity_checked_at=datetime('now'), similarity_decision=NULL,
               updated_at=datetime('now')
         WHERE id=?
        """,
        (query_hash, json.dumps(stored_candidates, ensure_ascii=False), int(row["id"])),
    )
    db.commit()
    return jsonify({
        "ok": True,
        "data": {
            "tmp_qid": tmp_qid,
            "provider": "vector_database",
            "query_hash": query_hash,
            "candidates": candidates,
            "required": str(row["processing_status"] or "") == "accepted",
        },
    })


@bp.post("/school/question-bank-review/items/<tmp_qid>/approve")
def approve_review_item(tmp_qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    decision = str(payload.get("decision") or ("matched" if payload.get("matched_qid") else "new")).strip().lower()
    if decision not in {"matched", "new", "replace"}:
        return jsonify({"ok": False, "error": "invalid_decision"}), 400
    db = get_db()
    _ensure_tables(db)
    ensure_question_upload_staging_tables(db)
    ensure_question_bank_question_core_schema(db)
    db.commit()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """
            SELECT i.*, b.owner_type, b.owner_id, b.bank_scope, b.source_filename,
                   b.source_mime, b.source_path, b.status AS batch_status,
                   b.paper_id, b.paper_title, b.subject_id, b.subject_name, b.source_url,
                   b.processing_status
            FROM question_bank_upload_staging_items i
            JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
            WHERE i.tmp_qid=?
            """,
            (tmp_qid,),
        ).fetchone()
        if not row:
            db.rollback()
            return jsonify({"ok": False, "error": "staging_item_not_found"}), 404
        if str(row["status"]) in TERMINAL_ITEM_STATUSES:
            db.rollback()
            return jsonify({"ok": False, "error": "item_already_reviewed", "formal_qid": row["formal_qid"]}), 409
        if str(row["status"]) == "hash_review_required":
            db.rollback()
            return jsonify({"ok": False, "error": "use_hash_review_workspace"}), 409

        if str(row["processing_status"] or "") == "accepted" and str(row["status"] or "") != "reviewing":
            db.rollback()
            return jsonify({"ok": False, "error": "content_review_required"}), 409

        parsed = _json_object(row["payload_json"])
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)
        source_qid = str(row["source_qid"] or _record_source_qid(parsed)).strip()
        source_mapping = _mapped_formal_question(db, source_qid)
        if source_mapping:
            decision = "matched"
        similarity_required = str(row["processing_status"] or "") == "accepted" and not source_mapping
        if similarity_required:
            submitted_content = str(payload.get("content") or "").strip()
            # Validation must use the same canonical staging record that was
            # vectorized.  The UI's rendered stem can legitimately select a
            # different alias (stem_html_tex/question_content/raw_record), so
            # hashing submitted display text here falsely invalidated a
            # completed review with ``similarity_review_required``.
            similarity_content = _staging_similarity_content(parsed, str(row["normalized_text"] or ""))
            similarity_hash = _similarity_query_hash(similarity_content)
            if not row["similarity_checked_at"] or str(row["similarity_query_hash"] or "") != similarity_hash:
                db.rollback()
                return jsonify({"ok": False, "error": "similarity_review_required"}), 409
            candidates = _json_array(row["similarity_candidates_json"])
            candidate_qids = {str(item.get("qid") or "") for item in candidates if isinstance(item, dict)}
            if decision in {"matched", "replace"}:
                requested_match = str(payload.get("matched_qid") or "").strip()
                if requested_match not in candidate_qids:
                    db.rollback()
                    return jsonify({"ok": False, "error": "matched_qid_outside_similarity_candidates"}), 400
            elif str(payload.get("similarity_decision") or "") != "distinct":
                db.rollback()
                return jsonify({"ok": False, "error": "distinct_similarity_confirmation_required"}), 409
        formal_qid: str
        created = False
        replaced_qid = ""
        replaced_metadata: dict[str, int] = {}

        reviewed_hash = str(row["content_hash"] or "")
        if decision in {"new", "replace"}:
            submitted_content = str(payload.get("content") or "").strip()
            reviewed_content = submitted_content or _record_content(parsed) or str(row["normalized_text"] or "").strip()
            normalized_text = _normalized_content_text(reviewed_content)
            if not normalized_text:
                db.rollback()
                return jsonify({"ok": False, "error": "question_content_required"}), 400
            if submitted_content:
                parsed["stem_html"] = submitted_content
            parsed["answer_html"] = str(payload.get("answer") or parsed.get("answer_html") or parsed.get("answer") or "")
            parsed["analysis_html"] = str(payload.get("explanation") or parsed.get("analysis_html") or parsed.get("analysis") or "")
            parsed["question_type"] = str(payload.get("question_type") or parsed.get("question_type") or parsed.get("qtype") or "")
            parsed["difficulty"] = payload.get("difficulty") or parsed.get("difficulty")
            parsed["subject_id"] = payload.get("subject_id") or parsed.get("subject_id")
            parsed["grade_id"] = payload.get("grade_id") or parsed.get("grade_id")
            reviewed_hash = _content_hash(normalized_text)
            db.execute(
                "UPDATE question_bank_upload_staging_items SET content_hash=?, normalized_text=?, payload_json=?, updated_at=datetime('now') WHERE id=?",
                (reviewed_hash, normalized_text, json.dumps(parsed, ensure_ascii=False), int(row["id"])),
            )

        if decision == "matched":
            formal_qid = str(
                source_mapping["qid"] if source_mapping
                else payload.get("matched_qid") or row["matched_qid"] or ""
            ).strip()
            if not re.fullmatch(r"\d{10}", formal_qid):
                db.rollback()
                return jsonify({"ok": False, "error": "valid_matched_qid_required"}), 400
            formal = db.execute("SELECT id, qid FROM question_bank_questions WHERE qid=?", (formal_qid,)).fetchone()
            if not formal:
                db.rollback()
                return jsonify({"ok": False, "error": "matched_question_not_found"}), 404
        elif decision == "replace":
            replaced_qid = str(payload.get("matched_qid") or "").strip()
            if not re.fullmatch(r"\d{10}", replaced_qid):
                db.rollback()
                return jsonify({"ok": False, "error": "valid_replacement_qid_required"}), 400
            formal = db.execute(
                "SELECT id, qid FROM question_bank_questions WHERE qid=? AND status='active'",
                (replaced_qid,),
            ).fetchone()
            if not formal:
                db.rollback()
                return jsonify({"ok": False, "error": "replacement_question_not_found"}), 404
            formal_qid = replaced_qid
            replaced_metadata = _replace_formal_question_in_place(
                db,
                formal_id=int(formal["id"]), formal_qid=formal_qid,
                row=row, parsed=parsed, content_hash=reviewed_hash,
                reviewer_id=reviewer_id, reviewer_name=reviewer_name,
            )
        else:
            formal_qid = allocate_question_qids(db, 1)[0]
            payload_uri = str(payload.get("payload_uri") or parsed.get("payload_uri") or "").strip()
            if not payload_uri:
                payload_uri = f'staging://{row["upload_id"]}/{row["tmp_qid"]}'
            vector_uri = str(payload.get("vector_uri") or parsed.get("vector_uri") or "").strip()
            vector_ref = str(payload.get("vector_ref") or parsed.get("vector_ref") or "").strip()
            if not vector_uri:
                vector_uri = f"embedding://question_bank/{formal_qid}"
            if not vector_ref:
                vector_ref = formal_qid
            canonical_paper_id, canonical_source_qid = canonical_source_values(parsed, row)
            cur = db.execute(
                """
                INSERT INTO question_bank_questions (
                    qid, content_hash, vector_uri, vector_ref, payload_uri,
                    canonical_paper_id, canonical_source_qid,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'), datetime('now'))
                """,
                (
                    formal_qid,
                    reviewed_hash,
                    vector_uri,
                    vector_ref,
                    payload_uri,
                    canonical_paper_id,
                    canonical_source_qid,
                ),
            )
            formal = {"id": int(cur.lastrowid), "qid": formal_qid}
            created = True

        _store_source_qid_mapping(
            db, source_qid, formal_qid, str(row["upload_id"]), str(row["tmp_qid"]),
            reviewer_id, reviewer_name,
        )
        _store_question_source_metadata(
            db, row, parsed, formal_qid, reviewer_id, reviewer_name,
        )
        _link_formal_question_to_paper(db, row, parsed, int(formal["id"]), formal_qid)
        db.execute(
            """
            UPDATE question_bank_upload_staging_items
               SET status='confirmed', source_qid=?, matched_qid=?, formal_qid=?, review_action=?, review_note=?,
                   similarity_decision=?, reviewed_by_id=?, reviewed_by_name=?,
                   reviewed_at=datetime('now'), updated_at=datetime('now')
             WHERE id=?
            """,
            (
                source_qid,
                formal_qid if decision == "matched" else (replaced_qid if decision == "replace" else row["matched_qid"]),
                formal_qid,
                "replaced_formal" if decision == "replace" else ("matched_reference" if decision == "matched" else "created_new"),
                str(payload.get("review_note") or "").strip(),
                ("replace" if decision == "replace" else ("matched" if decision == "matched" else "distinct")) if similarity_required else row["similarity_decision"],
                reviewer_id, reviewer_name, int(row["id"]),
            ),
        )
        batch_status = _refresh_batch_status(db, str(row["upload_id"]), reviewer_id, reviewer_name)
        db.commit()
        cache_result = _finalize_upload_cache_after_commit(db, str(row["upload_id"]))
        return jsonify({"ok": True, "data": {
            "tmp_qid": tmp_qid,
            "formal_qid": formal_qid,
            "created": created,
            "replaced_qid": replaced_qid or None,
            "replaced_metadata": replaced_metadata,
            "batch_status": batch_status,
            "cache": cache_result,
        }})
    except Exception:
        db.rollback()
        raise


@bp.post("/school/question-bank-review/items/<tmp_qid>/withdraw")
def withdraw_review_item(tmp_qid: str):
    """Return a similarity-confirmed staging item to review without damaging shared formal data."""
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason") or "撤回正式题，重新进行相似题审核").strip()[:500]
    db = get_db()
    ensure_question_upload_staging_tables(db)
    ensure_question_bank_question_core_schema(db)
    db.commit()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """
            SELECT i.*, b.paper_id AS batch_paper_id
              FROM question_bank_upload_staging_items i
              JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
             WHERE i.tmp_qid=?
            """,
            (tmp_qid,),
        ).fetchone()
        if not row:
            db.rollback()
            return jsonify({"ok": False, "error": "staging_item_not_found"}), 404
        if str(row["status"] or "") != "confirmed" or not str(row["formal_qid"] or "").strip():
            db.rollback()
            return jsonify({"ok": False, "error": "item_not_confirmed"}), 409

        formal_qid = str(row["formal_qid"]).strip()
        source_qid = str(row["source_qid"] or "").strip()
        upload_id = str(row["upload_id"])
        was_created_new = str(row["review_action"] or "") == "created_new"
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)

        # Remove only this upload item's source relation. Other uploads that
        # reference the same formal question remain untouched.
        db.execute(
            "DELETE FROM question_bank_question_sources WHERE upload_id=? AND tmp_qid=?",
            (upload_id, tmp_qid),
        )

        # A source_qid mapping belongs to this item only when no other
        # confirmed staging item still uses that source qid.
        if source_qid:
            mapping = db.execute(
                "SELECT qid, first_upload_id, first_tmp_qid FROM question_bank_source_qid_mappings WHERE source_qid=?",
                (source_qid,),
            ).fetchone()
            other_source = db.execute(
                """
                SELECT 1 FROM question_bank_upload_staging_items
                 WHERE source_qid=? AND status='confirmed' AND tmp_qid<>?
                 LIMIT 1
                """,
                (source_qid, tmp_qid),
            ).fetchone()
            if mapping and str(mapping["qid"]) == formal_qid and not other_source:
                db.execute("DELETE FROM question_bank_source_qid_mappings WHERE source_qid=?", (source_qid,))

        # Remove the paper placement only when this was the last confirmed
        # staging item for this formal qid in the same paper.
        paper_id = str(row["batch_paper_id"] or "").strip()
        paper_question_columns = _table_columns(db, "question_bank_paper_questions")
        other_paper_item = None
        if paper_id and paper_question_columns:
            other_paper_item = db.execute(
                """
                SELECT 1
                  FROM question_bank_upload_staging_items i
                  JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
                 WHERE b.paper_id=? AND i.formal_qid=? AND i.status='confirmed' AND i.tmp_qid<>?
                 LIMIT 1
                """,
                (paper_id, formal_qid, tmp_qid),
            ).fetchone()
            if not other_paper_item:
                db.execute(
                    "DELETE FROM question_bank_paper_questions WHERE paper_id=? AND qid=?",
                    (paper_id, formal_qid),
                )

        # Make the item eligible for a fresh vector comparison. Keep the
        # content-review result, but invalidate all previous similarity proof.
        db.execute(
            """
            UPDATE question_bank_upload_staging_items
               SET status='reviewing', formal_qid=NULL, matched_qid=NULL,
                   review_action='content_reviewed_pending_similarity', review_note=?,
                   similarity_decision=NULL, similarity_query_hash=NULL,
                   similarity_candidates_json=NULL, similarity_checked_at=NULL,
                   reviewed_by_id=?, reviewed_by_name=?, reviewed_at=datetime('now'),
                   updated_at=datetime('now')
             WHERE id=?
            """,
            (reason, reviewer_id, reviewer_name, int(row["id"])),
        )

        # If this was a newly-created formal question and it has no remaining
        # source/paper/staging references, remove its derived metadata and the
        # orphan formal row. Matched existing questions are preserved.
        remaining_source = db.execute(
            "SELECT 1 FROM question_bank_question_sources WHERE qid=? LIMIT 1", (formal_qid,)
        ).fetchone()
        remaining_paper = (
            db.execute("SELECT 1 FROM question_bank_paper_questions WHERE qid=? LIMIT 1", (formal_qid,)).fetchone()
            if paper_question_columns else None
        )
        remaining_staging = db.execute(
            "SELECT 1 FROM question_bank_upload_staging_items WHERE formal_qid=? OR matched_qid=? LIMIT 1",
            (formal_qid, formal_qid),
        ).fetchone()
        if was_created_new and not remaining_source and not remaining_paper and not remaining_staging:
            knowledge_columns = _table_columns(db, "question_bank_question_knowledge_points")
            if knowledge_columns:
                filters: list[str] = []
                parameters: list[Any] = []
                formal = db.execute("SELECT id FROM question_bank_questions WHERE qid=?", (formal_qid,)).fetchone()
                if formal and "question_id" in knowledge_columns:
                    filters.append("question_id=?")
                    parameters.append(int(formal["id"]))
                if "qid" in knowledge_columns:
                    filters.append("qid=?")
                    parameters.append(formal_qid)
                if filters:
                    db.execute('DELETE FROM "question_bank_question_knowledge_points" WHERE ' + " OR ".join(filters), parameters)
            _delete_unreferenced_formal_question(db, formal_qid)

        batch_status = _refresh_batch_status(db, upload_id, reviewer_id, reviewer_name)
        db.commit()
        return jsonify({
            "ok": True,
            "data": {"tmp_qid": tmp_qid, "status": "reviewing", "formal_qid": formal_qid, "batch_status": batch_status},
        })
    except Exception:
        db.rollback()
        raise


@bp.post("/school/question-bank-review/items/<tmp_qid>/discard")
def discard_review_item(tmp_qid: str):
    reviewer = _current_reviewer()
    if not reviewer:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    db = get_db()
    ensure_question_upload_staging_tables(db)
    db.commit()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM question_bank_upload_staging_items WHERE tmp_qid=?", (tmp_qid,)).fetchone()
        if not row:
            db.rollback()
            return jsonify({"ok": False, "error": "staging_item_not_found"}), 404
        if str(row["status"]) in TERMINAL_ITEM_STATUSES:
            db.rollback()
            return jsonify({"ok": False, "error": "item_already_reviewed"}), 409
        reviewer_id = int(reviewer["uid"])
        reviewer_name = _reviewer_name(db, reviewer)
        db.execute(
            """
            UPDATE question_bank_upload_staging_items
               SET status='discarded', formal_qid=NULL, review_action='discarded', review_note=?,
                   reviewed_by_id=?, reviewed_by_name=?, reviewed_at=datetime('now'), updated_at=datetime('now')
             WHERE id=?
            """,
            (str(payload.get("review_note") or "").strip(), reviewer_id, reviewer_name, int(row["id"])),
        )
        batch_status = _refresh_batch_status(db, str(row["upload_id"]), reviewer_id, reviewer_name)
        db.commit()
        cache_result = _finalize_upload_cache_after_commit(db, str(row["upload_id"]))
        return jsonify({"ok": True, "data": {"tmp_qid": tmp_qid, "status": "discarded", "batch_status": batch_status, "cache": cache_result}})
    except Exception:
        db.rollback()
        raise
