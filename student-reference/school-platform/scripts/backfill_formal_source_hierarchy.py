from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.routes.school_teacher.question_bank import _ensure_tables, ensure_paper_resource_identity


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill formal resource nodes from each paper's project json_path.")
    parser.add_argument("--db", type=Path, default=PROJECT_ROOT / "education.db")
    parser.add_argument("--commit-every", type=int, default=100)
    args = parser.parse_args()

    db = sqlite3.connect(args.db, timeout=60)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=60000")
    _ensure_tables(db)
    rows = db.execute(
        """
        SELECT paper_id FROM question_bank_papers
         WHERE source_category<>'user_upload'
         ORDER BY source_category, paper_id
        """
    ).fetchall()
    for index, row in enumerate(rows, 1):
        ensure_paper_resource_identity(db, str(row["paper_id"]), ensure_schema=False)
        if index % max(1, args.commit_every) == 0:
            db.commit()
            print(f"backfilled={index}/{len(rows)}", flush=True)
    db.commit()
    violations = db.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise RuntimeError(f"foreign_key_check_failed:{len(violations)}")
    print(f"backfilled={len(rows)}/{len(rows)}", flush=True)
    db.close()


if __name__ == "__main__":
    main()
