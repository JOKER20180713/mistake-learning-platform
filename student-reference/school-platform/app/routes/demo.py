# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Blueprint, jsonify, request
from ..db import connect_virtual_db, get_virtual_sqlite_path

bp = Blueprint("demo", __name__)

DEFAULT_TEMPLATE_STUDENT_ID = 10003
DEMO_STUDENT_ID = int(os.getenv("DEMO_STUDENT_ID") or "900000000")
DEMO_ID_MIN = 900_000_000
DEMO_ID_MAX = 999_999_999
DEMO_KEEP_HOURS = 24

SIMPLE_STUDENT_TABLES = (
    "learning_student_question_attempts",
    "analytics_student_knowledge_question_results",
    "analytics_student_knowledge_mastery",
    "analytics_student_knowledge_question_summary",
    "learning_student_paper_practice_records",
    "learning_student_question_pool",
    "analytics_student_chapter_mastery",
    "analytics_student_section_mastery",
    "analytics_student_textbook_mastery",
    "analytics_student_rank_snapshots",
    "learning_student_exam_records",
)


def _db_path() -> Path:
    return get_virtual_sqlite_path()


def _connect() -> sqlite3.Connection:
    return connect_virtual_db(row_factory=True)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
            (table,),
        ).fetchone()
    )


def _columns(conn: sqlite3.Connection, table: str) -> list[sqlite3.Row]:
    if not _table_exists(conn, table):
        return []
    return conn.execute(f"PRAGMA table_info({table})").fetchall()


def _column_names(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row["name"]) for row in _columns(conn, table)]


def _insertable_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    cols: list[str] = []
    for row in _columns(conn, table):
        name = str(row["name"])
        is_pk = int(row["pk"] or 0) > 0
        col_type = str(row["type"] or "").upper()
        auto_id = is_pk or "nextval(" in str(row["dflt_value"] or "")
        if auto_id and name == "id" and col_type in {"INTEGER", "INT", "BIGINT", "SMALLINT"}:
            continue
        cols.append(name)
    return cols


def _ensure_demo_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_demo_student_sessions (
            demo_student_id INTEGER PRIMARY KEY,
            template_student_id INTEGER NOT NULL,
            account_username TEXT,
            session_key TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_demo_student_sessions_created
        ON analytics_demo_student_sessions(created_at)
        """
    )


def _delete_rows_by_student_id(conn: sqlite3.Connection, table: str, student_id: int) -> None:
    if _table_exists(conn, table) and "student_id" in _column_names(conn, table):
        conn.execute(f"DELETE FROM {table} WHERE student_id=?", (student_id,))


def _reset_demo_student_data(conn: sqlite3.Connection, demo_student_id: int) -> None:
    if _table_exists(conn, "learning_practice_books"):
        ids = [
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM learning_practice_books WHERE student_id=?",
                (demo_student_id,),
            ).fetchall()
        ]
        if ids and _table_exists(conn, "learning_practice_book_items"):
            conn.executemany("DELETE FROM learning_practice_book_items WHERE book_id=?", [(i,) for i in ids])

    if _table_exists(conn, "learning_mistake_books"):
        ids = [
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM learning_mistake_books WHERE student_id=?",
                (demo_student_id,),
            ).fetchall()
        ]
        if ids and _table_exists(conn, "learning_mistake_book_items"):
            conn.executemany("DELETE FROM learning_mistake_book_items WHERE mistake_id=?", [(i,) for i in ids])

    for table in (
        "learning_study_plan_tasks",
        "learning_study_plans",
        "learning_practice_sessions",
        "learning_student_paper_mistake_items",
        "learning_practice_books",
        "learning_mistake_books",
        *SIMPLE_STUDENT_TABLES,
    ):
        _delete_rows_by_student_id(conn, table, demo_student_id)

    conn.execute("DELETE FROM student_profiles WHERE id=?", (demo_student_id,))


def _copy_simple_student_table(
    conn: sqlite3.Connection,
    table: str,
    template_student_id: int,
    demo_student_id: int,
) -> int:
    cols = _insertable_columns(conn, table)
    if not cols or "student_id" not in cols:
        return 0
    select_cols = ["? AS student_id" if col == "student_id" else col for col in cols]
    sql = (
        f"INSERT OR IGNORE INTO {table} ({', '.join(cols)}) "
        f"SELECT {', '.join(select_cols)} FROM {table} WHERE student_id=?"
    )
    cur = conn.execute(sql, (demo_student_id, template_student_id))
    return int(cur.rowcount or 0)


def _copy_students_row(conn: sqlite3.Connection, template_student_id: int, demo_student_id: int) -> dict[str, Any]:
    template = conn.execute(
        "SELECT * FROM student_profiles WHERE id=?",
        (template_student_id,),
    ).fetchone()
    if not template:
        raise ValueError("template_student_not_found")

    cols = _column_names(conn, "student_profiles")
    data = {col: template[col] for col in cols if col != "id"}
    data["name"] = "虚拟学生"
    if "student_code" in data:
        data["student_code"] = f"DEMO-{demo_student_id}"
    if "password_hash" in data:
        data["password_hash"] = None
    insert_cols = ["id", *data.keys()]
    values = [demo_student_id, *data.values()]
    conn.execute(
        f"INSERT INTO student_profiles ({', '.join(insert_cols)}) VALUES ({', '.join('?' for _ in insert_cols)})",
        values,
    )
    return {
        "id": demo_student_id,
        "name": "虚拟学生",
        "class_id": data.get("class_id"),
    }


def _copy_practice_books(conn: sqlite3.Connection, template_student_id: int, demo_student_id: int) -> int:
    if not (_table_exists(conn, "learning_practice_books") and _table_exists(conn, "learning_practice_book_items")):
        return 0

    book_cols = _insertable_columns(conn, "learning_practice_books")
    item_cols = _insertable_columns(conn, "learning_practice_book_items")
    copied = 0
    for row in conn.execute("SELECT * FROM learning_practice_books WHERE student_id=?", (template_student_id,)).fetchall():
        old_id = int(row["id"])
        values = [demo_student_id if col == "student_id" else row[col] for col in book_cols]
        cur = conn.execute(
            f"INSERT INTO learning_practice_books ({', '.join(book_cols)}) VALUES ({', '.join('?' for _ in book_cols)})",
            values,
        )
        new_id = int(cur.lastrowid)
        item_values = []
        for item in conn.execute("SELECT * FROM learning_practice_book_items WHERE book_id=?", (old_id,)).fetchall():
            item_values.append([new_id if col == "book_id" else item[col] for col in item_cols])
        if item_values:
            conn.executemany(
                f"INSERT INTO learning_practice_book_items ({', '.join(item_cols)}) VALUES ({', '.join('?' for _ in item_cols)})",
                item_values,
            )
        copied += 1
    return copied


def _copy_mistake_books(conn: sqlite3.Connection, template_student_id: int, demo_student_id: int) -> int:
    if not _table_exists(conn, "learning_mistake_books"):
        return 0

    book_cols = _insertable_columns(conn, "learning_mistake_books")
    qid_cols = _insertable_columns(conn, "learning_mistake_book_items")
    item_cols = _insertable_columns(conn, "learning_student_paper_mistake_items")
    id_map: dict[int, int] = {}
    copied = 0

    for row in conn.execute("SELECT * FROM learning_mistake_books WHERE student_id=?", (template_student_id,)).fetchall():
        old_id = int(row["id"])
        values = [demo_student_id if col == "student_id" else row[col] for col in book_cols]
        cur = conn.execute(
            f"INSERT INTO learning_mistake_books ({', '.join(book_cols)}) VALUES ({', '.join('?' for _ in book_cols)})",
            values,
        )
        id_map[old_id] = int(cur.lastrowid)
        copied += 1

    if id_map and qid_cols and _table_exists(conn, "learning_mistake_book_items"):
        for old_id, new_id in id_map.items():
            rows = conn.execute("SELECT * FROM learning_mistake_book_items WHERE mistake_id=?", (old_id,)).fetchall()
            values = [[new_id if col == "mistake_id" else row[col] for col in qid_cols] for row in rows]
            if values:
                conn.executemany(
                    f"INSERT INTO learning_mistake_book_items ({', '.join(qid_cols)}) VALUES ({', '.join('?' for _ in qid_cols)})",
                    values,
                )

    if id_map and item_cols and _table_exists(conn, "learning_student_paper_mistake_items"):
        rows = conn.execute(
            "SELECT * FROM learning_student_paper_mistake_items WHERE student_id=?",
            (template_student_id,),
        ).fetchall()
        values = []
        for row in rows:
            values.append(
                [
                    demo_student_id
                    if col == "student_id"
                    else id_map.get(int(row[col]), row[col])
                    if col == "mistake_book_id" and row[col] is not None
                    else row[col]
                    for col in item_cols
                ]
            )
        if values:
            conn.executemany(
                f"INSERT INTO learning_student_paper_mistake_items ({', '.join(item_cols)}) VALUES ({', '.join('?' for _ in item_cols)})",
                values,
            )

    return copied


def _student_payload(conn: sqlite3.Connection, student_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT s.id, s.name,
               s.class_id,
               c.name AS class_name,
               c.grade_id,
               g.name AS grade_name,
               sc.name AS school_name
        FROM student_profiles s
        JOIN school_org_classes c ON c.id = s.class_id
        JOIN school_org_grades g ON g.id = c.grade_id
        JOIN school_org_schools sc ON sc.id = c.school_id
        WHERE s.id=?
        """,
        (student_id,),
    ).fetchone()
    if not row:
        raise ValueError("demo_student_not_found")
    payload = dict(row)
    payload["is_demo"] = True
    return payload


def _new_demo_id(conn: sqlite3.Connection) -> int:
    return DEMO_STUDENT_ID


def _cleanup_old_demo_sessions(conn: sqlite3.Connection) -> None:
    cutoff = (datetime.now() - timedelta(hours=DEMO_KEEP_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    rows = conn.execute(
        "SELECT demo_student_id FROM analytics_demo_student_sessions WHERE created_at < ?",
        (cutoff,),
    ).fetchall()
    for row in rows:
        _reset_demo_student_data(conn, int(row["demo_student_id"]))
    conn.execute("DELETE FROM analytics_demo_student_sessions WHERE created_at < ?", (cutoff,))


def _cleanup_non_current_demo_sessions(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT demo_student_id FROM analytics_demo_student_sessions WHERE demo_student_id<>?",
        (DEMO_STUDENT_ID,),
    ).fetchall()
    for row in rows:
        _reset_demo_student_data(conn, int(row["demo_student_id"]))
    conn.execute("DELETE FROM analytics_demo_student_sessions WHERE demo_student_id<>?", (DEMO_STUDENT_ID,))


@bp.post("/demo/student-session")
def create_demo_student_session():
    data = request.get_json(silent=True) or {}
    account_username = str(data.get("account_username") or "").strip() or None
    session_key = str(data.get("session_key") or "").strip() or None
    template_student_id = int(os.getenv("DEMO_TEMPLATE_STUDENT_ID") or DEFAULT_TEMPLATE_STUDENT_ID)

    with _connect() as conn:
        if getattr(conn, "backend", None) == "postgresql":
            # The demo profile is shared. Serialize its schema/clone transaction
            # before taking any table locks, including concurrent page reloads.
            conn.execute("SELECT pg_advisory_xact_lock(?, ?)", (5456720, DEMO_STUDENT_ID))
        _ensure_demo_tables(conn)
        from .exercise import ensure_student_question_attempts_table
        ensure_student_question_attempts_table(conn)
        from ..services.mastery_hierarchy_cache import (
            ensure_hierarchy_mastery_cache_populated,
            refresh_student_hierarchy_mastery,
        )
        ensure_hierarchy_mastery_cache_populated(conn, commit=False)
        if account_username and session_key:
            cutoff = (datetime.now() - timedelta(hours=DEMO_KEEP_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
            existing = conn.execute(
                "SELECT demo_student_id FROM analytics_demo_student_sessions "
                "WHERE demo_student_id=? AND account_username=? AND session_key=? AND created_at>=?",
                (DEMO_STUDENT_ID, account_username, session_key, cutoff),
            ).fetchone()
            if existing and conn.execute("SELECT 1 FROM student_profiles WHERE id=?", (DEMO_STUDENT_ID,)).fetchone():
                student = _student_payload(conn, DEMO_STUDENT_ID)
                conn.execute("UPDATE analytics_demo_student_sessions SET last_used_at=CURRENT_TIMESTAMP WHERE demo_student_id=?", (DEMO_STUDENT_ID,))
                conn.commit()
                return jsonify({"ok": True, "data": student, "reused": True})
        _cleanup_non_current_demo_sessions(conn)
        _cleanup_old_demo_sessions(conn)
        demo_student_id = _new_demo_id(conn)
        _reset_demo_student_data(conn, demo_student_id)
        _copy_students_row(conn, template_student_id, demo_student_id)
        stats = {
            "practice_books": _copy_practice_books(conn, template_student_id, demo_student_id),
            "mistake_books": _copy_mistake_books(conn, template_student_id, demo_student_id),
        }
        for table in SIMPLE_STUDENT_TABLES:
            stats[table] = _copy_simple_student_table(conn, table, template_student_id, demo_student_id)
        refresh_student_hierarchy_mastery(conn, demo_student_id)

        conn.execute(
            """
            INSERT INTO analytics_demo_student_sessions
                (demo_student_id, template_student_id, account_username, session_key)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(demo_student_id) DO UPDATE SET
                template_student_id=excluded.template_student_id,
                account_username=excluded.account_username,
                session_key=excluded.session_key,
                last_used_at=CURRENT_TIMESTAMP
            """,
            (demo_student_id, template_student_id, account_username, session_key),
        )
        student = _student_payload(conn, demo_student_id)
        conn.commit()

    return jsonify({"ok": True, "data": student, "stats": stats})
