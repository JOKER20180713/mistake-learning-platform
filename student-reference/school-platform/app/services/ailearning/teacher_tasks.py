# -*- coding: utf-8 -*-
"""Teacher AI-paper publishing, student push records, and printable ZIP export."""
from __future__ import annotations

import base64
import html as html_lib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import urllib.request
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Iterable, List
from urllib.parse import quote, unquote, urlparse

from app.db import get_db
from app.routes.exercise import ensure_practice_book_tables
from app.routes.questions import build_question_payload
from app.services.formal_question_canonical import formal_canonical_source
from app.services.real_paper.question_builder import _load_generated_book_detail
from app.services.ailearning.question_time_estimator import question_type_for_item
from app.services.ailearning.paper_queue import (
    begin_generation_job,
    ensure_paper_queue_tables,
    fail_generation_job,
    finish_generation_job,
    mark_generation_job_running,
    record_knowledge_selections,
)


def ensure_teacher_task_tables(conn) -> None:
    ensure_practice_book_tables(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_teacher_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id INTEGER NOT NULL,
            class_id INTEGER,
            subject_id INTEGER,
            title TEXT NOT NULL,
            task_type TEXT,
            scope TEXT,
            practice_mode TEXT,
            question_mode TEXT,
            status TEXT NOT NULL DEFAULT 'published',
            kp_uids_json TEXT NOT NULL DEFAULT '[]',
            student_ids_json TEXT NOT NULL DEFAULT '[]',
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_teacher_task_books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            student_name TEXT,
            practice_book_id INTEGER NOT NULL,
            title TEXT,
            qids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(task_id) REFERENCES ai_teacher_tasks(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_teacher_tasks_teacher ON ai_teacher_tasks(teacher_id, id DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_teacher_task_books_task ON ai_teacher_task_books(task_id, student_id)")


def _json(value: Any, default: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value or "")
    except Exception:
        return default


def _subject_name(subject_id: int, conn=None) -> str:
    sid = int(subject_id or 0)
    if conn is not None:
        try:
            row = conn.execute("SELECT name FROM curriculum_subjects WHERE id=? LIMIT 1", (sid,)).fetchone()
            if row and row["name"]:
                return str(row["name"])
        except Exception:
            pass
    return {81: "语文", 82: "数学", 83: "英语", 84: "物理", 85: "化学", 86: "生物", 87: "政治", 88: "历史", 89: "地理"}.get(sid, str(sid or ""))


def _student_name(conn, student_id: int) -> str:
    row = conn.execute("SELECT name FROM student_profiles WHERE id=? LIMIT 1", (student_id,)).fetchone()
    return str(row["name"] if row and row["name"] else f"学生{student_id}")


def _normalize_questions(
    conn,
    rows: Iterable[Dict[str, Any]],
    canonical_cache: Dict[str, Dict[str, Any] | None] | None = None,
) -> List[Dict[str, str]]:
    """Resolve every formal qid to its one persisted canonical source.

    Teacher-task payloads are not trusted to identify a source paper.  Preview
    clients and old callers may omit ``paper_id`` or carry a linked occurrence
    of the same formal question.  A practice-book item must instead persist the
    canonical source owned by ``question_bank_questions``.  If that pointer is
    missing, publishing stops before any student book is written.
    """
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    cache = canonical_cache if canonical_cache is not None else {}
    for row in rows or []:
        qid = str(row.get("qid") or row.get("question_id") or row.get("questionId") or "").strip()
        if not qid or qid in seen:
            continue
        seen.add(qid)
        if qid not in cache:
            cache[qid] = formal_canonical_source(conn, qid)
        canonical = cache[qid]
        paper_id = str((canonical or {}).get("paper_id") or "").strip()
        if not canonical or not paper_id:
            raise ValueError(f"formal_question_source_missing:{qid}")
        out.append({
            "qid": qid,
            "qtype": question_type_for_item({
                "qtype": row.get("qtype")
                or row.get("type")
                or row.get("question_type")
                or canonical.get("question_type"),
            }),
            "paper_id": paper_id,
        })
    return out


def _create_practice_book(conn, *, student_id: int, title: str, subject_id: int, source: str, questions: List[Dict[str, str]]) -> int:
    cur = conn.execute(
        """
        INSERT INTO learning_practice_books (student_id, category, subject, term, name, source, status, created_at)
        VALUES (?, 'AI练习题', ?, '', ?, ?, '未复习', ?)
        """,
        (student_id, _subject_name(subject_id, conn), title, source, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    book_id = int(cur.lastrowid)
    for index, question in enumerate(questions, start=1):
        conn.execute(
            """
            INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (book_id, index, question["qid"], question.get("qtype") or "", source, question.get("paper_id") or ""),
        )
    return book_id


def _knowledge_points_for_questions(conn, questions: List[Dict[str, str]]) -> set[int]:
    qids = sorted({str(row.get("qid") or "").strip() for row in questions if row.get("qid")})
    if not qids:
        return set()
    placeholders = ",".join("?" for _ in qids)
    rows = conn.execute(
        f"""
        SELECT DISTINCT qkp.knowledge_point_id
        FROM question_bank_questions q
        JOIN question_bank_question_knowledge_points qkp ON qkp.question_id=q.id
        WHERE q.qid IN ({placeholders})
        """,
        tuple(qids),
    ).fetchall()
    return {int(row[0]) for row in rows if row[0] is not None}


def _task_strategy(task_type: Any) -> str:
    return {
        "学情测评": "coverage",
        "补差巩固": "remedial",
        "培优拓展": "advanced",
        "专项训练": "targeted",
        "分层作业": "layered",
        "班级掌握度测试": "coverage",
        "掌握度检测": "coverage",
        "阶段检测": "coverage",  # 兼容历史任务，前端已合并入口。
        "班级补差练习": "remedial",
        "班级培优练习": "advanced",
        "知识点专项卷": "targeted",
        "分层作业布置": "layered",
        "星火回望": "retention",
    }.get(str(task_type or ""), "coverage")


def publish_teacher_task(teacher_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db()
    ensure_teacher_task_tables(conn)
    # Schema checks must never leave a transaction open while papers are selected.
    conn.commit()
    student_ids = [int(value) for value in data.get("student_ids") or [] if str(value).isdigit()]
    if not student_ids:
        raise ValueError("missing_student_ids")
    subject_id = int(data.get("subject_id") or 82)
    practice_mode = str(data.get("practice_mode") or "规范化练习")
    title = str(data.get("title") or data.get("task_type") or "AI练习任务").strip()
    canonical_cache: Dict[str, Dict[str, Any] | None] = {}
    standard_questions = _normalize_questions(conn, data.get("questions") or [], canonical_cache)
    student_questions = data.get("student_questions") or {}
    if practice_mode != "个性化练习" and not standard_questions:
        raise ValueError("missing_questions")

    prepared_books = []
    missing_students = []
    requested_count = int(data.get("limit") or 0)
    batch_question_rows: Dict[int, List[Dict[str, Any]]] = {}

    if practice_mode == "个性化练习" and not standard_questions:
        students_without_questions = [
            student_id for student_id in student_ids
            if not (
                student_questions.get(str(student_id))
                or student_questions.get(student_id)
                or []
            )
        ]
        if students_without_questions:
            from app.services.ailearning.remedial_training import build_remedial_training_batch_preview
            for offset in range(0, len(students_without_questions), 10):
                generated = build_remedial_training_batch_preview({
                    "student_ids": students_without_questions[offset : offset + 10],
                    "subject_id": subject_id,
                    "book_ids": data.get("book_ids") or [],
                    "kp_uids": data.get("kp_uids") or [],
                    "questions_per_paper": requested_count or 19,
                    "paper_count": 1,
                    "threshold_rate": 0.85,
                    "auto_expand": False,
                })
                for student_preview in generated.get("students") or []:
                    selected = []
                    for paper in (student_preview.get("plan") or {}).get("papers") or []:
                        selected.extend(paper.get("selected_questions") or [])
                    batch_question_rows[int(student_preview.get("student_id") or 0)] = selected

    # Phase 1 is read-only. Complete every student's selection before opening the
    # single SQLite write transaction used to publish the task and practice books.
    for student_id in student_ids:
        specific_questions = _normalize_questions(
            conn,
            student_questions.get(str(student_id)) or student_questions.get(student_id) or [],
            canonical_cache,
        )
        generated_questions = _normalize_questions(
            conn,
            batch_question_rows.get(student_id) or [],
            canonical_cache,
        )
        questions = specific_questions or generated_questions or list(standard_questions)
        if practice_mode == "个性化练习" and specific_questions and standard_questions and requested_count > len(questions):
            seen = {question["qid"] for question in questions}
            for question in standard_questions:
                if question["qid"] in seen:
                    continue
                seen.add(question["qid"])
                questions.append(question)
                if len(questions) >= requested_count:
                    break
            questions = questions[:requested_count]
        if not questions:
            missing_students.append(student_id)
            continue
        student_name = _student_name(conn, student_id)
        paper_title = f"{title}-{student_name}" if practice_mode == "个性化练习" else title
        source = "教师AI个性化练习" if practice_mode == "个性化练习" else "教师AI规范化练习"
        prepared_books.append({
            "student_id": student_id,
            "student_name": student_name,
            "paper_title": paper_title,
            "source": source,
            "questions": questions,
        })

    if len(prepared_books) != len(student_ids):
        suffix = ":" + ",".join(str(student_id) for student_id in missing_students) if missing_students else ""
        raise ValueError(f"student_paper_incomplete{suffix}")

    # Persist the job before the write phase.  A later rollback must not erase
    # the fact that publishing was attempted and failed.
    strategy = _task_strategy(data.get("task_type"))
    queue_job_id = begin_generation_job(
        conn,
        strategy=strategy,
        data=data,
        source_type="teacher_task",
    )
    conn.commit()
    mark_generation_job_running(conn, queue_job_id)
    conn.commit()

    # Phase 2 is the only business-data write phase and contains no selection,
    # PDF, or file I/O.
    created_books = []
    try:
        cur = conn.execute(
            """
            INSERT INTO ai_teacher_tasks (
                teacher_id, class_id, subject_id, title, task_type, scope, practice_mode,
                question_mode, status, kp_uids_json, student_ids_json, config_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'published', ?, ?, ?)
            """,
            (
                teacher_id,
                int(data.get("class_id") or 0) or None,
                subject_id,
                title,
                str(data.get("task_type") or ""),
                str(data.get("scope") or ""),
                practice_mode,
                str(data.get("question_mode") or ""),
                json.dumps(data.get("kp_uids") or [], ensure_ascii=False),
                json.dumps(student_ids, ensure_ascii=False),
                json.dumps({
                    "limit": data.get("limit"),
                    "book_ids": data.get("book_ids") or [],
                    "review_older_than_days": data.get("review_older_than_days"),
                    "review_knowledge_limit": data.get("review_knowledge_limit"),
                }, ensure_ascii=False),
            ),
        )
        task_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE learning_paper_generation_jobs SET source_id=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (str(task_id), queue_job_id),
        )
        for prepared in prepared_books:
            book_id = _create_practice_book(
                conn,
                student_id=prepared["student_id"],
                title=prepared["paper_title"],
                subject_id=subject_id,
                source=prepared["source"],
                questions=prepared["questions"],
            )
            conn.execute(
                """
                INSERT INTO ai_teacher_task_books (task_id, student_id, student_name, practice_book_id, title, qids_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    prepared["student_id"],
                    prepared["student_name"],
                    book_id,
                    prepared["paper_title"],
                    json.dumps([q["qid"] for q in prepared["questions"]], ensure_ascii=False),
                ),
            )
            created_books.append({
                "student_id": prepared["student_id"],
                "student_name": prepared["student_name"],
                "book_id": book_id,
                "question_count": len(prepared["questions"]),
            })
            record_knowledge_selections(
                conn,
                strategy=strategy,
                student_id=prepared["student_id"],
                subject_id=subject_id,
                knowledge_point_ids=_knowledge_points_for_questions(conn, prepared["questions"]),
                selection_batch_id=f"task:{task_id}:student:{prepared['student_id']}",
                job_id=queue_job_id,
                source_task_id=task_id,
                source_book_id=book_id,
            )
        finish_generation_job(conn, queue_job_id, {
            "task_id": task_id,
            "student_count": len(created_books),
            "created_books": created_books,
        })
        conn.commit()
    except Exception as exc:
        conn.rollback()
        fail_generation_job(conn, queue_job_id, exc)
        conn.commit()
        raise
    return {"task_id": task_id, "status": "published", "student_count": len(created_books), "created_books": created_books}


def list_teacher_tasks(teacher_id: int, class_id: int | None = None) -> List[Dict[str, Any]]:
    conn = get_db()
    ensure_teacher_task_tables(conn)
    params: List[Any] = [teacher_id]
    where = "WHERE t.teacher_id=?"
    if class_id:
        where += " AND t.class_id=?"
        params.append(class_id)
    rows = conn.execute(
        f"""
        SELECT t.*, COUNT(DISTINCT tb.student_id) AS student_count,
               COALESCE(MAX(json_array_length(tb.qids_json)), 0) AS question_count
        FROM ai_teacher_tasks t
        LEFT JOIN ai_teacher_task_books tb ON tb.task_id=t.id
        {where}
        GROUP BY t.id
        ORDER BY t.id DESC
        LIMIT 100
        """,
        params,
    ).fetchall()
    return [{**dict(row), "kp_uids": _json(row["kp_uids_json"], []), "student_ids": _json(row["student_ids_json"], [])} for row in rows]


def delete_teacher_task(teacher_id: int, task_id: int) -> bool:
    conn = get_db()
    ensure_teacher_task_tables(conn)
    task = conn.execute("SELECT id FROM ai_teacher_tasks WHERE id=? AND teacher_id=?", (task_id, teacher_id)).fetchone()
    if not task:
        return False
    ensure_paper_queue_tables(conn)
    conn.execute("DELETE FROM learning_paper_knowledge_selections WHERE source_task_id=?", (task_id,))
    conn.execute(
        """
        UPDATE learning_paper_generation_jobs
        SET status='cancelled', updated_at=CURRENT_TIMESTAMP
        WHERE source_type='teacher_task' AND source_id=?
        """,
        (str(task_id),),
    )
    book_rows = conn.execute("SELECT practice_book_id FROM ai_teacher_task_books WHERE task_id=?", (task_id,)).fetchall()
    for row in book_rows:
        book_id = int(row["practice_book_id"])
        conn.execute("DELETE FROM learning_practice_book_items WHERE book_id=?", (book_id,))
        conn.execute("DELETE FROM learning_practice_books WHERE id=?", (book_id,))
    conn.execute("DELETE FROM ai_teacher_task_books WHERE task_id=?", (task_id,))
    conn.execute("DELETE FROM ai_teacher_tasks WHERE id=? AND teacher_id=?", (task_id, teacher_id))
    conn.commit()
    return True


@lru_cache(maxsize=2048)
def _question_payload(qid: str, paper_id: str = "") -> Dict[str, Any]:
    try:
        payload = build_question_payload(qid, paper_id=paper_id) or {}
    except Exception:
        payload = {}
    return payload


def _safe_filename(value: str) -> str:
    value = re.sub(r"[\\/:*?\"<>|\r\n]+", "_", str(value or "试卷")).strip(" ._")
    return value[:80] or "试卷"


@lru_cache(maxsize=4096)
def _remote_asset_data_uri(url: str) -> str:
    """Materialize a remote question asset for the headless PDF page."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "school-platform-pdf/1.0"})
        with urllib.request.urlopen(request, timeout=12) as response:
            content = response.read()
            if not content:
                return ""
            mime = response.headers.get_content_type() or mimetypes.guess_type(url)[0] or "application/octet-stream"
            return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"
    except Exception:
        return ""


def _shared_mathjax_url() -> str:
    workspace = Path(__file__).resolve().parents[4]
    local_script = workspace / "AI新苗学生档案" / "node_modules" / "mathjax-full" / "es5" / "tex-chtml.js"
    return local_script.as_uri() if local_script.is_file() else "https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-chtml.js"


def _shared_pdf_question(row: Dict[str, Any], payload_override: Dict[str, Any] | None = None) -> Dict[str, Any]:
    qid = str(row.get("qid") or "")
    payload = dict(payload_override) if payload_override is not None else (
        _question_payload(qid, str(row.get("paper_id") or "")) or {}
    )
    paper_id = str(payload.get("paper_id") or row.get("paper_id") or "")
    images_index = payload.get("images_index") or []
    local_image_map: Dict[str, str] = {}
    source_file = Path(str(payload.get("file") or ""))
    assets_base = str(payload.get("assets_base") or "").strip()
    if not assets_base and paper_id:
        assets_base = f"/api/real-papers/{quote(paper_id, safe='')}/assets/"
    if assets_base and not assets_base.endswith("/"):
        assets_base += "/"

    def printable_asset(value: Any) -> str:
        raw = str(value or "").strip().replace("\\", "/")
        relative = raw.lstrip("/")
        if relative.lower().split("?", 1)[0].endswith(".svg") and assets_base:
            # Match the student exporter: Chrome prints an SVG URL correctly,
            # while an SVG data URI inside page.setContent can disappear from
            # the generated PDF. Keep it vector and serve it from the same
            # local real-paper asset route used by the student page.
            return f"http://127.0.0.1:5000{assets_base}{relative}"
        return local_uri(raw)

    def local_uri(value: Any) -> str:
        raw = str(value or "").strip().replace("\\", "/")
        if not raw:
            return ""
        candidate = raw
        if raw.lower().startswith("file:"):
            parsed = urlparse(raw)
            candidate = unquote(parsed.path or "")
            if re.match(r"^/[A-Za-z]:/", candidate):
                candidate = candidate[1:]
        path = Path(candidate)
        if not path.is_absolute() and source_file:
            path = source_file.parent / path
        try:
            if not path.is_file():
                return ""
            # page.setContent() runs from an opaque document origin; Chrome
            # may refuse file:/// subresources even with file access enabled.
            # Embed local assets directly so the shared PDF pipeline receives
            # the exact deduplicated resource without another path lookup.
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            raw_bytes = path.read_bytes()
            # Preserve SVG here. The shared server adapter performs the one
            # required 2x rasterization pass before printing. Converting it in
            # Python as well created a second path that differed from student
            # browser export.
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            return f"data:{mime};base64,{encoded}"
        except (OSError, ValueError):
            return ""
    if paper_id:
        for placeholder, raw_path in (payload.get("images_map") or {}).items():
            relative_path = str(raw_path or "").replace("\\", "/").lstrip("/")
            if not placeholder or not relative_path or re.match(r"^(?:https?:|data:)", relative_path, re.I):
                continue
            local_asset = printable_asset(raw_path)
            if local_asset:
                local_image_map[str(placeholder)] = local_asset
    # images_index.path/local_path is the canonical local resource location;
    # apply it for every source type, including chapter/premium resources.
    for item in images_index:
        if not isinstance(item, dict):
            continue
        placeholder = str(item.get("placeholder") or "")
        relative_path = str(item.get("path") or item.get("local_path") or "").replace("\\", "/").lstrip("/")
        if placeholder and relative_path:
            local_asset_uri = printable_asset(relative_path)
            if local_asset_uri:
                local_image_map[placeholder] = local_asset_uri
    # Keep the canonical remote map produced by build_question_payload.  The
    # deduplicated formal qid may differ from both the source qid and the
    # asset filename prefix; images_map_full is the authoritative bridge.
    canonical_image_map: Dict[str, str] = {}
    raw_image_map: Dict[str, str] = {}
    for map_name in ("images_map_full", "images_map"):
        for placeholder, raw_path in (payload.get(map_name) or {}).items():
            value = str(raw_path or "").strip()
            if value and placeholder not in canonical_image_map:
                canonical_image_map[str(placeholder)] = value
            if value and placeholder not in raw_image_map:
                raw_image_map[str(placeholder)] = value
    canonical_image_map.update(local_image_map)
    svg_name_by_data_uri: Dict[str, str] = {}
    for item in images_index:
        if not isinstance(item, dict):
            continue
        placeholder = str(item.get("placeholder") or "")
        target = canonical_image_map.get(placeholder, "")
        raw_name = str(
            item.get("path") or item.get("local_path") or item.get("src") or item.get("url") or ""
        ).replace("\\", "/")
        if target.lower().startswith(("data:image/svg;base64,", "data:image/svg+xml;base64,")) and raw_name:
            svg_name_by_data_uri[target] = unquote(raw_name.rsplit("/", 1)[-1].split("?", 1)[0])
    # The PDF browser is intentionally isolated from network access. Materialize
    # remaining canonical HTTP assets here instead of leaving broken remote img
    # tags that disappear during the readiness check.
    for placeholder, value in list(canonical_image_map.items()):
        if value.lower().startswith(("http://", "https://")):
            if urlparse(value).path.lower().endswith(".svg"):
                continue
            embedded = _remote_asset_data_uri(value)
            if embedded:
                canonical_image_map[placeholder] = embedded
        elif value.startswith("/"):
            if urlparse(value).path.lower().endswith(".svg"):
                canonical_image_map[placeholder] = f"http://127.0.0.1:5000{value}"
                continue
            # Local API asset routes are also materialized before printing;
            # page.setContent must not perform resource requests itself.
            embedded = _remote_asset_data_uri(
                f"http://127.0.0.1:5000{value}"
            )
            if embedded:
                canonical_image_map[placeholder] = embedded

    def rewrite_resolved_images(html: str, part: str) -> str:
        """Replace already-resolved /api, http and file image sources.

        build_question_payload resolves placeholders before this adapter sees
        them, so looking only for ``file:///`` misses the normal ``/api/...``
        image tags.  Match the original canonical URL and swap it for the
        materialized data URI before page.setContent().
        """
        entries = [
            item for item in images_index
            if isinstance(item, dict) and str(item.get("part") or "").strip().lower() == part
        ]
        cursor = 0
        replacements = {
            str(raw): canonical_image_map.get(str(placeholder), "")
            for placeholder, raw in raw_image_map.items()
            if canonical_image_map.get(str(placeholder), "")
        }
        def replace_tag_source(tag: str, target: str, item: Dict[str, Any] | None = None) -> str:
            original_src_match = re.search(r"\bsrc\s*=\s*(['\"])(.*?)\1", tag, flags=re.I)
            original_src = original_src_match.group(2) if original_src_match else ""
            replaced = re.sub(r"\bsrc\s*=\s*(['\"]).*?\1", f'src="{target}"', tag, count=1, flags=re.I)
            raw_name = str(
                (item or {}).get("path")
                or (item or {}).get("local_path")
                or (item or {}).get("src")
                or original_src
                or ""
            ).replace("\\", "/")
            svg_name = (
                unquote(raw_name.rsplit("/", 1)[-1].split("?", 1)[0])
                if target.lower().startswith(("data:image/svg;base64,", "data:image/svg+xml;base64,"))
                else ""
            ) or svg_name_by_data_uri.get(target, "")
            if svg_name:
                escaped_name = html_lib.escape(svg_name, quote=True)
                if re.search(r"\bdata-svg-name\s*=", replaced, flags=re.I):
                    replaced = re.sub(
                        r"\bdata-svg-name\s*=\s*(['\"]).*?\1",
                        f'data-svg-name="{escaped_name}"',
                        replaced,
                        count=1,
                        flags=re.I,
                    )
                else:
                    replaced = re.sub(r"<img\b", f'<img data-svg-name="{escaped_name}"', replaced, count=1, flags=re.I)
                image_type = str((item or {}).get("type") or "").strip().lower()
                if not image_type:
                    image_type = "formula" if re.search(r"(?:^|[/_\\-])formula(?:[/_.\\-]|$)", raw_name, flags=re.I) else "image"
                if re.search(r"\bdata-image-type\s*=", replaced, flags=re.I):
                    replaced = re.sub(
                        r"\bdata-image-type\s*=\s*(['\"]).*?\1",
                        f'data-image-type="{image_type}"',
                        replaced,
                        count=1,
                        flags=re.I,
                    )
                else:
                    replaced = re.sub(r"<img\b", f'<img data-image-type="{image_type}"', replaced, count=1, flags=re.I)
            return replaced
        def replace(match):
            nonlocal cursor
            tag = match.group(0)
            src_match = re.search(r"\bsrc\s*=\s*(['\"])(.*?)\1", tag, flags=re.I)
            src = src_match.group(2) if src_match else ""
            if src.lower().startswith("data:image/svg+xml;base64,"):
                return replace_tag_source(tag, src)
            # images_index is ordered exactly like the images in each part.
            # Prefer that explicit placeholder over URL lookup: the same SVG
            # URL can legitimately occur in several stem/option positions.
            if cursor < len(entries):
                item = entries[cursor]
                placeholder = str(item.get("placeholder") or "").strip()
                indexed_target = canonical_image_map.get(placeholder, "")
                if indexed_target:
                    cursor += 1
                    return replace_tag_source(tag, indexed_target, item)
            target = replacements.get(src)
            if not target:
                # Some HTML serializers normalize leading slashes or append a
                # cache query.  Compare the URL without its query as a safe
                # fallback, while preserving unrelated images.
                src_base = src.split("?", 1)[0]
                for raw, candidate in replacements.items():
                    if src_base == raw.split("?", 1)[0]:
                        target = candidate
                        break
            if target:
                return replace_tag_source(tag, target)
            if not src.lower().startswith("file:"):
                return tag
            while cursor < len(entries):
                item = entries[cursor]
                cursor += 1
                placeholder = str(item.get("placeholder") or "").strip()
                target = canonical_image_map.get(placeholder, "")
                if target:
                    return replace_tag_source(tag, target)
            return tag
        return re.sub(r"<img\b[^>]*>", replace, str(html or ""), flags=re.I)

    def inline_svg_data(html: str) -> str:
        def repl(match):
            tag = match.group(0)
            m = re.search(r"\bsrc\s*=\s*(['\"])(data:image/svg\+xml;base64,[^'\"]+)\1", tag, flags=re.I)
            if not m:
                return tag
            try:
                svg = base64.b64decode(m.group(2).split(',', 1)[1]).decode('utf-8', errors='replace')
                return svg if svg.lstrip().startswith('<svg') else tag
            except Exception:
                return tag
        return re.sub(r'<img\b[^>]*>', repl, str(html or ''), flags=re.I)

    stem_html = rewrite_resolved_images(str(payload.get("stem") or ""), "stem")
    option_html = [
        rewrite_resolved_images(str(value or ""), f"opt{chr(65 + index)}")
        for index, value in enumerate(payload.get("options") or [])
    ]
    answer_html = rewrite_resolved_images(
        str(payload.get("answer") or payload.get("answer_html") or ""), "answer"
    )
    analysis_html = rewrite_resolved_images(
        str(payload.get("analysis") or payload.get("analysis_html") or ""), "analysis"
    )
    return {
        "qid": qid,
        "paper_id": paper_id,
        "stem": stem_html or str(payload.get("stem_resolved") or f"题目编号：{qid}"),
        "options": option_html or payload.get("options_resolved") or [],
        "answer": answer_html,
        "answer_html": answer_html,
        "analysis": analysis_html,
        "analysis_html": analysis_html,
        # Do not pass stale file:/// paths to the headless browser.  A missing
        # local asset must not make the whole ZIP fail; the shared renderer
        # will keep the surrounding text and the remaining valid images.
        "images_map": canonical_image_map,
        "images_map_full": canonical_image_map,
        "images_index": images_index,
        "assets_base": "",
    }


def _student_export_payload(row: Dict[str, Any], rich_question: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Mirror the payload selection used by the student practice-book page.

    The page starts with /exercise/books/:id and then merges the canonical
    /real-papers/books/:id question over it. ZIP generation must feed the same
    stem/options/assets into the shared PDF component, not independently fetch
    another same-qid representation.
    """
    qid = str(row.get("qid") or "")
    paper_id = str(row.get("paper_id") or "")
    item = dict(_question_payload(qid, paper_id) or {})
    rich = dict(rich_question or {})

    def option_values(value: Any) -> List[str]:
        result: List[str] = []
        for option in value if isinstance(value, list) else []:
            if isinstance(option, dict):
                result.append(str(option.get("html") or option.get("text") or option.get("content") or ""))
            else:
                result.append(str(option or ""))
        return result

    rich_options = option_values(rich.get("options"))
    item_options = option_values(item.get("options") or item.get("options_resolved"))
    merged = {**item, **rich}
    merged.update({
        "qid": qid,
        "paper_id": str(rich.get("paper_id") or item.get("paper_id") or paper_id),
        "file": item.get("file") or rich.get("file") or "",
        "stem": str(rich.get("stem") or rich.get("stem_resolved") or item.get("stem") or item.get("stem_resolved") or ""),
        "options": rich_options or item_options,
        "answer": str(rich.get("answer") or item.get("answer") or ""),
        "analysis": str(rich.get("analysis") or item.get("analysis") or ""),
        "assets_base": str(rich.get("assets_base") or item.get("assets_base") or ""),
        "images_map": {**(item.get("images_map") or {}), **(rich.get("images_map") or {})},
        "images_map_full": {**(item.get("images_map_full") or {}), **(rich.get("images_map_full") or {})},
        "images_index": (
            rich.get("images_index")
            if isinstance(rich.get("images_index"), list) and rich.get("images_index")
            else (item.get("images_index") or [])
        ),
    })
    return merged


def _documents_to_pdfs(documents: List[Dict[str, Any]]) -> List[bytes]:
    """Use the exact shared practice-book builder/readiness pipeline.

    The student client uses ``buildPracticeBookPrintHtml`` followed by the
    ``__practiceBookReady`` gate and browser printing.  The ZIP endpoint uses
    this server adapter for the final browser-print step; it no longer has a
    second teacher-specific HTML renderer or readiness implementation.
    """
    chrome = os.getenv("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if not Path(chrome).is_file():
        raise RuntimeError("服务器未找到 Chrome，无法生成共享习题本 PDF")
    if not documents:
        return []
    node = str(os.getenv("NODE_EXECUTABLE") or "").strip() or shutil.which("node") or shutil.which("node.exe")
    if not node:
        raise RuntimeError("服务器未找到 Node.js，无法生成共享习题本 PDF")
    # teacher_tasks.py is under school-platform/app/services/ailearning;
    # the shared renderer lives beside school-platform at the workspace root.
    script = Path(__file__).resolve().parents[4] / "question-block-shared" / "practice-book-pdf-server.mjs"
    if not script.is_file():
        raise RuntimeError(f"共享习题本 PDF 组件不存在: {script}")
    completed = subprocess.run(
        [node, str(script)],
        input=json.dumps({"chrome": chrome, "documents": documents}, ensure_ascii=False),
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip()[-2000:]
        raise RuntimeError(f"共享习题本 PDF 打印失败: {detail or completed.returncode}")
    try:
        encoded = json.loads(completed.stdout or "[]")
        results = [base64.b64decode(value) for value in encoded]
    except Exception as exc:
        raise RuntimeError("共享习题本 PDF 组件返回数据无效") from exc
    if len(results) != len(documents):
        raise RuntimeError("共享习题本 PDF 组件返回数量不一致")
    return results


def _pdf_is_complete(path: Path) -> bool:
    try:
        if path.stat().st_size < 1024:
            return False
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 2048))
            return b"%%EOF" in stream.read()
    except (FileNotFoundError, OSError):
        return False


def _remove_temp_tree(path: Path) -> None:
    for attempt in range(8):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt == 7:
                return
            import time
            time.sleep(0.25 * (attempt + 1))


def build_task_pdf_zip(teacher_id: int, task_id: int) -> tuple[BytesIO, str]:
    conn = get_db()
    ensure_teacher_task_tables(conn)
    task = conn.execute("SELECT * FROM ai_teacher_tasks WHERE id=? AND teacher_id=?", (task_id, teacher_id)).fetchone()
    if not task:
        raise LookupError("task_not_found")
    books = conn.execute(
        "SELECT * FROM ai_teacher_task_books WHERE task_id=? ORDER BY student_name, student_id",
        (task_id,),
    ).fetchall()
    document_specs: List[Dict[str, Any]] = []
    filenames: List[str] = []
    for row in books:
        items = conn.execute(
            "SELECT qid, qtype, paper_id FROM learning_practice_book_items WHERE book_id=? ORDER BY ord, id",
            (row["practice_book_id"],),
        ).fetchall()
        student_name = str(row["student_name"] or row["student_id"])
        detail = _load_generated_book_detail(int(row["practice_book_id"])) or {}
        rich_by_qid = {
            str(question.get("qid") or ""): question
            for question in (detail.get("questions") or [])
            if isinstance(question, dict) and str(question.get("qid") or "")
        }
        questions = []
        for item in items:
            item_dict = dict(item)
            qid = str(item_dict.get("qid") or "")
            payload = _student_export_payload(item_dict, rich_by_qid.get(qid))
            questions.append(_shared_pdf_question(item_dict, payload))
        book_title = str(row["title"] or task["title"] or "练习题")
        export_title = book_title if book_title.endswith("（导出）") else f"{book_title}（导出）"
        document_specs.append({
            # PdfExporter.vue uses the book name with the same suffix and lets
            # the shared renderer emit its standard export-time metadata.
            "title": export_title,
            "questions": questions,
            "asset_origin": str(os.getenv("PDF_ASSET_ORIGIN") or "http://127.0.0.1:5000").rstrip("/"),
            "mathjax_url": _shared_mathjax_url(),
        })
        filenames.append(f"{_safe_filename(row['student_name'] or row['student_id'])}-{_safe_filename(task['title'])}.pdf")
    pdf_documents = _documents_to_pdfs(document_specs)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename, pdf in zip(filenames, pdf_documents):
            archive.writestr(filename, pdf)
    out.seek(0)
    return out, f"{_safe_filename(task['title'])}-学生试卷.zip"


def build_practice_book_pdf(student_id: int, book_id: int) -> tuple[BytesIO, str]:
    """Generate one student's practice-book PDF through the shared PDF pipeline."""
    conn = get_db()
    ensure_practice_book_tables(conn)
    book = conn.execute(
        """
        SELECT id, student_id, name, subject
        FROM learning_practice_books
        WHERE id=?
        """,
        (book_id,),
    ).fetchone()
    if not book:
        raise LookupError("practice_book_not_found")
    if int(book["student_id"] or 0) != int(student_id or 0):
        raise PermissionError("practice_book_forbidden")

    items = conn.execute(
        """
        SELECT qid, qtype, paper_id
        FROM learning_practice_book_items
        WHERE book_id=?
        ORDER BY ord, id
        """,
        (book_id,),
    ).fetchall()
    detail = _load_generated_book_detail(book_id) or {}
    rich_by_qid = {
        str(question.get("qid") or ""): question
        for question in (detail.get("questions") or [])
        if isinstance(question, dict) and str(question.get("qid") or "")
    }
    questions = []
    for item in items:
        item_dict = dict(item)
        qid = str(item_dict.get("qid") or "")
        payload = _student_export_payload(item_dict, rich_by_qid.get(qid))
        questions.append(_shared_pdf_question(item_dict, payload))

    book_title = str(book["name"] or f"{book['subject'] or ''}练习题").strip() or "练习题"
    export_title = book_title if book_title.endswith("（导出）") else f"{book_title}（导出）"
    documents = [{
        "title": export_title,
        "questions": questions,
        "asset_origin": str(os.getenv("PDF_ASSET_ORIGIN") or "http://127.0.0.1:5000").rstrip("/"),
        "mathjax_url": _shared_mathjax_url(),
    }]
    pdf_documents = _documents_to_pdfs(documents)
    if not pdf_documents:
        raise RuntimeError("practice_book_pdf_empty")
    output = BytesIO(pdf_documents[0])
    output.seek(0)
    return output, f"{_safe_filename(book_title)}.pdf"
