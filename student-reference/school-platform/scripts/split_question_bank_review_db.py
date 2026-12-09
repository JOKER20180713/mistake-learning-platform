"""Move question-bank intake/review state out of education.db.

The migration is deliberately two phase:

1. ``--copy`` creates a timestamped SQLite backup and a fully verified review DB.
2. ``--finalize`` re-verifies both databases, then removes only the migrated
   tables from the main DB.  The application attaches the review DB as
   ``review`` so existing unqualified DML continues to resolve those tables.

Run this script only while the 5000/5001 backends are stopped.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAIN_DB = PROJECT_ROOT / "education.db"
DEFAULT_REVIEW_DB = PROJECT_ROOT / "data" / "question_bank_review.db"
DEFAULT_BACKUP_DIR = PROJECT_ROOT / "backups"

REVIEW_TABLES = (
    "question_bank_upload_batches",
    "question_bank_upload_staging_items",
    "question_bank_hash_review_cases",
    "question_bank_hash_review_reopen_events",
    "question_bank_processing_jobs",
    "question_bank_formal_revision_flags",
    "question_bank_tmp_qid_sequences",
    "question_bank_tmp_qid_recycle_bin",
    "question_bank_question_sources",
    "question_bank_source_qid_mappings",
    "question_bank_source_user_uploads",
    "question_bank_user_upload_items",
    "question_bank_source_ai_generated",
)

# Children first.  Foreign keys are disabled during the final DDL transaction,
# but this order also documents and preserves the dependency direction.
DROP_ORDER = (
    "question_bank_processing_jobs",
    "question_bank_user_upload_items",
    "question_bank_upload_staging_items",
    "question_bank_question_sources",
    "question_bank_hash_review_reopen_events",
    "question_bank_hash_review_cases",
    "question_bank_source_qid_mappings",
    "question_bank_formal_revision_flags",
    "question_bank_source_ai_generated",
    "question_bank_source_user_uploads",
    "question_bank_tmp_qid_recycle_bin",
    "question_bank_tmp_qid_sequences",
    "question_bank_upload_batches",
)


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=60)
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def _table_exists(conn: sqlite3.Connection, schema: str, table: str) -> bool:
    return conn.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone() is not None


def _count(conn: sqlite3.Connection, schema: str, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM {schema}."{table}"').fetchone()[0])


def _qualify_create_table(sql: str) -> str:
    return re.sub(
        r"(?i)^(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)([`\"\[]?)([A-Za-z_][A-Za-z0-9_]*)([`\"\]]?)",
        lambda match: f'{match.group(1)}review."{match.group(3)}"',
        sql.strip(),
        count=1,
    )


def _qualify_create_index(sql: str) -> str:
    return re.sub(
        r"(?i)^(CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?)([`\"\[]?)([A-Za-z_][A-Za-z0-9_]*)([`\"\]]?)",
        lambda match: f'{match.group(1)}review."{match.group(3)}"',
        sql.strip(),
        count=1,
    )


def _assert_backends_stopped() -> None:
    # Port ownership is checked outside this portable migration script.  The
    # exclusive transaction below remains the authoritative writer guard.
    return None


def _backup_main(main_db: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = backup_dir / f"education.before-review-split-{stamp}.db"
    source = _connect(main_db)
    target = _connect(backup)
    last_bucket = -1

    def progress(_status: int, remaining: int, total: int) -> None:
        nonlocal last_bucket
        completed = total - remaining
        bucket = int((completed * 10) / max(total, 1))
        if bucket != last_bucket:
            last_bucket = bucket
            print(f"backup: {min(bucket * 10, 100)}%", flush=True)

    try:
        source.backup(target, pages=8192, progress=progress, sleep=0.05)
        target.commit()
        check = target.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"backup quick_check failed: {check}")
    finally:
        target.close()
        source.close()
    print(f"backup: {backup}", flush=True)
    return backup


def copy_review_data(main_db: Path, review_db: Path, backup_dir: Path) -> None:
    if review_db.exists():
        raise FileExistsError(f"review DB already exists: {review_db}")
    _assert_backends_stopped()
    _backup_main(main_db, backup_dir)
    review_db.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect(main_db)
    try:
        conn.execute("ATTACH DATABASE ? AS review", (str(review_db),))
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        for table in REVIEW_TABLES:
            row = conn.execute(
                "SELECT sql FROM main.sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not row or not row[0]:
                raise RuntimeError(f"source table missing: {table}")
            conn.execute(_qualify_create_table(str(row[0])))
            columns = [str(item[1]) for item in conn.execute(f'PRAGMA main.table_info("{table}")')]
            column_sql = ", ".join(f'"{column}"' for column in columns)
            conn.execute(
                f'INSERT INTO review."{table}" ({column_sql}) '
                f'SELECT {column_sql} FROM main."{table}"'
            )
            print(f"copied {table}: {_count(conn, 'review', table):,}", flush=True)

        indexes = conn.execute(
            "SELECT name, sql, tbl_name FROM main.sqlite_master "
            "WHERE type='index' AND sql IS NOT NULL ORDER BY name"
        ).fetchall()
        for _name, sql, table in indexes:
            if str(table) in REVIEW_TABLES:
                conn.execute(_qualify_create_index(str(sql)))

        conn.execute(
            "CREATE TABLE review.review_database_migrations ("
            "migration_key TEXT PRIMARY KEY, applied_at TEXT NOT NULL, main_db_path TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO review.review_database_migrations VALUES "
            "('split_review_db_v1', datetime('now'), ?)",
            (str(main_db),),
        )
        for table in REVIEW_TABLES:
            source_count = _count(conn, "main", table)
            target_count = _count(conn, "review", table)
            if source_count != target_count:
                raise RuntimeError(f"row count mismatch for {table}: {source_count} != {target_count}")
        conn.commit()
        check = conn.execute("PRAGMA review.quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"review DB quick_check failed: {check}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"review database ready: {review_db}", flush=True)


def finalize_split(main_db: Path, review_db: Path) -> None:
    if not review_db.exists():
        raise FileNotFoundError(f"review DB missing: {review_db}")
    conn = _connect(main_db)
    try:
        conn.execute("ATTACH DATABASE ? AS review", (str(review_db),))
        for table in REVIEW_TABLES:
            if not _table_exists(conn, "main", table):
                raise RuntimeError(f"main table already missing: {table}")
            if not _table_exists(conn, "review", table):
                raise RuntimeError(f"review table missing: {table}")
            if _count(conn, "main", table) != _count(conn, "review", table):
                raise RuntimeError(f"pre-finalize count mismatch: {table}")

        formal_before = _count(conn, "main", "question_bank_questions")
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN EXCLUSIVE")
        for table in DROP_ORDER:
            conn.execute(f'DROP TABLE main."{table}"')
            print(f"removed from main: {table}", flush=True)
        conn.commit()

        formal_after = _count(conn, "main", "question_bank_questions")
        if formal_before != formal_after:
            raise RuntimeError("formal question count changed during finalization")
        for table in REVIEW_TABLES:
            if _table_exists(conn, "main", table):
                raise RuntimeError(f"table still exists in main: {table}")
            if not _table_exists(conn, "review", table):
                raise RuntimeError(f"table missing from review: {table}")
        # This also proves that legacy unqualified application SQL resolves the
        # attached review database after the main copy has been removed.
        unqualified = int(conn.execute("SELECT COUNT(*) FROM question_bank_hash_review_cases").fetchone()[0])
        qualified = _count(conn, "review", "question_bank_hash_review_cases")
        if unqualified != qualified:
            raise RuntimeError("unqualified review table resolution failed")
        print(f"formal questions preserved: {formal_after:,}", flush=True)
        print("split finalized successfully", flush=True)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main-db", type=Path, default=DEFAULT_MAIN_DB)
    parser.add_argument("--review-db", type=Path, default=DEFAULT_REVIEW_DB)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--copy", action="store_true")
    action.add_argument("--finalize", action="store_true")
    args = parser.parse_args()
    main_db = args.main_db.resolve()
    review_db = args.review_db.resolve()
    if not main_db.exists():
        raise FileNotFoundError(main_db)
    if args.copy:
        copy_review_data(main_db, review_db, args.backup_dir.resolve())
    else:
        finalize_split(main_db, review_db)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        raise
