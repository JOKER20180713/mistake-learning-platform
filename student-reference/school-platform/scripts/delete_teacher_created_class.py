# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def ensure_columns(conn: sqlite3.Connection, table: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if "is_virtual" not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN is_virtual INTEGER NOT NULL DEFAULT 0")
    if "source_type" not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN source_type TEXT NOT NULL DEFAULT 'admin_import'")
    if "created_by_teacher_id" not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN created_by_teacher_id INTEGER")


def delete_class(db_path: Path, class_name: str) -> int:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        has_bindings = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='teacher_class_bindings'"
        ).fetchone()
        if not has_bindings:
            return 0
        for table in ("schools", "classes", "students"):
            ensure_columns(conn, table)
        rows = conn.execute(
            """
            SELECT c.id, c.name, tcb.teacher_id
            FROM classes c
            JOIN teacher_class_bindings tcb ON tcb.class_id=c.id
            WHERE c.name=?
            """,
            (class_name,),
        ).fetchall()
        for row in rows:
            class_id = int(row["id"])
            teacher_id = int(row["teacher_id"])
            conn.execute(
                """
                UPDATE classes
                   SET is_virtual=1,
                       source_type='teacher_created',
                       created_by_teacher_id=COALESCE(created_by_teacher_id, ?)
                 WHERE id=?
                """,
                (teacher_id, class_id),
            )
            student_ids = [
                int(item["student_id"])
                for item in conn.execute(
                    """
                    SELECT student_id
                    FROM student_class_bindings
                    WHERE class_id=?
                    UNION
                    SELECT id AS student_id
                    FROM students
                    WHERE class_id=?
                    """,
                    (class_id, class_id),
                ).fetchall()
            ]
            for student_id in student_ids:
                conn.execute(
                    """
                    UPDATE students
                       SET is_virtual=1,
                           source_type='teacher_created',
                           created_by_teacher_id=COALESCE(created_by_teacher_id, ?)
                     WHERE id=?
                    """,
                    (teacher_id, student_id),
                )
                conn.execute(
                    "UPDATE user_accounts SET student_id=NULL, student_bind_key=NULL, updated_at=datetime('now') WHERE student_id=?",
                    (student_id,),
                )
                conn.execute("DELETE FROM student_bind_keys WHERE student_id=?", (student_id,))
                conn.execute("DELETE FROM students WHERE id=?", (student_id,))
            conn.execute("DELETE FROM student_class_bindings WHERE class_id=?", (class_id,))
            conn.execute("DELETE FROM class_bind_keys WHERE class_id=?", (class_id,))
            conn.execute("DELETE FROM teacher_class_bindings WHERE class_id=?", (class_id,))
            conn.execute("DELETE FROM classes WHERE id=?", (class_id,))
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete a teacher-created class from the isolated virtual DB")
    parser.add_argument("class_name", nargs="?", default="高三冲刺班")
    parser.add_argument("--database", type=Path, default=ROOT / "education_virtual.db")
    args = parser.parse_args()
    db_path = args.database.resolve()
    formal_path = (ROOT / "education.db").resolve()
    if db_path == formal_path or db_path.name.casefold() != "education_virtual.db":
        raise ValueError(f"refusing to modify non-virtual database: {db_path}")
    if db_path.exists():
        print(f"{db_path.name}: deleted {delete_class(db_path, args.class_name)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
