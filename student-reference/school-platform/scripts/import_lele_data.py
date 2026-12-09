"""Import the legacy workbook data for student 10001.

Sheet2 is the paper-practice summary. Sheet1 contains wrong item keys; its
second column is the 1-based paper index in Sheet2.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parent
DB_PATH = PROJECT_ROOT / "education.db"
PAPER_ROOT = WORKSPACE_ROOT / "学校试卷"
STUDENT_ID = int(__import__("os").environ["TARGET_STUDENT_ID"])
IMPORT_SOURCE = "legacy_excel_import"

PAPERS = json.loads(Path(__import__("os").environ["PRIVATE_IMPORT_JSON"]).read_text(encoding="utf8"))["PAPERS"]

WRONG_ITEMS = json.loads(Path(__import__("os").environ["PRIVATE_IMPORT_JSON"]).read_text(encoding="utf8"))["WRONG_ITEMS"]


def base_question_id(item_key: str) -> int:
    match = re.match(r"^(\d+)", item_key)
    if not match:
        raise ValueError(f"Invalid item key: {item_key}")
    return int(match.group(1))


def split_item_key(item_key: str) -> tuple[int, str]:
    question_id = base_question_id(item_key)
    if "#" in item_key:
        return question_id, f"label:{item_key.split('#', 1)[1]}"
    if "-sub" in item_key:
        return question_id, f"sub:{item_key.split('-sub', 1)[1]}"
    return question_id, ""


def find_paper_json(paper_id: str) -> Path:
    subject_dir, source_id = paper_id.split("::", 1)
    for folder in sorted((PAPER_ROOT / subject_dir).glob(f"{source_id}*")):
        path = folder / "paper.json"
        if path.is_file():
            return path
    raise FileNotFoundError(f"paper.json not found for {paper_id}")


def load_attempt_items(paper_id: str, wrong_items: list[str]) -> list[dict]:
    payload = json.loads(find_paper_json(paper_id).read_text(encoding="utf-8"))
    records = payload.get("records", payload if isinstance(payload, list) else [])
    items: list[dict] = []
    seen: set[str] = set()

    for record in records:
        question_id = int(record.get("qid") or record.get("question_id"))
        sub_questions = record.get("sub_questions") or []
        if sub_questions:
            for sub in sub_questions:
                item_key = str(sub.get("qid") or "").strip()
                if not item_key or item_key in seen:
                    continue
                seen.add(item_key)
                _, sub_question = split_item_key(item_key)
                items.append({
                    "question_id": question_id,
                    "sub_question": sub_question,
                    "item_key": item_key,
                })
        else:
            item_key = str(question_id)
            seen.add(item_key)
            items.append({
                "question_id": question_id,
                "sub_question": "",
                "item_key": item_key,
            })

    # Old math/physics data can identify a fill or subpart even when paper.json
    # has no explicit sub_questions array. Preserve those item-level mistakes.
    for item_key in wrong_items:
        if item_key in seen:
            continue
        question_id, sub_question = split_item_key(item_key)
        seen.add(item_key)
        items.append({
            "question_id": question_id,
            "sub_question": sub_question,
            "item_key": item_key,
        })
    return items


def create_backup() -> Path:
    backup_dir = PROJECT_ROOT / "backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"education.db.before-lele-import-{stamp}.bak"
    shutil.copy2(DB_PATH, target)
    return target


def ensure_student(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT id FROM students WHERE id=?", (STUDENT_ID,)).fetchone()
    if not row:
        raise RuntimeError(f"Student {STUDENT_ID} does not exist")


def upsert_paper_practice(
    conn: sqlite3.Connection,
    paper_id: str,
    title: str,
    subject: str,
    practice_count: int,
    practiced_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO student_paper_practice_records
            (student_id, paper_id, paper_title, subject, practice_count,
             last_practiced_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id, paper_id) DO UPDATE SET
            paper_title=excluded.paper_title,
            subject=excluded.subject,
            practice_count=excluded.practice_count,
            last_practiced_at=excluded.last_practiced_at,
            updated_at=excluded.updated_at
        """,
        (
            STUDENT_ID, paper_id, title, subject, practice_count,
            practiced_at, practiced_at, practiced_at,
        ),
    )


def create_mistake_book(
    conn: sqlite3.Connection,
    paper_id: str,
    title: str,
    subject: str,
    practiced_at: str,
) -> int:
    assigned_date = practiced_at[:10]
    row = conn.execute(
        """
        SELECT id FROM mistake_books
        WHERE student_id=? AND name=? AND source=? AND assigned_date=?
        LIMIT 1
        """,
        (STUDENT_ID, title, IMPORT_SOURCE, assigned_date),
    ).fetchone()
    if row:
        book_id = int(row["id"])
        conn.execute(
            """
            UPDATE mistake_books
            SET subject_text=?, status='已完成', updated_at=?
            WHERE id=?
            """,
            (subject, practiced_at, book_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO mistake_books
                (student_id, category, subject_text, term_text, name, source,
                 status, assigned_date, created_at, updated_at)
            VALUES (?, '错题本', ?, '', ?, ?, '已完成', ?, ?, ?)
            """,
            (
                STUDENT_ID, subject, title, IMPORT_SOURCE,
                assigned_date, practiced_at, practiced_at,
            ),
        )
        book_id = int(cursor.lastrowid)

    conn.execute(
        "DELETE FROM mistake_book_qids WHERE mistake_id=? AND paper_id=?",
        (book_id, paper_id),
    )
    conn.execute(
        "DELETE FROM student_paper_mistake_items WHERE student_id=? AND paper_id=?",
        (STUDENT_ID, paper_id),
    )
    return book_id


def insert_mistakes(
    conn: sqlite3.Connection,
    book_id: int,
    paper_id: str,
    title: str,
    subject: str,
    wrong_items: list[str],
    practiced_at: str,
) -> None:
    for item_key in wrong_items:
        question_id, _ = split_item_key(item_key)
        conn.execute(
            """
            INSERT INTO mistake_book_qids
                (mistake_id, qid, parent_qid, item_key, label, question_no,
                 paper_id, paper_question_no, item_type, question_id, created_at)
            VALUES (?, ?, ?, ?, ?, '', ?, ?, 'legacy', ?, ?)
            """,
            (
                book_id, item_key, str(question_id), item_key, item_key,
                paper_id, item_key, question_id, practiced_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO student_paper_mistake_items
                (student_id, paper_id, paper_title, subject, mistake_book_id,
                 question_qid, question_id, parent_qid, item_key, item_label,
                 question_no, item_type, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'legacy', ?, ?)
            """,
            (
                STUDENT_ID, paper_id, title, subject, book_id, item_key,
                question_id, str(question_id), item_key, item_key,
                practiced_at, practiced_at,
            ),
        )


def insert_attempts(
    conn: sqlite3.Connection,
    paper_id: str,
    attempt_items: list[dict],
    wrong_items: list[str],
    book_id: int,
    practiced_at: str,
) -> int:
    conn.execute(
        """
        DELETE FROM student_question_attempts
        WHERE student_id=? AND paper_id=? AND source=?
        """,
        (STUDENT_ID, paper_id, IMPORT_SOURCE),
    )
    wrong_set = set(wrong_items)
    batch_id = f"{IMPORT_SOURCE}:{STUDENT_ID}:{paper_id}"
    for item in attempt_items:
        conn.execute(
            """
            INSERT INTO student_question_attempts
                (student_id, paper_id, question_id, sub_question, attempt_no,
                 is_correct, created_at, answer, source, mistake_book_id,
                 submit_batch_id, scene_type)
            VALUES (?, ?, ?, ?, 1, ?, ?, '', ?, ?, ?, 'legacy_excel')
            """,
            (
                STUDENT_ID,
                paper_id,
                item["question_id"],
                item["sub_question"],
                0 if item["item_key"] in wrong_set else 1,
                practiced_at,
                IMPORT_SOURCE,
                book_id if item["item_key"] in wrong_set else None,
                batch_id,
            ),
        )
    return len(attempt_items)


def upsert_knowledge_results(
    conn: sqlite3.Connection,
    paper_id: str,
    attempt_items: list[dict],
    wrong_items: list[str],
    practiced_at: str,
) -> tuple[int, int]:
    wrong_question_ids = {base_question_id(item) for item in wrong_items}
    question_ids = sorted({int(item["question_id"]) for item in attempt_items})
    inserted = 0
    unmapped = 0
    for question_id in question_ids:
        kp_rows = conn.execute(
            """
            SELECT knowledge_point_id, COALESCE(weight, 1.0) AS weight
            FROM question_knowledge_points
            WHERE question_id=?
            """,
            (question_id,),
        ).fetchall()
        if not kp_rows:
            unmapped += 1
            continue
        score = 0.0 if question_id in wrong_question_ids else 1.0
        for row in kp_rows:
            conn.execute(
                """
                INSERT INTO student_knowledge_question_results
                    (student_id, knowledge_point_id, question_id, sub_weight,
                     score, source, assigned_at, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, knowledge_point_id, question_id)
                DO UPDATE SET
                    sub_weight=excluded.sub_weight,
                    score=excluded.score,
                    source=excluded.source,
                    last_updated=excluded.last_updated
                """,
                (
                    STUDENT_ID,
                    int(row["knowledge_point_id"]),
                    str(question_id),
                    float(row["weight"] or 1.0),
                    score,
                    f"{IMPORT_SOURCE}:{paper_id}",
                    practiced_at,
                    practiced_at,
                ),
            )
            inserted += 1
    return inserted, unmapped


def refresh_mastery(conn: sqlite3.Connection) -> int:
    conn.execute("DELETE FROM student_knowledge_mastery WHERE student_id=?", (STUDENT_ID,))
    conn.execute(
        """
        WITH RECURSIVE kp_closure(ancestor_id, descendant_id) AS (
            SELECT id, id FROM knowledge_points
            UNION ALL
            SELECT kp.parent_id, closure.descendant_id
            FROM kp_closure closure
            JOIN knowledge_points kp ON kp.id=closure.ancestor_id
            WHERE kp.parent_id IS NOT NULL
        ),
        answered AS (
            SELECT
                student_id,
                knowledge_point_id,
                MIN(1.0, MAX(0.0, score)) AS correctness,
                COALESCE(last_updated, assigned_at, CURRENT_TIMESTAMP) AS answered_at
            FROM student_knowledge_question_results
            WHERE student_id=? AND score IS NOT NULL
        )
        INSERT INTO student_knowledge_mastery
            (student_id, knowledge_point_id, mastery_score, last_practiced, practice_count)
        SELECT
            answered.student_id,
            kp_closure.ancestor_id,
            SUM(answered.correctness) / COUNT(*),
            MAX(answered.answered_at),
            COUNT(*)
        FROM answered
        JOIN kp_closure ON kp_closure.descendant_id=answered.knowledge_point_id
        GROUP BY answered.student_id, kp_closure.ancestor_id
        """,
        (STUDENT_ID,),
    )
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM student_knowledge_mastery WHERE student_id=?",
            (STUDENT_ID,),
        ).fetchone()[0]
    )


def import_data(apply: bool) -> dict:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    ensure_student(conn)

    totals = {
        "papers": 0,
        "attempts": 0,
        "mistakes": 0,
        "knowledge_results": 0,
        "unmapped_questions": 0,
        "mastery_rows": 0,
    }
    try:
        conn.execute("BEGIN IMMEDIATE")
        for index, (paper_id, title, subject, count, practiced_at) in enumerate(PAPERS, 1):
            wrong_items = WRONG_ITEMS[index]
            attempt_items = load_attempt_items(paper_id, wrong_items)
            upsert_paper_practice(
                conn, paper_id, title, subject, count, practiced_at
            )
            book_id = create_mistake_book(
                conn, paper_id, title, subject, practiced_at
            )
            insert_mistakes(
                conn, book_id, paper_id, title, subject, wrong_items, practiced_at
            )
            totals["attempts"] += insert_attempts(
                conn, paper_id, attempt_items, wrong_items, book_id, practiced_at
            )
            mapped, unmapped = upsert_knowledge_results(
                conn, paper_id, attempt_items, wrong_items, practiced_at
            )
            totals["papers"] += 1
            totals["mistakes"] += len(wrong_items)
            totals["knowledge_results"] += mapped
            totals["unmapped_questions"] += unmapped

        totals["mastery_rows"] = refresh_mastery(conn)
        if apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return totals


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit changes. Without this flag the script performs a dry run.",
    )
    args = parser.parse_args()

    backup = create_backup() if args.apply else None
    totals = import_data(args.apply)
    print(json.dumps({
        "applied": args.apply,
        "backup": str(backup) if backup else None,
        **totals,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
