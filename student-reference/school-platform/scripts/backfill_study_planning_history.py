from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.ailearning.study_planning import backfill_historical_practice_sessions


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill study-planning aggregate sessions from historical attempts")
    parser.add_argument("--db", default=str(ROOT / "education.db"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()
    with sqlite3.connect(str(db_path), timeout=60) as conn:
        conn.row_factory = sqlite3.Row
        result = backfill_historical_practice_sessions(conn, force=args.force)
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        result["db"] = str(db_path)
        result["quick_check"] = quick_check
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if quick_check == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
