# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
import time
from typing import List, Optional

from .common import *


def _paper_row_to_item(row: sqlite3.Row) -> dict:
    title = str(row["paper_title"] or "").strip()
    paper_id = str(row["paper_id"] or "")
    json_path = _resolve_paper_json_path(str(row["json_path"] or ""))
    folder_rel = _real_paper_asset_folder_rel(str(row["json_path"] or ""), json_path, str(row["subject_name"] or ""))
    subject_dir = folder_rel.split("/", 1)[0] if folder_rel else ""
    province, city = _parse_region(title)
    grade, semester, grade_term = _parse_grade_term(title)
    school_year, year = _parse_school_year(title)
    return {
        "id": paper_id,
        "paper_id": paper_id,
        "source_paper_id": _source_paper_id(paper_id),
        "title": title,
        "folder_name": json_path.parent.name,
        "folder_rel": folder_rel,
        "subject_dir": subject_dir,
        "subject": str(row["subject_name"] or ""),
        "region": province,
        "province": province,
        "city": city,
        "year": year,
        "school_year": school_year,
        "grade": grade,
        "semester": semester,
        "grade_term": grade_term,
        "exam_type": _parse_exam_type(title),
        "question_count": int(row["question_count"] or 0),
        "views": 0,
        "level": "普通",
        "difficulty": "适中",
        "captured_at": str(row["captured_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "has_json": json_path.is_file(),
        "json_name": json_path.name or "paper.json",
        "json_path": str(json_path),
    }

def _database_papers() -> List[dict]:
    with _db_connect() as conn:
        rows = conn.execute(
            """
            SELECT p.paper_id, p.paper_title, p.subject_id, p.subject_name,
                   p.source_url, p.json_path, p.captured_at, p.updated_at,
                   COUNT(pq.question_id) AS question_count
            FROM question_bank_papers AS p
            LEFT JOIN question_bank_paper_questions AS pq ON pq.paper_id = p.paper_id
            GROUP BY p.paper_id
            ORDER BY p.updated_at DESC, p.paper_id
            """
        ).fetchall()
    return [_paper_row_to_item(row) for row in rows]

def _database_paper(paper_id: str) -> Optional[dict]:
    with _db_connect() as conn:
        row = conn.execute(
            """
            SELECT p.paper_id, p.paper_title, p.subject_id, p.subject_name,
                   p.source_url, p.json_path, p.captured_at, p.updated_at,
                   COUNT(pq.question_id) AS question_count
            FROM question_bank_papers AS p
            LEFT JOIN question_bank_paper_questions AS pq ON pq.paper_id = p.paper_id
            WHERE p.paper_id = ?
            GROUP BY p.paper_id
            """,
            (paper_id,),
        ).fetchone()
    return _paper_row_to_item(row) if row else None


def _load_paper_attempt_states(
    conn: sqlite3.Connection,
    student_id: int,
    paper_id: str,
) -> list[dict]:
    """Return the current explicit judgement for every attempted item in one material."""
    pid = str(paper_id or "").strip()
    if not student_id or not pid:
        return []
    try:
        rows = conn.execute(
            """
            SELECT question_id, sub_question, judgement_state, created_at
            FROM learning_student_question_attempts
            WHERE student_id = ? AND paper_id = ?
            ORDER BY id ASC
            """,
            (student_id, pid),
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        question_id = str(
            row["question_id"] if hasattr(row, "keys") else row[0] or ""
        ).strip()
        sub_question = str(
            row["sub_question"] if hasattr(row, "keys") else row[1] or ""
        ).strip()
        judgement_state = str(
            row["judgement_state"] if hasattr(row, "keys") else row[2] or ""
        ).strip().lower()
        judged_at = str(
            row["created_at"] if hasattr(row, "keys") else row[3] or ""
        ).strip()
        item_key = question_id
        if sub_question.startswith("label:"):
            item_key = f"{question_id}#{sub_question.split(':', 1)[1]}"
        elif sub_question.startswith("sub:"):
            item_key = f"{question_id}-sub{sub_question.split(':', 1)[1]}"
        if not item_key or item_key in seen:
            continue
        seen.add(item_key)
        out.append({
            "item_key": item_key,
            "qid": question_id,
            "sub_question": sub_question,
            "state": judgement_state,
            "is_correct": judgement_state == "correct",
            "judged_at": judged_at,
        })
    return out

def _load_paper_mistake_qids(
    conn: sqlite3.Connection,
    student_id: int,
    paper_title: str,
    paper_id: str = "",
) -> list[str]:
    title = str(paper_title or "").strip()
    pid = str(paper_id or "").strip()
    if not student_id or (not title and not pid):
        return []

    if pid:
        attempt_states = _load_paper_attempt_states(conn, student_id, pid)
        if attempt_states:
            return [
                str(item["item_key"])
                for item in attempt_states
                if item.get("state") == "wrong"
            ]

    precise_rows = []
    try:
        precise_rows = conn.execute(
            """
            SELECT item_key
            FROM learning_student_paper_mistake_items
            WHERE student_id = ?
              AND (paper_id = ? OR paper_title = ? OR paper_title = ?)
            GROUP BY item_key
            ORDER BY MIN(id) ASC
            """,
            (student_id, pid, title, f"{title}错题集"),
        ).fetchall()
    except sqlite3.OperationalError:
        precise_rows = []

    if precise_rows:
        out: list[str] = []
        seen: set[str] = set()
        for row in precise_rows:
            qid = str(row["item_key"] if hasattr(row, "keys") else row[0] or "").strip()
            if qid and qid not in seen:
                seen.add(qid)
                out.append(qid)
        return out

    info_rows = conn.execute("PRAGMA table_info(learning_mistake_book_items)").fetchall()
    cols = {row["name"] if hasattr(row, "keys") else row[1] for row in info_rows}
    qid_expr = "COALESCE(NULLIF(q.item_key, ''), q.qid)" if "item_key" in cols else "q.qid"
    rows = conn.execute(
        f"""
        SELECT {qid_expr} AS qid
        FROM learning_mistake_books AS b
        JOIN learning_mistake_book_items AS q ON q.mistake_id = b.id
        WHERE b.student_id = ?
          AND (b.source = ? OR b.name = ? OR b.name = ?)
        GROUP BY {qid_expr}
        ORDER BY MIN(q.id) ASC
        """,
        (student_id, title, title, f"{title}错题集"),
    ).fetchall()

    out: list[str] = []
    seen: set[str] = set()
    for row in rows:
        qid = str(row["qid"] if hasattr(row, "keys") else row[0] or "").strip()
        if qid and qid not in seen:
            seen.add(qid)
            out.append(qid)
    return out

def _adapt_folder(folder: Path, subject_dir: str = "") -> Optional[dict]:
    paper_id, name_title = _strip_prefix(folder.name)
    item_id = _paper_key(subject_dir, paper_id)
    report = _read_json(folder / "report.json") or {}
    paper_json = _paper_json_path(folder)

    title = str(report.get("title") or name_title).strip()
    province, city = _parse_region(title)
    grade, semester, grade_term = _parse_grade_term(title)
    school_year, year = _parse_school_year(title)
    subject = (
        ((report.get("info") or {}).get("subject_name"))
        or re.sub(r"^\d+_", "", subject_dir)
        or "鏁板"
    )
    stat = folder.stat()
    count = _question_count(folder, report, paper_json)

    return {
        "id": item_id,
        "paper_id": item_id,
        "source_paper_id": paper_id,
        "title": title,
        "folder_name": folder.name,
        "folder_rel": _real_paper_asset_folder_rel(str((paper_json or (folder / "paper.json"))), paper_json or (folder / "paper.json"), subject),
        "subject_dir": subject_dir,
        "subject": subject,
        "region": province,
        "province": province,
        "city": city,
        "year": year,
        "school_year": school_year,
        "grade": grade,
        "semester": semester,
        "grade_term": grade_term,
        "exam_type": _parse_exam_type(title),
        "question_count": count,
        "views": 0,
        "level": "普通",
        "difficulty": "适中",
        "captured_at": report.get("captured_at") or "",
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
        "has_json": bool(paper_json and paper_json.is_file()),
        "json_name": paper_json.name if paper_json else "",
    }

def _scan_papers(force: bool = False) -> List[dict]:
    if not REAL_PAPER_ROOT.exists():
        return []

    now = time.time()
    if (
        not force
        and _CACHE["papers"]
        and now - float(_CACHE["built_at"] or 0.0) < _CACHE_TTL_SECONDS
    ):
        return list(_CACHE["papers"])

    # 首次打开页面时可能同时发出多个列表请求。只允许一个请求扫描磁盘，
    # 其余请求等待并直接复用已完成的缓存，避免重复遍历整个试卷库。
    with _CACHE_LOCK:
        now = time.time()
        if (
            not force
            and _CACHE["papers"]
            and now - float(_CACHE["built_at"] or 0.0) < _CACHE_TTL_SECONDS
        ):
            return list(_CACHE["papers"])

        papers: List[dict] = []
        for folder, subject_dir in _iter_paper_folders():
            item = _adapt_folder(folder, subject_dir)
            if item:
                papers.append(item)

        _CACHE.update({"built_at": time.time(), "papers": papers})
        return list(papers)

def _filter_match(item: dict, key: str, value: str) -> bool:
    if not value or value == "鍏ㄩ儴":
        return True
    if key == "region":
        return value in {item.get("region"), item.get("province"), item.get("city")}
    if key == "grade":
        return value in {item.get("grade"), item.get("grade_term")}
    return str(item.get(key) or "") == value


__all__ = [name for name in globals() if not name.startswith("__")]
