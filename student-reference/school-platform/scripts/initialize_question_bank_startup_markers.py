"""Validate completed question-bank migrations and mark them as startup-safe."""

from __future__ import annotations

import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAIN_DB = PROJECT_ROOT / "education.db"
REVIEW_DB = PROJECT_ROOT / "data" / "question_bank_review.db"
QID_KEY = "question_qids_initialized_v1"
HASH_KEY = "historical_hash_review_cases_v1"


def _count(conn: sqlite3.Connection, sql: str) -> int:
    return int(conn.execute(sql).fetchone()[0])


def main() -> int:
    conn = sqlite3.connect(str(MAIN_DB), timeout=60)
    conn.execute("PRAGMA busy_timeout=60000")
    conn.execute("ATTACH DATABASE ? AS review", (str(REVIEW_DB),))

    checks = {
        "formal_missing_or_invalid_qid": _count(
            conn,
            "SELECT COUNT(*) FROM main.question_bank_questions "
            "WHERE qid IS NULL OR length(trim(qid))<>10 OR trim(qid) GLOB '*[^0-9]*'",
        ),
        "paper_missing_qid": _count(
            conn,
            "SELECT COUNT(*) FROM main.question_bank_paper_questions "
            "WHERE qid IS NULL OR trim(qid)=''",
        ),
        "knowledge_missing_qid": _count(
            conn,
            "SELECT COUNT(*) FROM main.question_bank_question_knowledge_points "
            "WHERE qid IS NULL OR trim(qid)=''",
        ),
        "paper_qid_mismatch": _count(
            conn,
            "SELECT COUNT(*) FROM main.question_bank_paper_questions pq "
            "JOIN main.question_bank_questions q ON q.id=pq.question_id "
            "WHERE pq.qid<>q.qid",
        ),
        "knowledge_qid_mismatch": _count(
            conn,
            "SELECT COUNT(*) FROM main.question_bank_question_knowledge_points qk "
            "JOIN main.question_bank_questions q ON q.id=qk.question_id "
            "WHERE qk.qid<>q.qid",
        ),
    }
    failures = {name: value for name, value in checks.items() if value}
    if failures:
        raise RuntimeError(f"question qid validation failed: {failures}")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS main.question_bank_schema_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'completed',
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS review.question_bank_review_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'completed',
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        "INSERT OR REPLACE INTO main.question_bank_schema_migrations "
        "VALUES (?, 'completed', 'validated existing formal qids', datetime('now'))",
        (QID_KEY,),
    )
    conn.execute(
        "INSERT OR REPLACE INTO review.question_bank_review_migrations "
        "VALUES (?, 'completed', 'historical backfill previously completed', datetime('now'))",
        (HASH_KEY,),
    )
    conn.commit()
    print("validation", checks)
    print("markers", QID_KEY, HASH_KEY)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
