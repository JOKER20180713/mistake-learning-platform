# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "education.db"
DEFAULT_BACKUP_DIR = PROJECT_ROOT / "backups"

# Content and workflow data only. Scoring rules and curriculum configuration stay intact.
CONTENT_TABLES_IN_DELETE_ORDER = (
    "question_bank_question_sources",
    "question_bank_source_qid_mappings",
    "question_bank_upload_staging_items",
    "question_bank_upload_batches",
    "question_bank_tmp_qid_recycle_bin",
    "question_bank_tmp_qid_sequences",
    "question_bank_resource_copy_events",
    "question_bank_resource_nodes",
    "question_bank_resource_uids",
    "question_bank_question_knowledge_points",
    "question_bank_paper_questions",
    "question_bank_papers",
    "question_bank_questions",
    "question_bank_user_upload_items",
    "question_bank_source_user_uploads",
    "question_bank_album_topics",
    "question_bank_source_premium_albums",
    "question_bank_source_ai_generated",
    "question_bank_source_chapter_practice",
    "question_bank_qid_sequences",
)


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description="Back up and clear question-bank content data.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    if args.confirm != "RESET_QUESTION_BANK":
        raise SystemExit("confirmation must be RESET_QUESTION_BANK")

    db_path = args.db.resolve()
    backup_dir = args.backup_dir.resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"education.before_question_bank_reset_{datetime.now():%Y%m%d_%H%M%S}.db"

    source = sqlite3.connect(str(db_path), timeout=60)
    target = sqlite3.connect(str(backup_path))
    try:
        source.backup(target)
    finally:
        target.close()

    try:
        source.row_factory = sqlite3.Row
        existing = [table for table in CONTENT_TABLES_IN_DELETE_ORDER if table_exists(source, table)]
        before = {table: int(source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) for table in existing}
        source.execute("PRAGMA foreign_keys=OFF")
        source.execute("BEGIN IMMEDIATE")
        for table in existing:
            source.execute(f"DELETE FROM {table}")
        if table_exists(source, "sqlite_sequence"):
            placeholders = ",".join("?" for _ in existing)
            source.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})", existing)
        source.commit()
        after = {table: int(source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) for table in existing}
    except Exception:
        source.rollback()
        raise
    finally:
        source.close()

    print(f"backup={backup_path}")
    for table in existing:
        print(f"{table}: {before[table]} -> {after[table]}")


if __name__ == "__main__":
    main()
