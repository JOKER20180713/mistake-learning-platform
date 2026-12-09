# -*- coding: utf-8 -*-
from __future__ import annotations

"""Unified practice-book selection and persistence.

Every producer must persist the canonical formal qid together with its one
canonical paper source. Keeping this rule here prevents feature-specific
writers from storing an internal ``question_id`` or selecting another paper
occurrence of the same question.
"""

import re
from typing import Any, Iterable

from app.services.formal_question_canonical import formal_canonical_source
from app.services.ailearning.question_time_estimator import question_type_for_item


class PracticeBookWriteError(ValueError):
    def __init__(self, code: str, message: str, *, skipped: list[dict[str, str]] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.skipped = skipped or []


def _table_exists(conn, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table,),
    ).fetchone()
    return row is not None


def _table_columns(conn, table: str) -> set[str]:
    if not _table_exists(conn, table):
        return set()
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    out: set[str] = set()
    for row in rows:
        try:
            out.add(str(row["name"]))
        except (KeyError, TypeError, IndexError):
            out.add(str(row[1]))
    return out


def ensure_practice_book_storage(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_practice_books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            category TEXT,
            subject TEXT,
            term TEXT,
            name TEXT,
            source TEXT,
            status TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_practice_book_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            ord INTEGER,
            qid TEXT,
            qtype TEXT,
            src TEXT,
            paper_id TEXT
        )
        """
    )
    additions = {
        "book_id": "INTEGER",
        "ord": "INTEGER",
        "qid": "TEXT",
        "qtype": "TEXT",
        "src": "TEXT",
        "paper_id": "TEXT",
    }
    columns = _table_columns(conn, "learning_practice_book_items")
    for column, ddl_type in additions.items():
        if column not in columns:
            conn.execute(
                f"ALTER TABLE learning_practice_book_items ADD COLUMN {column} {ddl_type}"
            )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_practice_book_items_book_ord
        ON learning_practice_book_items(book_id, ord)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_practice_book_items_paper_qid
        ON learning_practice_book_items(paper_id, qid)
        """
    )


def _parent_qid(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    text = text.split("#", 1)[0].strip()
    return re.sub(r"(?:[-_]sub\d+)$", "", text, flags=re.I).strip()


def _formal_qid(conn, value: Any) -> str:
    candidate = _parent_qid(value)
    if not candidate:
        return ""
    row = conn.execute(
        "SELECT qid FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1",
        (candidate,),
    ).fetchone()
    if row:
        return str(row[0]).strip()
    if not _table_exists(conn, "question_bank_source_qid_mappings"):
        return ""
    row = conn.execute(
        """
        SELECT q.qid
        FROM question_bank_source_qid_mappings m
        JOIN question_bank_questions q ON q.qid=m.qid AND q.status='active'
        WHERE m.source_qid=?
        ORDER BY q.qid
        LIMIT 1
        """,
        (candidate,),
    ).fetchone()
    return str(row[0]).strip() if row else ""


def resolve_stored_practice_item_identity(
    conn,
    qid_value: Any,
    paper_id_value: Any = "",
) -> dict[str, str] | None:
    """Resolve a persisted practice-book item to its canonical identity.

    New writers only accept formal qids.  Older feature-specific writers stored
    ``question_bank_questions.id`` instead.  That integer is still an exact
    pointer to one formal question, so it can be upgraded safely without using
    a similar-question/source association as a substitute.
    """
    candidate = _parent_qid(qid_value)
    if not candidate:
        return None

    row = conn.execute(
        "SELECT qid FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1",
        (candidate,),
    ).fetchone()
    resolution = "formal_qid"
    if not row and candidate.isdigit():
        row = conn.execute(
            "SELECT qid FROM question_bank_questions WHERE id=? AND status='active' LIMIT 1",
            (int(candidate),),
        ).fetchone()
        resolution = "legacy_internal_id"
    if not row:
        return None

    formal_qid = str(row[0] or "").strip()
    canonical = formal_canonical_source(conn, formal_qid)
    if not canonical:
        return None
    canonical_paper_id = str(canonical.get("paper_id") or "").strip()
    if not canonical_paper_id:
        return None

    return {
        "qid": formal_qid,
        "paper_id": canonical_paper_id,
        "stored_qid": candidate,
        "stored_paper_id": str(paper_id_value or "").strip(),
        "resolution": resolution,
    }


def resolve_practice_item(conn, raw: dict[str, Any]) -> tuple[dict[str, str] | None, str]:
    incoming_qid = str(raw.get("qid") or raw.get("question_id") or "").strip()
    if not incoming_qid:
        return None, "empty_qid"

    qid = _formal_qid(conn, incoming_qid)
    if not qid:
        return None, "not_formal_qid"
    canonical = formal_canonical_source(conn, qid)
    if not canonical:
        return None, "canonical_source_missing"

    canonical_paper_id = str(canonical.get("paper_id") or "").strip()
    requested_paper_id = str(
        raw.get("paper_id") or raw.get("source_paper_id") or ""
    ).strip()
    if requested_paper_id and requested_paper_id != canonical_paper_id:
        return None, "paper_id_not_canonical"

    return {
        "qid": qid,
        "paper_id": canonical_paper_id,
        "qtype": question_type_for_item({
            "qtype": raw.get("qtype")
            or raw.get("question_type")
            or canonical.get("question_type"),
        }),
        "src": str(raw.get("src") or "").strip(),
    }, ""


def normalize_practice_items(
    conn,
    items: Iterable[Any],
    *,
    dedupe: bool = True,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    normalized: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for raw in items:
        if not isinstance(raw, dict):
            skipped.append({"qid": "", "reason": "invalid_item"})
            continue
        incoming_qid = str(raw.get("qid") or raw.get("question_id") or "").strip()
        item, reason = resolve_practice_item(conn, raw)
        if not item:
            skipped.append({"qid": incoming_qid, "reason": reason})
            continue
        key = (item["paper_id"], item["qid"])
        if dedupe and key in seen:
            skipped.append({"qid": incoming_qid, "reason": "duplicate_in_request"})
            continue
        seen.add(key)
        normalized.append(item)

    return normalized, skipped


def write_practice_book(
    conn,
    *,
    student_id: int,
    items: Iterable[Any],
    category: str = "自主练习",
    subject: str = "",
    term: str = "",
    name: str = "自主练习",
    source: str = "",
    status: str = "未复习",
) -> dict[str, Any]:
    """Write one practice book through the canonical-qid pipeline."""
    ensure_practice_book_storage(conn)
    requested_items = list(items)
    normalized, skipped = normalize_practice_items(conn, requested_items, dedupe=True)
    if not normalized:
        raise PracticeBookWriteError(
            "no_canonical_items",
            "没有题目能命中正式题库的唯一来源，未创建习题本。",
            skipped=skipped,
        )

    cur = conn.execute(
        """
        INSERT INTO learning_practice_books
            (student_id, category, subject, term, name, source, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(student_id),
            str(category or "自主练习").strip(),
            str(subject or "").strip(),
            str(term or "").strip(),
            str(name or "自主练习").strip(),
            str(source or "").strip(),
            str(status or "未复习").strip(),
        ),
    )
    book_id = int(cur.lastrowid)
    conn.executemany(
        """
        INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                book_id,
                index,
                item["qid"],
                item["qtype"],
                item["src"],
                item["paper_id"],
            )
            for index, item in enumerate(normalized, start=1)
        ],
    )
    return {
        "book_id": book_id,
        "items": normalized,
        "skipped": skipped,
        "requested": len(requested_items),
    }


def select_knowledge_point_items(
    conn,
    *,
    knowledge_point_ids: Iterable[int],
    student_id: int | None,
    subject: str,
    limit: int,
    exclude_done: bool,
    src: str,
) -> list[dict[str, str]]:
    """Return canonical formal questions for a knowledge-point drill."""
    kp_ids = sorted({int(value) for value in knowledge_point_ids if value})
    if not kp_ids:
        return []

    placeholders = ",".join("?" for _ in kp_ids)
    params: list[Any] = list(kp_ids)
    filters = [f"qkp.knowledge_point_id IN ({placeholders})"]
    subject_name = str(subject or "").strip()
    if subject_name and subject_name != "全科":
        filters.append("p.subject_name = ?")
        params.append(subject_name)
    if exclude_done and student_id and _table_exists(
        conn, "analytics_student_knowledge_question_results"
    ):
        filters.append(
            """
            NOT EXISTS (
                SELECT 1
                FROM analytics_student_knowledge_question_results done
                WHERE done.student_id = ?
                  AND CAST(done.question_id AS TEXT) = CAST(q.qid AS TEXT)
            )
            """
        )
        params.append(int(student_id))
    params.append(max(1, min(int(limit or 10), 50)))

    rows = conn.execute(
        f"""
        SELECT
            q.qid AS qid,
            q.canonical_paper_id AS paper_id,
            COALESCE(cpq.question_type, '') AS question_type,
            MIN(COALESCE(qkp.detail_order, 9999)) AS sort_order,
            MIN(COALESCE(cpq.question_order, 9999)) AS question_order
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
        WHERE {' AND '.join(filters)}
        GROUP BY q.id, q.qid, q.canonical_paper_id, cpq.question_type
        ORDER BY sort_order ASC, question_order ASC, q.qid ASC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [
        {
            "qid": str(row["qid"] or "").strip(),
            "paper_id": str(row["paper_id"] or "").strip(),
            "qtype": str(row["question_type"] or "").strip(),
            "src": str(src or "").strip(),
        }
        for row in rows
        if str(row["qid"] or "").strip() and str(row["paper_id"] or "").strip()
    ]
