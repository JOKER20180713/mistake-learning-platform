"""Rewrite persisted question-bank source paths after library root renames."""

from __future__ import annotations

import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIBRARY_ROOT = PROJECT_ROOT.parent
DATABASES = (PROJECT_ROOT / "education.db", PROJECT_ROOT / "education_virtual.db")

PATH_COLUMNS = (
    ("question_bank_papers", "json_path"),
    ("question_bank_paper_questions", "source_json_path"),
    ("question_bank_source_user_uploads", "file_path"),
    ("question_bank_upload_batches", "source_path"),
    ("question_bank_upload_staging_items", "payload_json"),
    ("question_bank_question_sources", "source_path"),
)


def replacements() -> tuple[tuple[str, str], ...]:
    old_roots = (
        (LIBRARY_ROOT / "题库", LIBRARY_ROOT / "章节练习"),
        (LIBRARY_ROOT / "高中试卷库", LIBRARY_ROOT / "学校试卷"),
        (LIBRARY_ROOT / "专辑库", LIBRARY_ROOT / "精品专辑"),
    )
    values: list[tuple[str, str]] = []
    for old_root, new_root in old_roots:
        for old_value, new_value in (
            (str(old_root) + "\\", str(new_root) + "\\"),
            (old_root.as_posix() + "/", new_root.as_posix() + "/"),
        ):
            values.append((old_value, new_value))
    return tuple(values)


def migrate(database: Path) -> list[tuple[str, str, int]]:
    conn = sqlite3.connect(database, timeout=60)
    changes: list[tuple[str, str, int]] = []
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.execute("BEGIN IMMEDIATE")
        for table, column in PATH_COLUMNS:
            if table not in tables:
                continue
            for old_value, new_value in replacements():
                cursor = conn.execute(
                    f'UPDATE "{table}" SET "{column}"=replace("{column}", ?, ?) '
                    f'WHERE instr("{column}", ?) > 0',
                    (old_value, new_value, old_value),
                )
                if cursor.rowcount:
                    changes.append((table, column, cursor.rowcount))
        conn.commit()
        return changes
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    for database_path in DATABASES:
        changed = migrate(database_path)
        print(f"{database_path.name}: {sum(row[2] for row in changed)} field values updated")
        for table_name, column_name, count in changed:
            print(f"  {table_name}.{column_name}: {count}")
