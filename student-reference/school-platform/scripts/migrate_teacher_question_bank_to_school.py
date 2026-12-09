from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def configured_database_url() -> str:
    value = str(os.getenv("DATABASE_URL") or "").strip()
    if value:
        return value
    env_path = ROOT / ".env"
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, raw_value = line.split("=", 1)
            if key.strip() == "DATABASE_URL":
                return raw_value.strip().strip('"').strip("'")
    return ""


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def consistent_backup(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(source), timeout=30) as src, sqlite3.connect(str(target)) as dst:
        src.backup(dst)


def teacher_school_map(main: sqlite3.Connection) -> dict[int, int]:
    return {
        int(row["id"]): int(row["school_id"])
        for row in main.execute(
            "SELECT id, school_id FROM teacher_profiles WHERE school_id IS NOT NULL"
        ).fetchall()
    }


def audit(main: sqlite3.Connection, review: sqlite3.Connection) -> dict[str, int]:
    return {
        "nodes": int(main.execute(
            "SELECT COUNT(*) FROM question_bank_resource_nodes WHERE bank_scope='teacher'"
        ).fetchone()[0]),
        "resources": int(main.execute(
            "SELECT COUNT(*) FROM question_bank_resource_uids WHERE bank_scope='teacher'"
        ).fetchone()[0]),
        "papers": int(main.execute(
            "SELECT COUNT(*) FROM question_bank_papers WHERE bank_scope='teacher'"
        ).fetchone()[0]),
        "upload_batches": int(review.execute(
            "SELECT COUNT(*) FROM question_bank_upload_batches WHERE bank_scope='teacher'"
        ).fetchone()[0]),
    }


def require_school(mapping: dict[int, int], teacher_id: object, label: str) -> int:
    try:
        normalized = int(teacher_id)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{label}: invalid teacher owner {teacher_id!r}") from exc
    school_id = mapping.get(normalized)
    if not school_id:
        raise RuntimeError(f"{label}: teacher {normalized} is not bound to a school")
    return school_id


def migrate_main(main: sqlite3.Connection, mapping: dict[int, int]) -> dict[str, int]:
    changed = {"nodes": 0, "resources": 0, "papers": 0}
    main.execute("BEGIN IMMEDIATE")
    try:
        for row in main.execute(
            "SELECT node_uid, owner_id FROM question_bank_resource_nodes "
            "WHERE bank_scope='teacher' AND owner_type='teacher'"
        ).fetchall():
            school_id = require_school(mapping, row["owner_id"], f"node {row['node_uid']}")
            main.execute(
                "UPDATE question_bank_resource_nodes "
                "SET bank_scope='school', owner_type='school', owner_id=?, updated_at=datetime('now') "
                "WHERE node_uid=?",
                (school_id, row["node_uid"]),
            )
            changed["nodes"] += 1

        for row in main.execute(
            "SELECT resource_uid, owner_id FROM question_bank_resource_uids "
            "WHERE bank_scope='teacher' AND owner_type='teacher'"
        ).fetchall():
            school_id = require_school(mapping, row["owner_id"], f"resource {row['resource_uid']}")
            main.execute(
                "UPDATE question_bank_resource_uids "
                "SET bank_scope='school', owner_type='school', owner_id=?, updated_at=CURRENT_TIMESTAMP "
                "WHERE resource_uid=?",
                (school_id, row["resource_uid"]),
            )
            changed["resources"] += 1

        for row in main.execute(
            "SELECT paper_id, owner_teacher_id FROM question_bank_papers WHERE bank_scope='teacher'"
        ).fetchall():
            school_id = require_school(mapping, row["owner_teacher_id"], f"paper {row['paper_id']}")
            main.execute(
                "UPDATE question_bank_papers "
                "SET bank_scope='school', owner_school_id=?, owner_teacher_id=NULL, updated_at=CURRENT_TIMESTAMP "
                "WHERE paper_id=?",
                (school_id, row["paper_id"]),
            )
            changed["papers"] += 1

        main.commit()
    except Exception:
        main.rollback()
        raise
    return changed


def migrate_review(review: sqlite3.Connection, mapping: dict[int, int]) -> dict[str, int]:
    changed = {"upload_batches": 0, "staging_items": 0}
    review.execute("BEGIN IMMEDIATE")
    try:
        batches = review.execute(
            "SELECT upload_id, owner_id FROM question_bank_upload_batches "
            "WHERE bank_scope='teacher' AND owner_type='teacher'"
        ).fetchall()
        for batch in batches:
            school_id = require_school(mapping, batch["owner_id"], f"upload {batch['upload_id']}")
            review.execute(
                "UPDATE question_bank_upload_batches "
                "SET bank_scope='school', owner_type='school', owner_id=?, updated_at=datetime('now') "
                "WHERE upload_id=?",
                (str(school_id), batch["upload_id"]),
            )
            changed["upload_batches"] += 1
            items = review.execute(
                "SELECT id, payload_json FROM question_bank_upload_staging_items WHERE upload_id=?",
                (batch["upload_id"],),
            ).fetchall()
            for item in items:
                payload = json.loads(str(item["payload_json"] or "{}"))
                if not isinstance(payload, dict):
                    raise RuntimeError(f"staging item {item['id']}: payload_json is not an object")
                payload["bank_scope"] = "school"
                payload["owner_type"] = "school"
                payload["owner_id"] = school_id
                review.execute(
                    "UPDATE question_bank_upload_staging_items "
                    "SET payload_json=?, updated_at=datetime('now') WHERE id=?",
                    (json.dumps(payload, ensure_ascii=False), item["id"]),
                )
                changed["staging_items"] += 1
        review.commit()
    except Exception:
        review.rollback()
        raise
    return changed


def postgres_audit(conn: Any) -> dict[str, int]:
    queries = {
        "nodes": "SELECT COUNT(*) AS count FROM question_bank_resource_nodes WHERE bank_scope='teacher'",
        "resources": "SELECT COUNT(*) AS count FROM question_bank_resource_uids WHERE bank_scope='teacher'",
        "papers": "SELECT COUNT(*) AS count FROM question_bank_papers WHERE bank_scope='teacher'",
        "upload_batches": "SELECT COUNT(*) AS count FROM review.question_bank_upload_batches WHERE bank_scope='teacher'",
        "staging_items": """
            SELECT COUNT(*) AS count
            FROM review.question_bank_upload_staging_items AS item
            JOIN review.question_bank_upload_batches AS batch USING (upload_id)
            WHERE batch.bank_scope='teacher'
        """,
    }
    result: dict[str, int] = {}
    with conn.cursor() as cursor:
        for key, statement in queries.items():
            cursor.execute(statement)
            result[key] = int(cursor.fetchone()["count"])
    return result


def postgres_teacher_school_map(conn: Any) -> dict[int, int]:
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, school_id FROM teacher_profiles WHERE school_id IS NOT NULL")
        return {int(row["id"]): int(row["school_id"]) for row in cursor.fetchall()}


def postgres_affected_rows(conn: Any) -> dict[str, list[dict[str, Any]]]:
    statements = {
        "nodes": "SELECT * FROM question_bank_resource_nodes WHERE bank_scope='teacher' ORDER BY node_uid",
        "resources": "SELECT * FROM question_bank_resource_uids WHERE bank_scope='teacher' ORDER BY resource_uid",
        "papers": "SELECT * FROM question_bank_papers WHERE bank_scope='teacher' ORDER BY paper_id",
        "upload_batches": "SELECT * FROM review.question_bank_upload_batches WHERE bank_scope='teacher' ORDER BY upload_id",
        "staging_items": """
            SELECT item.*
            FROM review.question_bank_upload_staging_items AS item
            JOIN review.question_bank_upload_batches AS batch USING (upload_id)
            WHERE batch.bank_scope='teacher'
            ORDER BY item.upload_id, item.id
        """,
    }
    snapshot: dict[str, list[dict[str, Any]]] = {}
    with conn.cursor() as cursor:
        for key, statement in statements.items():
            cursor.execute(statement)
            snapshot[key] = [dict(row) for row in cursor.fetchall()]
    return snapshot


def validate_postgres_snapshot(
    snapshot: dict[str, list[dict[str, Any]]], mapping: dict[int, int]
) -> None:
    for row in snapshot["nodes"]:
        require_school(mapping, row.get("owner_id"), f"node {row.get('node_uid')}")
    for row in snapshot["resources"]:
        require_school(mapping, row.get("owner_id"), f"resource {row.get('resource_uid')}")
    for row in snapshot["papers"]:
        require_school(mapping, row.get("owner_teacher_id"), f"paper {row.get('paper_id')}")
    for row in snapshot["upload_batches"]:
        require_school(mapping, row.get("owner_id"), f"upload {row.get('upload_id')}")
    for row in snapshot["staging_items"]:
        payload = json.loads(str(row.get("payload_json") or "{}"))
        if not isinstance(payload, dict):
            raise RuntimeError(f"staging item {row.get('id')}: payload_json is not an object")


def write_postgres_snapshot(
    snapshot: dict[str, list[dict[str, Any]]], stamp: str
) -> Path:
    backup_dir = ROOT / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"postgres-question-bank.before-school-bank-{stamp}.json.gz"
    with gzip.open(target, "wt", encoding="utf-8") as handle:
        json.dump(snapshot, handle, ensure_ascii=False, default=str)
    return target


def migrate_postgres(conn: Any) -> dict[str, int]:
    changed: dict[str, int] = {}
    with conn.transaction():
        with conn.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '5s'")
            cursor.execute("SET LOCAL statement_timeout = '30s'")
            cursor.execute(
                """
                UPDATE question_bank_resource_nodes AS node
                SET bank_scope='school', owner_type='school', owner_id=teacher.school_id,
                    updated_at=CURRENT_TIMESTAMP
                FROM teacher_profiles AS teacher
                WHERE node.bank_scope='teacher' AND node.owner_type='teacher'
                  AND teacher.id=node.owner_id AND teacher.school_id IS NOT NULL
                """
            )
            changed["nodes"] = cursor.rowcount
            cursor.execute(
                """
                UPDATE question_bank_resource_uids AS resource
                SET bank_scope='school', owner_type='school', owner_id=teacher.school_id,
                    updated_at=CURRENT_TIMESTAMP
                FROM teacher_profiles AS teacher
                WHERE resource.bank_scope='teacher' AND resource.owner_type='teacher'
                  AND teacher.id=resource.owner_id AND teacher.school_id IS NOT NULL
                """
            )
            changed["resources"] = cursor.rowcount
            cursor.execute(
                """
                UPDATE question_bank_papers AS paper
                SET bank_scope='school', owner_school_id=teacher.school_id,
                    owner_teacher_id=NULL, updated_at=CURRENT_TIMESTAMP
                FROM teacher_profiles AS teacher
                WHERE paper.bank_scope='teacher' AND teacher.id=paper.owner_teacher_id
                  AND teacher.school_id IS NOT NULL
                """
            )
            changed["papers"] = cursor.rowcount
            cursor.execute(
                """
                UPDATE review.question_bank_upload_staging_items AS item
                SET payload_json=(
                    item.payload_json::jsonb || jsonb_build_object(
                        'bank_scope', 'school',
                        'owner_type', 'school',
                        'owner_id', teacher.school_id
                    )
                )::text,
                    updated_at=CURRENT_TIMESTAMP
                FROM review.question_bank_upload_batches AS batch
                JOIN teacher_profiles AS teacher
                  ON teacher.id=CAST(batch.owner_id AS BIGINT)
                WHERE item.upload_id=batch.upload_id AND batch.bank_scope='teacher'
                  AND batch.owner_type='teacher' AND teacher.school_id IS NOT NULL
                """
            )
            changed["staging_items"] = cursor.rowcount
            cursor.execute(
                """
                UPDATE review.question_bank_upload_batches AS batch
                SET bank_scope='school', owner_type='school', owner_id=teacher.school_id::text,
                    updated_at=CURRENT_TIMESTAMP
                FROM teacher_profiles AS teacher
                WHERE batch.bank_scope='teacher' AND batch.owner_type='teacher'
                  AND teacher.id=CAST(batch.owner_id AS BIGINT)
                  AND teacher.school_id IS NOT NULL
                """
            )
            changed["upload_batches"] = cursor.rowcount
    return changed


def run_postgres(database_url: str, apply: bool) -> None:
    if not database_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError("PostgreSQL migration requires psycopg") from exc

    with psycopg.connect(database_url, row_factory=dict_row, autocommit=True) as conn:
        before = postgres_audit(conn)
        print(json.dumps({"mode": "apply" if apply else "dry-run", "backend": "postgresql", "before": before}, ensure_ascii=False))
        if not apply:
            return
        mapping = postgres_teacher_school_map(conn)
        snapshot = postgres_affected_rows(conn)
        validate_postgres_snapshot(snapshot, mapping)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = write_postgres_snapshot(snapshot, stamp)
        changed = migrate_postgres(conn)
        after = postgres_audit(conn)
        print(json.dumps({
            "changed": changed,
            "after": after,
            "backups": [str(backup)],
        }, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Promote legacy teacher question-bank ownership to the bound school."
    )
    parser.add_argument("--db", type=Path, default=ROOT / "education.db")
    parser.add_argument(
        "--review-db", type=Path, default=ROOT / "data" / "question_bank_review.db"
    )
    parser.add_argument(
        "--postgres",
        action="store_true",
        help="Migrate the configured PostgreSQL runtime database instead of SQLite.",
    )
    parser.add_argument("--database-url", default="")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.postgres:
        run_postgres(str(args.database_url or configured_database_url()).strip(), args.apply)
        return
    db_path = args.db.resolve()
    review_path = args.review_db.resolve()
    if not db_path.is_file() or not review_path.is_file():
        raise FileNotFoundError(f"database missing: {db_path} / {review_path}")

    with connect(db_path) as main_db, connect(review_path) as review_db:
        before = audit(main_db, review_db)
        print(json.dumps({"mode": "apply" if args.apply else "dry-run", "before": before}, ensure_ascii=False))
        if not args.apply:
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = ROOT / "backups"
        main_backup = backup_dir / f"education.db.before-school-bank-{stamp}"
        review_backup = backup_dir / f"question_bank_review.db.before-school-bank-{stamp}"
        consistent_backup(db_path, main_backup)
        consistent_backup(review_path, review_backup)
        mapping = teacher_school_map(main_db)
        changed = {
            **migrate_main(main_db, mapping),
            **migrate_review(review_db, mapping),
        }
        after = audit(main_db, review_db)
        print(json.dumps({
            "changed": changed,
            "after": after,
            "backups": [str(main_backup), str(review_backup)],
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
