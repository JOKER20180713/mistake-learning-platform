from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.virtual_student_store import (
    TEMPLATE_STUDENT_ID,
    VIRTUAL_DATABASE_FILENAME,
    build_virtual_student_database,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Demo Source Student into the minimal virtual database")
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / "education.db")
    parser.add_argument("--target", type=Path, default=PROJECT_ROOT / "education_virtual.db")
    parser.add_argument("--backup-dir", type=Path, default=PROJECT_ROOT / "backups")
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()

    source = args.source.resolve()
    target = args.target.resolve()
    if source == target:
        raise ValueError("virtual target must differ from formal database")
    if target.name.casefold() != VIRTUAL_DATABASE_FILENAME.casefold():
        raise ValueError(
            f"refusing to move or replace non-virtual database: {target}"
        )
    backup: Path | None = None
    if target.exists() and not args.no_backup:
        args.backup_dir.mkdir(parents=True, exist_ok=True)
        backup = args.backup_dir.resolve() / (
            "education_virtual.before-minimize-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".db"
        )
        target.replace(backup)
    try:
        result = build_virtual_student_database(source, target, student_id=TEMPLATE_STUDENT_ID)
    except Exception:
        if backup and backup.exists() and not target.exists():
            backup.replace(target)
        raise

    stamp = target.with_suffix(target.suffix + ".reset-date")
    stamp.write_text(datetime.now().date().isoformat(), encoding="utf-8")
    result["backup"] = str(backup) if backup else ""
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
