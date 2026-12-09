"""Move Source Student's legacy paper-practice history to Target Student.

The legacy database used Source Student's student row for data that belongs to
Target Student.  Paper identifiers were regenerated in the current database, so the
migration resolves every paper by its unchanged title and verifies every old
source qid against the newly mapped paper before writing anything.

The command is a dry run unless ``--apply`` is supplied.  Any target-side
collision aborts the whole migration and is reported; this script never merges
or overwrites existing target data.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = PROJECT_ROOT / "education.db"
DEFAULT_SOURCE = Path(__import__("os").environ.get("PRIVATE_SOURCE_PATH", "reference-input"))
SOURCE_STUDENT_ID = int(__import__("os").environ["SOURCE_STUDENT_ID"])
SOURCE_STUDENT_NAME = __import__("os").environ["SOURCE_STUDENT_NAME"]
TARGET_STUDENT_ID = int(__import__("os").environ["TARGET_STUDENT_ID"])
TARGET_STUDENT_NAME = __import__("os").environ["TARGET_STUDENT_NAME"]


def normalized_title(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')]


def insert_dict(conn: sqlite3.Connection, table: str, values: dict[str, object]) -> int:
    columns = [column for column in table_columns(conn, table) if column != "id" and column in values]
    placeholders = ", ".join("?" for _ in columns)
    conn.execute(
        f'INSERT INTO "{table}" ({", ".join(columns)}) VALUES ({placeholders})',
        [values[column] for column in columns],
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def rewrite_item_qid(value: object, source_qid: str, target_qid: str) -> str:
    text = str(value or "")
    if text == source_qid:
        return target_qid
    if text.startswith(source_qid + "#") or text.startswith(source_qid + "-sub"):
        return target_qid + text[len(source_qid) :]
    return text


def rewrite_batch(value: object, old_paper_id: str, new_paper_id: str) -> str:
    text = str(value or "")
    if not text:
        return f"legacy-transfer:{TARGET_STUDENT_ID}:{new_paper_id}"
    return text.replace(str(SOURCE_STUDENT_ID), str(TARGET_STUDENT_ID)).replace(old_paper_id, new_paper_id)


def paper_maps(source: sqlite3.Connection, target: sqlite3.Connection) -> tuple[list[sqlite3.Row], dict[str, str]]:
    records = source.execute(
        """
        SELECT r.*, COALESCE(p.paper_title, r.paper_title) AS canonical_title
        FROM student_paper_practice_records r
        LEFT JOIN papers p ON p.paper_id=r.paper_id
        WHERE r.student_id=?
        ORDER BY r.last_practiced_at, r.id
        """,
        (SOURCE_STUDENT_ID,),
    ).fetchall()
    if not records:
        raise RuntimeError("source student has no paper-practice records")

    title_index: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in target.execute("SELECT paper_id, paper_title FROM question_bank_papers"):
        title_index[normalized_title(row["paper_title"])].append(row)

    mapping: dict[str, str] = {}
    errors: list[str] = []
    for record in records:
        matches = title_index.get(normalized_title(record["canonical_title"]), [])
        if len(matches) != 1:
            errors.append(
                f'{record["paper_id"]}: title match count={len(matches)} title={record["canonical_title"]!r}'
            )
            continue
        mapping[str(record["paper_id"])] = str(matches[0]["paper_id"])
    if errors:
        raise RuntimeError("paper-title mapping failed:\n" + "\n".join(errors))
    return records, mapping


def qid_maps(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    mapping: dict[str, str],
) -> dict[tuple[str, int], tuple[str, int, str]]:
    """Return (old paper, source qid) -> (formal qid, internal id, question no)."""
    result: dict[tuple[str, int], tuple[str, int, str]] = {}
    errors: list[str] = []
    rows = source.execute(
        """
        SELECT DISTINCT CAST(paper_id AS TEXT) AS paper_id, question_id
        FROM student_question_attempts
        WHERE student_id=?
        """,
        (SOURCE_STUDENT_ID,),
    ).fetchall()
    for row in rows:
        old_paper_id = str(row["paper_id"])
        source_qid = str(int(row["question_id"]))
        new_paper_id = mapping.get(old_paper_id)
        if not new_paper_id:
            errors.append(f"attempt references an unmapped paper: {old_paper_id}")
            continue
        hits = target.execute(
            """
            SELECT pq.qid, pq.question_id, pq.question_no
            FROM question_bank_source_qid_mappings m
            JOIN question_bank_paper_questions pq ON pq.qid=m.qid
            WHERE m.source_qid=? AND pq.paper_id=?
            """,
            (source_qid, new_paper_id),
        ).fetchall()
        if len(hits) != 1:
            errors.append(
                f"qid mapping count={len(hits)} old_paper={old_paper_id} "
                f"new_paper={new_paper_id} source_qid={source_qid}"
            )
            continue
        result[(old_paper_id, int(source_qid))] = (
            str(hits[0]["qid"]), int(hits[0]["question_id"]), str(hits[0]["question_no"] or "")
        )
    if errors:
        raise RuntimeError("question mapping failed:\n" + "\n".join(errors))
    return result


def source_analytics_rows(
    target: sqlite3.Connection,
    mapping: dict[str, str],
) -> list[sqlite3.Row]:
    clauses = []
    params: list[object] = [SOURCE_STUDENT_ID]
    for old_paper_id in mapping:
        clauses.append("source LIKE ?")
        params.append(f"%{old_paper_id}%")
    return target.execute(
        "SELECT * FROM analytics_student_knowledge_question_results "
        f"WHERE student_id=? AND ({' OR '.join(clauses)})",
        params,
    ).fetchall()


def preflight_conflicts(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    records: list[sqlite3.Row],
    mapping: dict[str, str],
    analytics_rows: list[sqlite3.Row],
) -> list[str]:
    conflicts: list[str] = []
    for record in records:
        old_id = str(record["paper_id"])
        new_id = mapping[old_id]
        title = str(record["canonical_title"] or "")
        summary_count = target.execute(
            """
            SELECT COUNT(*) FROM learning_student_paper_practice_records
            WHERE student_id=? AND (
                paper_id=? OR REPLACE(paper_title, ' ', '')=REPLACE(?, ' ', '')
            )
            """,
            (TARGET_STUDENT_ID, new_id, title),
        ).fetchone()[0]
        attempt_count = target.execute(
            "SELECT COUNT(*) FROM learning_student_question_attempts "
            "WHERE student_id=? AND CAST(paper_id AS TEXT)=?",
            (TARGET_STUDENT_ID, new_id),
        ).fetchone()[0]
        mistake_count = target.execute(
            "SELECT COUNT(*) FROM learning_student_paper_mistake_items WHERE student_id=? AND paper_id=?",
            (TARGET_STUDENT_ID, new_id),
        ).fetchone()[0]
        session_count = target.execute(
            "SELECT COUNT(*) FROM learning_practice_sessions "
            "WHERE student_id=? AND (content_key=? OR source_name=?)",
            (TARGET_STUDENT_ID, f"real_paper:{new_id}", title),
        ).fetchone()[0]
        if summary_count or attempt_count or mistake_count or session_count:
            conflicts.append(
                f"paper {title!r} ({new_id}): summaries={summary_count}, attempts={attempt_count}, "
                f"mistakes={mistake_count}, sessions={session_count}"
            )

    old_books = source.execute(
        "SELECT * FROM mistake_books WHERE student_id=?",
        (SOURCE_STUDENT_ID,),
    ).fetchall()
    for book in old_books:
        count = target.execute(
            """
            SELECT COUNT(*) FROM learning_mistake_books
            WHERE student_id=? AND name=? AND COALESCE(assigned_date, '')=COALESCE(?, '')
            """,
            (TARGET_STUDENT_ID, book["name"], book["assigned_date"]),
        ).fetchone()[0]
        if count:
            conflicts.append(
                f'mistake book {book["name"]!r} on {book["assigned_date"]}: rows={count}'
            )

    for row in analytics_rows:
        count = target.execute(
            """
            SELECT COUNT(*) FROM analytics_student_knowledge_question_results
            WHERE student_id=? AND knowledge_point_id=? AND question_id=?
            """,
            (TARGET_STUDENT_ID, row["knowledge_point_id"], row["question_id"]),
        ).fetchone()[0]
        if count:
            conflicts.append(
                f'analytics knowledge_point={row["knowledge_point_id"]} qid={row["question_id"]}'
            )
    return conflicts


def create_backup(target_path: Path) -> Path:
    backup_dir = PROJECT_ROOT / "backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = backup_dir / f"education.db.before-source_demo-paper-history-{stamp}.bak"
    source_conn = sqlite3.connect(str(target_path))
    backup_conn = sqlite3.connect(str(backup_path))
    try:
        source_conn.backup(backup_conn)
    finally:
        backup_conn.close()
        source_conn.close()
    return backup_path


def refresh_target_mastery(conn: sqlite3.Connection) -> int:
    conn.execute(
        "DELETE FROM analytics_student_knowledge_mastery WHERE student_id=?",
        (TARGET_STUDENT_ID,),
    )
    conn.execute(
        """
        WITH RECURSIVE kp_closure(ancestor_id, descendant_id) AS (
            SELECT id, id FROM curriculum_knowledge_points
            UNION ALL
            SELECT kp.parent_id, kc.descendant_id
            FROM kp_closure kc
            JOIN curriculum_knowledge_points kp ON kp.id=kc.ancestor_id
            WHERE kp.parent_id IS NOT NULL
        ), answered AS (
            SELECT student_id, knowledge_point_id,
                   MIN(1.0, MAX(0.0, score)) AS correctness,
                   COALESCE(last_updated, assigned_at, CURRENT_TIMESTAMP) AS answered_at
            FROM analytics_student_knowledge_question_results
            WHERE student_id=? AND score IS NOT NULL
        )
        INSERT INTO analytics_student_knowledge_mastery
            (student_id, knowledge_point_id, mastery_score, last_practiced, practice_count)
        SELECT a.student_id, kc.ancestor_id, AVG(a.correctness), MAX(a.answered_at), COUNT(*)
        FROM answered a
        JOIN kp_closure kc ON kc.descendant_id=a.knowledge_point_id
        GROUP BY a.student_id, kc.ancestor_id
        """,
        (TARGET_STUDENT_ID,),
    )
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM analytics_student_knowledge_mastery WHERE student_id=?",
            (TARGET_STUDENT_ID,),
        ).fetchone()[0]
    )


def refresh_target_class_mastery(conn: sqlite3.Connection) -> int:
    """Refresh the target class using only students who have data for a KP."""
    class_row = conn.execute(
        "SELECT class_id FROM student_profiles WHERE id=?",
        (TARGET_STUDENT_ID,),
    ).fetchone()
    if not class_row:
        raise RuntimeError("target student has no class")
    class_id = int(class_row[0])
    conn.execute("DELETE FROM analytics_class_knowledge_mastery WHERE class_id=?", (class_id,))
    conn.execute(
        """
        INSERT INTO analytics_class_knowledge_mastery
            (class_id, knowledge_point_id, avg_mastery)
        SELECT p.class_id, m.knowledge_point_id, AVG(m.mastery_score)
        FROM student_profiles p
        JOIN analytics_student_knowledge_mastery m ON m.student_id=p.id
        WHERE p.class_id=?
        GROUP BY p.class_id, m.knowledge_point_id
        """,
        (class_id,),
    )
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM analytics_class_knowledge_mastery WHERE class_id=?",
            (class_id,),
        ).fetchone()[0]
    )


def migrate(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    records: list[sqlite3.Row],
    mapping: dict[str, str],
    qids: dict[tuple[str, int], tuple[str, int, str]],
    analytics_rows: list[sqlite3.Row],
) -> dict[str, int]:
    counts = defaultdict(int)

    # Copy mistake-book headers first so attempts and detailed mistakes can
    # reference their newly allocated ids.
    book_map: dict[int, int] = {}
    old_books = source.execute(
        "SELECT * FROM mistake_books WHERE student_id=? ORDER BY id",
        (SOURCE_STUDENT_ID,),
    ).fetchall()
    for row in old_books:
        values = dict(row)
        values["student_id"] = TARGET_STUDENT_ID
        new_book_id = insert_dict(target, "learning_mistake_books", values)
        book_map[int(row["id"])] = new_book_id
        counts["mistake_books"] += 1

    record_by_old_id = {str(row["paper_id"]): row for row in records}
    for row in records:
        old_id = str(row["paper_id"])
        new_id = mapping[old_id]
        target.execute(
            """
            INSERT INTO learning_student_paper_practice_records
                (student_id, paper_id, paper_title, subject, practice_count,
                 last_practiced_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                TARGET_STUDENT_ID, new_id, row["canonical_title"], row["subject"],
                row["practice_count"], row["last_practiced_at"], row["created_at"], row["updated_at"],
            ),
        )
        counts["paper_records"] += 1

    for row in source.execute(
        "SELECT rowid AS source_rowid, * FROM student_question_attempts "
        "WHERE student_id=? ORDER BY rowid",
        (SOURCE_STUDENT_ID,),
    ):
        old_id = str(row["paper_id"])
        new_id = mapping[old_id]
        # Validation already proved this source qid belongs to the mapped new paper.
        formal_qid, _, _ = qids[(old_id, int(row["question_id"]))]
        target.execute(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, attempt_no,
                 is_correct, created_at, answer, source, mistake_book_id,
                 submit_batch_id, scene_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                TARGET_STUDENT_ID, new_id, formal_qid, row["sub_question"], row["attempt_no"],
                row["is_correct"], "2000-01-01 00:00:00", row["answer"], row["source"],
                book_map.get(int(row["mistake_book_id"])) if row["mistake_book_id"] is not None else None,
                rewrite_batch(row["submit_batch_id"], old_id, new_id), row["scene_type"],
            ),
        )
        counts["attempts"] += 1

    for row in old_books:
        for item in source.execute(
            "SELECT * FROM mistake_book_qids WHERE mistake_id=? ORDER BY id",
            (row["id"],),
        ):
            values = dict(item)
            values["mistake_id"] = book_map[int(row["id"])]
            old_paper_id = str(item["paper_id"] or "")
            if old_paper_id in mapping:
                values["paper_id"] = mapping[old_paper_id]
            insert_dict(target, "learning_mistake_book_items", values)
            counts["mistake_book_items"] += 1

    for row in source.execute(
        "SELECT * FROM student_paper_mistake_items WHERE student_id=? ORDER BY id",
        (SOURCE_STUDENT_ID,),
    ):
        values = dict(row)
        old_id = str(row["paper_id"])
        values["student_id"] = TARGET_STUDENT_ID
        values["paper_id"] = mapping[old_id]
        values["paper_title"] = record_by_old_id[old_id]["canonical_title"]
        if row["mistake_book_id"] is not None:
            values["mistake_book_id"] = book_map[int(row["mistake_book_id"])]
        insert_dict(target, "learning_student_paper_mistake_items", values)
        counts["paper_mistake_items"] += 1

    for row in analytics_rows:
        values = dict(row)
        values["student_id"] = TARGET_STUDENT_ID
        source_name = str(row["source"] or "")
        for old_id, new_id in mapping.items():
            source_name = source_name.replace(old_id, new_id)
        values["source"] = source_name
        insert_dict(target, "analytics_student_knowledge_question_results", values)
        counts["analytics_rows"] += 1

    # One planning session per paper matches the application's current
    # "new submission replaces old content summary" rule. practice_count in
    # the paper summary still preserves the original 39 submissions.
    for old_id, record in record_by_old_id.items():
        batches = source.execute(
            """
            SELECT COALESCE(submit_batch_id, '') AS batch_id,
                   MAX(rowid) AS last_rowid
            FROM student_question_attempts
            WHERE student_id=? AND CAST(paper_id AS TEXT)=?
            GROUP BY COALESCE(submit_batch_id, '')
            ORDER BY last_rowid DESC
            """,
            (SOURCE_STUDENT_ID, old_id),
        ).fetchall()
        latest_batch = str(batches[0]["batch_id"] if batches else "")
        attempt_rows = source.execute(
            """
            SELECT question_id, MIN(CASE WHEN is_correct=1 THEN 1 ELSE 0 END) AS correct
            FROM student_question_attempts
            WHERE student_id=? AND CAST(paper_id AS TEXT)=? AND COALESCE(submit_batch_id, '')=?
            GROUP BY question_id
            """,
            (SOURCE_STUDENT_ID, old_id, latest_batch),
        ).fetchall()
        total = len(attempt_rows)
        correct = sum(int(row["correct"] or 0) for row in attempt_rows)
        new_id = mapping[old_id]
        new_batch = rewrite_batch(latest_batch, old_id, new_id)
        practiced_at = str(record["last_practiced_at"] or record["updated_at"] or record["created_at"])
        target.execute(
            """
            INSERT INTO learning_practice_sessions
                (student_id, subject, source_type, source_name, practiced_at,
                 total_questions, correct_questions, wrong_questions,
                 unanswered_questions, duration_seconds, entry_method,
                 source_ref, created_at, updated_at, content_key)
            VALUES (?, ?, 'real_paper', ?, ?, ?, ?, ?, 0, 0, 'system', ?, ?, ?, ?)
            """,
            (
                TARGET_STUDENT_ID, record["subject"], record["canonical_title"], practiced_at,
                total, correct, total - correct, new_batch, practiced_at, practiced_at,
                f"real_paper:{new_id}",
            ),
        )
        counts["practice_sessions"] += 1

    counts["mastery_rows"] = refresh_target_mastery(target)
    counts["class_mastery_rows"] = refresh_target_class_mastery(target)
    return dict(counts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source_path = args.source.resolve()
    target_path = args.target.resolve()
    if not source_path.is_file() or not target_path.is_file():
        raise SystemExit(f"database missing: source={source_path} target={target_path}")

    source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(str(target_path))
    source.row_factory = sqlite3.Row
    target.row_factory = sqlite3.Row
    try:
        source_student = source.execute(
            "SELECT id, name FROM students WHERE id=?", (SOURCE_STUDENT_ID,)
        ).fetchone()
        target_student = target.execute(
            "SELECT id, name FROM student_profiles WHERE id=?", (TARGET_STUDENT_ID,)
        ).fetchone()
        if not source_student or source_student["name"] != SOURCE_STUDENT_NAME:
            raise RuntimeError("source student identity mismatch")
        if not target_student or target_student["name"] != TARGET_STUDENT_NAME:
            raise RuntimeError("target student identity mismatch")

        records, mapping = paper_maps(source, target)
        qids = qid_maps(source, target, mapping)
        analytics_rows = source_analytics_rows(target, mapping)
        conflicts = preflight_conflicts(source, target, records, mapping, analytics_rows)
        print(
            f"preflight papers={len(records)} qids={len(qids)} "
            f"attempts={source.execute('SELECT COUNT(*) FROM student_question_attempts WHERE student_id=?', (SOURCE_STUDENT_ID,)).fetchone()[0]} "
            f"mistakes={source.execute('SELECT COUNT(*) FROM student_paper_mistake_items WHERE student_id=?', (SOURCE_STUDENT_ID,)).fetchone()[0]} "
            f"analytics={len(analytics_rows)} conflicts={len(conflicts)}"
        )
        if conflicts:
            print("CONFLICTS (migration aborted):")
            for conflict in conflicts:
                print(f"- {conflict}")
            return 2
        if not args.apply:
            print("dry-run complete; use --apply to create a backup and migrate")
            return 0

        target.close()
        backup = create_backup(target_path)
        print(f"backup={backup}")
        target = sqlite3.connect(str(target_path))
        target.row_factory = sqlite3.Row
        target.execute("PRAGMA foreign_keys=ON")
        target.execute("BEGIN IMMEDIATE")
        try:
            counts = migrate(source, target, records, mapping, qids, analytics_rows)
            target.commit()
        except Exception:
            target.rollback()
            raise
        print("migrated " + " ".join(f"{key}={value}" for key, value in sorted(counts.items())))
        return 0
    finally:
        source.close()
        target.close()


if __name__ == "__main__":
    raise SystemExit(main())
