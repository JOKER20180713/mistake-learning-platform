from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")
os.environ.setdefault("SKIP_DATA_WARMUP", "1")
os.environ.setdefault("SKIP_RETRIEVER", "1")

from app.postgres_db import connect_postgres, postgres_enabled  # noqa: E402
from app.services.paper_practice import (  # noqa: E402
    HISTORICAL_PAPER_ID_MIGRATION_KEY,
    canonicalize_historical_student_material_ids,
)


TARGET_TABLES = (
    "learning_student_question_attempts",
    "learning_student_paper_practice_records",
    "learning_student_paper_mistake_items",
    "learning_mistake_book_items",
    "learning_practice_book_items",
)


def _table_exists(conn, table_name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _snapshot(conn) -> dict:
    tables: dict[str, dict[str, int]] = {}
    for table_name in TARGET_TABLES:
        if not _table_exists(conn, table_name):
            continue
        total = int(conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])
        alias_rows = int(
            conn.execute(
                f"""
                SELECT COUNT(*)
                FROM {table_name} AS activity
                JOIN question_bank_resource_nodes AS node
                  ON node.node_uid=activity.paper_id
                WHERE node.resource_table='question_bank_papers'
                  AND node.node_uid<>node.resource_id
                """
            ).fetchone()[0]
        )
        tables[table_name] = {"total": total, "alias_rows": alias_rows}

    judgement_counts: dict[str, int] = {}
    if _table_exists(conn, "learning_student_question_attempts"):
        for row in conn.execute(
            """
            SELECT COALESCE(judgement_state, '') AS state, COUNT(*) AS amount
            FROM learning_student_question_attempts
            GROUP BY COALESCE(judgement_state, '')
            ORDER BY state
            """
        ).fetchall():
            judgement_counts[str(row[0])] = int(row[1])

    backup_rows = 0
    if _table_exists(conn, "learning_material_id_migration_backup"):
        backup_rows = int(
            conn.execute(
                "SELECT COUNT(*) FROM learning_material_id_migration_backup WHERE migration_key=?",
                (HISTORICAL_PAPER_ID_MIGRATION_KEY,),
            ).fetchone()[0]
        )
    submitted_materials_without_attempts = 0
    missing_submission_rows: list[dict] = []
    if _table_exists(conn, "learning_student_paper_practice_records") and _table_exists(
        conn, "learning_student_question_attempts"
    ):
        missing_rows = conn.execute(
                """
                SELECT submitted.id, submitted.student_id, submitted.paper_id,
                       submitted.paper_title, submitted.subject,
                       submitted.last_practiced_at
                FROM learning_student_paper_practice_records AS submitted
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM learning_student_question_attempts AS attempt
                    WHERE attempt.student_id=submitted.student_id
                      AND attempt.paper_id=submitted.paper_id
                )
                ORDER BY submitted.id
                """
            ).fetchall()
        submitted_materials_without_attempts = len(missing_rows)
        for row in missing_rows:
            student_id = int(row[1])
            paper_id = str(row[2] or "")
            question_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM question_bank_paper_questions WHERE paper_id=?",
                    (paper_id,),
                ).fetchone()[0]
            )
            mistake_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM learning_student_paper_mistake_items
                    WHERE student_id=? AND paper_id=?
                    """,
                    (student_id, paper_id),
                ).fetchone()[0]
            )
            missing_submission_rows.append(
                {
                    "id": int(row[0]),
                    "student_id": student_id,
                    "paper_id": paper_id,
                    "paper_title": str(row[3] or ""),
                    "subject": str(row[4] or ""),
                    "last_practiced_at": str(row[5] or ""),
                    "question_count": question_count,
                    "mistake_count": mistake_count,
                }
            )
    return {
        "tables": tables,
        "judgement_counts": judgement_counts,
        "backup_rows": backup_rows,
        "submitted_materials_without_attempts": submitted_materials_without_attempts,
        "missing_submissions": missing_submission_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Canonicalize historical student material references without deleting activity data."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit the migration. Without this flag the transaction is rolled back.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run the scanner even if the migration ledger is already complete.",
    )
    args = parser.parse_args()

    if not postgres_enabled():
        raise SystemExit("DATABASE_URL must point to PostgreSQL")

    conn = connect_postgres()
    try:
        before = _snapshot(conn)
        result = canonicalize_historical_student_material_ids(conn, force=args.force)
        after = _snapshot(conn)

        for table_name, before_table in before["tables"].items():
            after_table = after["tables"][table_name]
            if before_table["total"] != after_table["total"]:
                raise RuntimeError(f"row count changed for {table_name}")
        if before["judgement_counts"] != after["judgement_counts"]:
            raise RuntimeError("question judgement totals changed")
        if sum(item["alias_rows"] for item in after["tables"].values()) != sum(
            result.get("skipped_conflicts_by_table", {}).values()
        ):
            raise RuntimeError("unexpected legacy aliases remain after migration")

        payload = {
            "mode": "apply" if args.apply else "dry-run",
            "result": result,
            "before": before,
            "after": after,
        }
        if args.apply:
            conn.commit()
        else:
            conn.rollback()
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
