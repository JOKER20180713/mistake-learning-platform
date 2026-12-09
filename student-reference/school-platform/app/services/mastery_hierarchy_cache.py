"""Materialized section/chapter/textbook mastery aggregates.

The knowledge-point result table remains the source of truth.  This module
turns it into the six hierarchy cache tables that are read by reports and the
teacher profile.  A submission refreshes only the affected student and class;
startup performs a versioned full backfill for historical data.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from app.algorithms.mastery import DEFAULT_MASTERY_POLICY, normalize_rate, weighted_mastery


CACHE_VERSION = "hierarchy-mastery-v1"

_STUDENT_TABLES = {
    "section": ("analytics_student_section_mastery", "section_id"),
    "chapter": ("analytics_student_chapter_mastery", "chapter_id"),
    "book": ("analytics_student_textbook_mastery", "book_id"),
}
_CLASS_TABLES = {
    "section": ("analytics_class_section_mastery", "section_id"),
    "chapter": ("analytics_class_chapter_mastery", "chapter_id"),
    "book": ("analytics_class_textbook_mastery", "book_id"),
}


def _row_value(row: Any, key: str, index: int) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return row[index]


def _table_columns(conn, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(_row_value(row, "name", 1)) for row in rows}


def _ensure_column(conn, table: str, column: str, definition: str) -> None:
    if column not in _table_columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def ensure_hierarchy_mastery_cache_schema(conn) -> None:
    """Create/upgrade the six aggregate tables without changing source data."""
    postgres = getattr(conn, "backend", None) == "postgresql"
    id_type = "BIGINT" if postgres else "INTEGER"
    for table, id_col in _STUDENT_TABLES.values():
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                student_id {id_type} NOT NULL,
                {id_col} {id_type} NOT NULL,
                mastery_score REAL,
                practice_count INTEGER NOT NULL DEFAULT 0,
                weak_count INTEGER NOT NULL DEFAULT 0,
                last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (student_id, {id_col})
            )
            """
        )
        _ensure_column(conn, table, "practice_count", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, table, "weak_count", "INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_node ON {table}({id_col})"
        )

    for table, id_col in _CLASS_TABLES.values():
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                class_id {id_type} NOT NULL,
                {id_col} {id_type} NOT NULL,
                avg_mastery REAL,
                student_count INTEGER NOT NULL DEFAULT 0,
                last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (class_id, {id_col})
            )
            """
        )
        _ensure_column(conn, table, "student_count", "INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_node ON {table}({id_col})"
        )

    if postgres:
        # Imported SQLite IDs can exceed PostgreSQL's 32-bit INTEGER range.
        for owner, tables in (("student_id", _STUDENT_TABLES), ("class_id", _CLASS_TABLES)):
            for table, id_col in tables.values():
                for column in conn.execute(f"PRAGMA table_info({table})"):
                    if column["name"] in (owner, id_col) and column["type"] in ("integer", "smallint"):
                        conn.execute(f'ALTER TABLE {table} ALTER COLUMN {column["name"]} TYPE BIGINT')

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_mastery_cache_meta (
            cache_key TEXT PRIMARY KEY,
            cache_value TEXT NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _catalog(
    conn,
    subject_ids: set[int] | None = None,
) -> tuple[dict[int, tuple[int, int, int]], dict[int, set[int]]]:
    """Return section metadata and section -> descendant knowledge-point IDs."""
    section_meta: dict[int, tuple[int, int, int]] = {}
    for row in conn.execute(
        """
        SELECT section.id AS section_id, chapter.id AS chapter_id,
               book.id AS book_id, book.subject_id AS subject_id
        FROM curriculum_textbook_sections AS section
        JOIN curriculum_textbook_chapters AS chapter ON chapter.id=section.chapter_id
        JOIN curriculum_textbooks AS book ON book.id=chapter.book_id
        """
    ).fetchall():
        subject_id = int(_row_value(row, "subject_id", 3))
        if subject_ids and subject_id not in subject_ids:
            continue
        sid = int(_row_value(row, "section_id", 0))
        section_meta[sid] = (
            int(_row_value(row, "chapter_id", 1)),
            int(_row_value(row, "book_id", 2)),
            subject_id,
        )

    children: dict[int, list[int]] = defaultdict(list)
    kp_subject: dict[int, int] = {}
    for row in conn.execute(
        "SELECT id, parent_id, subject_id FROM curriculum_knowledge_points"
    ).fetchall():
        kid = int(_row_value(row, "id", 0))
        parent = _row_value(row, "parent_id", 1)
        kp_subject[kid] = int(_row_value(row, "subject_id", 2))
        if parent is not None:
            children[int(parent)].append(kid)

    roots: dict[int, set[int]] = defaultdict(set)
    for row in conn.execute(
        "SELECT section_id, knowledge_point_id FROM curriculum_textbook_section_knowledge_points"
    ).fetchall():
        sid = int(_row_value(row, "section_id", 0))
        kid = int(_row_value(row, "knowledge_point_id", 1))
        if sid in section_meta and kid in kp_subject and kp_subject[kid] == section_meta[sid][2]:
            roots[sid].add(kid)

    # Preserve the old shared-ID fallback only for sections without an explicit link.
    for sid, (_, _, subject_id) in section_meta.items():
        if not roots.get(sid) and kp_subject.get(sid) == subject_id:
            roots[sid].add(sid)

    section_kps: dict[int, set[int]] = {}
    for sid, root_ids in roots.items():
        seen: set[int] = set()
        stack = list(root_ids)
        subject_id = section_meta[sid][2]
        while stack:
            kid = stack.pop()
            if kid in seen or kp_subject.get(kid) != subject_id:
                continue
            seen.add(kid)
            stack.extend(children.get(kid, ()))
        if seen:
            section_kps[sid] = seen
    return section_meta, section_kps


def _student_kp_values(
    conn, student_id: int, subject_ids: set[int] | None = None
) -> dict[int, tuple[float, int]]:
    result: dict[int, tuple[float, int]] = {}
    subject_clause = ""
    params: list[Any] = [student_id]
    if subject_ids:
        subject_clause = f" AND kp.subject_id IN ({','.join('?' * len(subject_ids))})"
        params.extend(sorted(subject_ids))
    rows = conn.execute(
        f"""
        SELECT mastery.knowledge_point_id, mastery.mastery_score,
               COALESCE(mastery.practice_count, 0) AS practice_count
        FROM analytics_student_knowledge_mastery AS mastery
        JOIN curriculum_knowledge_points AS kp ON kp.id=mastery.knowledge_point_id
        WHERE mastery.student_id=? AND mastery.mastery_score IS NOT NULL
          AND COALESCE(mastery.practice_count, 0) > 0 {subject_clause}
        """,
        tuple(params),
    ).fetchall()
    for row in rows:
        result[int(_row_value(row, "knowledge_point_id", 0))] = (
            normalize_rate(_row_value(row, "mastery_score", 1)),
            int(_row_value(row, "practice_count", 2) or 0),
        )
    return result


def _student_kp_questions(
    conn, student_id: int, subject_ids: set[int] | None = None
) -> dict[int, set[str]]:
    result: dict[int, set[str]] = defaultdict(set)
    occurrence_table = "analytics_student_knowledge_question_occurrences"
    occurrence_columns = _table_columns(conn, occurrence_table)
    result_table = (
        occurrence_table
        if {"source_type", "source_id", "question_id"}.issubset(occurrence_columns)
        else "analytics_student_knowledge_question_results"
    )
    if not _table_columns(conn, result_table):
        return result
    subject_clause = ""
    params: list[Any] = [student_id]
    if subject_ids:
        subject_clause = f" AND kp.subject_id IN ({','.join('?' * len(subject_ids))})"
        params.extend(sorted(subject_ids))
    rows = conn.execute(
        f"""
        SELECT result.knowledge_point_id, result.question_id
               {', result.source_type, result.source_id' if result_table == occurrence_table else ''}
        FROM {result_table} AS result
        JOIN curriculum_knowledge_points AS kp ON kp.id=result.knowledge_point_id
        WHERE result.student_id=? AND result.score IS NOT NULL {subject_clause}
        """,
        tuple(params),
    ).fetchall()
    for row in rows:
        qid = str(_row_value(row, "question_id", 1) or "").strip()
        if qid:
            occurrence_key = qid
            if result_table == occurrence_table:
                occurrence_key = "|".join(
                    (
                        str(_row_value(row, "source_type", 2) or ""),
                        str(_row_value(row, "source_id", 3) or ""),
                        qid,
                    )
                )
            result[int(_row_value(row, "knowledge_point_id", 0))].add(occurrence_key)
    return result


def _weighted_rows(rows: Iterable[dict[str, Any]]) -> tuple[float, int, int] | None:
    rows = [row for row in rows if int(row.get("practice_count") or 0) > 0]
    if not rows:
        return None
    practice_count = sum(int(row["practice_count"]) for row in rows)
    return (
        weighted_mastery((row["mastery_score"], row["practice_count"]) for row in rows),
        practice_count,
        sum(int(row.get("weak_count") or 0) for row in rows),
    )


def _compute_student_rows(
    conn,
    student_id: int,
    *,
    subject_ids: set[int] | None = None,
    catalog: tuple[dict[int, tuple[int, int, int]], dict[int, set[int]]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    section_meta, section_kps = catalog or _catalog(conn, subject_ids)
    kp_values = _student_kp_values(conn, student_id, subject_ids)
    kp_questions = _student_kp_questions(conn, student_id, subject_ids)

    def aggregate(kp_ids: set[int]) -> tuple[float, int, int] | None:
        pairs = [kp_values[kid] for kid in kp_ids if kid in kp_values]
        if not pairs:
            return None
        question_ids: set[str] = set()
        for kid in kp_ids:
            question_ids.update(kp_questions.get(kid, ()))
        practice_count = len(question_ids) or max(weight for _, weight in pairs)
        if practice_count <= 0:
            return None
        return (
            weighted_mastery(pairs),
            int(practice_count),
            sum(
                1
                for kid in kp_ids
                if kid in kp_values
                and kp_values[kid][0] < DEFAULT_MASTERY_POLICY.weak_max_exclusive
            ),
        )

    section_rows: list[dict[str, Any]] = []
    for section_id, kp_ids in section_kps.items():
        aggregate_row = aggregate(kp_ids)
        if aggregate_row is None:
            continue
        mastery_score, practice_count, weak_count = aggregate_row
        chapter_id, book_id, _ = section_meta[section_id]
        section_rows.append({
            "section_id": section_id,
            "chapter_id": chapter_id,
            "book_id": book_id,
            "mastery_score": mastery_score,
            "practice_count": int(practice_count),
            "weak_count": weak_count,
            "_kp_ids": kp_ids,
        })

    by_chapter: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in section_rows:
        by_chapter[int(row["chapter_id"])].append(row)
    chapter_rows: list[dict[str, Any]] = []
    for chapter_id, rows in by_chapter.items():
        chapter_kps: set[int] = set()
        for row in rows:
            chapter_kps.update(row["_kp_ids"])
        aggregate_row = aggregate(chapter_kps)
        if aggregate_row is None:
            continue
        mastery_score, practice_count, weak_count = aggregate_row
        chapter_rows.append({
            "chapter_id": chapter_id,
            "book_id": int(rows[0]["book_id"]),
            "mastery_score": mastery_score,
            "practice_count": practice_count,
            "weak_count": weak_count,
            "_kp_ids": chapter_kps,
        })

    by_book: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in chapter_rows:
        by_book[int(row["book_id"])].append(row)
    book_rows: list[dict[str, Any]] = []
    for book_id, rows in by_book.items():
        book_kps: set[int] = set()
        for row in rows:
            book_kps.update(row["_kp_ids"])
        aggregate_row = aggregate(book_kps)
        if aggregate_row is None:
            continue
        mastery_score, practice_count, weak_count = aggregate_row
        book_rows.append({
            "book_id": book_id,
            "mastery_score": mastery_score,
            "practice_count": practice_count,
            "weak_count": weak_count,
        })

    return {"section": section_rows, "chapter": chapter_rows, "book": book_rows}


def _upsert_student_rows(
    conn,
    student_id: int,
    kind: str,
    rows: list[dict[str, Any]],
    *,
    scope_ids: set[int] | None = None,
) -> None:
    table, id_col = _STUDENT_TABLES[kind]
    if scope_ids is None:
        conn.execute(f"DELETE FROM {table} WHERE student_id=?", (student_id,))
    elif scope_ids:
        placeholders = ",".join("?" * len(scope_ids))
        conn.execute(
            f"DELETE FROM {table} WHERE student_id=? AND {id_col} IN ({placeholders})",
            (student_id, *sorted(scope_ids)),
        )
    if not rows:
        return
    conn.executemany(
        f"""
        INSERT INTO {table}
            (student_id, {id_col}, mastery_score, practice_count, weak_count, last_updated)
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(student_id, {id_col}) DO UPDATE SET
            mastery_score=excluded.mastery_score,
            practice_count=excluded.practice_count,
            weak_count=excluded.weak_count,
            last_updated=CURRENT_TIMESTAMP
        """,
        [
            (
                student_id,
                int(row[id_col]),
                float(row["mastery_score"]),
                int(row["practice_count"]),
                int(row["weak_count"]),
            )
            for row in rows
        ],
    )


def refresh_student_hierarchy_mastery(
    conn,
    student_id: int,
    *,
    refresh_class: bool = True,
    subject_ids: Iterable[int] | None = None,
    catalog: tuple[dict[int, tuple[int, int, int]], dict[int, set[int]]] | None = None,
) -> dict[str, int]:
    """Refresh all hierarchy rows for one student and optionally their class."""
    ensure_hierarchy_mastery_cache_schema(conn)
    subject_scope = {int(value) for value in subject_ids or ()} or None
    active_catalog = catalog or _catalog(conn, subject_scope)
    section_meta = active_catalog[0]
    scope_ids_by_kind = None
    if subject_scope:
        scope_ids_by_kind = {
            "section": set(section_meta),
            "chapter": {value[0] for value in section_meta.values()},
            "book": {value[1] for value in section_meta.values()},
        }
    rows_by_kind = _compute_student_rows(
        conn,
        int(student_id),
        subject_ids=subject_scope,
        catalog=active_catalog,
    )
    for kind, rows in rows_by_kind.items():
        _upsert_student_rows(
            conn,
            int(student_id),
            kind,
            rows,
            scope_ids=scope_ids_by_kind[kind] if scope_ids_by_kind else None,
        )

    class_row = conn.execute(
        "SELECT class_id FROM student_profiles WHERE id=?", (int(student_id),)
    ).fetchone()
    class_id = int(class_row[0]) if class_row and class_row[0] is not None else None
    if refresh_class and class_id is not None:
        refresh_class_hierarchy_mastery(conn, class_id)
    return {kind: len(rows) for kind, rows in rows_by_kind.items()}


def refresh_class_hierarchy_mastery(conn, class_id: int) -> dict[str, int]:
    """Rebuild one class from practiced student cache rows only."""
    ensure_hierarchy_mastery_cache_schema(conn)
    counts: dict[str, int] = {}
    for kind, (class_table, id_col) in _CLASS_TABLES.items():
        student_table = _STUDENT_TABLES[kind][0]
        conn.execute(f"DELETE FROM {class_table} WHERE class_id=?", (int(class_id),))
        conn.execute(
            f"""
            INSERT INTO {class_table}
                (class_id, {id_col}, avg_mastery, student_count, last_updated)
            SELECT ?, mastery.{id_col}, AVG(mastery.mastery_score), COUNT(*), CURRENT_TIMESTAMP
            FROM {student_table} AS mastery
            JOIN student_profiles AS student ON student.id=mastery.student_id
            WHERE student.class_id=?
              AND mastery.mastery_score IS NOT NULL
              AND COALESCE(mastery.practice_count, 0) > 0
            GROUP BY mastery.{id_col}
            """,
            (int(class_id), int(class_id)),
        )
        counts[kind] = int(
            conn.execute(
                f"SELECT COUNT(*) FROM {class_table} WHERE class_id=?", (int(class_id),)
            ).fetchone()[0]
        )
    return counts


def refresh_all_hierarchy_mastery(conn, *, commit: bool = True) -> dict[str, int]:
    """Backfill all hierarchy caches from the current KP mastery source."""
    ensure_hierarchy_mastery_cache_schema(conn)
    for table, _ in (*_STUDENT_TABLES.values(), *_CLASS_TABLES.values()):
        conn.execute(f"DELETE FROM {table}")

    student_ids = [
        int(row[0])
        for row in conn.execute(
            """
            SELECT DISTINCT student_id
            FROM analytics_student_knowledge_mastery
            WHERE COALESCE(practice_count, 0) > 0
            ORDER BY student_id
            """
        ).fetchall()
    ]
    totals = {"students": len(student_ids), "section": 0, "chapter": 0, "book": 0}
    catalog = _catalog(conn)
    for student_id in student_ids:
        counts = refresh_student_hierarchy_mastery(
            conn, student_id, refresh_class=False, catalog=catalog
        )
        for kind in ("section", "chapter", "book"):
            totals[kind] += counts[kind]

    class_ids = [
        int(row[0])
        for row in conn.execute(
            "SELECT DISTINCT class_id FROM student_profiles WHERE class_id IS NOT NULL ORDER BY class_id"
        ).fetchall()
    ]
    for class_id in class_ids:
        refresh_class_hierarchy_mastery(conn, class_id)
    totals["classes"] = len(class_ids)

    conn.execute(
        """
        INSERT INTO analytics_mastery_cache_meta(cache_key, cache_value, updated_at)
        VALUES ('hierarchy_version', ?, CURRENT_TIMESTAMP)
        ON CONFLICT(cache_key) DO UPDATE SET
            cache_value=excluded.cache_value, updated_at=CURRENT_TIMESTAMP
        """,
        (CACHE_VERSION,),
    )
    if commit:
        conn.commit()
    return totals


def ensure_hierarchy_mastery_cache_populated(conn, *, commit: bool = True) -> dict[str, int] | None:
    """Versioned startup migration/backfill; no full rebuild on normal boots."""
    ensure_hierarchy_mastery_cache_schema(conn)
    row = conn.execute(
        "SELECT cache_value FROM analytics_mastery_cache_meta WHERE cache_key='hierarchy_version'"
    ).fetchone()
    version = str(row[0]) if row else ""
    source_count = int(
        conn.execute(
            "SELECT COUNT(*) FROM analytics_student_knowledge_mastery WHERE COALESCE(practice_count,0)>0"
        ).fetchone()[0]
    )
    cached_count = int(conn.execute("SELECT COUNT(*) FROM analytics_student_textbook_mastery").fetchone()[0])
    if version != CACHE_VERSION or (source_count > 0 and cached_count == 0):
        return refresh_all_hierarchy_mastery(conn, commit=commit)
    if commit:
        conn.commit()
    return None


def refresh_student_mastery_caches(
    conn,
    student_id: int,
    *,
    subject_ids: Iterable[int] | None = None,
    commit: bool = False,
) -> dict[str, Any]:
    """Refresh KP + hierarchy caches for one submission inside its transaction."""
    from app.db import (
        refresh_class_knowledge_mastery_for_class,
        refresh_student_knowledge_mastery_for_student,
    )

    kp_rows = refresh_student_knowledge_mastery_for_student(
        conn, int(student_id), commit=False
    )
    class_row = conn.execute(
        "SELECT class_id FROM student_profiles WHERE id=?", (int(student_id),)
    ).fetchone()
    class_id = int(class_row[0]) if class_row and class_row[0] is not None else None
    if class_id is not None:
        refresh_class_knowledge_mastery_for_class(conn, class_id, commit=False)
    hierarchy_rows = refresh_student_hierarchy_mastery(
        conn,
        int(student_id),
        refresh_class=True,
        subject_ids=subject_ids,
    )
    if commit:
        conn.commit()
    return {
        "knowledge_points": kp_rows,
        "class_id": class_id,
        "hierarchy": hierarchy_rows,
    }
