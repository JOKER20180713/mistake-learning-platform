# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
from typing import Any, Iterable, Optional, Sequence, Set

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


def as_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    try:
        if value is None or str(value).strip() == "":
            return default
        return int(value)
    except Exception:
        return default


def subject_id(value: Any) -> Optional[int]:
    sid = as_int(value)
    if sid:
        return sid
    raw = str(value or "").strip()
    return SUBJECT_ALIASES.get(raw.lower()) or SUBJECT_ALIASES.get(raw)


def table_columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    try:
        return {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    except Exception:
        return set()


def ensure_practice_book_item_paper_id(conn: sqlite3.Connection) -> None:
    """给 practice_book_items 补 paper_id，便于习题本直接回到 paper_questions。"""
    try:
        cols = table_columns(conn, "learning_practice_book_items")
        if not cols:
            return
        if "paper_id" not in cols:
            conn.execute("ALTER TABLE learning_practice_book_items ADD COLUMN paper_id TEXT")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_practice_book_items_paper_qid
            ON learning_practice_book_items(paper_id, qid)
            """
        )
    except Exception:
        return


def chunked(values: Sequence[Any], size: int = 800) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]
