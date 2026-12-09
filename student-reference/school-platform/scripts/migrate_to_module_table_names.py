from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from table_module_mapping import TABLE_MODULE_MAPPING


ROOT = Path(__file__).resolve().parents[1]
DATABASES = [
    ROOT / "education.db",
    ROOT / "education_virtual.db",
]


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def list_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def migrate_database(db_path: Path) -> list[str]:
    if not db_path.exists():
        return [f"skip missing {db_path.name}"]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = db_path.with_name(f"{db_path.name}.before-module-rename-{stamp}.bak")
    shutil.copy2(db_path, backup_path)

    actions: list[str] = [f"backup {db_path.name} -> {backup_path.name}"]
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        tables = list_tables(conn)
        for old_name, new_name in TABLE_MODULE_MAPPING:
            if old_name == new_name:
                actions.append(f"keep {old_name}")
                continue
            old_exists = old_name in tables
            new_exists = new_name in tables
            if old_exists and not new_exists:
                conn.execute(
                    f"ALTER TABLE {quote_ident(old_name)} RENAME TO {quote_ident(new_name)}"
                )
                tables.remove(old_name)
                tables.add(new_name)
                actions.append(f"rename {old_name} -> {new_name}")
            elif old_exists and new_exists:
                raise RuntimeError(
                    f"{db_path.name}: both {old_name} and {new_name} exist; merge manually"
                )
            elif new_exists:
                actions.append(f"already {new_name}")
            else:
                actions.append(f"missing {old_name}")
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            actions.append(f"foreign_key_check returned {len(fk_errors)} rows")
        else:
            actions.append("foreign_key_check ok")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return actions


def main() -> None:
    for db_path in DATABASES:
        print(f"== {db_path.name} ==")
        for action in migrate_database(db_path):
            print(action)


if __name__ == "__main__":
    main()
