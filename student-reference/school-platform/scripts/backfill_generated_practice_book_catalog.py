# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.routes.school_teacher.question_bank import (
    _ensure_tables,
    _sync_student_generated_practice_books,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Backfill learning_practice_books into 学习资料/AI生成."
    )
    parser.add_argument(
        "--database",
        default=str(PROJECT_ROOT / "education.db"),
        help="SQLite database path (defaults to the project education.db)",
    )
    args = parser.parse_args()

    database = Path(args.database).resolve()
    if not database.is_file():
        raise SystemExit(f"Database not found: {database}")

    db = sqlite3.connect(str(database))
    db.row_factory = sqlite3.Row
    try:
        _ensure_tables(db)
        students = [
            int(row["student_id"])
            for row in db.execute(
                """
                SELECT DISTINCT student_id
                FROM learning_practice_books
                WHERE student_id IS NOT NULL
                ORDER BY student_id
                """
            ).fetchall()
        ]
        for student_id in students:
            _sync_student_generated_practice_books(db, student_id)

        rows = db.execute(
            """
            SELECT source_label, COUNT(*) AS count
            FROM question_bank_resource_nodes
            WHERE resource_table='learning_practice_books' AND status='active'
            GROUP BY source_label
            ORDER BY count DESC, source_label
            """
        ).fetchall()
        total = sum(int(row["count"] or 0) for row in rows)
        print(f"Students: {len(students)}")
        print(f"Indexed generated materials: {total}")
        for row in rows:
            print(f"- {row['source_label']}: {int(row['count'] or 0)}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
