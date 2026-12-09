# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import re
import sqlite3
import threading
from collections import defaultdict, deque
from concurrent.futures import Future
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.db import get_db

from .candidate_cache import CANDIDATE_MAPPING_CACHE, candidate_cache_version

from .paper_format import (
    build_paper_format,
    format_brief,
    normalize_question_type,
    question_type_counts,
    question_type_rank,
)

SUBJECT_ALIASES = {
    "语文": 81,
    "数学": 82,
    "英语": 83,
    "物理": 84,
    "化学": 85,
    "生物": 86,
    "chinese": 81,
    "math": 82,
    "english": 83,
    "physics": 84,
    "chem": 85,
    "bio": 86,
}


# Cold candidate matrices are large enough that two identical preview requests
# can put substantial duplicate load on PostgreSQL and Python.  Flights are
# scoped by both the public cache key and the database-owned revision.  The
# registry lock only protects the tiny lookup/insert/remove sections; loaders
# for different keys always run outside it and can proceed concurrently.
_CANDIDATE_MAPPING_FLIGHTS_LOCK = threading.Lock()
_CANDIDATE_MAPPING_FLIGHTS: Dict[Tuple[Any, Optional[int]], Future] = {}


def _as_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    try:
        if value is None or str(value).strip() == "":
            return default
        return int(value)
    except Exception:
        return default


def _subject_id(value: Any) -> Optional[int]:
    sid = _as_int(value)
    if sid:
        return sid
    return SUBJECT_ALIASES.get(str(value or "").strip().lower()) or SUBJECT_ALIASES.get(str(value or "").strip())


def _id12(value: int | str) -> str:
    return str(value).zfill(12)[:12]


def _section_level(value: int | str) -> int:
    sid = _id12(value)
    if sid.endswith("0000"):
        return 2
    if sid.endswith("00"):
        return 3
    return 4


def _section_scope_contains(parent_id: int | str, child_id: int | str) -> bool:
    """Return whether a selected textbook section contains another section."""
    parent = _id12(parent_id)
    child = _id12(child_id)
    level = _section_level(parent)
    prefix_len = 8 if level == 2 else 10 if level == 3 else 12
    return child[:prefix_len] == parent[:prefix_len]


def _parent_section_key(section_id: int, chapter_id: int) -> str:
    sid = _id12(section_id)
    level = _section_level(sid)
    if level == 4:
        return f"sec:{sid[:10]}00"
    if level == 3:
        return f"sec:{sid[:8]}0000"
    return f"ch:{chapter_id}"


def _table_columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    try:
        return {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    except Exception:
        return set()


def _chunked(values: Sequence[Any], size: int = 800) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _ensure_practice_book_item_paper_id(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "learning_practice_book_items")
    if cols and "paper_id" not in cols:
        conn.execute("ALTER TABLE learning_practice_book_items ADD COLUMN paper_id TEXT")
    if cols:
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_practice_book_items_paper_qid
            ON learning_practice_book_items(paper_id, qid)
            """
        )


def _leading_qid(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    if not text:
        return None
    m = re.match(r"^(\d+)", text)
    return m.group(1) if m else text


def _load_books(conn: sqlite3.Connection, subject_id: int, raw_book_ids: Sequence[Any]) -> List[Dict[str, Any]]:
    book_ids = [_as_int(v) for v in raw_book_ids]
    book_ids = [v for v in book_ids if v]
    if not book_ids:
        rows = conn.execute(
            """
            SELECT id, name
            FROM curriculum_textbooks
            WHERE subject_id = ? AND name NOT LIKE ?
            ORDER BY id
            """,
            (subject_id, "%竞赛%"),
        ).fetchall()
    else:
        placeholders = ",".join("?" for _ in book_ids)
        rows = conn.execute(
            f"""
            SELECT id, name
            FROM curriculum_textbooks
            WHERE subject_id = ? AND id IN ({placeholders}) AND name NOT LIKE ?
            ORDER BY id
            """,
            (subject_id, *book_ids, "%竞赛%"),
        ).fetchall()
    return [{"id": int(row["id"]), "name": str(row["name"])} for row in rows]


def _group_books(books: List[Dict[str, Any]], mode: str) -> List[List[Dict[str, Any]]]:
    size = 2 if mode == "two-books" else 1
    groups: List[List[Dict[str, Any]]] = []
    for start in range(0, len(books), size):
        groups.append(books[start : start + size])
    return groups


def _leaf_sections_for_books(conn: sqlite3.Connection, book_ids: Sequence[int]) -> List[Dict[str, Any]]:
    if not book_ids:
        return []
    placeholders = ",".join("?" for _ in book_ids)
    rows = conn.execute(
        f"""
        SELECT
            tb.id AS book_id,
            tb.name AS book_name,
            ch.id AS chapter_id,
            ch.name AS chapter_name,
            COALESCE(ch.order_num, 0) AS chapter_order,
            sec.id AS section_id,
            sec.name AS section_name,
            COALESCE(sec.order_num, 0) AS section_order
        FROM curriculum_textbooks tb
        JOIN curriculum_textbook_chapters ch ON ch.book_id = tb.id
        JOIN curriculum_textbook_sections sec ON sec.chapter_id = ch.id
        WHERE tb.id IN ({placeholders})
        ORDER BY tb.id, chapter_order, ch.id, section_order, sec.id
        """,
        tuple(book_ids),
    ).fetchall()
    all_rows = [dict(row) for row in rows]
    section_ids = {_id12(int(row["section_id"])) for row in all_rows}

    leaves: List[Dict[str, Any]] = []
    for row in all_rows:
        sid = _id12(int(row["section_id"]))
        level = _section_level(sid)
        has_child = False
        if level == 2:
            has_child = any(other.startswith(sid[:8]) and other != sid for other in section_ids)
        elif level == 3:
            has_child = any(other.startswith(sid[:10]) and other != sid for other in section_ids)
        if not has_child:
            leaves.append(row)
    return leaves or all_rows


FIRST_LAYER_RE = re.compile(r"^\s*(\d+)\s*[\.\uff0e]\s*(\d+)")


def _first_layer_key(name: str, section_id: int, chapter_id: int) -> str:
    m = FIRST_LAYER_RE.match(str(name or ""))
    if m:
        return f"ch:{chapter_id}:sec:{m.group(1)}.{m.group(2)}"
    return f"ch:{chapter_id}:sec:{section_id}"


def _first_layer_title(rows: Sequence[Dict[str, Any]]) -> str:
    if not rows:
        return ""
    def score(row: Dict[str, Any]) -> Tuple[int, int]:
        name = str(row.get("section_name") or "")
        parts = re.findall(r"\d+", name.split(" ", 1)[0])
        return (len(parts), len(name))
    best = sorted(rows, key=score)[0]
    return str(best.get("section_name") or "")


def _first_layer_section_groups(sections: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for sec in sections:
        grouped[_first_layer_key(str(sec["section_name"]), int(sec["section_id"]), int(sec["chapter_id"]))].append(sec)

    out: List[Dict[str, Any]] = []
    for key, rows in grouped.items():
        rows = sorted(rows, key=lambda item: (int(item["section_order"]), int(item["section_id"])))
        head = rows[0]
        out.append(
            {
                "group_key": key,
                "book_id": int(head["book_id"]),
                "book_name": str(head["book_name"]),
                "chapter_id": int(head["chapter_id"]),
                "chapter_name": str(head["chapter_name"]),
                "section_ids": [int(row["section_id"]) for row in rows],
                "section_names": [str(row["section_name"]) for row in rows],
                "name": _first_layer_title(rows),
                "order": min(int(row["section_order"]) for row in rows),
            }
        )
    out.sort(key=lambda item: (item["book_id"], item["chapter_id"], item["order"], item["section_ids"][0]))
    return out


def _kp_descendants(conn: sqlite3.Connection, roots: Sequence[int]) -> List[int]:
    roots = [int(v) for v in roots if v]
    if not roots:
        return []
    out: Set[int] = set()
    for chunk in _chunked(roots):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            WITH RECURSIVE kp_tree(id) AS (
                SELECT id FROM curriculum_knowledge_points WHERE id IN ({placeholders})
                UNION
                SELECT kp.id
                FROM curriculum_knowledge_points kp
                JOIN kp_tree parent ON kp.parent_id = parent.id
            )
            SELECT DISTINCT id FROM kp_tree
            """,
            tuple(chunk),
        ).fetchall()
        out.update(int(row["id"]) for row in rows)
    return sorted(out)


def _section_kps(conn: sqlite3.Connection, section_id: int) -> List[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT knowledge_point_id
        FROM curriculum_textbook_section_knowledge_points
        WHERE section_id = ?
        """,
        (section_id,),
    ).fetchall()
    return _kp_descendants(conn, [int(row["knowledge_point_id"]) for row in rows])


def _load_kp_children(conn: sqlite3.Connection, subject_id: int) -> Dict[int, List[int]]:
    rows = conn.execute(
        """
        SELECT id, parent_id
        FROM curriculum_knowledge_points
        WHERE subject_id = ?
        """,
        (subject_id,),
    ).fetchall()
    children: Dict[int, List[int]] = defaultdict(list)
    for row in rows:
        parent = row["parent_id"]
        if parent is not None:
            children[int(parent)].append(int(row["id"]))
    return children


def _descendants_from_children(
    roots: Sequence[int],
    children: Dict[int, List[int]],
    cache: Dict[int, Set[int]],
) -> Set[int]:
    out: Set[int] = set()
    for root in roots:
        rid = int(root)
        if rid not in cache:
            seen: Set[int] = set()
            stack = [rid]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                stack.extend(children.get(cur, []))
            cache[rid] = seen
        out.update(cache[rid])
    return out


def _section_kps_map(
    conn: sqlite3.Connection,
    subject_id: int,
    section_ids: Sequence[int],
) -> Dict[int, List[int]]:
    section_ids = [int(v) for v in section_ids if v]
    if not section_ids:
        return {}
    roots_by_section: Dict[int, List[int]] = defaultdict(list)
    for chunk in _chunked(section_ids, 800):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT section_id, knowledge_point_id
            FROM curriculum_textbook_section_knowledge_points
            WHERE section_id IN ({placeholders})
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            roots_by_section[int(row["section_id"])].append(int(row["knowledge_point_id"]))

    children = _load_kp_children(conn, subject_id)
    desc_cache: Dict[int, Set[int]] = {}
    return {
        sid: sorted(_descendants_from_children(roots, children, desc_cache))
        for sid, roots in roots_by_section.items()
    }


def _practiced_qids(conn: sqlite3.Connection, student_id: Optional[int]) -> Set[str]:
    if not student_id:
        return set()
    qids: Set[str] = set()

    for table, sql in [
        (
            "student_knowledge_question_results",
            "SELECT DISTINCT question_id AS qid FROM analytics_student_knowledge_question_results WHERE student_id=?",
        ),
        (
            "student_question_attempts",
            "SELECT DISTINCT question_id AS qid FROM learning_student_question_attempts WHERE student_id=?",
        ),
    ]:
        try:
            rows = conn.execute(sql, (student_id,)).fetchall()
        except Exception:
            rows = []
        for row in rows:
            qid = _leading_qid(row["qid"])
            if qid:
                qids.add(qid)

    try:
        rows = conn.execute(
            """
            SELECT DISTINCT pbi.qid
            FROM learning_practice_book_items pbi
            JOIN learning_practice_books pb ON pb.id = pbi.book_id
            WHERE pb.student_id = ?
            """,
            (student_id,),
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        qid = _leading_qid(row["qid"])
        if qid:
            qids.add(qid)

    # Student attempts store the source question id used by the imported
    # resource page, while generation candidates use the confirmed formal qid.
    # Keep both forms so historical attempts can actually participate in the
    # "exclude practised questions" coverage calculation.
    try:
        rows = conn.execute(
            """
            WITH attempted_source_qids AS (
                SELECT DISTINCT CAST(question_id AS TEXT) AS source_qid
                FROM learning_student_question_attempts
                WHERE student_id = ?
            )
            SELECT DISTINCT qsi.formal_qid AS qid
            FROM attempted_source_qids a
            JOIN question_bank_upload_staging_items qsi
              ON qsi.source_qid = a.source_qid
             AND qsi.status = 'confirmed'
             AND COALESCE(qsi.formal_qid, '') <> ''
            """,
            (student_id,),
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        qid = _leading_qid(row["qid"])
        if qid:
            qids.add(qid)
    return qids


def _candidate_rows_for_kps(
    conn: sqlite3.Connection,
    subject_id: int,
    kp_ids: Sequence[int],
    practiced: Set[str],
) -> Tuple[List[Dict[str, Any]], int]:
    if not kp_ids:
        return [], 0

    by_qid: Dict[str, Dict[str, Any]] = {}
    for chunk in _chunked([int(v) for v in kp_ids]):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT
                q.qid AS qid,
                COUNT(DISTINCT qkp.knowledge_point_id) AS hit_count,
                MAX(COALESCE(cpq.question_type, '')) AS question_type,
                '' AS difficulty,
                q.canonical_paper_id AS paper_id,
                MIN(COALESCE(cpq.question_order, 9999)) AS question_order,
                MAX(COALESCE(cpq.source_json_path, '')) AS source_json_path,
                MAX(COALESCE(q.canonical_source_qid, '')) AS canonical_source_qid,
                MAX(COALESCE(p.json_path, '')) AS paper_json_path
            FROM question_bank_question_knowledge_points qkp
            JOIN question_bank_questions q
              ON q.id = qkp.question_id
             AND q.status = 'active'
             AND COALESCE(q.canonical_paper_id, '') <> ''
             AND COALESCE(q.canonical_source_qid, '') <> ''
            JOIN question_bank_paper_questions cpq
              ON cpq.question_id = q.id
             AND cpq.paper_id = q.canonical_paper_id
            JOIN question_bank_papers p
              ON p.paper_id = q.canonical_paper_id
            WHERE qkp.knowledge_point_id IN ({placeholders})
              AND p.subject_id = ?
            GROUP BY q.qid, q.canonical_paper_id
            """,
            (*chunk, subject_id),
        ).fetchall()
        for row in rows:
            qid = _leading_qid(row["qid"])
            if not qid:
                continue
            item = by_qid.setdefault(
                qid,
                {
                    "qid": qid,
                    "hit_count": 0,
                    "question_type": normalize_question_type(row["question_type"]),
                    "raw_question_type": row["question_type"],
                    "difficulty": row["difficulty"],
                    "paper_id": str(row["paper_id"] or ""),
                    "question_order": row["question_order"],
                    "_source_json_path": str(row["source_json_path"] or ""),
                    "_canonical_source_qid": str(row["canonical_source_qid"] or ""),
                    "_paper_json_path": str(row["paper_json_path"] or ""),
                },
            )
            item["hit_count"] = max(int(item["hit_count"]), int(row["hit_count"] or 0))

    total = len(by_qid)
    available = [item for qid, item in by_qid.items() if qid not in practiced]
    available.sort(key=lambda x: (-int(x["hit_count"] or 0), int(x["question_order"] or 9999), int(x["qid"]) if str(x["qid"]).isdigit() else 0))
    return available, total


def _query_candidate_map_for_kps(
    conn: sqlite3.Connection,
    subject_id: int,
    kp_ids: Sequence[int],
) -> Dict[int, Dict[str, Dict[str, Any]]]:
    """Batch load paper-bank candidates for many KP ids.

    The preview flow may contain dozens of displayed knowledge leaves. Querying
    each leaf separately is too slow on the real database, so we load the
    kp->qid relation once per generated paper group and aggregate in memory.
    """
    out: Dict[int, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    unique_kps = sorted({int(v) for v in kp_ids if v})
    if not unique_kps:
        return out

    for chunk in _chunked(unique_kps, 500):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT
                qkp.knowledge_point_id AS kp_id,
                q.qid AS qid,
                MAX(COALESCE(cpq.question_type, '')) AS question_type,
                '' AS difficulty,
                q.canonical_paper_id AS paper_id,
                MIN(COALESCE(cpq.question_order, 9999)) AS question_order,
                MAX(COALESCE(cpq.source_json_path, '')) AS source_json_path,
                MAX(COALESCE(q.canonical_source_qid, '')) AS canonical_source_qid,
                MAX(COALESCE(p.json_path, '')) AS paper_json_path
            FROM question_bank_question_knowledge_points qkp
            JOIN question_bank_questions q
              ON q.id = qkp.question_id
             AND q.status = 'active'
             AND COALESCE(q.canonical_paper_id, '') <> ''
             AND COALESCE(q.canonical_source_qid, '') <> ''
            JOIN question_bank_paper_questions cpq
              ON cpq.question_id = q.id
             AND cpq.paper_id = q.canonical_paper_id
            JOIN question_bank_papers p
              ON p.paper_id = q.canonical_paper_id
            WHERE qkp.knowledge_point_id IN ({placeholders})
              AND p.subject_id = ?
            GROUP BY qkp.knowledge_point_id, q.qid, q.canonical_paper_id
            """,
            (*chunk, subject_id),
        ).fetchall()
        for row in rows:
            qid = _leading_qid(row["qid"])
            if not qid:
                continue
            kp_id = int(row["kp_id"])
            out[kp_id][qid] = {
                "qid": qid,
                "hit_count": 1,
                "question_type": normalize_question_type(row["question_type"]),
                "raw_question_type": row["question_type"],
                "difficulty": row["difficulty"],
                "paper_id": str(row["paper_id"] or ""),
                "question_order": row["question_order"],
                "_source_json_path": str(row["source_json_path"] or ""),
                "_canonical_source_qid": str(row["canonical_source_qid"] or ""),
                "_paper_json_path": str(row["paper_json_path"] or ""),
            }
    return out


def _candidate_map_for_kps(
    conn: sqlite3.Connection,
    subject_id: int,
    kp_ids: Sequence[int],
) -> Dict[int, Dict[str, Dict[str, Any]]]:
    """Load a shared knowledge-point -> formal-question mapping.

    The cache is keyed by the database-owned question-bank revision. It never
    contains student practice state, so the same mapping can be reused safely
    by preview, generation, and different students.
    """
    unique_kps = tuple(sorted({int(value) for value in kp_ids if value}))
    if not unique_kps:
        return defaultdict(dict)
    version = candidate_cache_version(conn)
    key = (int(subject_id), unique_kps)
    cached = CANDIDATE_MAPPING_CACHE.get(key, version)
    if cached is not None:
        return cached

    flight_key = (key, version)
    with _CANDIDATE_MAPPING_FLIGHTS_LOCK:
        # Close the race where another loader published after our optimistic
        # cache lookup but before we joined/created the flight.
        cached = CANDIDATE_MAPPING_CACHE.get(key, version)
        if cached is not None:
            return cached
        flight = _CANDIDATE_MAPPING_FLIGHTS.get(flight_key)
        is_loader = flight is None
        if is_loader:
            flight = Future()
            _CANDIDATE_MAPPING_FLIGHTS[flight_key] = flight

    if not is_loader:
        # Future.result propagates the loader's exception to every waiter.
        # A failed flight is removed by the loader, so a later request retries.
        return flight.result()

    try:
        loaded = _query_candidate_map_for_kps(conn, subject_id, unique_kps)
        published = CANDIDATE_MAPPING_CACHE.put(key, version, loaded)
        flight.set_result(published)
        return published
    except BaseException as exc:
        # BaseException is intentional: even cancellation/interrupt must wake
        # every waiter instead of leaving an in-flight key poisoned forever.
        flight.set_exception(exc)
        raise
    finally:
        with _CANDIDATE_MAPPING_FLIGHTS_LOCK:
            if _CANDIDATE_MAPPING_FLIGHTS.get(flight_key) is flight:
                _CANDIDATE_MAPPING_FLIGHTS.pop(flight_key, None)


def _candidate_rows_from_map(
    kp_ids: Sequence[int],
    candidate_map: Dict[int, Dict[str, Dict[str, Any]]],
    practiced: Set[str],
) -> Tuple[List[Dict[str, Any]], int]:
    by_qid: Dict[str, Dict[str, Any]] = {}
    for kp_id in kp_ids:
        for qid, item in candidate_map.get(int(kp_id), {}).items():
            old = by_qid.setdefault(
                qid,
                {
                    "qid": qid,
                    "hit_count": 0,
                    "question_type": normalize_question_type(item.get("question_type") or ""),
                    "raw_question_type": item.get("raw_question_type") or item.get("question_type") or "",
                    "difficulty": item.get("difficulty") or "",
                    "paper_id": str(item.get("paper_id") or ""),
                    "question_order": item.get("question_order") or 9999,
                    "_source_json_path": item.get("_source_json_path") or "",
                    "_canonical_source_qid": item.get("_canonical_source_qid") or "",
                    "_paper_json_path": item.get("_paper_json_path") or "",
                },
            )
            old["hit_count"] = int(old.get("hit_count") or 0) + 1
            old["question_order"] = min(int(old.get("question_order") or 9999), int(item.get("question_order") or 9999))

    total = len(by_qid)
    available = [item for qid, item in by_qid.items() if qid not in practiced]
    available.sort(key=lambda x: (-int(x["hit_count"] or 0), int(x["question_order"] or 9999), int(x["qid"]) if str(x["qid"]).isdigit() else 0))
    return available, total


def _build_raw_units(
    conn: sqlite3.Connection,
    subject_id: int,
    books: Sequence[Dict[str, Any]],
    practiced: Set[str],
    selected_node_uids: Sequence[Any] | None = None,
) -> List[Dict[str, Any]]:
    sections = _leaf_sections_for_books(conn, [int(book["id"]) for book in books])
    section_ids = [int(sec["section_id"]) for sec in sections]
    section_to_kps = _section_kps_map(conn, subject_id, section_ids)
    groups = _first_layer_section_groups(sections)
    selected_book_ids: Set[int] = set()
    selected_chapter_ids: Set[int] = set()
    selected_section_ids: Set[int] = set()
    selected_kp_ids: Set[int] = set()
    for raw_uid in selected_node_uids or []:
        text = str(raw_uid or "").strip()
        prefix, sep, raw_id = text.partition(":")
        value = _as_int(raw_id if sep else text)
        if not value:
            continue
        if prefix == "book":
            selected_book_ids.add(value)
        elif prefix == "ch":
            selected_chapter_ids.add(value)
        elif prefix == "sec":
            selected_section_ids.add(value)
        elif not sep or prefix == "kp":
            selected_kp_ids.add(value)
    unit_kps: Dict[str, List[int]] = {}
    all_kps: Set[int] = set()
    for group in groups:
        kp_set: Set[int] = set()
        for section_id in group["section_ids"]:
            kp_set.update(section_to_kps.get(int(section_id), []))
        kp_ids = sorted(kp_set)
        if selected_node_uids:
            matches_scope = (
                int(group["book_id"]) in selected_book_ids
                or int(group["chapter_id"]) in selected_chapter_ids
                or any(
                    _section_scope_contains(selected_id, group_section_id)
                    for selected_id in selected_section_ids
                    for group_section_id in group["section_ids"]
                )
                or bool(set(kp_ids) & selected_kp_ids)
            )
            if not matches_scope:
                continue
        unit_kps[str(group["group_key"])] = kp_ids
        all_kps.update(kp_ids)

    groups = [group for group in groups if str(group["group_key"]) in unit_kps]

    candidate_map = _candidate_map_for_kps(conn, subject_id, sorted(all_kps))

    units: List[Dict[str, Any]] = []
    for group in groups:
        kp_ids = unit_kps.get(str(group["group_key"]), [])
        candidates, total_candidates = _candidate_rows_from_map(kp_ids, candidate_map, practiced)
        units.append(
            {
                "unit_id": str(group["group_key"]),
                "name": str(group["name"]),
                "book_id": int(group["book_id"]),
                "book_name": str(group["book_name"]),
                "chapter_id": int(group["chapter_id"]),
                "chapter_name": str(group["chapter_name"]),
                "parent_key": f"ch:{int(group['chapter_id'])}",
                "knowledge_point_ids": kp_ids,
                "section_ids": list(group["section_ids"]),
                "candidates": candidates,
                "candidate_qids": {row["qid"] for row in candidates},
                "total_question_count": total_candidates,
                "available_question_count": len(candidates),
                "merged": False,
                "children": list(group["section_names"]),
                "merge_score": None,
                "slot_count": 1,
            }
        )
    return units


def _merge_similarity(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    qa = set(a.get("candidate_qids") or set())
    qb = set(b.get("candidate_qids") or set())
    if not qa and not qb:
        overlap = 0.0
    else:
        overlap = len(qa & qb) / max(1, min(len(qa), len(qb)))
    same_chapter = 1.0 if a.get("chapter_id") == b.get("chapter_id") else 0.0
    return round(0.75 * overlap + 0.25 * same_chapter, 4)


def _merge_units(a: Dict[str, Any], b: Dict[str, Any], score: float) -> Dict[str, Any]:
    candidates_by_qid: Dict[str, Dict[str, Any]] = {}
    for item in list(a.get("candidates") or []) + list(b.get("candidates") or []):
        qid = str(item["qid"])
        old = candidates_by_qid.get(qid)
        if not old or int(item.get("hit_count") or 0) > int(old.get("hit_count") or 0):
            candidates_by_qid[qid] = item
    candidates = list(candidates_by_qid.values())
    candidates.sort(key=lambda x: (-int(x["hit_count"] or 0), int(x.get("question_order") or 9999), int(x["qid"]) if str(x["qid"]).isdigit() else 0))
    names = list(a.get("children") or [a.get("name")]) + list(b.get("children") or [b.get("name")])
    return {
        "unit_id": f"merge:{a['unit_id']}+{b['unit_id']}",
        "name": " + ".join(names),
        "book_id": a.get("book_id"),
        "book_name": a.get("book_name"),
        "chapter_id": a.get("chapter_id"),
        "chapter_name": a.get("chapter_name"),
        "parent_key": a.get("parent_key"),
        "knowledge_point_ids": sorted(set(a.get("knowledge_point_ids") or []) | set(b.get("knowledge_point_ids") or [])),
        "section_ids": sorted(set(a.get("section_ids") or []) | set(b.get("section_ids") or [])),
        "candidates": candidates,
        "candidate_qids": set(candidates_by_qid),
        "total_question_count": int(a.get("total_question_count") or 0) + int(b.get("total_question_count") or 0),
        "available_question_count": len(candidates),
        "merged": True,
        "children": names,
        "merge_score": score,
        "slot_count": 1,
    }


def _compress_units(raw_units: List[Dict[str, Any]], target_count: int) -> List[Dict[str, Any]]:
    units = list(raw_units)
    while len(units) > target_count:
        best: Optional[Tuple[float, int, int, float]] = None
        for parent_key in sorted({str(u.get("parent_key")) for u in units}):
            idxs = [i for i, unit in enumerate(units) if str(unit.get("parent_key")) == parent_key]
            if len(idxs) < 2:
                continue
            for pos, i in enumerate(idxs):
                for j in idxs[pos + 1 :]:
                    a, b = units[i], units[j]
                    if not set(a.get("candidate_qids") or set()) and not set(b.get("candidate_qids") or set()):
                        continue
                    sim = _merge_similarity(a, b)
                    importance_penalty = 1.0 / (1.0 + math.log1p((a.get("total_question_count") or 0) + (b.get("total_question_count") or 0)))
                    score = sim + 0.15 * importance_penalty
                    if best is None or score > best[0]:
                        best = (score, i, j, sim)
        if best is None:
            break
        _, i, j, sim = best
        a, b = units[i], units[j]
        merged = _merge_units(a, b, sim)
        for idx in sorted([i, j], reverse=True):
            units.pop(idx)
        units.append(merged)

    units.sort(
        key=lambda unit: (
            int(unit.get("book_id") or 0),
            int(unit.get("chapter_id") or 0),
            min(unit.get("section_ids") or [0]),
        )
    )
    return units


def _allocate_slots(units: List[Dict[str, Any]], question_count: int) -> None:
    for unit in units:
        unit["slot_count"] = 1 if unit.get("available_question_count", 0) > 0 else 0
    used = sum(int(unit["slot_count"]) for unit in units)
    remaining = max(0, question_count - used)
    ranked = sorted(units, key=lambda x: (int(x.get("total_question_count") or 0), int(x.get("available_question_count") or 0)), reverse=True)
    idx = 0
    while remaining > 0 and ranked:
        unit = ranked[idx % len(ranked)]
        if int(unit.get("slot_count") or 0) < int(unit.get("available_question_count") or 0):
            unit["slot_count"] = int(unit.get("slot_count") or 0) + 1
            remaining -= 1
        idx += 1
        if idx > len(ranked) * max(1, question_count):
            break


def _candidate_matches_type(candidate: Dict[str, Any], target_type: Optional[str]) -> bool:
    if not target_type or target_type == "未限定":
        return True
    return normalize_question_type(candidate.get("question_type")) == normalize_question_type(target_type)


def _take_candidate_from_unit(
    unit: Dict[str, Any],
    seen: Set[str],
    target_type: Optional[str],
) -> Optional[Dict[str, Any]]:
    candidates = unit.get("candidates") or []
    for idx, candidate in enumerate(candidates):
        qid = str(candidate.get("qid") or "")
        if not qid or qid in seen:
            continue
        if not _candidate_matches_type(candidate, target_type):
            continue
        candidates.pop(idx)
        seen.add(qid)
        return candidate
    return None


def _selected_question_payload(unit: Dict[str, Any], candidate: Dict[str, Any]) -> Dict[str, Any]:
    qtype = normalize_question_type(candidate.get("question_type") or candidate.get("raw_question_type") or "")
    return {
        "qid": str(candidate.get("qid") or ""),
        "unit_id": unit["unit_id"],
        "unit_name": unit["name"],
        "book_id": str(unit.get("book_id") or ""),
        "book_name": str(unit.get("book_name") or ""),
        "knowledge_point_ids": unit.get("knowledge_point_ids") or [],
        "merged": bool(unit.get("merged")),
        "merge_score": unit.get("merge_score"),
        "question_type": qtype,
        "raw_question_type": candidate.get("raw_question_type") or candidate.get("question_type") or "",
        "question_order": candidate.get("question_order") or 9999,
        "_source_json_path": candidate.get("_source_json_path") or "",
        "_canonical_source_qid": candidate.get("_canonical_source_qid") or "",
        "_paper_json_path": candidate.get("_paper_json_path") or "",
    }


def _select_questions(
    units: List[Dict[str, Any]],
    question_count: int,
    question_type_sequence: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """按卷型题型顺序选题。

    - 数学地区卷型会传入固定题型序列，例如北京卷：10单选+5填空+6解答；
    - 先尊重测试单元 slot_count，保证覆盖；
    - 如果某一题型在当前 slot_count 内不足，会放宽单元配额继续找同题型；
    - 如果题库确实没有该题型，才兜底用其他题型，避免整套卷无法生成。
    """
    selected: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    if question_type_sequence:
        sequence = [normalize_question_type(item) for item in question_type_sequence][:question_count]
    else:
        sequence = ["未限定"] * question_count
    if len(sequence) < question_count:
        sequence.extend(["未限定"] * (question_count - len(sequence)))

    remaining_slots: Dict[str, int] = {
        str(unit.get("unit_id")): max(0, int(unit.get("slot_count") or 0))
        for unit in units
    }

    # Build immutable-order queues once. The old implementation recomputed the
    # number of unseen candidates by scanning every unit's full candidate list
    # inside Python's sort comparator for every question slot. With six books
    # this repeated tens of thousands of scans over candidate pools containing
    # tens of thousands of rows. Reverse qid references keep the counts exact
    # while making the comparator O(1).
    all_queues: Dict[str, deque[Dict[str, Any]]] = {}
    type_queues: Dict[str, Dict[str, deque[Dict[str, Any]]]] = {}
    remaining_all: Dict[str, Set[str]] = {}
    remaining_by_type: Dict[str, Dict[str, Set[str]]] = {}
    qid_references: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for unit in units:
        uid = str(unit.get("unit_id"))
        all_queue: deque[Dict[str, Any]] = deque()
        queues_for_type: Dict[str, deque[Dict[str, Any]]] = defaultdict(deque)
        all_qids: Set[str] = set()
        qids_for_type: Dict[str, Set[str]] = defaultdict(set)
        for candidate in unit.get("candidates") or []:
            qid = str(candidate.get("qid") or "")
            if not qid or qid in all_qids:
                continue
            qtype = normalize_question_type(
                candidate.get("question_type") or candidate.get("raw_question_type") or ""
            )
            all_queue.append(candidate)
            queues_for_type[qtype].append(candidate)
            all_qids.add(qid)
            qids_for_type[qtype].add(qid)
            qid_references[qid].append((uid, qtype))
        all_queues[uid] = all_queue
        type_queues[uid] = dict(queues_for_type)
        remaining_all[uid] = all_qids
        remaining_by_type[uid] = dict(qids_for_type)

    def invalidate_qid(qid: str) -> None:
        for ref_uid, ref_type in qid_references.pop(qid, []):
            remaining_all.get(ref_uid, set()).discard(qid)
            remaining_by_type.get(ref_uid, {}).get(ref_type, set()).discard(qid)

    def take_candidate(unit: Dict[str, Any], target_type: Optional[str]) -> Optional[Dict[str, Any]]:
        uid = str(unit.get("unit_id"))
        normalized_target = normalize_question_type(target_type) if target_type else "未限定"
        queue = (
            all_queues.get(uid)
            if normalized_target == "未限定"
            else type_queues.get(uid, {}).get(normalized_target)
        )
        if not queue:
            return None
        allowed = (
            remaining_all.get(uid, set())
            if normalized_target == "未限定"
            else remaining_by_type.get(uid, {}).get(normalized_target, set())
        )
        while queue:
            candidate = queue.popleft()
            qid = str(candidate.get("qid") or "")
            if not qid or qid not in allowed or qid in seen:
                continue
            seen.add(qid)
            invalidate_qid(qid)
            return candidate
        return None

    def unit_sort_key(unit: Dict[str, Any], target_type: Optional[str], *, relaxed: bool = False) -> Tuple[int, int, int, int, int, str]:
        uid = str(unit.get("unit_id"))
        normalized_target = normalize_question_type(target_type) if target_type else "未限定"
        type_available = (
            len(remaining_all.get(uid, set()))
            if normalized_target == "未限定"
            else len(remaining_by_type.get(uid, {}).get(normalized_target, set()))
        )
        total_available = len(remaining_all.get(uid, set()))
        return (
            0 if (relaxed or remaining_slots.get(uid, 0) > 0) else 1,
            -type_available,
            -remaining_slots.get(uid, 0),
            -int(unit.get("slot_count") or 0),
            -total_available,
            str(unit.get("unit_id") or ""),
        )

    for target_type in sequence:
        picked: Optional[Dict[str, Any]] = None
        picked_unit: Optional[Dict[str, Any]] = None

        # 第一轮：严格按目标题型，并优先不超过单元配额。
        for unit in sorted(units, key=lambda u: unit_sort_key(u, target_type, relaxed=False)):
            if remaining_slots.get(str(unit.get("unit_id")), 0) <= 0:
                continue
            candidate = take_candidate(unit, target_type)
            if candidate:
                picked = candidate
                picked_unit = unit
                break

        # 第二轮：仍然按目标题型，但允许超过单元配额，保证地区题型结构。
        if picked is None:
            for unit in sorted(units, key=lambda u: unit_sort_key(u, target_type, relaxed=True)):
                candidate = take_candidate(unit, target_type)
                if candidate:
                    picked = candidate
                    picked_unit = unit
                    break

        # 第三轮：如果该题型确实不足，兜底拿任意题，避免空题位。
        if picked is None:
            for unit in sorted(units, key=lambda u: unit_sort_key(u, None, relaxed=True)):
                candidate = take_candidate(unit, None)
                if candidate:
                    picked = candidate
                    picked_unit = unit
                    break

        if picked is None or picked_unit is None:
            break

        uid = str(picked_unit.get("unit_id"))
        if remaining_slots.get(uid, 0) > 0:
            remaining_slots[uid] -= 1
        selected.append(_selected_question_payload(picked_unit, picked))
        if len(selected) >= question_count:
            break

    return selected[:question_count]

def _summarize_unit(unit: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "unit_id": unit["unit_id"],
        "name": unit["name"],
        "chapter": unit.get("chapter_name"),
        "book": unit.get("book_name"),
        "knowledge_point_ids": [str(v) for v in unit.get("knowledge_point_ids") or []],
        "section_ids": [str(v) for v in unit.get("section_ids") or []],
        "merged": bool(unit.get("merged")),
        "merge_score": unit.get("merge_score"),
        "children": unit.get("children") or [],
        "total_question_count": int(unit.get("total_question_count") or 0),
        "available_question_count": int(unit.get("available_question_count") or 0),
        "slot_count": int(unit.get("slot_count") or 0),
    }


def _build_preview_legacy(data: Dict[str, Any]) -> Dict[str, Any]:
    subject_id = _subject_id(data.get("subject") or data.get("subject_id") or 82) or 82
    student_id = _as_int(data.get("student_id"))
    mode = str(data.get("test_mode") or data.get("testMode") or "one-book")
    question_count = max(1, min(50, _as_int(data.get("questions_per_paper") or data.get("questionsPerPaper"), 19) or 19))
    exclude_practiced = bool(data.get("exclude_practiced", data.get("excludePracticed", True)))
    raw_book_ids = data.get("book_ids") or data.get("bookIds") or []

    conn = get_db()
    books = _load_books(conn, subject_id, raw_book_ids)
    practiced = _practiced_qids(conn, student_id) if exclude_practiced else set()
    paper_units: List[Dict[str, Any]] = []

    for group_index, group in enumerate(_group_books(books, mode), start=1):
        raw_units = _build_raw_units(
            conn,
            subject_id,
            group,
            practiced,
            data.get("kp_uids") or data.get("kpUids") or [],
        )
        compressed = _compress_units(raw_units, question_count)
        _allocate_slots(compressed, question_count)
        selected = _select_questions(compressed, question_count)
        uncovered = [unit for unit in compressed if int(unit.get("slot_count") or 0) <= 0 or int(unit.get("available_question_count") or 0) <= 0]
        merge_groups = [unit for unit in compressed if unit.get("merged")]
        title_books = " + ".join(book["name"] for book in group)
        title = f"{title_books}{'简版' if mode == 'two-books' else ''}掌握测试"
        paper_units.append(
            {
                "key": "-".join(str(book["id"]) for book in group),
                "title": title,
                "book_ids": [str(book["id"]) for book in group],
                "books": [{"id": str(book["id"]), "name": book["name"]} for book in group],
                "leaf_count": len(raw_units),
                "unit_count": len(compressed),
                "merge_groups": len(merge_groups),
                "uncovered": len(uncovered),
                "available": sum(int(unit.get("available_question_count") or 0) for unit in compressed),
                "status": "可以生成" if len(selected) >= question_count else "题量不足",
                "question_count": question_count,
                "selected_count": len(selected),
                "test_units": [_summarize_unit(unit) for unit in compressed],
                "merge_preview": [_summarize_unit(unit) for unit in merge_groups[:20]],
                "selected_questions": selected,
                "order": group_index,
            }
        )

    return {
        "subject_id": subject_id,
        "test_mode": mode,
        "questions_per_paper": question_count,
        "exclude_practiced": exclude_practiced,
        "books": [{"id": str(book["id"]), "name": book["name"]} for book in books],
        "summary": {
            "book_count": len(books),
            "paper_count": len(paper_units),
            "total_slots": len(paper_units) * question_count,
            "total_leaf_count": sum(int(unit["leaf_count"]) for unit in paper_units),
            "total_uncovered": sum(int(unit["uncovered"]) for unit in paper_units),
        },
        "paper_units": paper_units,
    }


def _paper_count_for_mode_v2(books: Sequence[Dict[str, Any]], mode: str) -> int:
    if not books:
        return 0
    if mode == "two-books":
        return math.ceil(len(books) / 2)
    return len(books)


def _split_selected_questions_v2(
    selected: Sequence[Dict[str, Any]],
    paper_count: int,
    question_count: int,
) -> List[List[Dict[str, Any]]]:
    chunks: List[List[Dict[str, Any]]] = []
    for index in range(max(0, paper_count)):
        start = index * question_count
        chunks.append(list(selected[start : start + question_count]))
    return chunks


def _preview_candidate_inventory(units: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Count unique selectable qids by normalized question type."""
    qid_types: Dict[str, str] = {}
    for unit in units:
        for candidate in unit.get("candidates") or []:
            qid = str(candidate.get("qid") or "")
            if not qid or qid in qid_types:
                continue
            qid_types[qid] = normalize_question_type(
                candidate.get("question_type") or candidate.get("raw_question_type") or ""
            )
    counts: Dict[str, int] = defaultdict(int)
    for qtype in qid_types.values():
        counts[qtype] += 1
    return dict(counts)


def _preview_paper_feasibility(
    *,
    books: Sequence[Dict[str, Any]],
    mode: str,
    compressed: Sequence[Dict[str, Any]],
    raw_units: Sequence[Dict[str, Any]],
    paper_count: int,
    question_count: int,
    paper_format: Dict[str, Any],
    enforce_type_structure: bool,
    per_paper_type_sequence: Sequence[str],
) -> List[Dict[str, Any]]:
    """Build coverage/count feasibility without choosing concrete qids."""
    remaining_by_type = _preview_candidate_inventory(compressed)
    book_groups = _group_books(list(books), mode)
    paper_units: List[Dict[str, Any]] = []

    def fallback_type() -> Optional[str]:
        available = [
            (qtype, count)
            for qtype, count in remaining_by_type.items()
            if int(count or 0) > 0
        ]
        if not available:
            return None
        available.sort(key=lambda item: (-int(item[1]), question_type_rank(item[0]), item[0]))
        return available[0][0]

    for paper_index in range(1, paper_count + 1):
        available_before = sum(max(0, int(value or 0)) for value in remaining_by_type.values())
        distribution: List[str] = []
        format_ok = True
        for raw_target in per_paper_type_sequence[:question_count]:
            target = normalize_question_type(raw_target)
            picked_type: Optional[str] = None
            if target != "未限定" and int(remaining_by_type.get(target) or 0) > 0:
                picked_type = target
            else:
                picked_type = fallback_type()
                if target != "未限定":
                    format_ok = False
            if not picked_type:
                break
            remaining_by_type[picked_type] = int(remaining_by_type.get(picked_type) or 0) - 1
            distribution.append(picked_type)

        selected_count = len(distribution)
        if selected_count < question_count:
            format_ok = False

        group = book_groups[paper_index - 1] if paper_index - 1 < len(book_groups) else list(books)
        group_ids = {int(book["id"]) for book in group}
        group_units = [unit for unit in compressed if int(unit.get("book_id") or 0) in group_ids]
        group_raw_units = [unit for unit in raw_units if int(unit.get("book_id") or 0) in group_ids]
        group_uncovered = [
            unit
            for unit in group_units
            if int(unit.get("slot_count") or 0) <= 0 or int(unit.get("available_question_count") or 0) <= 0
        ]
        group_merges = [unit for unit in group_units if unit.get("merged")]
        paper_units.append(
            {
                "key": f"paper-{paper_index}",
                "title": f"{paper_format.get('region_label') or '掌握测试'}第{paper_index}套",
                "book_ids": [str(book["id"]) for book in group],
                "books": [{"id": str(book["id"]), "name": book["name"]} for book in group],
                "leaf_count": len(group_raw_units),
                "unit_count": len(group_units),
                "merge_groups": len(group_merges),
                "uncovered": len(group_uncovered),
                "available": available_before,
                "status": "可以生成" if selected_count >= question_count else "题量不足",
                "format_ok": format_ok if enforce_type_structure else selected_count >= question_count,
                "format_status": (
                    "题量已补足（未干预题型结构）"
                    if selected_count >= question_count and not enforce_type_structure
                    else (
                        "题型结构匹配"
                        if format_ok
                        else ("题量不足" if selected_count < question_count else "题型结构不足")
                    )
                ),
                "region_rule": paper_format.get("region_rule"),
                "region_label": paper_format.get("region_label"),
                "question_type_quota": list(paper_format.get("type_counts") or []) if enforce_type_structure else [],
                "question_type_distribution": question_type_counts(distribution),
                "question_type_order": list(per_paper_type_sequence) if enforce_type_structure else [],
                "question_count": question_count,
                "selected_count": selected_count,
                "test_units": [_summarize_unit(unit) for unit in group_units],
                "merge_preview": [_summarize_unit(unit) for unit in group_merges],
                "order": paper_index,
            }
        )
    return paper_units


def _build_plan(data: Dict[str, Any], *, materialize_questions: bool) -> Dict[str, Any]:
    """Build mastery-test preview with global quota allocation and regional paper format.

    对数学学科，题量不再由前端自由输入，而由 region_rule 决定：
    北京、全国1、全国2、上海、天津分别使用固定的题型数量与排列顺序。
    """
    subject_id = _subject_id(data.get("subject") or data.get("subject_id") or 82) or 82
    student_id = _as_int(data.get("student_id"))
    mode = str(data.get("test_mode") or data.get("testMode") or "one-book")
    requested_question_count = max(1, min(50, _as_int(data.get("questions_per_paper") or data.get("questionsPerPaper"), 19) or 19))
    paper_format = build_paper_format(
        subject_id=subject_id,
        region_rule=data.get("region_rule") or data.get("regionRule") or data.get("exam_region") or data.get("examRegion") or "national1",
        fallback_questions=requested_question_count,
    )
    use_region_format = bool(data.get("enforce_question_type_structure", True))
    # 数学卷型可以严格按题型配额预检；物化生公开卷型与本地题库对综合题
    # 的拆分粒度不同，只使用地区题量与参考结构，不因某一题型不足误判失败。
    enforce_type_structure = use_region_format and bool(paper_format.get("strict_format"))
    question_count = (
        int(paper_format.get("total_questions") or requested_question_count)
        if use_region_format else requested_question_count
    )
    per_paper_type_sequence = (
        list(paper_format.get("type_sequence") or ["未限定"] * question_count)
        if enforce_type_structure else ["未限定"] * question_count
    )
    exclude_practiced = bool(data.get("exclude_practiced", data.get("excludePracticed", True)))
    raw_book_ids = data.get("book_ids") or data.get("bookIds") or []

    conn = get_db()
    books = _load_books(conn, subject_id, raw_book_ids)
    practiced = _practiced_qids(conn, student_id) if exclude_practiced else set()

    paper_count = _paper_count_for_mode_v2(books, mode)
    total_question_slots = paper_count * question_count
    raw_units = _build_raw_units(
        conn,
        subject_id,
        books,
        practiced,
        data.get("kp_uids") or data.get("kpUids") or [],
    )
    compressed = _compress_units(raw_units, total_question_slots)
    _allocate_slots(compressed, total_question_slots)

    uncovered_all = [
        unit
        for unit in compressed
        if int(unit.get("slot_count") or 0) <= 0 or int(unit.get("available_question_count") or 0) <= 0
    ]
    merge_groups_all = [unit for unit in compressed if unit.get("merged")]

    if not materialize_questions:
        paper_units = _preview_paper_feasibility(
            books=books,
            mode=mode,
            compressed=compressed,
            raw_units=raw_units,
            paper_count=paper_count,
            question_count=question_count,
            paper_format=paper_format,
            enforce_type_structure=enforce_type_structure,
            per_paper_type_sequence=per_paper_type_sequence,
        )
        return {
            "subject_id": subject_id,
            "test_mode": mode,
            "preview_kind": "coverage_feasibility",
            "region_rule": paper_format.get("region_rule"),
            "region_label": paper_format.get("region_label"),
            "paper_format": {**paper_format, "brief": format_brief(paper_format)},
            "questions_per_paper": question_count,
            "exclude_practiced": exclude_practiced,
            "books": [{"id": str(book["id"]), "name": book["name"]} for book in books],
            "summary": {
                "book_count": len(books),
                "paper_count": paper_count,
                "total_slots": total_question_slots,
                "total_leaf_count": len(raw_units),
                "total_unit_count": len(compressed),
                "total_merge_groups": len(merge_groups_all),
                "total_uncovered": len(uncovered_all),
                "selected_count": sum(int(paper.get("selected_count") or 0) for paper in paper_units),
                "paper_format_brief": format_brief(paper_format),
            },
            "global_merge_preview": [_summarize_unit(unit) for unit in merge_groups_all[:40]],
            "paper_units": paper_units,
        }

    selected_all = _select_questions(
        compressed,
        total_question_slots,
        question_type_sequence=per_paper_type_sequence * max(1, paper_count),
    )
    if not enforce_type_structure:
        from app.algorithms.paper_generation import _hydrate_candidate_metadata
        _hydrate_candidate_metadata(selected_all)
        for item in selected_all:
            item.pop("_source_json_path", None)
            item.pop("_canonical_source_qid", None)
            item.pop("_paper_json_path", None)
    unit_by_id = {str(unit["unit_id"]): unit for unit in compressed}
    books_by_id = {str(book["id"]): book for book in books}

    paper_units: List[Dict[str, Any]] = []
    for paper_index, selected in enumerate(_split_selected_questions_v2(selected_all, paper_count, question_count), start=1):
        selected_unit_ids = {str(item.get("unit_id") or "") for item in selected if item.get("unit_id")}
        selected_units = [unit_by_id[uid] for uid in selected_unit_ids if uid in unit_by_id]

        selected_book_ids: List[str] = []
        for item in selected:
            bid = str(item.get("book_id") or "")
            if bid and bid not in selected_book_ids:
                selected_book_ids.append(bid)
        paper_books = [books_by_id[bid] for bid in selected_book_ids if bid in books_by_id] or books

        type_distribution = question_type_counts([item.get("question_type") for item in selected])
        expected_distribution = question_type_counts(per_paper_type_sequence) if enforce_type_structure else {}
        format_ok = len(selected) >= question_count and (
            not enforce_type_structure or type_distribution == expected_distribution
        )
        paper_units.append(
            {
                "key": f"paper-{paper_index}",
                "title": f"{paper_format.get('region_label') or '掌握测试'}第{paper_index}套",
                "book_ids": [str(book["id"]) for book in paper_books],
                "books": [{"id": str(book["id"]), "name": book["name"]} for book in paper_books],
                "leaf_count": len(selected_units),
                "unit_count": len(selected_units),
                "merge_groups": sum(1 for unit in selected_units if unit.get("merged")),
                "uncovered": 0,
                "available": sum(int(unit.get("available_question_count") or 0) for unit in selected_units),
                "status": "可以生成" if len(selected) >= question_count else "题量不足",
                "format_ok": format_ok,
                "format_status": (
                    "题量已补足（未干预题型结构）"
                    if format_ok and not enforce_type_structure
                    else ("题型结构匹配" if format_ok else "题量不足")
                ),
                "region_rule": paper_format.get("region_rule"),
                "region_label": paper_format.get("region_label"),
                "question_type_quota": list(paper_format.get("type_counts") or []) if enforce_type_structure else [],
                "question_type_distribution": type_distribution,
                "question_type_order": per_paper_type_sequence if enforce_type_structure else [],
                "question_count": question_count,
                "selected_count": len(selected),
                "test_units": [_summarize_unit(unit) for unit in selected_units],
                "merge_preview": [_summarize_unit(unit) for unit in selected_units if unit.get("merged")],
                "selected_questions": selected,
                "order": paper_index,
            }
        )

    return {
        "subject_id": subject_id,
        "test_mode": mode,
        "region_rule": paper_format.get("region_rule"),
        "region_label": paper_format.get("region_label"),
        "paper_format": {
            **paper_format,
            "brief": format_brief(paper_format),
        },
        "questions_per_paper": question_count,
        "exclude_practiced": exclude_practiced,
        "books": [{"id": str(book["id"]), "name": book["name"]} for book in books],
        "summary": {
            "book_count": len(books),
            "paper_count": paper_count,
            "total_slots": total_question_slots,
            "total_leaf_count": len(raw_units),
            "total_unit_count": len(compressed),
            "total_merge_groups": len(merge_groups_all),
            "total_uncovered": len(uncovered_all),
            "selected_count": len(selected_all),
            "paper_format_brief": format_brief(paper_format),
        },
        "global_merge_preview": [_summarize_unit(unit) for unit in merge_groups_all[:40]],
        "paper_units": paper_units,
    }





def build_mastery_test_preview(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return coverage/count feasibility without selecting concrete qids."""
    return _build_plan(data or {}, materialize_questions=False)


def build_mastery_test_selection(data: Dict[str, Any]) -> Dict[str, Any]:
    """Materialize concrete qids for generation or an internal fallback."""
    return _build_plan(data or {}, materialize_questions=True)


def generate_mastery_test_books(data: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """生成掌握测试并写入练习本。返回 (payload, http_status)。"""
    data = data or {}
    student_id = _as_int(data.get("student_id"))
    if not student_id:
        return {"ok": False, "error": "missing_student_id"}, 400

    preview = build_mastery_test_selection(data)
    bad_format = [paper for paper in preview.get("paper_units") or [] if not paper.get("format_ok")]
    if bad_format:
        return {
            "ok": False,
            "error": "question_type_format_insufficient",
            "detail": "当前题库无法严格满足所选地区卷型的题型数量，未写入练习本。请先查看预检结果或补充对应题型题目。",
            "data": {"preview": preview},
        }, 409

    conn = get_db()
    _ensure_practice_book_item_paper_id(conn)
    pb_cols = _table_columns(conn, "learning_practice_books")
    pbi_cols = _table_columns(conn, "learning_practice_book_items")
    has_item_paper_id = "paper_id" in pbi_cols
    created: List[Dict[str, Any]] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for paper in preview["paper_units"]:
        selected = paper.get("selected_questions") or []
        if not selected:
            continue
        subject_name = "数学" if int(preview["subject_id"]) == 82 else str(preview["subject_id"])
        fields = ["student_id", "category", "subject", "term", "name", "source", "status", "created_at"]
        values: List[Any] = [
            student_id,
            "AI练习题",
            subject_name,
            "",
            paper["title"],
            "AI掌握测试",
            "未复习",
            now,
        ]
        if "term_no" in pb_cols:
            fields.append("term_no")
            values.append(None)
        placeholders = ",".join("?" for _ in fields)
        cur = conn.execute(
            f"INSERT INTO learning_practice_books ({','.join(fields)}) VALUES ({placeholders})",
            values,
        )
        book_id = int(cur.lastrowid)
        for index, item in enumerate(selected, start=1):
            if has_item_paper_id:
                conn.execute(
                    """
                    INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        book_id,
                        index,
                        str(item["qid"]),
                        normalize_question_type(item.get("question_type")),
                        "AI掌握测试",
                        str(item.get("paper_id") or ""),
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (book_id, index, str(item["qid"]), normalize_question_type(item.get("question_type")), "AI掌握测试"),
                )
        created.append(
            {
                "book_id": book_id,
                "title": paper["title"],
                "qids": [str(item["qid"]) for item in selected],
                "question_count": len(selected),
                "paper_key": paper["key"],
            }
        )

    if not data.get("_defer_commit"):
        conn.commit()
    return {"ok": True, "data": {"created_books": created, "preview": preview}}, 200
