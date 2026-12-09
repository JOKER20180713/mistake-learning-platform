# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "education.db"
DEFAULT_REPAIR_BACKUP = ROOT / "backups" / "education.before_partial_reset_reference_repair_20260809_112841.db"
DEFAULT_PRECLEAR_BACKUP = ROOT / "backups" / "education.before_resource_uid_backfill_20260809_033953.db"
DEFAULT_BACKUP_DIR = ROOT / "backups"


def backup_database(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target_path = backup_dir / f"education.before_pending_hash_review_restore_{datetime.now():%Y%m%d_%H%M%S}.db"
    source = sqlite3.connect(str(db_path), timeout=120)
    target = sqlite3.connect(str(target_path), timeout=120)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return target_path


def copy_rows(
    db: sqlite3.Connection,
    table: str,
    source_schema: str,
    where_sql: str,
) -> int:
    columns = [str(row[1]) for row in db.execute(f"PRAGMA main.table_info({table})")]
    source_columns = {str(row[1]) for row in db.execute(f"PRAGMA {source_schema}.table_info({table})")}
    common = [column for column in columns if column in source_columns]
    joined = ", ".join(f'"{column}"' for column in common)
    before = int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    db.execute(
        f"INSERT OR IGNORE INTO {table} ({joined}) "
        f"SELECT {joined} FROM {source_schema}.{table} WHERE {where_sql}"
    )
    after = int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return after - before


def restore(db: sqlite3.Connection) -> dict[str, int]:
    db.execute(
        """
        CREATE TEMP TABLE restore_cases AS
        SELECT *
          FROM repair_backup.question_bank_hash_review_cases h
         WHERE h.status='pending'
           AND h.created_at<'2026-08-09'
           AND NOT EXISTS (
               SELECT 1 FROM main.question_bank_hash_review_cases current
                WHERE current.source_qid=h.source_qid
           )
        """
    )
    expected = int(db.execute("SELECT COUNT(*) FROM restore_cases").fetchone()[0])
    if expected == 0:
        return {"cases": 0, "questions": 0, "batches": 0, "staging": 0, "mappings": 0}

    db.execute("CREATE TEMP TABLE restore_candidate_qids AS SELECT DISTINCT candidate_qid AS qid FROM restore_cases")
    db.execute(
        """
        CREATE TEMP TABLE restore_staging_ids AS
        SELECT DISTINCT i.id
          FROM repair_backup.question_bank_upload_staging_items i
         WHERE i.source_qid IN (SELECT source_qid FROM restore_cases)
            OR i.formal_qid IN (SELECT qid FROM restore_candidate_qids)
        """
    )
    db.execute(
        """
        CREATE TEMP TABLE restore_upload_ids AS
        SELECT DISTINCT i.upload_id
          FROM repair_backup.question_bank_upload_staging_items i
         WHERE i.id IN (SELECT id FROM restore_staging_ids)
        """
    )

    # The candidate side was a valid formal question before the partial reset.
    # Restore only those 67 candidate rows, assigning fresh internal ids while
    # retaining their permanent 10-digit qids and payload references.
    before_questions = int(db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0])
    db.execute(
        """
        INSERT OR IGNORE INTO question_bank_questions (
            qid, content_hash, vector_uri, vector_ref, payload_uri,
            status, created_at, updated_at
        )
        SELECT q.qid, q.content_hash, q.vector_uri, q.vector_ref, q.payload_uri,
               'active', q.created_at, q.updated_at
          FROM preclear.question_bank_questions q
          JOIN restore_candidate_qids wanted ON wanted.qid=q.qid
        """
    )
    restored_questions = int(db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0]) - before_questions

    restored_batches = copy_rows(
        db,
        "question_bank_upload_batches",
        "repair_backup",
        "upload_id IN (SELECT upload_id FROM restore_upload_ids)",
    )
    restored_staging = copy_rows(
        db,
        "question_bank_upload_staging_items",
        "repair_backup",
        "id IN (SELECT id FROM restore_staging_ids)",
    )
    restored_mappings = copy_rows(
        db,
        "question_bank_source_qid_mappings",
        "repair_backup",
        "qid IN (SELECT qid FROM restore_candidate_qids)",
    )
    restored_cases = copy_rows(
        db,
        "question_bank_hash_review_cases",
        "repair_backup",
        "id IN (SELECT id FROM restore_cases)",
    )

    if restored_cases != expected:
        raise RuntimeError(f"pending case restore mismatch: expected={expected}, restored={restored_cases}")
    missing_incoming = int(db.execute(
        """
        SELECT COUNT(*) FROM restore_cases c
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_upload_staging_items i WHERE i.source_qid=c.source_qid
         )
        """
    ).fetchone()[0])
    missing_candidates = int(db.execute(
        """
        SELECT COUNT(*) FROM restore_cases c
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_questions q
              WHERE q.qid=c.candidate_qid AND q.status='active'
         )
        """
    ).fetchone()[0])
    mapping_conflicts = int(db.execute(
        """
        SELECT COUNT(*)
          FROM repair_backup.question_bank_source_qid_mappings old
          JOIN restore_candidate_qids wanted ON wanted.qid=old.qid
          JOIN main.question_bank_source_qid_mappings current ON current.source_qid=old.source_qid
         WHERE current.qid<>old.qid
        """
    ).fetchone()[0])
    if missing_incoming or missing_candidates or mapping_conflicts:
        raise RuntimeError(
            f"restore validation failed: missing_incoming={missing_incoming}, "
            f"missing_candidates={missing_candidates}, mapping_conflicts={mapping_conflicts}"
        )
    return {
        "cases": restored_cases,
        "questions": restored_questions,
        "batches": restored_batches,
        "staging": restored_staging,
        "mappings": restored_mappings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore only unresolved hash-review cases removed by cleanup.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--repair-backup", type=Path, default=DEFAULT_REPAIR_BACKUP)
    parser.add_argument("--preclear-backup", type=Path, default=DEFAULT_PRECLEAR_BACKUP)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    if args.confirm != "RESTORE_PENDING_HASH_REVIEWS":
        raise SystemExit("confirmation must be RESTORE_PENDING_HASH_REVIEWS")

    db_path = args.db.resolve()
    repair_backup = args.repair_backup.resolve()
    preclear_backup = args.preclear_backup.resolve()
    current_backup = backup_database(db_path, args.backup_dir.resolve())

    db = sqlite3.connect(str(db_path), timeout=120)
    try:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("ATTACH DATABASE ? AS repair_backup", (str(repair_backup),))
        db.execute("ATTACH DATABASE ? AS preclear", (str(preclear_backup),))
        db.execute("BEGIN IMMEDIATE")
        result = restore(db)
        db.commit()
        integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"backup={current_backup}")
    for key, value in result.items():
        print(f"restored.{key}={value}")
    print(f"integrity_check={integrity}")


if __name__ == "__main__":
    main()
