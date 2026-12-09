# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "education.db"
DEFAULT_BASE = ROOT / "backups" / "education.before_resource_uid_backfill_20260809_033953.db"
DEFAULT_PROGRESS = ROOT / "backups" / "education.hash_review_progress_20260809_123147.db"


def restore_file(source_path: Path, destination_path: Path) -> None:
    source = sqlite3.connect(str(source_path), timeout=120)
    destination = sqlite3.connect(str(destination_path), timeout=120)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def common_columns(db: sqlite3.Connection, table: str, source_schema: str, *, exclude: set[str] | None = None) -> list[str]:
    excluded = exclude or set()
    target = [str(row[1]) for row in db.execute(f"PRAGMA main.table_info({table})")]
    source = {str(row[1]) for row in db.execute(f"PRAGMA {source_schema}.table_info({table})")}
    return [column for column in target if column in source and column not in excluded]


def insert_ignore_from_progress(
    db: sqlite3.Connection,
    table: str,
    where_sql: str,
    *,
    exclude: set[str] | None = None,
) -> None:
    columns = common_columns(db, table, "progress", exclude=exclude)
    names = ", ".join(f'"{column}"' for column in columns)
    db.execute(
        f"INSERT OR IGNORE INTO main.{table} ({names}) "
        f"SELECT {names} FROM progress.{table} WHERE {where_sql}"
    )


def overlay_hash_review_progress(db: sqlite3.Connection) -> None:
    db.execute("CREATE TEMP TABLE progress_cases AS SELECT * FROM progress.question_bank_hash_review_cases")
    db.execute(
        """
        CREATE TEMP TABLE needed_qids AS
        SELECT candidate_qid AS qid FROM progress_cases WHERE candidate_qid IS NOT NULL AND candidate_qid<>''
        UNION
        SELECT result_qid AS qid FROM progress_cases WHERE result_qid IS NOT NULL AND result_qid<>''
        """
    )
    db.execute(
        """
        CREATE TEMP TABLE needed_staging_ids AS
        SELECT DISTINCT i.id
          FROM progress.question_bank_upload_staging_items i
         WHERE i.source_qid IN (SELECT source_qid FROM progress_cases)
            OR i.formal_qid IN (SELECT qid FROM needed_qids)
        """
    )
    db.execute(
        """
        CREATE TEMP TABLE needed_upload_ids AS
        SELECT DISTINCT i.upload_id
          FROM progress.question_bank_upload_staging_items i
         WHERE i.id IN (SELECT id FROM needed_staging_ids)
        """
    )

    # Keep only unresolved legacy cases, then overlay every case from the
    # progress snapshot. Previously resolved legacy history stays archived in
    # the backup rather than returning to the active review workspace.
    db.execute("DELETE FROM question_bank_hash_review_cases WHERE status<>'pending'")

    insert_ignore_from_progress(
        db,
        "question_bank_questions",
        "qid IN (SELECT qid FROM needed_qids)",
        exclude={"id"},
    )

    batch_columns = common_columns(db, "question_bank_upload_batches", "progress")
    batch_names = ", ".join(f'"{column}"' for column in batch_columns)
    batch_updates = ", ".join(
        f'"{column}"=excluded."{column}"' for column in batch_columns if column != "upload_id"
    )
    db.execute(
        f"""
        INSERT INTO question_bank_upload_batches ({batch_names})
        SELECT {batch_names} FROM progress.question_bank_upload_batches
         WHERE upload_id IN (SELECT upload_id FROM needed_upload_ids)
        ON CONFLICT(upload_id) DO UPDATE SET {batch_updates}
        """
    )

    staging_columns = common_columns(db, "question_bank_upload_staging_items", "progress", exclude={"id"})
    staging_names = ", ".join(f'"{column}"' for column in staging_columns)
    # Older snapshots did not yet have the later UNIQUE(upload_id, tmp_qid)
    # index. Replace only the selected rows explicitly so the rollback works
    # against both schema generations.
    db.execute(
        """
        DELETE FROM question_bank_upload_staging_items
         WHERE EXISTS (
             SELECT 1
               FROM progress.question_bank_upload_staging_items incoming
              WHERE incoming.id IN (SELECT id FROM needed_staging_ids)
                AND incoming.upload_id=question_bank_upload_staging_items.upload_id
                AND incoming.tmp_qid=question_bank_upload_staging_items.tmp_qid
         )
        """
    )
    db.execute(
        f"""
        INSERT INTO question_bank_upload_staging_items ({staging_names})
        SELECT {staging_names} FROM progress.question_bank_upload_staging_items
         WHERE id IN (SELECT id FROM needed_staging_ids)
        """
    )
    # Only hash-review-dependent staging rows are overlaid, not the source
    # batch's complete item set. Never retain a terminal batch status here:
    # the next intake pass must reconcile the batch against its source JSON.
    db.execute(
        """
        UPDATE question_bank_upload_batches
           SET status='reviewing', reviewed_at=NULL, updated_at=datetime('now')
         WHERE upload_id IN (SELECT upload_id FROM needed_upload_ids)
        """
    )

    db.execute(
        """
        INSERT INTO question_bank_source_qid_mappings (
            source_qid, qid, first_upload_id, first_tmp_qid,
            created_by_id, created_by_name, created_at, updated_at
        )
        SELECT m.source_qid, m.qid, m.first_upload_id, m.first_tmp_qid,
               m.created_by_id, m.created_by_name, m.created_at, m.updated_at
          FROM progress.question_bank_source_qid_mappings m
         WHERE m.source_qid IN (SELECT source_qid FROM progress_cases)
            OR m.qid IN (SELECT qid FROM needed_qids)
        ON CONFLICT(source_qid) DO UPDATE SET
            qid=excluded.qid,
            first_upload_id=excluded.first_upload_id,
            first_tmp_qid=excluded.first_tmp_qid,
            created_by_id=excluded.created_by_id,
            created_by_name=excluded.created_by_name,
            updated_at=excluded.updated_at
        """
    )

    source_columns = common_columns(db, "question_bank_question_sources", "progress", exclude={"id"})
    source_names = ", ".join(f'"{column}"' for column in source_columns)
    db.execute(
        """
        DELETE FROM question_bank_question_sources
         WHERE EXISTS (
             SELECT 1
               FROM progress.question_bank_question_sources incoming
              WHERE (incoming.source_qid IN (SELECT source_qid FROM progress_cases)
                  OR incoming.qid IN (SELECT qid FROM needed_qids))
                AND incoming.upload_id=question_bank_question_sources.upload_id
                AND incoming.tmp_qid=question_bank_question_sources.tmp_qid
         )
        """
    )
    db.execute(
        f"""
        INSERT INTO question_bank_question_sources ({source_names})
        SELECT {source_names} FROM progress.question_bank_question_sources
         WHERE source_qid IN (SELECT source_qid FROM progress_cases)
            OR qid IN (SELECT qid FROM needed_qids)
        """
    )

    # Preserve paper context for newly created audit results. Relational ids
    # are resolved again by permanent qid, so post-reset integer ids never leak
    # into the restored database.
    db.execute(
        """
        CREATE TEMP TABLE needed_paper_ids AS
        SELECT DISTINCT pq.paper_id
          FROM progress.question_bank_paper_questions pq
         WHERE pq.qid IN (SELECT qid FROM needed_qids)
        """
    )
    insert_ignore_from_progress(
        db,
        "question_bank_papers",
        "paper_id IN (SELECT paper_id FROM needed_paper_ids)",
    )
    link_columns = [
        "paper_id", "question_order", "question_no", "section", "question_type", "score",
        "source_json_path", "created_at", "source_category", "source_ref_id", "source_label",
        "node_uid", "qid",
    ]
    available = set(common_columns(db, "question_bank_paper_questions", "progress", exclude={"question_id"}))
    link_columns = [column for column in link_columns if column in available]
    insert_columns = ["paper_id", "question_id", *[c for c in link_columns if c != "paper_id"]]
    select_columns = ["pq.paper_id", "q.id", *[f'pq."{c}"' for c in link_columns if c != "paper_id"]]
    db.execute(
        f"""
        INSERT OR IGNORE INTO question_bank_paper_questions (
            {', '.join(f'"{c}"' for c in insert_columns)}
        )
        SELECT {', '.join(select_columns)}
          FROM progress.question_bank_paper_questions pq
          JOIN question_bank_questions q ON q.qid=pq.qid
         WHERE pq.qid IN (SELECT qid FROM needed_qids)
        """
    )

    case_columns = [
        "source_qid", "candidate_qid", "content_hash", "status", "case_origin",
        "first_upload_id", "first_tmp_qid", "result_qid", "review_note",
        "reviewed_by_id", "reviewed_by_name", "reviewed_at", "created_at", "updated_at",
    ]
    case_names = ", ".join(case_columns)
    case_updates = ", ".join(
        f"{column}=excluded.{column}" for column in case_columns if column != "source_qid"
    )
    db.execute(
        f"""
        INSERT INTO question_bank_hash_review_cases ({case_names})
        SELECT {case_names} FROM progress_cases WHERE 1
        ON CONFLICT(source_qid) DO UPDATE SET {case_updates}
        """
    )

    # Preserve allocator high-water marks from the progress snapshot so newly
    # overlaid qids can never be allocated again.
    db.execute(
        """
        UPDATE question_bank_qid_sequences
           SET next_value=MAX(
               next_value,
               COALESCE((SELECT next_value FROM progress.question_bank_qid_sequences WHERE name='question'), 0),
               COALESCE((SELECT MAX(CAST(qid AS INTEGER))+1 FROM question_bank_questions), 0)
           )
         WHERE name='question'
        """
    )
    db.execute(
        """
        UPDATE question_bank_tmp_qid_sequences
           SET next_value=MAX(
               next_value,
               COALESCE((SELECT next_value FROM progress.question_bank_tmp_qid_sequences WHERE name='question_upload_tmp'), 0),
               COALESCE((
                   SELECT MAX(CAST(SUBSTR(tmp_qid, 4) AS INTEGER))+1
                     FROM question_bank_upload_staging_items
                    WHERE tmp_qid GLOB 'tmp[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'
               ), 0)
           )
         WHERE name='question_upload_tmp'
        """
    )


def validate(db: sqlite3.Connection) -> None:
    expected_cases = int(db.execute("SELECT COUNT(*) FROM progress.question_bank_hash_review_cases").fetchone()[0])
    actual_cases = int(db.execute("SELECT COUNT(*) FROM question_bank_hash_review_cases").fetchone()[0])
    if actual_cases != expected_cases:
        raise RuntimeError(f"hash case count mismatch: expected={expected_cases}, actual={actual_cases}")
    for label, sql in {
        "missing_candidate": """
            SELECT COUNT(*) FROM question_bank_hash_review_cases h
             WHERE NOT EXISTS (SELECT 1 FROM question_bank_questions q WHERE q.qid=h.candidate_qid)
        """,
        "missing_result": """
            SELECT COUNT(*) FROM question_bank_hash_review_cases h
             WHERE h.result_qid IS NOT NULL AND h.result_qid<>''
               AND NOT EXISTS (SELECT 1 FROM question_bank_questions q WHERE q.qid=h.result_qid)
        """,
        "missing_incoming": """
            SELECT COUNT(*) FROM question_bank_hash_review_cases h
             WHERE NOT EXISTS (SELECT 1 FROM question_bank_upload_staging_items i WHERE i.source_qid=h.source_qid)
        """,
        "orphan_mapping": """
            SELECT COUNT(*) FROM question_bank_source_qid_mappings m
             WHERE NOT EXISTS (SELECT 1 FROM question_bank_questions q WHERE q.qid=m.qid)
        """,
    }.items():
        value = int(db.execute(sql).fetchone()[0])
        if value:
            raise RuntimeError(f"{label}={value}")
    if int(db.execute("SELECT COUNT(*) FROM question_bank_papers").fetchone()[0]) < 4391:
        raise RuntimeError("restored paper count is below rollback baseline")
    if int(db.execute("SELECT COUNT(*) FROM question_bank_paper_questions").fetchone()[0]) < 65054:
        raise RuntimeError("restored paper-question relation count is below rollback baseline")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rollback the question bank while preserving current hash-review progress.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--base", type=Path, default=DEFAULT_BASE)
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    if args.confirm != "ROLLBACK_KEEP_HASH_PROGRESS":
        raise SystemExit("confirmation must be ROLLBACK_KEEP_HASH_PROGRESS")

    db_path = args.db.resolve()
    base_path = args.base.resolve()
    progress_path = args.progress.resolve()
    try:
        restore_file(base_path, db_path)
        db = sqlite3.connect(str(db_path), timeout=120)
        try:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("ATTACH DATABASE ? AS progress", (str(progress_path),))
            db.execute("BEGIN IMMEDIATE")
            overlay_hash_review_progress(db)
            validate(db)
            db.commit()
            summary = db.execute(
                "SELECT status, COUNT(*) FROM question_bank_hash_review_cases GROUP BY status ORDER BY status"
            ).fetchall()
            result = {
                "questions": db.execute("SELECT COUNT(*) FROM question_bank_questions").fetchone()[0],
                "papers": db.execute("SELECT COUNT(*) FROM question_bank_papers").fetchone()[0],
                "paper_links": db.execute("SELECT COUNT(*) FROM question_bank_paper_questions").fetchone()[0],
                "cases": summary,
                "integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    except Exception:
        # The progress snapshot is also a complete safety backup. Put it back
        # automatically if either the overlay or validation fails.
        restore_file(progress_path, db_path)
        raise

    print(f"base={base_path}")
    print(f"progress={progress_path}")
    for key, value in result.items():
        print(f"{key}={value}")


if __name__ == "__main__":
    main()
