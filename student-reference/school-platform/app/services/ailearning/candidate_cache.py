from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Hashable


CANDIDATE_CACHE_NAME = "paper_generation_candidates"
_CACHE_TABLE = "question_bank_cache_versions"
_VERSION_FUNCTION = "bump_question_bank_candidate_cache_version"
_WATCHED_TABLES = (
    "question_bank_question_knowledge_points",
    "question_bank_questions",
    "question_bank_paper_questions",
    "question_bank_papers",
)


def _table_exists(conn: Any, table: str) -> bool:
    try:
        conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
        return True
    except Exception:
        return False


def _ensure_postgres_triggers(conn: Any) -> None:
    conn.execute(
        f"""
        CREATE OR REPLACE FUNCTION {_VERSION_FUNCTION}()
        RETURNS trigger AS $$
        BEGIN
            INSERT INTO {_CACHE_TABLE} (cache_name, version, updated_at)
            VALUES ('{CANDIDATE_CACHE_NAME}', 2, CURRENT_TIMESTAMP)
            ON CONFLICT (cache_name) DO UPDATE SET
                version={_CACHE_TABLE}.version + 1,
                updated_at=CURRENT_TIMESTAMP;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in _WATCHED_TABLES:
        if not _table_exists(conn, table):
            continue
        trigger = f"trg_{table}_candidate_cache_version"
        exists = conn.execute(
            """
            SELECT 1
            FROM pg_trigger
            WHERE tgname=? AND tgrelid=?::regclass AND NOT tgisinternal
            LIMIT 1
            """,
            (trigger, table),
        ).fetchone()
        if exists:
            continue
        conn.execute(
            f"""
            CREATE TRIGGER {trigger}
            AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH STATEMENT
            EXECUTE FUNCTION {_VERSION_FUNCTION}()
            """
        )


def _ensure_sqlite_triggers(conn: Any) -> None:
    for table in _WATCHED_TABLES:
        if not _table_exists(conn, table):
            continue
        for action in ("INSERT", "UPDATE", "DELETE"):
            trigger = f"trg_{table}_{action.lower()}_candidate_cache_version"
            conn.execute(
                f"""
                CREATE TRIGGER IF NOT EXISTS {trigger}
                AFTER {action} ON {table}
                BEGIN
                    INSERT INTO {_CACHE_TABLE} (cache_name, version, updated_at)
                    VALUES ('{CANDIDATE_CACHE_NAME}', 2, CURRENT_TIMESTAMP)
                    ON CONFLICT(cache_name) DO UPDATE SET
                        version=version + 1,
                        updated_at=CURRENT_TIMESTAMP;
                END
                """
            )


def ensure_candidate_cache_versioning(conn: Any) -> None:
    """Create the shared bank revision and invalidate it on relevant writes.

    PostgreSQL uses statement-level triggers so a bulk import bumps the version
    once per statement rather than once per inserted question. SQLite is kept as
    a compatible development/test fallback.
    """
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {_CACHE_TABLE} (
            cache_name TEXT PRIMARY KEY,
            version INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        f"""
        INSERT INTO {_CACHE_TABLE} (cache_name, version, updated_at)
        VALUES (?, 1, CURRENT_TIMESTAMP)
        ON CONFLICT(cache_name) DO NOTHING
        """,
        (CANDIDATE_CACHE_NAME,),
    )
    if getattr(conn, "backend", None) == "postgresql":
        _ensure_postgres_triggers(conn)
    else:
        _ensure_sqlite_triggers(conn)


def candidate_cache_version(conn: Any) -> int | None:
    """Return the database-owned question-bank revision.

    Returning ``None`` intentionally disables reuse when a small isolated test
    database has not installed the version table yet.
    """
    try:
        row = conn.execute(
            f"SELECT version FROM {_CACHE_TABLE} WHERE cache_name=?",
            (CANDIDATE_CACHE_NAME,),
        ).fetchone()
        return int(row["version"] if row and hasattr(row, "keys") else row[0]) if row else None
    except Exception:
        return None


@dataclass(frozen=True)
class CandidateCacheStats:
    hits: int
    misses: int
    entries: int
    version: int | None


class CandidateMappingCache:
    """Small process-local LRU guarded by a database revision.

    The value contains only public question-bank mappings. Student practice
    history is deliberately applied after lookup and is never cached here.
    """

    def __init__(self, max_entries: int = 4):
        self.max_entries = max(1, int(max_entries))
        self._lock = threading.RLock()
        self._version: int | None = None
        self._values: OrderedDict[Hashable, Any] = OrderedDict()
        self._hits = 0
        self._misses = 0

    def get(self, key: Hashable, version: int | None) -> Any | None:
        if version is None:
            return None
        with self._lock:
            if self._version != version:
                self._values.clear()
                self._version = version
            value = self._values.get(key)
            if value is None:
                self._misses += 1
                return None
            self._values.move_to_end(key)
            self._hits += 1
            return value

    def put(self, key: Hashable, version: int | None, value: Any) -> Any:
        if version is None:
            return value
        with self._lock:
            if self._version != version:
                self._values.clear()
                self._version = version
            self._values[key] = value
            self._values.move_to_end(key)
            while len(self._values) > self.max_entries:
                self._values.popitem(last=False)
        return value

    def clear(self) -> None:
        with self._lock:
            self._values.clear()
            self._version = None

    def stats(self) -> CandidateCacheStats:
        with self._lock:
            return CandidateCacheStats(
                hits=self._hits,
                misses=self._misses,
                entries=len(self._values),
                version=self._version,
            )


CANDIDATE_MAPPING_CACHE = CandidateMappingCache()


__all__ = [
    "CANDIDATE_CACHE_NAME",
    "CANDIDATE_MAPPING_CACHE",
    "CandidateCacheStats",
    "CandidateMappingCache",
    "candidate_cache_version",
    "ensure_candidate_cache_versioning",
]
