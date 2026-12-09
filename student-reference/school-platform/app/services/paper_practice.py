# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any


HISTORICAL_PAPER_ID_MIGRATION_KEY = "canonicalize_historical_student_material_ids_v1"


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _row_value(row: Any, key: str, index: int) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return row[index]


def canonicalize_historical_student_material_ids(
    conn: sqlite3.Connection,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Move historical student activity from distributed node IDs to paper IDs.

    Older student pages submitted ``question_bank_resource_nodes.node_uid`` as
    ``paper_id``. Current pages use the underlying ``resource_id``. This
    one-time repair changes only the reference key; all answers, judgements,
    timestamps and mistake records remain intact. Every changed row is logged
    first so the reference rewrite is reversible.
    """
    if not _table_exists(conn, "learning_data_migrations"):
        return {
            "migration_key": HISTORICAL_PAPER_ID_MIGRATION_KEY,
            "status": "skipped",
            "updated": 0,
            "detail": "migration_table_missing",
        }

    existing = conn.execute(
        "SELECT status, affected_rows, detail, completed_at "
        "FROM learning_data_migrations WHERE migration_key=?",
        (HISTORICAL_PAPER_ID_MIGRATION_KEY,),
    ).fetchone()
    if existing and not force:
        return {
            "migration_key": HISTORICAL_PAPER_ID_MIGRATION_KEY,
            "status": _row_value(existing, "status", 0),
            "updated": int(_row_value(existing, "affected_rows", 1) or 0),
            "detail": str(_row_value(existing, "detail", 2) or ""),
            "completed_at": _row_value(existing, "completed_at", 3),
            "skipped": True,
        }

    if not _table_exists(conn, "question_bank_resource_nodes"):
        return {
            "migration_key": HISTORICAL_PAPER_ID_MIGRATION_KEY,
            "status": "skipped",
            "updated": 0,
            "detail": "resource_nodes_missing",
        }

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

    mappings = conn.execute(
        """
        SELECT DISTINCT node_uid, resource_id
        FROM question_bank_resource_nodes
        WHERE resource_table='question_bank_papers'
          AND COALESCE(node_uid, '')<>''
          AND COALESCE(resource_id, '')<>''
          AND node_uid<>resource_id
        ORDER BY node_uid
        """
    ).fetchall()

    # Conflict predicates preserve any newer canonical record verbatim. In a
    # collision only the old alias row remains as an audit trail; it is never
    # used by current pages, and no row is deleted.
    targets: tuple[tuple[str, str], ...] = (
        (
            "learning_student_question_attempts",
            "AND NOT EXISTS ("
            "SELECT 1 FROM learning_student_question_attempts canonical "
            "WHERE canonical.student_id=legacy.student_id "
            "AND canonical.paper_id=? "
            "AND canonical.question_id=legacy.question_id "
            "AND COALESCE(canonical.sub_question, '')=COALESCE(legacy.sub_question, '')"
            ")",
        ),
        (
            "learning_student_paper_practice_records",
            "AND NOT EXISTS ("
            "SELECT 1 FROM learning_student_paper_practice_records canonical "
            "WHERE canonical.student_id=legacy.student_id AND canonical.paper_id=?"
            ")",
        ),
        (
            "learning_student_paper_mistake_items",
            "AND NOT EXISTS ("
            "SELECT 1 FROM learning_student_paper_mistake_items canonical "
            "WHERE canonical.student_id=legacy.student_id "
            "AND canonical.paper_id=? AND canonical.item_key=legacy.item_key"
            ")",
        ),
        ("learning_mistake_book_items", ""),
        ("learning_practice_book_items", ""),
    )

    updated_by_table: dict[str, int] = {}
    skipped_conflicts_by_table: dict[str, int] = {}
    for mapping in mappings:
        old_paper_id = str(_row_value(mapping, "node_uid", 0) or "").strip()
        new_paper_id = str(_row_value(mapping, "resource_id", 1) or "").strip()
        if not old_paper_id or not new_paper_id:
            continue

        for table_name, conflict_sql in targets:
            if not _table_exists(conn, table_name):
                continue
            select_params: tuple[Any, ...] = (
                (old_paper_id, new_paper_id) if conflict_sql else (old_paper_id,)
            )
            candidate_rows = conn.execute(
                f"SELECT legacy.id FROM {table_name} AS legacy "
                f"WHERE legacy.paper_id=? {conflict_sql}",
                select_params,
            ).fetchall()
            if candidate_rows:
                conn.executemany(
                    """
                    INSERT INTO learning_material_id_migration_backup
                        (migration_key, table_name, row_id, old_paper_id, new_paper_id)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(migration_key, table_name, row_id) DO NOTHING
                    """,
                    [
                        (
                            HISTORICAL_PAPER_ID_MIGRATION_KEY,
                            table_name,
                            int(_row_value(row, "id", 0)),
                            old_paper_id,
                            new_paper_id,
                        )
                        for row in candidate_rows
                    ],
                )
                update_params: tuple[Any, ...] = (
                    (new_paper_id, old_paper_id, new_paper_id)
                    if conflict_sql else (new_paper_id, old_paper_id)
                )
                conn.execute(
                    f"UPDATE {table_name} AS legacy SET paper_id=? "
                    f"WHERE legacy.paper_id=? {conflict_sql}",
                    update_params,
                )
                updated_by_table[table_name] = (
                    updated_by_table.get(table_name, 0) + len(candidate_rows)
                )

            if conflict_sql:
                conflict_count = conn.execute(
                    f"SELECT COUNT(*) FROM {table_name} AS legacy "
                    f"WHERE legacy.paper_id=? AND EXISTS ("
                    f"SELECT 1 FROM {table_name} canonical WHERE canonical.id<>legacy.id "
                    + (
                        "AND canonical.student_id=legacy.student_id "
                        "AND canonical.paper_id=? "
                        "AND canonical.question_id=legacy.question_id "
                        "AND COALESCE(canonical.sub_question, '')=COALESCE(legacy.sub_question, '')"
                        if table_name == "learning_student_question_attempts"
                        else "AND canonical.student_id=legacy.student_id "
                        "AND canonical.paper_id=? "
                        + (
                            "AND canonical.item_key=legacy.item_key"
                            if table_name == "learning_student_paper_mistake_items"
                            else ""
                        )
                    )
                    + ")",
                    (old_paper_id, new_paper_id),
                ).fetchone()[0]
                if conflict_count:
                    skipped_conflicts_by_table[table_name] = (
                        skipped_conflicts_by_table.get(table_name, 0)
                        + int(conflict_count)
                    )

    updated = sum(updated_by_table.values())
    detail = (
        f"updated={updated_by_table}; "
        f"skipped_conflicts={skipped_conflicts_by_table}; "
        f"mappings={len(mappings)}"
    )
    conn.execute(
        """
        INSERT INTO learning_data_migrations
            (migration_key, status, affected_rows, detail, completed_at)
        VALUES (?, 'completed', ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(migration_key) DO UPDATE SET
            status='completed', affected_rows=excluded.affected_rows,
            detail=excluded.detail, completed_at=excluded.completed_at
        """,
        (HISTORICAL_PAPER_ID_MIGRATION_KEY, updated, detail),
    )
    return {
        "migration_key": HISTORICAL_PAPER_ID_MIGRATION_KEY,
        "status": "completed",
        "updated": updated,
        "updated_by_table": updated_by_table,
        "skipped_conflicts_by_table": skipped_conflicts_by_table,
        "mappings": len(mappings),
        "skipped": False,
    }


def ensure_student_paper_practice_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_student_paper_practice_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            paper_title TEXT,
            subject TEXT,
            practice_count INTEGER NOT NULL DEFAULT 0,
            last_practiced_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_id, paper_id)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_student_paper_practice_student
        ON learning_student_paper_practice_records(student_id, last_practiced_at DESC)
        """
    )


def record_student_paper_practice(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    paper_id: str,
    paper_title: str = "",
    subject: str = "",
) -> dict[str, Any]:
    ensure_student_paper_practice_table(conn)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO learning_student_paper_practice_records
            (student_id, paper_id, paper_title, subject, practice_count, last_practiced_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        ON CONFLICT(student_id, paper_id) DO UPDATE SET
            paper_title = excluded.paper_title,
            subject = excluded.subject,
            practice_count = 1,
            last_practiced_at = excluded.last_practiced_at,
            updated_at = excluded.updated_at
        """,
        (student_id, paper_id, paper_title, subject, now, now, now),
    )
    row = conn.execute(
        """
        SELECT paper_id, practice_count, last_practiced_at
        FROM learning_student_paper_practice_records
        WHERE student_id=? AND paper_id=?
        """,
        (student_id, paper_id),
    ).fetchone()
    if not row:
        return {"paper_id": paper_id, "practice_count": 0, "last_practiced_at": ""}
    return {
        "paper_id": row["paper_id"] if hasattr(row, "keys") else row[0],
        "practice_count": int(row["practice_count"] if hasattr(row, "keys") else row[1] or 0),
        "last_practiced_at": row["last_practiced_at"] if hasattr(row, "keys") else row[2],
    }


def get_student_paper_practice_map(
    conn: sqlite3.Connection,
    student_id: int,
) -> dict[str, dict[str, Any]]:
    ensure_student_paper_practice_table(conn)
    rows = conn.execute(
        """
        SELECT paper_id, practice_count, last_practiced_at
        FROM learning_student_paper_practice_records
        WHERE student_id=?
        """,
        (student_id,),
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        paper_id = str(row["paper_id"] if hasattr(row, "keys") else row[0])
        count = int(row["practice_count"] if hasattr(row, "keys") else row[1] or 0)
        practiced_at = row["last_practiced_at"] if hasattr(row, "keys") else row[2]
        aliases = {paper_id, paper_id.split("::")[-1].strip()}
        for alias in aliases:
            if not alias:
                continue
            current = out.get(alias)
            if current is None:
                out[alias] = {
                    "has_practiced": count > 0,
                    "practice_count": count,
                    "last_practiced_at": practiced_at,
                }
                continue
            current["has_practiced"] = bool(current["has_practiced"] or count > 0)
            current["practice_count"] = int(current["practice_count"] or 0) + count
            if str(practiced_at or "") > str(current.get("last_practiced_at") or ""):
                current["last_practiced_at"] = practiced_at
    return out
