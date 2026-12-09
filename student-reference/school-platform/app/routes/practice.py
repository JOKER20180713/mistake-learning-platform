# app/routes/practice.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, jsonify, request

from ..db import get_db
from app.services.ailearning.training_writer import (
    PracticeBookWriteError,
    select_knowledge_point_items,
    write_practice_book,
)

bp = Blueprint("practice", __name__)


def _id12(n: int | str) -> str:
    s = str(n)
    return s.zfill(12)[:12]


def _sec_level(id12: str) -> int:
    s = _id12(id12)
    if s.endswith("0000"):
        return 2
    if s.endswith("00"):
        return 3
    return 4


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    for row in conn.execute("PRAGMA database_list").fetchall():
        schema = str(row[1])
        if not schema.replace("_", "").isalnum():
            continue
        found = conn.execute(
            f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        if found:
            return True
    return False


def _has_cols(conn: sqlite3.Connection, table: str, cols: List[str]) -> bool:
    try:
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        names = {row["name"] for row in info}
        return all(c in names for c in cols)
    except Exception:
        return False


KP_Q_LIST_TABLE = "analytics_student_knowledge_question_results"
KP_Q_COLS_REQUIRED = ["student_id", "knowledge_point_id", "question_id"]
KP_Q_COL_SCORE = "score"
KP_Q_COL_UPDATED = "last_updated"

PRACTICE_TABLE_CANDIDATES = [
    ("student_practice", "student_id", "section_id", "qid", "correct", "done_at"),
    ("student_question_logs", "student_id", "section_id", "question_id", "is_right", "done_at"),
    ("student_answers", "student_id", "section_id", "qid", "is_correct", "submit_time"),
    ("practice_logs", "student_id", "section_id", "qid", "correct", "ts"),
]

SECTION_Q_MAP_CANDIDATES = [
    ("section_question_map", "section_id", "qid"),
    ("question_textbook_sections", "section_id", "question_id"),
]


def _kp_prefix_for_node(node_id: str) -> Optional[str]:
    if node_id.startswith("ch:"):
        ch12 = _id12(node_id.split(":", 1)[1])
        return ch12[:6]
    if node_id.startswith("sec:"):
        sid = _id12(node_id.split(":", 1)[1])
        lvl = _sec_level(sid)
        if lvl == 2:
            return sid[:8]
        if lvl == 3:
            return sid[:10]
        return sid[:12]
    return None


def _find_practice_table(conn: sqlite3.Connection) -> Optional[Tuple[str, str, str, str, Optional[str], Optional[str]]]:
    for t, c_stu, c_sec, c_q, c_ok, c_ts in PRACTICE_TABLE_CANDIDATES:
        if _table_exists(conn, t) and _has_cols(conn, t, [c_stu, c_q]):
            return (
                t,
                c_stu,
                c_sec,
                c_q,
                (c_ok if _has_cols(conn, t, [c_ok]) else None),
                (c_ts if _has_cols(conn, t, [c_ts]) else None),
            )
    return None


def _find_sec_q_map(conn: sqlite3.Connection) -> Optional[Tuple[str, str, str]]:
    for t, c_sec, c_q in SECTION_Q_MAP_CANDIDATES:
        if _table_exists(conn, t) and _has_cols(conn, t, [c_sec, c_q]):
            return t, c_sec, c_q
    return None


def _score_to_correct(sc: Any) -> Optional[bool]:
    if sc is None:
        return None
    try:
        v = float(sc)
        if v == 1.0:
            return True
        if v == 0.0:
            return False
    except Exception:
        pass
    return None


def _book_like_prefix(book_id: str) -> str:
    """知识点 id 常以教材 book_id 的数字前缀标识；空串表示不按书过滤。"""
    s = (book_id or "").strip()
    if not s:
        return "%"
    digits = "".join(ch for ch in s if ch.isdigit())
    if not digits:
        return "%"
    if len(digits) >= 4:
        return digits[:4] + "%"
    return digits.zfill(4) + "%"


def _collect_section_ids(conn: sqlite3.Connection, node_id: str) -> List[int]:
    if node_id.startswith("ch:"):
        ch_id = int(node_id.split(":", 1)[1])
        rows = conn.execute("SELECT id FROM curriculum_textbook_sections WHERE chapter_id=?", (ch_id,)).fetchall()
        return [int(r["id"]) for r in rows]
    if node_id.startswith("sec:"):
        sid = _id12(node_id.split(":", 1)[1])
        lvl = _sec_level(sid)
        if lvl == 4:
            return [int(sid)]
        if lvl == 3:
            prefix = sid[:10]
            rows = conn.execute("SELECT id FROM curriculum_textbook_sections WHERE id LIKE ?", (prefix + "__",)).fetchall()
            return [int(r["id"]) for r in rows] or [int(sid)]
        prefix = sid[:8]
        rows = conn.execute("SELECT id FROM curriculum_textbook_sections WHERE id LIKE ?", (prefix + "____",)).fetchall()
        return [int(r["id"]) for r in rows] or [int(sid)]
    return []


def _collect_knowledge_point_ids(conn: sqlite3.Connection, node_id: str) -> List[int]:
    """Resolve a textbook tree node to its mapped knowledge points and descendants."""
    if not _table_exists(conn, "curriculum_textbook_section_knowledge_points"):
        return []

    section_ids = _collect_section_ids(conn, node_id)
    if not section_ids:
        return []

    placeholders = ",".join("?" for _ in section_ids)
    mapped_rows = conn.execute(
        f"""
        SELECT DISTINCT knowledge_point_id
        FROM curriculum_textbook_section_knowledge_points
        WHERE section_id IN ({placeholders})
        """,
        section_ids,
    ).fetchall()
    mapped_ids = [int(row["knowledge_point_id"]) for row in mapped_rows]
    if not mapped_ids:
        return []

    root_placeholders = ",".join("?" for _ in mapped_ids)
    rows = conn.execute(
        f"""
        WITH RECURSIVE kp_tree(id) AS (
            SELECT id
            FROM curriculum_knowledge_points
            WHERE id IN ({root_placeholders})
            UNION
            SELECT kp.id
            FROM curriculum_knowledge_points kp
            JOIN kp_tree parent ON kp.parent_id = parent.id
        )
        SELECT DISTINCT id
        FROM kp_tree
        """,
        mapped_ids,
    ).fetchall()
    return [int(row["id"]) for row in rows]


def _collect_book_knowledge_point_ids(conn: sqlite3.Connection, book_id: str) -> List[int]:
    """Resolve every mapped knowledge point (including descendants) for one textbook."""
    if not book_id or not _table_exists(conn, "curriculum_textbook_section_knowledge_points"):
        return []
    rows = conn.execute(
        """
        SELECT DISTINCT skp.knowledge_point_id
        FROM curriculum_textbook_section_knowledge_points AS skp
        JOIN curriculum_textbook_sections AS sec ON sec.id = skp.section_id
        JOIN curriculum_textbook_chapters AS ch ON ch.id = sec.chapter_id
        WHERE ch.book_id = ?
        """,
        (book_id,),
    ).fetchall()
    mapped_ids = [int(row["knowledge_point_id"]) for row in rows]
    if not mapped_ids:
        return []
    placeholders = ",".join("?" for _ in mapped_ids)
    descendants = conn.execute(
        f"""
        WITH RECURSIVE kp_tree(id) AS (
            SELECT id FROM curriculum_knowledge_points WHERE id IN ({placeholders})
            UNION
            SELECT kp.id
            FROM curriculum_knowledge_points AS kp
            JOIN kp_tree AS parent ON kp.parent_id = parent.id
        )
        SELECT DISTINCT id FROM kp_tree
        """,
        mapped_ids,
    ).fetchall()
    return [int(row["id"]) for row in descendants]


def _collect_kp_descendants(conn: sqlite3.Connection, knowledge_point_id: int) -> List[int]:
    if not _table_exists(conn, "curriculum_knowledge_points"):
        return [knowledge_point_id]
    rows = conn.execute(
        """
        WITH RECURSIVE kp_tree(id) AS (
            SELECT id
            FROM curriculum_knowledge_points
            WHERE id = ?
            UNION
            SELECT kp.id
            FROM curriculum_knowledge_points kp
            JOIN kp_tree parent ON kp.parent_id = parent.id
        )
        SELECT DISTINCT id
        FROM kp_tree
        """,
        (knowledge_point_id,),
    ).fetchall()
    ids = [int(row["id"]) for row in rows]
    return ids or [knowledge_point_id]


def _payload_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


@bp.post("/books/from_knowledge_point")
def create_knowledge_point_practice_book():
    """Create a knowledge-point drill through the regular practice-book writer."""
    payload = request.get_json(silent=True) or {}
    try:
        student_id = int(payload.get("student_id") or payload.get("user_id") or 0)
        knowledge_point_id = int(payload.get("knowledge_point_id") or payload.get("kp_id") or 0)
    except (TypeError, ValueError):
        student_id = 0
        knowledge_point_id = 0
    if not student_id:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400
    if not knowledge_point_id:
        return jsonify({"ok": False, "error": "missing_knowledge_point_id"}), 400

    subject = str(payload.get("subject") or "").strip()
    kp_name = str(payload.get("knowledge_point_name") or payload.get("kp_name") or knowledge_point_id).strip()
    try:
        limit = max(1, min(int(payload.get("limit") or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    exclude_done = _payload_bool(payload.get("exclude_done"), True)
    source = f"专项训练 {date.today().isoformat()}"
    name = f"{subject + ' ' if subject and subject != '全科' else ''}专项训练：{kp_name}"

    with get_db() as conn:
        kp_ids = _collect_kp_descendants(conn, knowledge_point_id)
        candidates = select_knowledge_point_items(
            conn,
            knowledge_point_ids=kp_ids,
            student_id=student_id,
            subject=subject,
            limit=limit,
            exclude_done=exclude_done,
            src=source,
        )
        if not candidates:
            return jsonify({
                "ok": False,
                "error": "no_canonical_items",
                "message": "当前知识点暂未找到可用于生成习题本的正式题目。",
            }), 400
        try:
            result = write_practice_book(
                conn,
                student_id=student_id,
                items=candidates,
                category="自主练习",
                subject=subject,
                term=str(payload.get("term") or "").strip(),
                name=name,
                source=source,
                status=str(payload.get("status") or "未复习").strip(),
            )
        except PracticeBookWriteError as exc:
            return jsonify({
                "ok": False,
                "error": exc.code,
                "message": exc.message,
                "skipped": exc.skipped,
            }), 400
        conn.commit()

    return jsonify({
        "ok": True,
        "book_id": result["book_id"],
        "count": len(result["items"]),
        "requested": limit,
        "skipped_count": len(result["skipped"]),
        "subject": subject,
        "source": source,
    })


@bp.get("/practice/by_node")
def by_node():
    student_id = request.args.get("student_id")
    node_id = request.args.get("node_id")
    if not student_id or not node_id:
        return jsonify({"ok": False, "error": "missing_params"}), 400

    items: List[Dict[str, Any]] = []
    conn = get_db()

    if _table_exists(conn, KP_Q_LIST_TABLE) and _has_cols(conn, KP_Q_LIST_TABLE, KP_Q_COLS_REQUIRED):
        knowledge_point_ids = _collect_knowledge_point_ids(conn, node_id)
        if knowledge_point_ids:
            placeholders = ",".join("?" for _ in knowledge_point_ids)
            rows = conn.execute(
                f"""
                    SELECT
                        question_id AS qid,
                        MIN(COALESCE({KP_Q_COL_SCORE}, NULL)) AS score,
                        MAX(COALESCE({KP_Q_COL_UPDATED}, NULL)) AS ts
                    FROM {KP_Q_LIST_TABLE}
                    WHERE student_id = ?
                      AND knowledge_point_id IN ({placeholders})
                    GROUP BY question_id
                    ORDER BY MAX(COALESCE({KP_Q_COL_UPDATED}, '')) DESC, question_id
                    """,
                (student_id, *knowledge_point_ids),
            ).fetchall()

            for r in rows:
                items.append(
                    {
                        "qid": str(r["qid"]),
                        "correct": _score_to_correct(r["score"]),
                        "done_at": r["ts"],
                    }
                )
        else:
            # Compatibility fallback for databases that have no textbook-to-KP mapping.
            prefix = _kp_prefix_for_node(node_id)
            if prefix is not None:
                rows = conn.execute(
                    f"""
                    SELECT
                        question_id AS qid,
                        MIN(COALESCE({KP_Q_COL_SCORE}, NULL)) AS score,
                        MAX(COALESCE({KP_Q_COL_UPDATED}, NULL)) AS ts
                    FROM {KP_Q_LIST_TABLE}
                    WHERE student_id = ?
                      AND CAST(knowledge_point_id AS TEXT) LIKE ?
                    GROUP BY question_id
                    ORDER BY MAX(COALESCE({KP_Q_COL_UPDATED}, '')) DESC, question_id
                    """,
                    (student_id, prefix + "%"),
                ).fetchall()
                for r in rows:
                    items.append(
                        {
                            "qid": str(r["qid"]),
                            "correct": _score_to_correct(r["score"]),
                            "done_at": r["ts"],
                        }
                    )

    if not items:
        pt = _find_practice_table(conn)
        mp = _find_sec_q_map(conn)
        if pt:
            t, c_stu, c_sec, c_q, c_ok, c_ts = pt
            sec_ids = _collect_section_ids(conn, node_id)
            rows = []
            if c_sec and sec_ids:
                placeholders = ",".join("?" * len(sec_ids))
                sql = f"SELECT {c_q} AS qid, {c_ok} AS ok, {c_ts} AS ts FROM {t} WHERE {c_stu}=? AND {c_sec} IN ({placeholders})"
                rows = conn.execute(sql, (student_id, *sec_ids)).fetchall()
            elif mp and sec_ids:
                mt, m_sec, m_q = mp
                placeholders = ",".join("?" * len(sec_ids))
                qrows = conn.execute(
                    f"SELECT DISTINCT {m_q} AS qid FROM {mt} WHERE {m_sec} IN ({placeholders})",
                    (*sec_ids,),
                ).fetchall()
                qids = [str(r["qid"]) for r in qrows] or ["__NOPE__"]
                p_place = ",".join("?" * len(qids))
                sql = f"SELECT {c_q} AS qid, {c_ok} AS ok, {c_ts} AS ts FROM {t} WHERE {c_stu}=? AND {c_q} IN ({p_place})"
                rows = conn.execute(sql, (student_id, *qids)).fetchall()

            for r in rows:
                ok_raw = r["ok"] if "ok" in r.keys() else None
                correct = None
                if ok_raw is not None:
                    if ok_raw in (0, 1):
                        correct = bool(ok_raw)
                    elif isinstance(ok_raw, (float, int)):
                        correct = True if float(ok_raw) >= 0.5 else False
                    elif isinstance(ok_raw, str):
                        s = ok_raw.lower()
                        if s in ("1", "true", "t", "y", "yes"):
                            correct = True
                        elif s in ("0", "false", "f", "n", "no"):
                            correct = False
                items.append(
                    {
                        "qid": str(r["qid"]),
                        "correct": correct,
                        "done_at": r["ts"] if "ts" in r.keys() else None,
                    }
                )

    # Historical attempts may contain the source qid from page.json. Expose
    # the canonical formal-bank qid without requiring destructive backfills.
    source_qids = sorted({str(item.get("qid") or "").strip() for item in items if item.get("qid")})
    formal_by_source: Dict[str, str] = {}
    if source_qids and _table_exists(conn, "question_bank_source_qid_mappings"):
        placeholders = ",".join("?" for _ in source_qids)
        mapping_rows = conn.execute(
            f"SELECT source_qid, qid FROM question_bank_source_qid_mappings WHERE source_qid IN ({placeholders})",
            source_qids,
        ).fetchall()
        formal_by_source = {
            str(row["source_qid"]): str(row["qid"])
            for row in mapping_rows
            if row["source_qid"] and row["qid"]
        }

    normalized_items: List[Dict[str, Any]] = []
    seen_qids: set[str] = set()
    for item in items:
        source_qid = str(item.get("qid") or "").strip()
        formal_qid = formal_by_source.get(source_qid, source_qid)
        if not formal_qid or formal_qid in seen_qids:
            continue
        seen_qids.add(formal_qid)
        normalized_items.append({**item, "qid": formal_qid})

    return jsonify({"ok": True, "data": {"node_id": node_id, "total": len(normalized_items), "items": normalized_items}})


@bp.get("/practice/by_book")
def by_book():
    """
    某学生在当前教材（book_id）下的练习记录：按 student_knowledge_question_results 中
    knowledge_point_id 与书本编号前缀一致筛选，按 last_updated 倒序。
    """
    student_id = request.args.get("student_id")
    book_id = request.args.get("book_id", "").strip()
    if not student_id:
        return jsonify({"ok": False, "error": "missing_params"}), 400

    lim_raw = request.args.get("limit", type=int)
    limit = 50 if lim_raw is None else max(0, min(int(lim_raw), 200))
    items: List[Dict[str, Any]] = []
    total = 0
    correct_total = 0
    rows: List[sqlite3.Row] = []
    conn = get_db()

    if _table_exists(conn, KP_Q_LIST_TABLE) and _has_cols(conn, KP_Q_LIST_TABLE, KP_Q_COLS_REQUIRED):
        knowledge_point_ids = _collect_book_knowledge_point_ids(conn, book_id)
        if knowledge_point_ids:
            placeholders = ",".join("?" for _ in knowledge_point_ids)
            grouped_sql = f"""
                SELECT
                    question_id AS qid,
                    MIN(COALESCE({KP_Q_COL_SCORE}, NULL)) AS score,
                    MAX(COALESCE({KP_Q_COL_UPDATED}, NULL)) AS ts
                FROM {KP_Q_LIST_TABLE}
                WHERE student_id = ?
                  AND knowledge_point_id IN ({placeholders})
                GROUP BY question_id
            """
            summary = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN score = 1 THEN 1 ELSE 0 END) AS correct_total
                FROM ({grouped_sql})
                """,
                (student_id, *knowledge_point_ids),
            ).fetchone()
            total = int(summary["total"] or 0)
            correct_total = int(summary["correct_total"] or 0)
            if limit:
                rows = conn.execute(
                    grouped_sql + " ORDER BY ts DESC, qid DESC LIMIT ?",
                    (student_id, *knowledge_point_ids, limit),
                ).fetchall()

        for r in rows:
            items.append(
                {
                    "qid": str(r["qid"]),
                    "correct": _score_to_correct(r["score"]),
                    "done_at": r["ts"],
                }
            )

    return jsonify(
        {
            "ok": True,
            "data": {
                "book_id": book_id or None,
                "total": total,
                "correct_total": correct_total,
                "items": items,
            },
        }
    )
