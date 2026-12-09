# -*- coding: utf-8 -*-
# Historical one-time repair script. Do not use this for routine cleanup.
# Routine age-based cleanup must use cleanup_old_question_bank_associations.py,
# which never deletes papers, formal questions, batches or hash-review audits.
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "education.db"
DEFAULT_BACKUP_DIR = PROJECT_ROOT / "backups"


COUNT_TABLES = (
    "question_bank_questions",
    "question_bank_source_qid_mappings",
    "question_bank_question_sources",
    "question_bank_upload_staging_items",
    "question_bank_upload_batches",
    "question_bank_hash_review_cases",
    "question_bank_hash_review_reopen_events",
    "question_bank_paper_questions",
    "question_bank_papers",
    "question_bank_resource_nodes",
    "question_bank_resource_uids",
)


def counts(db: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in COUNT_TABLES
    }


def scalar(db: sqlite3.Connection, sql: str) -> int:
    return int(db.execute(sql).fetchone()[0])


def backup_database(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / (
        f"education.before_partial_reset_reference_repair_{datetime.now():%Y%m%d_%H%M%S}.db"
    )
    source = sqlite3.connect(str(db_path), timeout=120)
    target = sqlite3.connect(str(backup_path), timeout=120)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return backup_path


def repair(db: sqlite3.Connection) -> None:
    # A batch is current when at least one of its staging rows points to a
    # surviving formal question, or when it owns a current hash-review case.
    db.execute("CREATE TEMP TABLE keep_upload_ids (upload_id TEXT PRIMARY KEY)")
    db.execute(
        """
        INSERT OR IGNORE INTO keep_upload_ids(upload_id)
        SELECT DISTINCT i.upload_id
          FROM question_bank_upload_staging_items i
          JOIN question_bank_questions q ON q.qid=i.formal_qid
        """
    )
    db.execute(
        """
        INSERT OR IGNORE INTO keep_upload_ids(upload_id)
        SELECT DISTINCT h.first_upload_id
          FROM question_bank_hash_review_cases h
          JOIN question_bank_questions q ON q.qid=h.candidate_qid
         WHERE h.first_upload_id IS NOT NULL
        """
    )

    # Remove rows whose canonical formal qid disappeared during the partial
    # reset. A valid active mapping is never overwritten or deleted here.
    db.execute(
        """
        DELETE FROM question_bank_source_qid_mappings
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_questions q WHERE q.qid=question_bank_source_qid_mappings.qid
         )
        """
    )
    db.execute(
        """
        DELETE FROM question_bank_question_sources
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_questions q WHERE q.qid=question_bank_question_sources.qid
         )
        """
    )
    db.execute(
        """
        DELETE FROM question_bank_paper_questions
         WHERE NOT EXISTS (
             SELECT 1
               FROM question_bank_questions q
              WHERE q.id=question_bank_paper_questions.question_id
                AND q.qid=question_bank_paper_questions.qid
         )
        """
    )

    # Old review cases can otherwise surface candidates that no longer exist.
    db.execute(
        """
        DELETE FROM question_bank_hash_review_cases
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_questions q
              WHERE q.qid=question_bank_hash_review_cases.candidate_qid
         )
           AND NOT EXISTS (
             SELECT 1 FROM question_bank_questions q
              WHERE q.qid=question_bank_hash_review_cases.result_qid
         )
        """
    )
    db.execute(
        """
        DELETE FROM question_bank_hash_review_reopen_events
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_hash_review_cases h
              WHERE h.id=question_bank_hash_review_reopen_events.creator_case_id
         )
        """
    )

    db.execute(
        "DELETE FROM question_bank_upload_staging_items "
        "WHERE upload_id NOT IN (SELECT upload_id FROM keep_upload_ids)"
    )
    db.execute(
        "DELETE FROM question_bank_upload_batches "
        "WHERE upload_id NOT IN (SELECT upload_id FROM keep_upload_ids)"
    )

    # A paper remains only if at least one relation still resolves by both the
    # internal id and the permanent 10-digit qid.
    db.execute(
        """
        DELETE FROM question_bank_papers
         WHERE NOT EXISTS (
             SELECT 1 FROM question_bank_paper_questions pq
              WHERE pq.paper_id=question_bank_papers.paper_id
         )
        """
    )

    # Retain current paper nodes and every folder ancestor needed to display
    # their hierarchy. All other nodes belong to the pre-reset catalogue.
    db.execute("CREATE TEMP TABLE keep_node_uids (node_uid TEXT PRIMARY KEY)")
    db.execute(
        """
        INSERT OR IGNORE INTO keep_node_uids(node_uid)
        SELECT n.node_uid
          FROM question_bank_resource_nodes n
          JOIN question_bank_papers p
            ON n.resource_table='question_bank_papers' AND n.resource_id=p.paper_id
        """
    )
    db.execute(
        """
        INSERT OR IGNORE INTO keep_node_uids(node_uid)
        WITH RECURSIVE ancestors(node_uid, parent_node_uid) AS (
            SELECT n.node_uid, n.parent_node_uid
              FROM question_bank_resource_nodes n
              JOIN keep_node_uids k ON k.node_uid=n.node_uid
            UNION
            SELECT p.node_uid, p.parent_node_uid
              FROM question_bank_resource_nodes p
              JOIN ancestors a ON p.node_uid=a.parent_node_uid
        )
        SELECT node_uid FROM ancestors
        """
    )
    db.execute(
        "DELETE FROM question_bank_resource_nodes "
        "WHERE node_uid NOT IN (SELECT node_uid FROM keep_node_uids)"
    )
    db.execute(
        """
        DELETE FROM question_bank_resource_uids
         WHERE resource_type='paper'
           AND NOT EXISTS (
               SELECT 1 FROM question_bank_papers p
                WHERE p.paper_id=question_bank_resource_uids.resource_id
           )
        """
    )


def validate(db: sqlite3.Connection, expected_questions: int) -> dict[str, int]:
    checks = {
        "questions": scalar(db, "SELECT COUNT(*) FROM question_bank_questions"),
        "orphan_mappings": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_source_qid_mappings m "
            "LEFT JOIN question_bank_questions q ON q.qid=m.qid WHERE q.qid IS NULL",
        ),
        "orphan_sources": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_question_sources s "
            "LEFT JOIN question_bank_questions q ON q.qid=s.qid WHERE q.qid IS NULL",
        ),
        "invalid_paper_links": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_paper_questions pq "
            "LEFT JOIN question_bank_questions q ON q.id=pq.question_id AND q.qid=pq.qid "
            "WHERE q.id IS NULL",
        ),
        "invalid_staging_formal_qids": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_upload_staging_items i "
            "LEFT JOIN question_bank_questions q ON q.qid=i.formal_qid "
            "WHERE i.formal_qid IS NOT NULL AND i.formal_qid<>'' AND q.qid IS NULL",
        ),
        "invalid_hash_candidates": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_hash_review_cases h "
            "LEFT JOIN question_bank_questions q ON q.qid=h.candidate_qid "
            "WHERE q.qid IS NULL",
        ),
        "empty_papers": scalar(
            db,
            "SELECT COUNT(*) FROM question_bank_papers p "
            "WHERE NOT EXISTS (SELECT 1 FROM question_bank_paper_questions pq WHERE pq.paper_id=p.paper_id)",
        ),
    }
    if checks["questions"] != expected_questions:
        raise RuntimeError(f"formal question count changed: {expected_questions} -> {checks['questions']}")
    broken = {key: value for key, value in checks.items() if key != "questions" and value}
    if broken:
        raise RuntimeError(f"reference validation failed: {broken}")
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair references left by a partial formal-question reset.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    if args.confirm != "REPAIR_PARTIAL_RESET_REFERENCES":
        raise SystemExit("confirmation must be REPAIR_PARTIAL_RESET_REFERENCES")

    db_path = args.db.resolve()
    backup_path = backup_database(db_path, args.backup_dir.resolve())
    db = sqlite3.connect(str(db_path), timeout=120)
    try:
        db.execute("PRAGMA foreign_keys=OFF")
        before = counts(db)
        expected_questions = before["question_bank_questions"]
        db.execute("BEGIN IMMEDIATE")
        repair(db)
        checks = validate(db, expected_questions)
        after = counts(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"backup={backup_path}")
    for table in COUNT_TABLES:
        print(f"{table}: {before[table]} -> {after[table]}")
    for name, value in checks.items():
        print(f"check.{name}={value}")


if __name__ == "__main__":
    main()
