"""Backfill canonical folder nodes for already-imported premium album papers."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE_PATH = PROJECT_ROOT / "education.db"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.routes.school_teacher.question_bank import ensure_paper_resource_identity


def main() -> None:
    db = sqlite3.connect(DATABASE_PATH)
    db.row_factory = sqlite3.Row
    try:
        paper_ids = [
            str(row[0])
            for row in db.execute(
                "SELECT paper_id FROM question_bank_papers WHERE source_category='premium_album' ORDER BY paper_id"
            ).fetchall()
        ]
        for index, paper_id in enumerate(paper_ids, start=1):
            ensure_paper_resource_identity(db, paper_id)
            if index % 100 == 0:
                db.commit()
        db.commit()
        folder_count = int(db.execute(
            "SELECT COUNT(*) FROM question_bank_resource_nodes WHERE status='active' AND source_category='premium_album' AND node_kind='folder'"
        ).fetchone()[0])
        attached_count = int(db.execute(
            """
            SELECT COUNT(*) FROM question_bank_papers p
            JOIN question_bank_resource_nodes n ON n.node_uid=p.node_uid
            WHERE p.source_category='premium_album' AND n.parent_node_uid IS NOT NULL AND n.parent_node_uid<>''
            """
        ).fetchone()[0])
        print(f"premium papers: {len(paper_ids)}")
        print(f"hierarchy folders: {folder_count}")
        print(f"papers attached to hierarchy: {attached_count}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
