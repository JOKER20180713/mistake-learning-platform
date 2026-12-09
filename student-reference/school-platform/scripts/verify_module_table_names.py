from __future__ import annotations

import sqlite3
from pathlib import Path

from table_module_mapping import TABLE_MODULE_MAPPING


ROOT = Path(__file__).resolve().parents[1]
DATABASES = [ROOT / "education.db", ROOT / "education_virtual.db"]


def main() -> None:
    for path in DATABASES:
        conn = sqlite3.connect(path)
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            old_remaining = [old for old, new in TABLE_MODULE_MAPPING if old != new and old in tables]
            missing_new = [new for old, new in TABLE_MODULE_MAPPING if new not in tables]
            print(path.name)
            print("  table_count:", len(tables))
            print("  old_remaining:", old_remaining)
            print("  missing_new:", missing_new)
        finally:
            conn.close()


if __name__ == "__main__":
    main()
