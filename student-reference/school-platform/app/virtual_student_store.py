"""Build the small daily database used by the designated virtual student."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime
from pathlib import Path


TEMPLATE_STUDENT_ID = 10003
VIRTUAL_STUDENT_ID = 900_000_000
VIRTUAL_DATABASE_FILENAME = "education_virtual.db"
EXPLICIT_LOCAL_TABLES = {
    "student_profiles",
    "learning_mistake_book_items",
    "learning_practice_book_items",
    "learning_student_exam_question_results",
    "analytics_demo_student_sessions",
    "question_bank_resource_nodes",
    "question_bank_resource_copy_events",
    "question_bank_resource_uids",
}


def _quote(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({_quote(table)})")]


def _local_tables(conn: sqlite3.Connection) -> list[str]:
    result: set[str] = set()
    for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ):
        table = str(row[0])
        columns = _table_columns(conn, table)
        if "student_id" in columns or table in EXPLICIT_LOCAL_TABLES:
            result.add(table)
    return sorted(result)


def _qualified_create_table(sql: str) -> str:
    return re.sub(
        r"(?i)^(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)([`\"\[]?)([A-Za-z_][A-Za-z0-9_]*)([`\"\]]?)",
        lambda match: f'{match.group(1)}dest."{match.group(3)}"',
        sql.strip(),
        count=1,
    )


def _qualified_create_index(sql: str) -> str:
    return re.sub(
        r"(?i)^(CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?)([`\"\[]?)([A-Za-z_][A-Za-z0-9_]*)([`\"\]]?)",
        lambda match: f'{match.group(1)}dest."{match.group(3)}"',
        sql.strip(),
        count=1,
    )


def _where_clause(
    conn: sqlite3.Connection,
    table: str,
    student_id: int,
) -> tuple[str, tuple[object, ...]]:
    columns = _table_columns(conn, table)
    if "student_id" in columns:
        return f"WHERE {_quote('student_id')}=?", (student_id,)
    if table in {"question_bank_resource_nodes", "question_bank_resource_uids"}:
        return (
            "WHERE owner_type='student' AND owner_id=?",
            (student_id,),
        )
    if table == "question_bank_resource_copy_events":
        return (
            "WHERE target_owner_type='student' AND target_owner_id=?",
            (student_id,),
        )
    if table == "student_profiles":
        return f"WHERE {_quote('id')}=?", (student_id,)
    if table == "learning_mistake_book_items":
        return (
            "WHERE mistake_id IN (SELECT id FROM main.learning_mistake_books WHERE student_id=?)",
            (student_id,),
        )
    if table == "learning_practice_book_items":
        return (
            "WHERE book_id IN (SELECT id FROM main.learning_practice_books WHERE student_id=?)",
            (student_id,),
        )
    if table == "learning_student_exam_question_results":
        return (
            "WHERE record_id IN (SELECT id FROM main.learning_student_exam_records WHERE student_id=?)",
            (student_id,),
        )
    if table == "analytics_demo_student_sessions":
        return "WHERE demo_student_id=?", (student_id,)
    return "WHERE 0", ()


def build_virtual_student_database(
    source_db: Path | str,
    target_db: Path | str,
    *,
    student_id: int = TEMPLATE_STUDENT_ID,
) -> dict[str, object]:
    """Atomically replace target with the student's latest formal-DB snapshot."""
    source = Path(source_db).resolve()
    target = Path(target_db).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"formal database not found: {source}")
    if source == target:
        raise ValueError("virtual target must differ from formal database")
    if target.name.casefold() != VIRTUAL_DATABASE_FILENAME.casefold():
        raise ValueError(
            f"virtual target must be named {VIRTUAL_DATABASE_FILENAME}: {target}"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".syncing")
    if temporary.exists():
        temporary.unlink()

    # The formal database is a read-only snapshot source.  Even if future sync
    # code accidentally issues DDL/DML against main, SQLite must reject it.
    conn = sqlite3.connect(source.as_uri() + "?mode=ro", timeout=60, uri=True)
    conn.execute("PRAGMA busy_timeout=60000")
    tables = _local_tables(conn)
    counts: dict[str, int] = {}
    try:
        conn.execute("ATTACH DATABASE ? AS dest", (str(temporary),))
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        for table in tables:
            row = conn.execute(
                "SELECT sql FROM main.sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not row or not row[0]:
                continue
            conn.execute(_qualified_create_table(str(row[0])))
            columns = _table_columns(conn, table)
            names = ", ".join(_quote(column) for column in columns)
            where_sql, params = _where_clause(conn, table, student_id)
            conn.execute(
                f"INSERT INTO dest.{_quote(table)} ({names}) "
                f"SELECT {names} FROM main.{_quote(table)} {where_sql}",
                params,
            )
            counts[table] = int(
                conn.execute(f"SELECT COUNT(*) FROM dest.{_quote(table)}").fetchone()[0]
            )

        for _name, sql, table in conn.execute(
            "SELECT name, sql, tbl_name FROM main.sqlite_master "
            "WHERE type='index' AND sql IS NOT NULL ORDER BY name"
        ):
            if str(table) in tables:
                conn.execute(_qualified_create_index(str(sql)))

        conn.execute(
            "CREATE TABLE dest.virtual_student_sync_metadata ("
            "student_id INTEGER PRIMARY KEY, source_db TEXT NOT NULL, "
            "synced_at TEXT NOT NULL, sync_date TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO dest.virtual_student_sync_metadata VALUES (?, ?, ?, ?)",
            (student_id, str(source), datetime.now().isoformat(timespec="seconds"), date.today().isoformat()),
        )
        conn.commit()
        check = conn.execute("PRAGMA dest.quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"virtual database quick_check failed: {check}")
    except Exception:
        conn.rollback()
        if temporary.exists():
            temporary.unlink()
        raise
    finally:
        conn.close()

    temporary.replace(target)
    return {
        "student_id": student_id,
        "source_db": str(source),
        "target_db": str(target),
        "tables": len(tables),
        "counts": counts,
        "size_bytes": target.stat().st_size,
    }
