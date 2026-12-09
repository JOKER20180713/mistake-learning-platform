# -*- coding: utf-8 -*-
from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "education.db"

RENAMES = [
    ("books", "textbooks"),
    ("chapters", "textbook_chapters"),
    ("sections", "textbook_sections"),
    ("section_knowledge_points", "textbook_section_knowledge_points"),
    ("student_kp_qidlist", "student_knowledge_question_results"),
    ("student_knowledge_status", "student_knowledge_mastery"),
    ("student_book_mastery", "student_textbook_mastery"),
    ("class_book_mastery", "class_textbook_mastery"),
    ("student_exam_details", "student_exam_question_results"),
    ("student_rank_snapshot", "student_rank_snapshots"),
]


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (name,),
    ).fetchone()
    return bool(row)


def main() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(DB_PATH)

    backup = DB_PATH.with_name(
        f"{DB_PATH.stem}.before_table_rename_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    )
    shutil.copy2(DB_PATH, backup)
    print(f"backup: {backup}")

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        for old, new in RENAMES:
            old_exists = table_exists(conn, old)
            new_exists = table_exists(conn, new)
            if old_exists and not new_exists:
                print(f"rename {old} -> {new}")
                conn.execute(f"ALTER TABLE {old} RENAME TO {new}")
            elif old_exists and new_exists:
                old_count = conn.execute(f"SELECT COUNT(*) FROM {old}").fetchone()[0]
                new_count = conn.execute(f"SELECT COUNT(*) FROM {new}").fetchone()[0]
                raise RuntimeError(
                    f"both {old}({old_count}) and {new}({new_count}) exist; stop"
                )
            else:
                print(f"skip {old}; {new} already exists or source missing")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.close()


if __name__ == "__main__":
    main()
