from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")
os.environ.setdefault("SKIP_DATA_WARMUP", "1")
os.environ.setdefault("SKIP_RETRIEVER", "1")

from app import create_app  # noqa: E402
from app.db import get_connection  # noqa: E402
from app.routes.school_teacher.question_bank import _paper_page_payload  # noqa: E402
from app.services.material_completion import save_student_material_completion  # noqa: E402
from app.services.real_paper.question_builder import _load_generated_book_detail  # noqa: E402


RETARGET_MIGRATION_KEY = "retarget_historical_attempt_item_keys_v2"
BACKFILL_MIGRATION_KEY = "complete_historical_submitted_material_judgements_v1"
TITLE_ALIAS_MIGRATION_KEY = "canonicalize_historical_material_ids_by_unique_title_v1"
BOOK_ALIAS_MIGRATION_KEY = "canonicalize_historical_practice_book_ids_v1"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _attempt_item_key(question_id: Any, sub_question: Any) -> str:
    qid = _text(question_id)
    sub = _text(sub_question)
    if sub.startswith("label:"):
        return f"{qid}#{sub.split(':', 1)[1]}"
    if sub.startswith("sub:"):
        return f"{qid}-sub{sub.split(':', 1)[1]}"
    return qid


def _current_item(item: dict[str, Any]) -> dict[str, str]:
    key = _text(item.get("item_key") or item.get("key"))
    qid = _text(item.get("qid") or item.get("parent_qid"))
    label = _text(item.get("label") or item.get("question_no"))
    sub_question = f"label:{label}" if "#" in key and label else ""
    return {
        "item_key": key,
        "qid": qid,
        "label": label,
        "sub_question": sub_question,
    }


def _audit_items(
    conn,
    *,
    student_id: int,
    paper_id: str,
    paper_title: str,
    submitted_at: str,
    raw_items: list[dict[str, Any]],
    material_type: str,
    book_id: int | None = None,
) -> dict[str, Any]:
    current_items = {
        item["item_key"]: item
        for item in (
            _current_item(raw)
            for raw in raw_items
            if isinstance(raw, dict)
        )
        if item["item_key"] and item["qid"]
    }
    attempt_rows = conn.execute(
        """
        SELECT id, question_id, sub_question, judgement_state, created_at
        FROM learning_student_question_attempts
        WHERE student_id=? AND paper_id=?
        ORDER BY id
        """,
        (student_id, paper_id),
    ).fetchall()
    attempts = [
        {
            "id": int(row["id"]),
            "question_id": _text(row["question_id"]),
            "sub_question": _text(row["sub_question"]),
            "state": _text(row["judgement_state"]),
            "created_at": _text(row["created_at"]),
            "item_key": _attempt_item_key(row["question_id"], row["sub_question"]),
        }
        for row in attempt_rows
    ]
    mistake_rows = conn.execute(
        """
        SELECT item_key, item_label, question_no
        FROM learning_student_paper_mistake_items
        WHERE student_id=? AND paper_id=?
        """,
        (student_id, paper_id),
    ).fetchall()
    wrong_item_keys = {
        _text(row["item_key"]) for row in mistake_rows if _text(row["item_key"])
    }
    wrong_labels = {
        value
        for row in mistake_rows
        for value in (_text(row["question_no"]), _text(row["item_label"]))
        if value
    }

    current_keys = set(current_items)
    attempt_keys = {row["item_key"] for row in attempts}
    missing_keys = sorted(current_keys - attempt_keys)
    obsolete = [row for row in attempts if row["item_key"] not in current_keys]

    obsolete_by_sub: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in obsolete:
        if row["sub_question"]:
            obsolete_by_sub[row["sub_question"]].append(row)

    safe_retargets: list[dict[str, Any]] = []
    unresolved: list[str] = []
    used_attempt_ids: set[int] = set()
    for item_key in missing_keys:
        target = current_items[item_key]
        sub_question = target["sub_question"]
        candidates = [
            row
            for row in obsolete_by_sub.get(sub_question, [])
            if row["id"] not in used_attempt_ids
        ]
        if not sub_question or len(candidates) != 1:
            unresolved.append(item_key)
            continue
        candidate = candidates[0]
        used_attempt_ids.add(candidate["id"])
        safe_retargets.append(
            {
                "attempt_id": candidate["id"],
                "old_item_key": candidate["item_key"],
                "new_item_key": item_key,
                "old_question_id": candidate["question_id"],
                "new_question_id": target["qid"],
                "sub_question": sub_question,
                "state": candidate["state"],
            }
        )

    return {
        "student_id": student_id,
        "paper_id": paper_id,
        "paper_title": paper_title,
        "submitted_at": submitted_at,
        "current_items": len(current_items),
        "attempt_items": len(attempts),
        "missing_items": len(missing_keys),
        "obsolete_items": len(obsolete),
        "safe_retargets": safe_retargets,
        "unresolved": unresolved,
        "_current_items": current_items,
        "_wrong_item_keys": wrong_item_keys,
        "_wrong_labels": wrong_labels,
        "_material_type": material_type,
        "_book_id": book_id,
    }


def _audit_material(conn, *, student_id: int, paper_row) -> dict[str, Any]:
    payload = _paper_page_payload(conn, paper_row, "")
    return _audit_items(
        conn,
        student_id=student_id,
        paper_id=_text(paper_row["paper_id"]),
        paper_title=_text(paper_row["paper_title"]),
        submitted_at=_text(paper_row["submitted_at"]),
        raw_items=[
            item
            for item in payload.get("mistake_items") or []
            if isinstance(item, dict)
        ],
        material_type="paper",
    )


def _audit_practice_book(conn, *, student_id: int, book_row) -> dict[str, Any]:
    book_id = int(book_row["book_id"])
    detail = _load_generated_book_detail(book_id) or {}
    raw_items = [
        item
        for question in detail.get("questions") or []
        if isinstance(question, dict)
        for item in question.get("mistake_items") or []
        if isinstance(item, dict)
    ]
    return _audit_items(
        conn,
        student_id=student_id,
        paper_id=f"book-{book_id}",
        paper_title=_text(book_row["paper_title"]),
        submitted_at=_text(book_row["submitted_at"]),
        raw_items=raw_items,
        material_type="practice_book",
        book_id=book_id,
    )


def _ensure_backup_tables(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_material_id_migration_backup (
            migration_key TEXT NOT NULL,
            table_name TEXT NOT NULL,
            row_id INTEGER NOT NULL,
            old_paper_id TEXT NOT NULL,
            new_paper_id TEXT NOT NULL,
            backed_up_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (migration_key, table_name, row_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_attempt_item_key_migration_backup (
            migration_key TEXT NOT NULL,
            attempt_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            old_question_id TEXT NOT NULL,
            new_question_id TEXT NOT NULL,
            sub_question TEXT NOT NULL DEFAULT '',
            judgement_state TEXT NOT NULL,
            created_at TEXT,
            backed_up_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (migration_key, attempt_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_historical_judgement_backfill_backup (
            migration_key TEXT NOT NULL,
            attempt_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            item_key TEXT NOT NULL,
            question_id TEXT NOT NULL,
            sub_question TEXT NOT NULL DEFAULT '',
            judgement_state TEXT NOT NULL,
            derivation TEXT NOT NULL,
            created_at TEXT,
            backed_up_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (migration_key, attempt_id),
            UNIQUE (migration_key, student_id, paper_id, item_key)
        )
        """
    )


def _title_alias_mappings(conn, *, student_id: int | None) -> list[dict[str, Any]]:
    params: list[Any] = []
    sql = """
        SELECT submitted.student_id, submitted.paper_id AS old_paper_id,
               MIN(current.paper_id) AS new_paper_id,
               submitted.paper_title
        FROM learning_student_paper_practice_records submitted
        LEFT JOIN question_bank_papers old
          ON old.paper_id=submitted.paper_id
        JOIN question_bank_papers current
          ON current.paper_title=submitted.paper_title
        WHERE COALESCE(submitted.practice_count, 0)>0
          AND old.paper_id IS NULL
    """
    if student_id is not None:
        sql += " AND submitted.student_id=?"
        params.append(student_id)
    sql += """
        GROUP BY submitted.student_id, submitted.paper_id, submitted.paper_title
        HAVING COUNT(current.paper_id)=1
        ORDER BY submitted.student_id, submitted.paper_id
    """
    return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]


def _practice_book_alias_mappings(
    conn, *, student_id: int | None
) -> list[dict[str, Any]]:
    params: list[Any] = []
    sql = """
        SELECT submitted.student_id, submitted.paper_id AS old_paper_id,
               'book-' || CAST(book.id AS TEXT) AS new_paper_id,
               submitted.paper_title
        FROM learning_student_paper_practice_records submitted
        JOIN question_bank_resource_nodes node
          ON node.node_uid=submitted.paper_id
         AND node.resource_table='learning_practice_books'
        JOIN learning_practice_books book
          ON CAST(book.id AS TEXT)=node.resource_id
         AND book.student_id=submitted.student_id
        WHERE COALESCE(submitted.practice_count, 0)>0
          AND submitted.paper_id<>'book-' || CAST(book.id AS TEXT)
    """
    if student_id is not None:
        sql += " AND submitted.student_id=?"
        params.append(student_id)
    sql += " ORDER BY submitted.student_id, submitted.paper_id"
    return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]


def _apply_material_aliases(
    conn,
    mappings: list[dict[str, Any]],
    *,
    migration_key: str,
) -> dict[str, int]:
    updated = {
        "learning_student_paper_practice_records": 0,
        "learning_student_question_attempts": 0,
        "learning_student_paper_mistake_items": 0,
    }
    for mapping in mappings:
        student_id = int(mapping["student_id"])
        old_paper_id = _text(mapping["old_paper_id"])
        new_paper_id = _text(mapping["new_paper_id"])
        conflict_specs = {
            "learning_student_paper_practice_records": (
                "student_id=? AND paper_id=?",
                (student_id, new_paper_id),
            ),
            "learning_student_question_attempts": (
                "student_id=? AND paper_id=? AND EXISTS ("
                "SELECT 1 FROM learning_student_question_attempts old "
                "WHERE old.student_id=? AND old.paper_id=? "
                "AND old.question_id=learning_student_question_attempts.question_id "
                "AND COALESCE(old.sub_question,'')="
                "COALESCE(learning_student_question_attempts.sub_question,''))",
                (student_id, new_paper_id, student_id, old_paper_id),
            ),
            "learning_student_paper_mistake_items": (
                "student_id=? AND paper_id=? AND EXISTS ("
                "SELECT 1 FROM learning_student_paper_mistake_items old "
                "WHERE old.student_id=? AND old.paper_id=? "
                "AND old.item_key=learning_student_paper_mistake_items.item_key)",
                (student_id, new_paper_id, student_id, old_paper_id),
            ),
        }
        for table_name, (conflict_where, conflict_params) in conflict_specs.items():
            if conn.execute(
                f"SELECT 1 FROM {table_name} WHERE {conflict_where} LIMIT 1",
                conflict_params,
            ).fetchone():
                raise RuntimeError(
                    f"title alias target conflict: {table_name} "
                    f"student={student_id} old={old_paper_id} new={new_paper_id}"
                )
            rows = conn.execute(
                f"SELECT id FROM {table_name} WHERE student_id=? AND paper_id=?",
                (student_id, old_paper_id),
            ).fetchall()
            if not rows:
                continue
            conn.executemany(
                """
                INSERT INTO learning_material_id_migration_backup
                    (migration_key, table_name, row_id, old_paper_id, new_paper_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(migration_key, table_name, row_id) DO NOTHING
                """,
                [
                    (
                        migration_key,
                        table_name,
                        int(row["id"]),
                        old_paper_id,
                        new_paper_id,
                    )
                    for row in rows
                ],
            )
            conn.execute(
                f"UPDATE {table_name} SET paper_id=? "
                "WHERE student_id=? AND paper_id=?",
                (new_paper_id, student_id, old_paper_id),
            )
            updated[table_name] += len(rows)
    return updated


def _apply_retargets(conn, audits: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"total": 0, "correct": 0, "wrong": 0}
    for audit in audits:
        for item in audit["safe_retargets"]:
            row = conn.execute(
                """
                SELECT id, student_id, paper_id, question_id, sub_question,
                       judgement_state, created_at
                FROM learning_student_question_attempts
                WHERE id=?
                """,
                (item["attempt_id"],),
            ).fetchone()
            if not row or _text(row["question_id"]) != item["old_question_id"]:
                continue
            conflict = conn.execute(
                """
                SELECT 1 FROM learning_student_question_attempts
                WHERE student_id=? AND paper_id=? AND question_id=?
                  AND COALESCE(sub_question, '')=? AND id<>?
                LIMIT 1
                """,
                (
                    int(row["student_id"]),
                    _text(row["paper_id"]),
                    item["new_question_id"],
                    item["sub_question"],
                    item["attempt_id"],
                ),
            ).fetchone()
            if conflict:
                raise RuntimeError(
                    f"canonical attempt already exists for {item['new_item_key']}"
                )
            conn.execute(
                """
                INSERT INTO learning_attempt_item_key_migration_backup
                    (migration_key, attempt_id, student_id, paper_id,
                     old_question_id, new_question_id, sub_question,
                     judgement_state, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(migration_key, attempt_id) DO NOTHING
                """,
                (
                    RETARGET_MIGRATION_KEY,
                    int(row["id"]),
                    int(row["student_id"]),
                    _text(row["paper_id"]),
                    _text(row["question_id"]),
                    item["new_question_id"],
                    _text(row["sub_question"]),
                    _text(row["judgement_state"]),
                    _text(row["created_at"]),
                ),
            )
            conn.execute(
                "UPDATE learning_student_question_attempts SET question_id=? WHERE id=?",
                (item["new_question_id"], item["attempt_id"]),
            )
            state = _text(row["judgement_state"])
            counts["total"] += 1
            counts[state] += 1
    return counts


def _backfill_remaining_current_items(
    conn, audits: list[dict[str, Any]]
) -> dict[str, int]:
    counts = {"total": 0, "correct": 0, "wrong": 0}
    for audit in audits:
        current_items = audit["_current_items"]
        existing_rows = conn.execute(
            """
            SELECT question_id, sub_question
            FROM learning_student_question_attempts
            WHERE student_id=? AND paper_id=?
            """,
            (audit["student_id"], audit["paper_id"]),
        ).fetchall()
        existing_keys = {
            _attempt_item_key(row["question_id"], row["sub_question"])
            for row in existing_rows
        }
        for item_key in sorted(set(current_items) - existing_keys):
            item = current_items[item_key]
            created_at = audit["submitted_at"] or datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            # Historical completed materials were binary: recorded mistakes stay
            # wrong; every other current item in that submitted material was done
            # correctly. This script is an explicit one-time migration, never a
            # request-time compatibility path for future partial submissions.
            is_historical_wrong = (
                item_key in audit["_wrong_item_keys"]
                or item["label"] in audit["_wrong_labels"]
            )
            state = "wrong" if is_historical_wrong else "correct"
            derivation = (
                "historical_mistake_record"
                if is_historical_wrong
                else "submitted_non_mistake"
            )
            row = conn.execute(
                """
                INSERT INTO learning_student_question_attempts
                    (student_id, paper_id, question_id, sub_question, attempt_no,
                     judgement_state, is_correct, answer, source, mistake_book_id,
                     submit_batch_id, scene_type, created_at)
                VALUES (?, ?, ?, ?, 1, ?, ?, '',
                        'historical_completion_backfill', NULL, NULL,
                        'historical_completed_material', ?)
                ON CONFLICT(student_id, paper_id, question_id, sub_question) DO NOTHING
                RETURNING id, created_at
                """,
                (
                    audit["student_id"],
                    audit["paper_id"],
                    item["qid"],
                    item["sub_question"],
                    state,
                    0 if state == "wrong" else 1,
                    created_at,
                ),
            ).fetchone()
            if not row:
                continue
            conn.execute(
                """
                INSERT INTO learning_historical_judgement_backfill_backup
                    (migration_key, attempt_id, student_id, paper_id, item_key,
                     question_id, sub_question, judgement_state, derivation, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(migration_key, attempt_id) DO NOTHING
                """,
                (
                    BACKFILL_MIGRATION_KEY,
                    int(row["id"]),
                    audit["student_id"],
                    audit["paper_id"],
                    item_key,
                    item["qid"],
                    item["sub_question"],
                    state,
                    derivation,
                    _text(row["created_at"]),
                ),
            )
            counts["total"] += 1
            counts[state] += 1
    return counts


def _public_audit(audit: dict[str, Any], *, details: bool) -> dict[str, Any]:
    result = {key: value for key, value in audit.items() if not key.startswith("_")}
    if not details:
        result["safe_retargets"] = len(audit["safe_retargets"])
        result["unresolved"] = len(audit["unresolved"])
    return result


def _state_counts(conn, student_ids: list[int]) -> dict[str, int]:
    if not student_ids:
        return {}
    marks = ",".join("?" for _ in student_ids)
    rows = conn.execute(
        f"""
        SELECT judgement_state, COUNT(*) AS amount
        FROM learning_student_question_attempts
        WHERE student_id IN ({marks})
        GROUP BY judgement_state ORDER BY judgement_state
        """,
        tuple(student_ids),
    ).fetchall()
    return {
        _text(row["judgement_state"]): int(row["amount"])
        for row in rows
    }


def _reaudit(conn, audit: dict[str, Any]) -> dict[str, Any]:
    if audit["_material_type"] == "practice_book":
        row = conn.execute(
            """
            SELECT book.id AS book_id, book.name AS paper_title,
                   submitted.student_id,
                   submitted.last_practiced_at AS submitted_at
            FROM learning_practice_books book
            JOIN learning_student_paper_practice_records submitted
              ON submitted.paper_id='book-' || CAST(book.id AS TEXT)
             AND submitted.student_id=book.student_id
            WHERE book.id=? AND submitted.student_id=?
            """,
            (audit["_book_id"], audit["student_id"]),
        ).fetchone()
        return _audit_practice_book(
            conn,
            student_id=audit["student_id"],
            book_row=row,
        )
    row = conn.execute(
        """
        SELECT paper.*, submitted.student_id,
               submitted.last_practiced_at AS submitted_at
        FROM question_bank_papers paper
        JOIN learning_student_paper_practice_records submitted
          ON submitted.paper_id=paper.paper_id
         AND submitted.student_id=?
        WHERE paper.paper_id=?
        """,
        (audit["student_id"], audit["paper_id"]),
    ).fetchone()
    return _audit_material(
        conn,
        student_id=audit["student_id"],
        paper_row=row,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Audit submitted historical materials, preserve uniquely matchable old "
            "judgements after QID changes, and fill all remaining current items from "
            "the old binary completion/mistake model."
        )
    )
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--student-id", type=int)
    scope.add_argument("--all-students", action="store_true")
    parser.add_argument("--paper-id", default="", help="Limit the audit to one material.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--summary-only", action="store_true")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        conn = get_connection()
        try:
            title_aliases = _title_alias_mappings(
                conn,
                student_id=args.student_id,
            )
            book_aliases = _practice_book_alias_mappings(
                conn,
                student_id=args.student_id,
            )
            title_alias_updates = {
                "learning_student_paper_practice_records": 0,
                "learning_student_question_attempts": 0,
                "learning_student_paper_mistake_items": 0,
            }
            if args.apply and title_aliases:
                _ensure_backup_tables(conn)
                title_alias_updates = _apply_material_aliases(
                    conn,
                    title_aliases,
                    migration_key=TITLE_ALIAS_MIGRATION_KEY,
                )
            book_alias_updates = {
                "learning_student_paper_practice_records": 0,
                "learning_student_question_attempts": 0,
                "learning_student_paper_mistake_items": 0,
            }
            if args.apply and book_aliases:
                _ensure_backup_tables(conn)
                book_alias_updates = _apply_material_aliases(
                    conn,
                    book_aliases,
                    migration_key=BOOK_ALIAS_MIGRATION_KEY,
                )

            params: list[Any] = []
            sql = """
                SELECT paper.*, submitted.student_id,
                       submitted.last_practiced_at AS submitted_at
                FROM learning_student_paper_practice_records submitted
                JOIN question_bank_papers paper ON paper.paper_id=submitted.paper_id
                WHERE COALESCE(submitted.practice_count, 0)>0
            """
            if args.student_id is not None:
                sql += " AND submitted.student_id=?"
                params.append(args.student_id)
            if args.paper_id:
                sql += " AND submitted.paper_id=?"
                params.append(args.paper_id)
            sql += " ORDER BY submitted.student_id, paper.paper_title, paper.paper_id"
            papers = conn.execute(sql, tuple(params)).fetchall()
            book_params: list[Any] = []
            book_sql = """
                SELECT book.id AS book_id, book.name AS paper_title,
                       submitted.student_id,
                       submitted.last_practiced_at AS submitted_at
                FROM learning_student_paper_practice_records submitted
                JOIN learning_practice_books book
                  ON submitted.paper_id='book-' || CAST(book.id AS TEXT)
                 AND book.student_id=submitted.student_id
                WHERE COALESCE(submitted.practice_count, 0)>0
            """
            if args.student_id is not None:
                book_sql += " AND submitted.student_id=?"
                book_params.append(args.student_id)
            if args.paper_id:
                book_sql += " AND submitted.paper_id=?"
                book_params.append(args.paper_id)
            book_sql += " ORDER BY submitted.student_id, book.name, book.id"
            books = conn.execute(book_sql, tuple(book_params)).fetchall()
            audits = [
                _audit_material(
                    conn,
                    student_id=int(paper["student_id"]),
                    paper_row=paper,
                )
                for paper in papers
            ] + [
                _audit_practice_book(
                    conn,
                    student_id=int(book["student_id"]),
                    book_row=book,
                )
                for book in books
            ]
            affected = [
                audit
                for audit in audits
                if audit["missing_items"] or audit["obsolete_items"]
            ]
            student_ids = sorted({audit["student_id"] for audit in audits})
            before_counts = _state_counts(conn, student_ids)
            retargeted = {"total": 0, "correct": 0, "wrong": 0}
            backfilled = {"total": 0, "correct": 0, "wrong": 0}
            if args.apply:
                _ensure_backup_tables(conn)
                retargeted = _apply_retargets(conn, affected)
                backfilled = _backfill_remaining_current_items(conn, affected)

            after_audits = (
                [_reaudit(conn, audit) for audit in affected]
                if args.apply
                else affected
            )
            after_counts = _state_counts(conn, student_ids)
            expected_after = dict(before_counts)
            expected_after["correct"] = (
                expected_after.get("correct", 0) + backfilled["correct"]
            )
            expected_after["wrong"] = (
                expected_after.get("wrong", 0) + backfilled["wrong"]
            )
            if args.apply and after_counts != expected_after:
                raise RuntimeError(
                    "judgement totals changed unexpectedly: "
                    f"expected={expected_after}, actual={after_counts}"
                )
            remaining_missing = sum(audit["missing_items"] for audit in after_audits)
            if args.apply and remaining_missing:
                raise RuntimeError(
                    f"current historical items still unjudged: {remaining_missing}"
                )

            completion_snapshots = 0
            if args.apply:
                audits_by_material = {
                    (audit["student_id"], audit["paper_id"]): audit
                    for audit in audits
                }
                for audit in after_audits:
                    audits_by_material[(audit["student_id"], audit["paper_id"])] = audit
                for audit in audits_by_material.values():
                    save_student_material_completion(
                        conn,
                        student_id=audit["student_id"],
                        paper_id=audit["paper_id"],
                        current_item_keys=audit["_current_items"].keys(),
                    )
                    completion_snapshots += 1

            result = {
                "mode": "apply" if args.apply else "audit",
                "students_checked": len(student_ids),
                "student_ids": student_ids,
                "materials_checked": len(audits),
                "materials_affected": len(affected),
                "unique_title_aliases": len(title_aliases),
                "title_alias_updates": title_alias_updates,
                "practice_book_aliases": len(book_aliases),
                "practice_book_alias_updates": book_alias_updates,
                "safe_retargets": sum(
                    len(row["safe_retargets"]) for row in affected
                ),
                "unresolved_before_backfill": sum(
                    len(row["unresolved"]) for row in affected
                ),
                "retargeted": retargeted,
                "backfilled": backfilled,
                "before_states": before_counts,
                "after_states": after_counts,
                "remaining_current_unjudged": remaining_missing,
                "completion_snapshots": completion_snapshots,
            }
            if not args.summary_only:
                result["affected"] = [
                    _public_audit(row, details=args.details) for row in affected
                ]
                result["after"] = [
                    _public_audit(row, details=args.details) for row in after_audits
                ]
            if args.apply:
                conn.commit()
            else:
                conn.rollback()
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            return 0
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
