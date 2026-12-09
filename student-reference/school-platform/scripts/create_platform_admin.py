# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.routes.authadmins import ensure_platform_admin_tables  # noqa: E402
from app.routes.authteachers import make_password_hash  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or reset a platform administrator account.")
    parser.add_argument("username")
    parser.add_argument("--name", default="平台管理员")
    parser.add_argument("--password", required=True)
    parser.add_argument("--db", default=str(PROJECT_ROOT / "education.db"))
    args = parser.parse_args()
    if len(args.password) < 8:
        raise SystemExit("password must contain at least 8 characters")
    db = sqlite3.connect(str(Path(args.db).resolve()))
    try:
        db.row_factory = sqlite3.Row
        ensure_platform_admin_tables(db)
        db.execute(
            """
            INSERT INTO platform_admin_accounts (username, name, password_hash, status, created_at, updated_at)
            VALUES (?, ?, ?, 'active', datetime('now'), datetime('now'))
            ON CONFLICT(username) DO UPDATE SET
                name=excluded.name, password_hash=excluded.password_hash,
                status='active', updated_at=datetime('now')
            """,
            (args.username.strip(), args.name.strip(), make_password_hash(args.password)),
        )
        db.commit()
        print(f"platform admin ready: {args.username.strip()}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
