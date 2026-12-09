# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "education.db"
DEFAULT_BACKUP_DIR = ROOT / "backups"

# Association rows only. Formal questions, papers, upload batches, staging
# payloads, resource nodes and hash-review audit records are deliberately out
# of scope and must never be removed by this maintenance command.
ASSOCIATION_TABLES = (
    "question_bank_paper_questions",
    "question_bank_question_sources",
    "question_bank_source_qid_mappings",
)


def valid_date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d 00:00:00")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from exc


def backup_database(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target_path = backup_dir / f"education.before_old_association_cleanup_{datetime.now():%Y%m%d_%H%M%S}.db"
    source = sqlite3.connect(str(db_path), timeout=120)
    target = sqlite3.connect(str(target_path), timeout=120)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return target_path


def matching_counts(db: sqlite3.Connection, cutoff: str) -> dict[str, int]:
    return {
        table: int(db.execute(f"SELECT COUNT(*) FROM {table} WHERE created_at < ?", (cutoff,)).fetchone()[0])
        for table in ASSOCIATION_TABLES
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Delete only question-bank association rows created before a cutoff date."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--before", type=valid_date, default="2026-06-01 00:00:00")
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--confirm", action="store_true", help="Apply the deletion; otherwise preview only.")
    args = parser.parse_args()

    db_path = args.db.resolve()
    db = sqlite3.connect(str(db_path), timeout=120)
    try:
        before = matching_counts(db, args.before)
    finally:
        db.close()

    print(f"cutoff={args.before}")
    for table, count in before.items():
        print(f"preview.{table}={count}")
    if not args.confirm or not any(before.values()):
        print("changed=0")
        return

    backup_path = backup_database(db_path, args.backup_dir.resolve())
    db = sqlite3.connect(str(db_path), timeout=120)
    try:
        expected_questions = int(db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0])
        expected_papers = int(db.execute("SELECT COUNT(*) FROM question_bank_papers").fetchone()[0])
        expected_batches = int(db.execute("SELECT COUNT(*) FROM question_bank_upload_batches").fetchone()[0])
        expected_cases = int(db.execute("SELECT COUNT(*) FROM question_bank_hash_review_cases").fetchone()[0])
        db.execute("BEGIN IMMEDIATE")
        for table in ASSOCIATION_TABLES:
            db.execute(f"DELETE FROM {table} WHERE created_at < ?", (args.before,))
        protected_after = {
            "questions": int(db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0]),
            "papers": int(db.execute("SELECT COUNT(*) FROM question_bank_papers").fetchone()[0]),
            "batches": int(db.execute("SELECT COUNT(*) FROM question_bank_upload_batches").fetchone()[0]),
            "hash_cases": int(db.execute("SELECT COUNT(*) FROM question_bank_hash_review_cases").fetchone()[0]),
        }
        protected_before = {
            "questions": expected_questions,
            "papers": expected_papers,
            "batches": expected_batches,
            "hash_cases": expected_cases,
        }
        if protected_after != protected_before:
            raise RuntimeError(f"protected table count changed: {protected_before} -> {protected_after}")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"backup={backup_path}")
    print(f"changed={sum(before.values())}")


if __name__ == "__main__":
    main()
