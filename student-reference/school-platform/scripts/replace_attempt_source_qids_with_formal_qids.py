"""Replace every stored attempt source qid with its canonical formal qid."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db import configure_sqlite_connection

DEFAULT_DB = PROJECT_ROOT / "education.db"
DEFAULT_REVIEW_DB = PROJECT_ROOT / "data" / "question_bank_review.db"
SOURCE_DEMO_STUDENT_ID = 10003
SOURCE_DEMO_CREATED_AT = "2000-01-01 00:00:00"


def scalar(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    return int(conn.execute(sql, params).fetchone()[0] or 0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--review-db", type=Path, default=DEFAULT_REVIEW_DB)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db_path = args.db.resolve()
    review_path = args.review_db.resolve()
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    configure_sqlite_connection(conn, review_db_path=review_path)

    total = scalar(conn, "SELECT COUNT(*) FROM learning_student_question_attempts")
    mapped = scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM learning_student_question_attempts a
        JOIN review.question_bank_source_qid_mappings m
          ON m.source_qid=CAST(a.question_id AS TEXT)
        JOIN question_bank_questions q ON q.qid=m.qid
        """,
    )
    collisions = scalar(
        conn,
        """
        SELECT COUNT(*) FROM (
            SELECT a.student_id, a.paper_id, m.qid, a.sub_question, a.attempt_no
            FROM learning_student_question_attempts a
            JOIN review.question_bank_source_qid_mappings m
              ON m.source_qid=CAST(a.question_id AS TEXT)
            GROUP BY a.student_id, a.paper_id, m.qid, a.sub_question, a.attempt_no
            HAVING COUNT(*) > 1
        )
        """,
    )
    print({"total": total, "mapped": mapped, "unmapped": total - mapped, "collisions": collisions})
    if mapped != total or collisions:
        raise RuntimeError("formal qid replacement audit failed")
    if not args.apply:
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(f"education.before_formal_qid_repair_{stamp}.db")
    with sqlite3.connect(backup_path) as backup:
        conn.backup(backup)

    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DROP TABLE IF EXISTS learning_student_question_attempts_formal")
        conn.execute(
            """
            CREATE TABLE learning_student_question_attempts_formal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                paper_id TEXT,
                question_id TEXT NOT NULL,
                sub_question TEXT NOT NULL DEFAULT '',
                attempt_no INTEGER NOT NULL,
                is_correct INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                answer TEXT,
                source TEXT NOT NULL DEFAULT 'real_paper',
                mistake_book_id INTEGER,
                submit_batch_id TEXT,
                scene_type TEXT,
                CHECK (attempt_no >= 1),
                CHECK (is_correct IN (0, 1)),
                UNIQUE(student_id, paper_id, question_id, sub_question, attempt_no)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO learning_student_question_attempts_formal
                (id, student_id, paper_id, question_id, sub_question, attempt_no,
                 is_correct, created_at, answer, source, mistake_book_id,
                 submit_batch_id, scene_type)
            SELECT
                a.rowid,
                a.student_id,
                CAST(a.paper_id AS TEXT),
                m.qid,
                COALESCE(CAST(a.sub_question AS TEXT), ''),
                a.attempt_no,
                a.is_correct,
                CASE WHEN a.student_id=? THEN ?
                     ELSE COALESCE(CAST(a.created_at AS TEXT), ?)
                END,
                CAST(a.answer AS TEXT),
                COALESCE(a.source, 'real_paper'),
                a.mistake_book_id,
                a.submit_batch_id,
                a.scene_type
            FROM learning_student_question_attempts a
            JOIN review.question_bank_source_qid_mappings m
              ON m.source_qid=CAST(a.question_id AS TEXT)
            ORDER BY a.rowid
            """,
            (SOURCE_DEMO_STUDENT_ID, SOURCE_DEMO_CREATED_AT, SOURCE_DEMO_CREATED_AT),
        )
        conn.execute("DROP TABLE learning_student_question_attempts")
        conn.execute(
            "ALTER TABLE learning_student_question_attempts_formal "
            "RENAME TO learning_student_question_attempts"
        )
        conn.execute("CREATE INDEX idx_sqa_student ON learning_student_question_attempts(student_id)")
        conn.execute(
            "CREATE INDEX idx_sqa_student_question "
            "ON learning_student_question_attempts(student_id, question_id, sub_question)"
        )
        conn.execute(
            "CREATE INDEX idx_sqa_student_correct "
            "ON learning_student_question_attempts(student_id, is_correct)"
        )
        conn.execute("CREATE INDEX idx_sqa_paper ON learning_student_question_attempts(paper_id)")
        conn.execute(
            "CREATE INDEX idx_sqa_mistake_book "
            "ON learning_student_question_attempts(mistake_book_id)"
        )
        conn.execute(
            "CREATE INDEX idx_sqa_submit_batch "
            "ON learning_student_question_attempts(submit_batch_id)"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    repaired = scalar(conn, "SELECT COUNT(*) FROM learning_student_question_attempts")
    invalid = scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM learning_student_question_attempts a
        LEFT JOIN question_bank_questions q ON q.qid=a.question_id
        WHERE q.qid IS NULL
        """,
    )
    target_bad_dates = scalar(
        conn,
        "SELECT COUNT(*) FROM learning_student_question_attempts WHERE student_id=? AND created_at<>?",
        (SOURCE_DEMO_STUDENT_ID, SOURCE_DEMO_CREATED_AT),
    )
    print(
        {
            "backup": str(backup_path),
            "repaired": repaired,
            "invalid_formal_qids": invalid,
            "lv_yide_bad_dates": target_bad_dates,
        }
    )
    if repaired != total or invalid or target_bad_dates:
        raise RuntimeError("post-repair verification failed")


if __name__ == "__main__":
    main()
