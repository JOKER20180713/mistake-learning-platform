"""PostgreSQL connection pool and a small sqlite3-compatible facade.

The facade lets the existing application move route-by-route without keeping
SQLite write transactions alive.  It deliberately implements only DB-API
behaviour used by this project and keeps all SQL adaptation in one place.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg.rows import RowMaker
from psycopg_pool import ConnectionPool


_POOL: ConnectionPool | None = None
_POOL_LOCK = threading.Lock()


class CompatRow(Sequence):
    """A row supporting both ``row[0]`` and ``row['column']`` like sqlite3.Row."""

    __slots__ = ("_names", "_values", "_index")

    def __init__(self, names: tuple[str, ...], values: tuple[Any, ...]):
        self._names = names
        self._values = values
        self._index = {name: index for index, name in enumerate(names)}

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._index[key]]
        return self._values[key]

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def keys(self):
        return list(self._names)

    def __repr__(self) -> str:
        return repr(dict(zip(self._names, self._values)))


def compat_row_factory(cursor: psycopg.Cursor) -> RowMaker[CompatRow]:
    names = tuple(column.name for column in (cursor.description or ()))

    def make_row(values: tuple[Any, ...]) -> CompatRow:
        return CompatRow(names, values)

    return make_row


def database_url() -> str | None:
    value = os.getenv("DATABASE_URL")
    return value.strip() if value and value.strip().startswith(("postgres://", "postgresql://")) else None


def postgres_enabled() -> bool:
    return database_url() is not None


def get_pool() -> ConnectionPool:
    global _POOL
    url = database_url()
    if not url:
        raise RuntimeError("DATABASE_URL is not configured for PostgreSQL")
    if _POOL is None:
        with _POOL_LOCK:
            if _POOL is None:
                _POOL = ConnectionPool(
                    conninfo=url,
                    min_size=int(os.getenv("POSTGRES_POOL_MIN", "2")),
                    max_size=int(os.getenv("POSTGRES_POOL_MAX", "20")),
                    timeout=float(os.getenv("POSTGRES_POOL_TIMEOUT", "10")),
                    kwargs={"row_factory": compat_row_factory},
                    open=True,
                )
    return _POOL


def close_pool() -> None:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
            _POOL = None


def _qmark_to_psycopg(statement: str) -> str:
    result: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(statement):
        char = statement[index]
        if quote:
            result.append(char)
            if char == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    result.append(statement[index + 1])
                    index += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
            result.append(char)
        elif char == "?":
            result.append("%s")
        elif char == ":" and index + 1 < len(statement) and statement[index + 1] == ":":
            result.append("::")
            index += 1
        elif char == ":" and (named := re.match(r":([A-Za-z_][A-Za-z0-9_]*)", statement[index:])):
            result.append(f"%({named.group(1)})s")
            index += len(named.group(0)) - 1
        else:
            result.append(char)
        index += 1
    return "".join(result)


def _append_on_conflict_do_nothing(statement: str) -> str:
    stripped = statement.rstrip().rstrip(";")
    if re.search(r"\bON\s+CONFLICT\b", stripped, flags=re.I):
        return stripped
    returning = re.search(r"\s+RETURNING\s+", stripped, flags=re.I)
    if returning:
        return stripped[: returning.start()] + " ON CONFLICT DO NOTHING" + stripped[returning.start() :]
    return stripped + " ON CONFLICT DO NOTHING"


def rewrite_sql(statement: str) -> str:
    value = statement.strip()
    # The INSERT may follow a WITH/RECURSIVE CTE, so it is not necessarily at
    # the beginning of the statement.
    ignore = bool(re.search(r"(?is)\bINSERT\s+OR\s+IGNORE\s+INTO\b", value))
    value = re.sub(r"(?is)\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", value)
    # SQLite's INTEGER PRIMARY KEY AUTOINCREMENT owns an implicit rowid.
    # Removing only AUTOINCREMENT leaves PostgreSQL with no sequence/default,
    # so lazy-created shared tables fail on their first INSERT.
    value = re.sub(
        r"(?i)\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b",
        "BIGSERIAL PRIMARY KEY",
        value,
    )
    value = re.sub(r"(?i)\bAUTOINCREMENT\b", "", value)
    # SQLite-only table option; PostgreSQL tables are already heap-backed and
    # do not accept this clause.
    value = re.sub(r"(?i)\s+WITHOUT\s+ROWID\b", "", value)
    value = re.sub(r"(?i)\bIFNULL\s*\(", "COALESCE(", value)
    value = re.sub(r"(?i)\bCOLLATE\s+NOCASE\b", "", value)
    # SQLite query planner hints are not valid PostgreSQL syntax. PostgreSQL
    # chooses an index from its own planner statistics.
    value = re.sub(r"(?i)\s+INDEXED\s+BY\s+[A-Za-z_][A-Za-z0-9_]*", "", value)
    value = re.sub(r"(?i)\bmain\.", "public.", value)
    value = re.sub(r'(?i)"main"\.', 'public.', value)
    # PostgreSQL derives an index's schema from its table and doesn't accept a
    # schema-qualified index name in CREATE INDEX.
    value = re.sub(
        r"(?i)(CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?)(?:review|public|virtual)\.",
        r"\1",
        value,
    )
    value = re.sub(r"(?i)datetime\s*\(\s*'now'\s*,\s*'localtime'\s*\)", "to_char(CURRENT_TIMESTAMP, 'YYYY-MM-DD HH24:MI:SS')", value)
    value = re.sub(r"(?i)datetime\s*\(\s*'now'\s*\)", "to_char(CURRENT_TIMESTAMP, 'YYYY-MM-DD HH24:MI:SS')", value)
    value = re.sub(r"(?i)datetime\s*\(\s*'now'\s*,\s*(%s|\?)\s*\)", r"to_char(CURRENT_TIMESTAMP + (\1)::interval, 'YYYY-MM-DD HH24:MI:SS')", value)
    value = re.sub(r"(?i)datetime\s*\(\s*([^,()]+)\s*\)", r"\1", value)
    value = re.sub(r"(?i)strftime\s*\(\s*'%Y-%m'\s*,\s*([^()]+)\)", r"substr(CAST(\1 AS text), 1, 7)", value)
    value = re.sub(r"(?i)json_array_length\s*\(([^()]+)\)", r"jsonb_array_length(COALESCE(NULLIF(\1, ''), '[]')::jsonb)", value)
    # GROUP_CONCAT commonly uses CHAR(31) as a collision-safe delimiter.  Its
    # nested parentheses need a dedicated rewrite before the generic pattern.
    value = re.sub(
        r"(?i)GROUP_CONCAT\s*\(\s*([^,()]+?)\s*,\s*CHAR\s*\(\s*(\d+)\s*\)\s*\)",
        r"string_agg(CAST(\1 AS text), chr(\2))",
        value,
    )
    # Normalize remaining standalone SQLite CHAR calls.
    value = re.sub(r"(?i)CHAR\s*\(\s*(\d+)\s*\)", r"chr(\1)", value)
    value = re.sub(
        r"(?i)GROUP_CONCAT\s*\(\s*DISTINCT\s+([^,()]+?)\s*,\s*([^()]+?)\s*\)",
        r"string_agg(DISTINCT CAST(\1 AS text), \2)",
        value,
    )
    value = re.sub(
        r"(?i)GROUP_CONCAT\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)",
        r"string_agg(CAST(\1 AS text), \2)",
        value,
    )
    value = re.sub(
        r"(?i)GROUP_CONCAT\s*\(\s*DISTINCT\s+([^,)]+)\s*\)",
        r"string_agg(DISTINCT CAST(\1 AS text), ',')",
        value,
    )
    value = _qmark_to_psycopg(value)
    if ignore:
        value = _append_on_conflict_do_nothing(value)
    return value


class SyntheticCursor:
    def __init__(self, rows: list[CompatRow]):
        self._rows = rows
        self._position = 0
        self.rowcount = len(rows)
        self.description = None
        self.lastrowid = None

    def fetchone(self):
        if self._position >= len(self._rows):
            return None
        row = self._rows[self._position]
        self._position += 1
        return row

    def fetchall(self):
        rows = self._rows[self._position :]
        self._position = len(self._rows)
        return rows

    def fetchmany(self, size: int = 1):
        rows = self._rows[self._position : self._position + size]
        self._position += len(rows)
        return rows

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row


class CompatCursor:
    def __init__(self, connection: "PostgresConnection", cursor: psycopg.Cursor):
        self.connection = connection
        self._cursor = cursor

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def description(self):
        return self._cursor.description

    @property
    def lastrowid(self):
        try:
            row = self.connection._conn.execute("SELECT lastval()").fetchone()
            return row[0] if row else None
        except Exception:
            return None

    def execute(self, statement: str, params=()):
        result = self.connection.execute(statement, params, cursor=self._cursor)
        return result

    def executemany(self, statement: str, params_seq):
        self._cursor.executemany(rewrite_sql(statement), params_seq)
        return self

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def fetchmany(self, size: int = 1):
        return self._cursor.fetchmany(size)

    def close(self):
        self._cursor.close()

    def __iter__(self):
        return iter(self._cursor)


class PostgresConnection:
    backend = "postgresql"

    def __init__(self, *, virtual: bool = False, close_on_exit: bool = True):
        self._pool = get_pool()
        self._conn = self._pool.getconn()
        self._closed = False
        self._close_on_exit = close_on_exit
        search_path = "virtual, review, public" if virtual else "public, review"
        self._conn.execute(f"SET search_path TO {search_path}")
        self._conn.execute("SET statement_timeout=0")
        self._conn.execute("SET lock_timeout='10s'")

    @property
    def in_transaction(self) -> bool:
        return self._conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE

    @property
    def row_factory(self):
        return compat_row_factory

    @row_factory.setter
    def row_factory(self, value):
        # Existing SQLite-oriented callers assign sqlite3.Row here.  Rows are
        # already created with CompatRow at the connection level.
        return None

    def schema_names(self) -> list[str]:
        return ["virtual", "review", "formal", "public"]

    def _synthetic(self, statement: str, params) -> SyntheticCursor | None:
        compact = " ".join(statement.strip().split())

        # SQLite exposes attached-database tables through pragma_table_list.
        # Several shared reporting routes use it for an unqualified existence
        # check, so reproduce that result across the PostgreSQL search schemas.
        if re.search(r"(?i)\bpragma_table_list\b", compact):
            name = params[0] if params else None
            query = """
                SELECT table_name AS name
                FROM information_schema.tables
                WHERE table_type='BASE TABLE'
                  AND table_schema = ANY(%s)
            """
            values: list[Any] = [["virtual", "review", "formal", "public"]]
            if name is not None:
                query += " AND table_name=%s"
                values.append(name)
            query += " ORDER BY CASE table_schema WHEN 'virtual' THEN 0 WHEN 'review' THEN 1 WHEN 'formal' THEN 2 ELSE 3 END LIMIT 1"
            rows = self._conn.execute(query, values).fetchall()
            return SyntheticCursor(rows)

        pragma = re.match(r"(?is)^PRAGMA\s+(?:(\w+)\.)?(\w+)(?:\(([^)]+)\))?(?:\s*=\s*(.+))?;?$", compact)
        if pragma:
            schema, operation, argument, assignment = pragma.groups()
            operation = operation.lower()
            if operation == "database_list":
                rows = [
                    CompatRow(("seq", "name", "file"), (0, "main", database_url() or "")),
                    CompatRow(("seq", "name", "file"), (1, "review", database_url() or "")),
                    CompatRow(("seq", "name", "file"), (2, "formal", database_url() or "")),
                ]
                return SyntheticCursor(rows)
            if operation in {"foreign_keys", "journal_mode", "busy_timeout", "legacy_alter_table"}:
                value = "on" if operation == "foreign_keys" else ("postgresql" if operation == "journal_mode" else 0)
                return SyntheticCursor([CompatRow((operation,), (value,))])
            if operation == "quick_check":
                return SyntheticCursor([CompatRow(("quick_check",), ("ok",))])
            if operation == "table_info" and argument:
                table = argument.strip().strip('"\'')
                # Resolve unqualified tables through this connection's search_path
                # (including virtual students). Catalog lookup by relation OID is
                # much cheaper than joining all information_schema constraints
                # for every column check during startup and on each request.
                target = '"' + table.replace('"', '""') + '"'
                if schema:
                    target_schema = "public" if schema == "main" else schema
                    target = '"' + target_schema.replace('"', '""') + '".' + target
                rows = self._conn.execute(
                    """
                    SELECT (a.attnum - 1)::int AS cid, a.attname AS name,
                           CASE WHEN t.typelem<>0 AND t.typlen=-1 THEN 'ARRAY'
                                WHEN tn.nspname='pg_catalog' THEN pg_catalog.format_type(t.oid, NULL)
                                ELSE 'USER-DEFINED' END AS type,
                           (a.attnotnull OR declared.typnotnull)::int AS notnull,
                           CASE WHEN a.attgenerated='' THEN pg_catalog.pg_get_expr(d.adbin, d.adrelid) END AS dflt_value,
                           COALESCE(CASE WHEN array_position(k.indkey::smallint[], a.attnum)<k.indnkeyatts
                                         THEN array_position(k.indkey::smallint[], a.attnum)+1 END, 0)::int AS pk
                    FROM pg_catalog.pg_attribute a
                    JOIN pg_catalog.pg_class r ON r.oid=a.attrelid
                    JOIN pg_catalog.pg_type declared ON declared.oid=a.atttypid
                    JOIN pg_catalog.pg_type t ON t.oid=CASE WHEN declared.typtype='d' THEN declared.typbasetype ELSE declared.oid END
                    JOIN pg_catalog.pg_namespace tn ON tn.oid=t.typnamespace
                    LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
                    LEFT JOIN pg_catalog.pg_index k ON k.indrelid=a.attrelid AND k.indisprimary
                    WHERE a.attrelid=pg_catalog.to_regclass(%s)
                      AND a.attnum>0 AND NOT a.attisdropped AND r.relkind IN ('r', 'v', 'f', 'p')
                      AND (pg_has_role(r.relowner, 'USAGE') OR has_column_privilege(r.oid, a.attnum, 'SELECT, INSERT, UPDATE, REFERENCES'))
                    ORDER BY a.attnum
                    """,
                    (target,),
                ).fetchall()
                return SyntheticCursor(rows)
            # DDL-maintenance PRAGMAs are SQLite-only and safely become no-ops.
            return SyntheticCursor([])

        sqlite_master = re.search(
            r"(?is)(?:(\w+)\.)?sqlite_master\s+WHERE\s+type\s*=\s*'?(table|index)'?",
            compact,
        )
        if sqlite_master:
            schema = sqlite_master.group(1)
            schema = "public" if schema == "main" else schema
            kind = sqlite_master.group(2).lower()
            name = params[0] if params else None
            if name is None:
                literal = re.search(r"(?i)\bname\s*=\s*'((?:''|[^'])*)'", compact)
                if literal:
                    name = literal.group(1).replace("''", "'")
            kinds = "('r', 'p', 'v', 'f')" if kind == "table" else "('i', 'I')"
            query = (
                "SELECT c.relname AS name FROM pg_catalog.pg_class c "
                "JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace "
                f"WHERE c.relkind IN {kinds}"
            )
            values: list[Any] = []
            if schema:
                query += " AND n.nspname=%s"
                values.append(schema)
            else:
                query += " AND pg_catalog.pg_table_is_visible(c.oid) AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
            if name is not None:
                query += " AND c.relname=%s"
                values.append(name)
            rows = self._conn.execute(query, values).fetchall()
            return SyntheticCursor(rows)
        return None

    def execute(self, statement: str, params=(), *, cursor: psycopg.Cursor | None = None):
        synthetic = self._synthetic(statement, params)
        if synthetic is not None:
            return synthetic
        active = cursor or self._conn.cursor(row_factory=compat_row_factory)
        active.execute(rewrite_sql(statement), params or ())
        return CompatCursor(self, active)

    def executemany(self, statement: str, params_seq):
        cursor = self._conn.cursor(row_factory=compat_row_factory)
        cursor.executemany(rewrite_sql(statement), params_seq)
        return CompatCursor(self, cursor)

    def executescript(self, script: str):
        cursor = self._conn.cursor(row_factory=compat_row_factory)
        cursor.execute(rewrite_sql(script), prepare=False)
        return CompatCursor(self, cursor)

    def cursor(self):
        return CompatCursor(self, self._conn.cursor(row_factory=compat_row_factory))

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._closed:
            return
        try:
            if self.in_transaction:
                self._conn.rollback()
        finally:
            self._pool.putconn(self._conn)
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        if self._close_on_exit:
            self.close()
        return False


def connect_postgres(*, virtual: bool = False, close_on_exit: bool = True) -> PostgresConnection:
    return PostgresConnection(virtual=virtual, close_on_exit=close_on_exit)
