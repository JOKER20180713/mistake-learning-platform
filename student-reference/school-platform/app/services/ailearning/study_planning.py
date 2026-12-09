# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def ensure_study_planning_tables(conn: sqlite3.Connection) -> None:
    """Create the planning aggregate tables in the learning business namespace."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS learning_practice_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            subject TEXT NOT NULL DEFAULT '数学',
            source_type TEXT NOT NULL,
            source_name TEXT NOT NULL,
            practiced_at TEXT NOT NULL,
            total_questions INTEGER NOT NULL DEFAULT 0,
            correct_questions INTEGER NOT NULL DEFAULT 0,
            wrong_questions INTEGER NOT NULL DEFAULT 0,
            unanswered_questions INTEGER NOT NULL DEFAULT 0,
            duration_seconds INTEGER NOT NULL DEFAULT 0,
            entry_method TEXT NOT NULL DEFAULT 'manual',
            source_ref TEXT,
            practice_book_id INTEGER,
            plan_task_id INTEGER,
            notes TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            CHECK(total_questions >= 0),
            CHECK(correct_questions >= 0),
            CHECK(wrong_questions >= 0),
            CHECK(unanswered_questions >= 0),
            CHECK(duration_seconds >= 0)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_learning_session_source_ref
        ON learning_practice_sessions(student_id, entry_method, source_ref)
        WHERE source_ref IS NOT NULL AND source_ref <> '';

        CREATE INDEX IF NOT EXISTS idx_learning_session_student_date
        ON learning_practice_sessions(student_id, practiced_at DESC);

        CREATE TABLE IF NOT EXISTS learning_study_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            subject TEXT NOT NULL DEFAULT '数学',
            title TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'remedial',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE INDEX IF NOT EXISTS idx_learning_plan_student_date
        ON learning_study_plans(student_id, start_date DESC);

        CREATE TABLE IF NOT EXISTS learning_study_plan_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            scheduled_date TEXT NOT NULL,
            title TEXT NOT NULL,
            task_type TEXT NOT NULL DEFAULT 'remedial',
            practice_book_id INTEGER,
            target_questions INTEGER NOT NULL DEFAULT 0,
            estimated_minutes INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            completed_questions INTEGER NOT NULL DEFAULT 0,
            completed_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY(plan_id) REFERENCES learning_study_plans(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_learning_plan_task_student_date
        ON learning_study_plan_tasks(student_id, scheduled_date);
        CREATE INDEX IF NOT EXISTS idx_learning_plan_task_book
        ON learning_study_plan_tasks(student_id, practice_book_id, status);

        CREATE TABLE IF NOT EXISTS learning_data_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            affected_rows INTEGER NOT NULL DEFAULT 0,
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
        """
    )

    if getattr(conn, "backend", None) == "postgresql":
        # Older SQLite imports retained NOT NULL but lost DEFAULT expressions.
        defaults = {
            "learning_practice_sessions": {
                "subject": "'数学'", "entry_method": "'manual'",
                **{name: "0" for name in ("total_questions", "correct_questions", "wrong_questions", "unanswered_questions", "duration_seconds")},
                "created_at": "CURRENT_TIMESTAMP::text", "updated_at": "CURRENT_TIMESTAMP::text",
            },
            "learning_study_plans": {
                "subject": "'数学'", "source_type": "'remedial'", "status": "'active'",
                "created_at": "CURRENT_TIMESTAMP::text", "updated_at": "CURRENT_TIMESTAMP::text",
            },
            "learning_study_plan_tasks": {
                "task_type": "'remedial'", "status": "'pending'", "target_questions": "0",
                "estimated_minutes": "0", "completed_questions": "0",
                "created_at": "CURRENT_TIMESTAMP::text", "updated_at": "CURRENT_TIMESTAMP::text",
            },
            "learning_data_migrations": {"affected_rows": "0", "completed_at": "CURRENT_TIMESTAMP::text"},
        }
        for table, definitions in defaults.items():
            for column in conn.execute(f"PRAGMA table_info({table})"):
                name = column["name"]
                if name in definitions and column["dflt_value"] is None:
                    conn.execute(f"ALTER TABLE {table} ALTER COLUMN {name} SET DEFAULT {definitions[name]}")

    session_columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(learning_practice_sessions)").fetchall()
    }
    if "content_key" not in session_columns:
        conn.execute("ALTER TABLE learning_practice_sessions ADD COLUMN content_key TEXT")

    # A submission batch identifies one click, not one piece of practice
    # content. This historical repair must run once only. Running the UPDATE
    # and self-join DELETE on every page load both delays the overview and can
    # leave concurrent requests waiting on a SQLite write lock.
    content_key_index = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_learning_session_content_key'"
    ).fetchone()
    if not content_key_index:
        conn.execute(
            """
            UPDATE learning_practice_sessions AS s
            SET content_key = s.source_type || ':' || COALESCE(
                (
                    SELECT CAST(a.paper_id AS TEXT)
                    FROM learning_student_question_attempts AS a
                    WHERE a.student_id=s.student_id
                      AND a.submit_batch_id=s.source_ref
                      AND COALESCE(a.paper_id, '')<>''
                    LIMIT 1
                ),
                CASE WHEN s.practice_book_id IS NOT NULL THEN 'book-' || s.practice_book_id END,
                s.source_name
            )
            WHERE s.entry_method='system'
              AND COALESCE(s.content_key, '')=''
            """
        )
        conn.execute(
            """
            DELETE FROM learning_practice_sessions
            WHERE id IN (
                SELECT older.id
                FROM learning_practice_sessions AS older
                JOIN learning_practice_sessions AS newer
                  ON newer.student_id=older.student_id
                 AND newer.entry_method=older.entry_method
                 AND newer.content_key=older.content_key
                 AND (
                     newer.practiced_at > older.practiced_at
                     OR (newer.practiced_at=older.practiced_at AND newer.id > older.id)
                 )
                WHERE older.entry_method='system'
                  AND COALESCE(older.content_key, '')<>''
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX idx_learning_session_content_key
            ON learning_practice_sessions(student_id, entry_method, content_key)
            WHERE entry_method='system' AND content_key IS NOT NULL AND content_key<>''
            """
        )

    # Do not scan/backfill the historical attempt table here. Some legacy rows
    # have no usable timestamp and production datasets can be large. New system
    # submissions are aggregated transactionally by record_system_practice_session.


def _practice_book_id_from_paper_id(paper_id: Any) -> int | None:
    text = str(paper_id or "").strip().lower()
    if text.startswith("book-"):
        value = _as_int(text[5:])
        return value or None
    return None


def _attempt_source_ref(submit_batch_id: Any) -> str:
    batch = str(submit_batch_id or "").strip()
    return batch if batch.startswith("attempt:") else f"attempt:{batch}"


def _batch_datetime(submit_batch_id: Any) -> str:
    """Restore local submit time from attempt:<student>:YYYYmmddHHMMSSffffff."""
    match = re.search(r"(?:^|:)(20\d{12})(?:\d{1,6})?$", str(submit_batch_id or "").strip())
    if not match:
        return ""
    try:
        return datetime.strptime(match.group(1), "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""


def _subject_from_paper_id(paper_id: Any) -> str:
    text = str(paper_id or "")
    for name in ("语文", "数学", "英语", "物理", "化学", "生物", "政治", "历史", "地理"):
        if name in text:
            return name
    return "未标注"


def summarize_major_question_attempts(
    attempt_items: Iterable[dict[str, Any]], wrong_item_keys: Iterable[str]
) -> dict[str, int]:
    """Count submitted answer items by their parent/major question.

    This follows the same identity rule as the mistake-book UI: all leaf
    answer items carrying the same real ``question_id`` belong to one major
    question. A major question is correct only when all of its submitted leaf
    items are correct.
    """
    wrong_keys = {str(value or "").strip() for value in wrong_item_keys}
    major_correct: dict[int, bool] = {}
    for item in attempt_items:
        question_id = _as_int(item.get("question_id"), default=-1)
        if question_id < 0:
            continue
        item_key = str(item.get("item_key") or item.get("qid") or question_id).strip()
        is_correct = item_key not in wrong_keys
        major_correct[question_id] = major_correct.get(question_id, True) and is_correct
    total = len(major_correct)
    correct = sum(1 for value in major_correct.values() if value)
    return {"total_questions": total, "correct_questions": correct, "wrong_questions": total - correct}


def backfill_historical_practice_sessions(conn: sqlite3.Connection, *, force: bool = False) -> dict[str, Any]:
    """Backfill one aggregate session per historical submit batch.

    Per-question rows remain in learning_student_question_attempts. This only
    creates the aggregate records used by daily/weekly/monthly planning views.
    """
    ensure_study_planning_tables(conn)
    # v2 changes the metric grain from answer-item rows to parent/major
    # questions, matching the mistake-book grouping rule.
    migration_key = "study_planning_attempt_sessions_v2_major_questions"
    done = conn.execute(
        "SELECT status, affected_rows, detail, completed_at FROM learning_data_migrations WHERE migration_key=?",
        (migration_key,),
    ).fetchone()
    if done and not force:
        return {
            "migration_key": migration_key, "status": done[0],
            "inserted": int(done[1] or 0), "detail": done[2] or "",
            "completed_at": done[3], "skipped": True,
        }
    attempt_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_student_question_attempts'"
    ).fetchone()
    if not attempt_table:
        return {"migration_key": migration_key, "status": "skipped", "inserted": 0, "detail": "attempt_table_missing"}

    metadata: dict[tuple[int, str], dict[str, str]] = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_student_paper_practice_records'").fetchone():
        for row in conn.execute(
            "SELECT student_id, paper_id, paper_title, subject, created_at, last_practiced_at FROM learning_student_paper_practice_records"
        ).fetchall():
            metadata[(int(row[0]), str(row[1] or ""))] = {
                "title": str(row[2] or ""), "subject": str(row[3] or ""),
                "created_at": str(row[4] or ""), "last_practiced_at": str(row[5] or ""),
            }

    paper_metadata: dict[str, tuple[str, str]] = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_bank_papers'").fetchone():
        for row in conn.execute("SELECT paper_id, paper_title, subject_name FROM question_bank_papers").fetchall():
            paper_metadata[str(row[0] or "")] = (str(row[1] or ""), str(row[2] or ""))

    batches = conn.execute(
        """
        WITH major_questions AS (
            SELECT student_id, COALESCE(paper_id, '') AS paper_id,
                   COALESCE(submit_batch_id, '') AS submit_batch_id,
                   question_id, MAX(source) AS source, MAX(scene_type) AS scene_type,
                   MAX(created_at) AS created_at,
                   MIN(CASE WHEN is_correct=1 THEN 1 ELSE 0 END) AS is_correct
            FROM learning_student_question_attempts
            WHERE question_id IS NOT NULL
            GROUP BY student_id, paper_id, submit_batch_id, question_id
        )
        SELECT student_id, paper_id, submit_batch_id,
               MAX(source) AS source, MAX(scene_type) AS scene_type,
               MAX(created_at) AS created_at, COUNT(*) AS total_questions,
               SUM(is_correct) AS correct_questions
        FROM major_questions
        GROUP BY student_id, paper_id, submit_batch_id
        ORDER BY student_id, submit_batch_id
        """
    ).fetchall()

    inserted = 0
    skipped_without_date = 0
    for row in batches:
        student_id, paper_id, batch_id = int(row[0]), str(row[1] or ""), str(row[2] or "")
        info = metadata.get((student_id, paper_id), {})
        practiced_at = _batch_datetime(batch_id) or str(row[5] or "")
        if not practiced_at:
            # Paper-level created time is only safe for a single undated batch.
            practiced_at = str(info.get("created_at") or "")
        try:
            practiced_at = datetime.fromisoformat(practiced_at.replace("T", " ")[:19]).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            skipped_without_date += 1
            continue
        bank_title, bank_subject = paper_metadata.get(paper_id, ("", ""))
        title = str(info.get("title") or bank_title or paper_id or "历史练习")
        subject = str(info.get("subject") or bank_subject or _subject_from_paper_id(paper_id))
        total = int(row[6] or 0)
        correct = int(row[7] or 0)
        before = conn.total_changes
        conn.execute(
            """
            INSERT INTO learning_practice_sessions (
                student_id, subject, source_type, source_name, practiced_at,
                total_questions, correct_questions, wrong_questions,
                unanswered_questions, duration_seconds, entry_method,
                source_ref, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'system', ?, ?, ?, ?)
            ON CONFLICT(student_id, entry_method, source_ref)
            WHERE source_ref IS NOT NULL AND source_ref <> ''
            DO UPDATE SET
                total_questions=excluded.total_questions,
                correct_questions=excluded.correct_questions,
                wrong_questions=excluded.wrong_questions,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (
                student_id, subject, str(row[4] or row[3] or "historical"), title,
                practiced_at, total, correct, max(0, total - correct),
                _attempt_source_ref(batch_id or f"legacy:{student_id}:{paper_id}:{practiced_at}"),
                "由历史答题记录按大题回填；同一大题的多个小问合计为1题；历史学习时长未记录",
                practiced_at, practiced_at,
            ),
        )
        inserted += max(0, conn.total_changes - before)

    detail = f"batches={len(batches)}, skipped_without_date={skipped_without_date}"
    conn.execute(
        """
        INSERT INTO learning_data_migrations (migration_key, status, affected_rows, detail, completed_at)
        VALUES (?, 'completed', ?, ?, ?)
        ON CONFLICT(migration_key) DO UPDATE SET status='completed', affected_rows=excluded.affected_rows,
            detail=excluded.detail, completed_at=excluded.completed_at
        """,
        (migration_key, inserted, detail, _now()),
    )
    conn.commit()
    return {"migration_key": migration_key, "status": "completed", "inserted": inserted, "detail": detail, "skipped": False}


def record_system_practice_session(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    subject: str,
    source_type: str,
    source_name: str,
    paper_id: str,
    submit_batch_id: str,
    total_questions: int,
    wrong_questions: int,
) -> int:
    ensure_study_planning_tables(conn)
    total = max(0, _as_int(total_questions))
    wrong = min(total, max(0, _as_int(wrong_questions)))
    book_id = _practice_book_id_from_paper_id(paper_id)
    source_ref = _attempt_source_ref(submit_batch_id)
    stable_source_id = str(paper_id or (f"book-{book_id}" if book_id else source_name)).strip()
    content_key = f"{source_type or 'system'}:{stable_source_id}"

    task_id = None
    if book_id:
        task = conn.execute(
            """
            SELECT id FROM learning_study_plan_tasks
            WHERE student_id=? AND practice_book_id=? AND status IN ('pending', 'in_progress')
            ORDER BY scheduled_date, id LIMIT 1
            """,
            (student_id, book_id),
        ).fetchone()
        task_id = int(task[0]) if task else None

    now_text = _now()
    cur = conn.execute(
        """
        INSERT INTO learning_practice_sessions (
            student_id, subject, source_type, source_name, practiced_at,
            total_questions, correct_questions, wrong_questions,
            unanswered_questions, duration_seconds, entry_method, source_ref,
            practice_book_id, plan_task_id, content_key, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'system', ?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id, entry_method, content_key)
        WHERE entry_method='system' AND content_key IS NOT NULL AND content_key<>''
        DO UPDATE SET
            subject=excluded.subject,
            source_type=excluded.source_type,
            source_name=excluded.source_name,
            practiced_at=excluded.practiced_at,
            total_questions=excluded.total_questions,
            correct_questions=excluded.correct_questions,
            wrong_questions=excluded.wrong_questions,
            unanswered_questions=excluded.unanswered_questions,
            duration_seconds=excluded.duration_seconds,
            source_ref=excluded.source_ref,
            practice_book_id=excluded.practice_book_id,
            plan_task_id=excluded.plan_task_id,
            updated_at=excluded.practiced_at
        RETURNING id
        """,
        (
            student_id, subject or "数学", source_type or "system",
            source_name or paper_id or "系统练习", now_text, total, total - wrong,
            wrong, source_ref, book_id, task_id, content_key, now_text, now_text,
        ),
    )
    session_id = int(cur.fetchone()[0])

    if task_id:
        done = conn.execute(
            "SELECT COALESCE(SUM(total_questions), 0) FROM learning_practice_sessions WHERE plan_task_id=?",
            (task_id,),
        ).fetchone()[0]
        target = conn.execute(
            "SELECT target_questions FROM learning_study_plan_tasks WHERE id=?", (task_id,)
        ).fetchone()[0]
        status = "completed" if int(done or 0) >= int(target or 0) else "in_progress"
        conn.execute(
            """
            UPDATE learning_study_plan_tasks
            SET completed_questions=?, status=?, completed_at=CASE WHEN ?='completed' THEN ? ELSE completed_at END,
                updated_at=?
            WHERE id=?
            """,
            (done, status, status, _now(), _now(), task_id),
        )
    return session_id


def create_manual_session(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_study_planning_tables(conn)
    total = max(0, _as_int(payload.get("total_questions")))
    correct = max(0, _as_int(payload.get("correct_questions")))
    wrong = max(0, _as_int(payload.get("wrong_questions"), total - correct))
    unanswered = max(0, _as_int(payload.get("unanswered_questions")))
    if total <= 0:
        raise ValueError("total_questions_required")
    if correct + wrong + unanswered != total:
        raise ValueError("question_totals_mismatch")
    practiced_at = str(payload.get("practiced_at") or _now()).strip().replace("T", " ")[:19]
    now_text = _now()
    cur = conn.execute(
        """
        INSERT INTO learning_practice_sessions (
            student_id, subject, source_type, source_name, practiced_at,
            total_questions, correct_questions, wrong_questions,
            unanswered_questions, duration_seconds, entry_method, notes,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?)
        """,
        (
            _as_int(payload.get("student_id")), str(payload.get("subject") or "数学"),
            str(payload.get("source_type") or "material"),
            str(payload.get("source_name") or "线下练习").strip(), practiced_at,
            total, correct, wrong, unanswered,
            max(0, _as_int(payload.get("duration_minutes"))) * 60,
            str(payload.get("notes") or "").strip(),
            now_text,
            now_text,
        ),
    )
    conn.commit()
    return {"id": int(cur.lastrowid)}


def submit_plan_task(conn: sqlite3.Connection, *, student_id: int, task_id: int) -> dict[str, Any]:
    """Mark one planned task as submitted/completed for the owning student."""
    ensure_study_planning_tables(conn)
    task = conn.execute(
        """
        SELECT t.*, p.start_date, p.end_date
        FROM learning_study_plan_tasks t
        JOIN learning_study_plans p ON p.id=t.plan_id
        WHERE t.id=? AND t.student_id=? AND p.student_id=? AND p.status='active'
        LIMIT 1
        """,
        (task_id, student_id, student_id),
    ).fetchone()
    if not task:
        raise ValueError("plan_task_not_found")
    now = _now()
    completed_questions = max(_as_int(task["completed_questions"]), _as_int(task["target_questions"]))
    if task["practice_book_id"]:
        practiced = conn.execute(
            "SELECT COALESCE(SUM(total_questions), 0) FROM learning_practice_sessions "
            "WHERE student_id=? AND practice_book_id=?",
            (student_id, int(task["practice_book_id"])),
        ).fetchone()[0]
        completed_questions = int(practiced or 0)
        if completed_questions < _as_int(task["target_questions"]):
            raise ValueError("plan_task_practice_incomplete")
    conn.execute(
        """
        UPDATE learning_study_plan_tasks
        SET status='completed', completed_questions=?, completed_at=COALESCE(completed_at, ?), updated_at=?
        WHERE id=? AND student_id=?
        """,
        (completed_questions, now, now, task_id, student_id),
    )
    conn.commit()
    return get_active_plan(conn, student_id=student_id, anchor=date.fromisoformat(str(task["scheduled_date"])[:10])) or {}


def delete_manual_session(conn: sqlite3.Connection, *, student_id: int, session_id: int) -> bool:
    ensure_study_planning_tables(conn)
    cur = conn.execute(
        "DELETE FROM learning_practice_sessions WHERE id=? AND student_id=? AND entry_method='manual'",
        (session_id, student_id),
    )
    conn.commit()
    return cur.rowcount > 0


def _period_bounds(anchor: date, period: str) -> tuple[date, date]:
    if period == "today":
        return anchor, anchor
    if period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=6)
    start = anchor.replace(day=1)
    next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, next_month - timedelta(days=1)


def _summary(conn: sqlite3.Connection, student_id: int, start: date, end: date) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT COUNT(*) AS session_count,
               COALESCE(SUM(CASE WHEN entry_method='manual' THEN total_questions ELSE 0 END), 0) AS manual_total,
               COALESCE(SUM(CASE WHEN entry_method='manual' THEN correct_questions ELSE 0 END), 0) AS manual_correct,
               COALESCE(SUM(CASE WHEN entry_method='manual' THEN wrong_questions ELSE 0 END), 0) AS manual_wrong,
               COALESCE(SUM(CASE WHEN entry_method='manual' THEN unanswered_questions ELSE 0 END), 0) AS manual_unanswered,
               COALESCE(SUM(duration_seconds), 0) AS duration,
               COUNT(DISTINCT date(practiced_at)) AS study_days
        FROM learning_practice_sessions
        WHERE student_id=? AND date(practiced_at) BETWEEN ? AND ?
        """,
        (student_id, start.isoformat(), end.isoformat()),
    ).fetchone()
    unique = conn.execute(
        """
        WITH attempted AS (
            SELECT a.question_id,
                   MAX(s.practiced_at) AS practiced_at,
                   MAX(s.id) AS session_id,
                   MIN(CASE WHEN COALESCE(a.is_correct, 0)=1 THEN 1 ELSE 0 END) AS is_correct
            FROM learning_student_question_attempts a
            JOIN learning_practice_sessions s
              ON s.student_id=a.student_id AND s.source_ref=a.submit_batch_id
            WHERE a.student_id=? AND s.entry_method='system'
              AND date(s.practiced_at) BETWEEN ? AND ?
            GROUP BY a.submit_batch_id, a.question_id
        ), canonical AS (
            SELECT attempted.*, CAST(attempted.question_id AS TEXT) AS canonical_qid
            FROM attempted
        ), ranked AS (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY canonical_qid ORDER BY practiced_at DESC, session_id DESC
            ) AS rn
            FROM canonical
        )
        SELECT COUNT(*), COALESCE(SUM(is_correct), 0)
        FROM ranked WHERE rn=1
        """,
        (student_id, start.isoformat(), end.isoformat()),
    ).fetchone()
    total = int(row[1] or 0) + int(unique[0] or 0)
    correct = int(row[2] or 0) + int(unique[1] or 0)
    wrong = int(row[3] or 0) + max(0, int(unique[0] or 0) - int(unique[1] or 0))
    answered = correct + wrong
    return {
        "session_count": int(row[0] or 0), "total_questions": total,
        "correct_questions": correct, "wrong_questions": wrong,
        "unanswered_questions": int(row[4] or 0),
        "duration_minutes": round(int(row[5] or 0) / 60),
        "study_days": int(row[6] or 0),
        "accuracy_rate": round(correct / answered, 4) if answered else 0,
    }


def get_planning_overview(conn: sqlite3.Connection, *, student_id: int, anchor: date) -> dict[str, Any]:
    ensure_study_planning_tables(conn)
    periods = {}
    for key in ("today", "week", "month"):
        start, end = _period_bounds(anchor, key)
        periods[key] = {**_summary(conn, student_id, start, end), "start_date": start.isoformat(), "end_date": end.isoformat()}

    month_start, month_end = _period_bounds(anchor, "month")
    week_start, week_end = _period_bounds(anchor, "week")
    trend_start = min(month_start, week_start)
    trend_end = max(month_end, week_end)
    daily_rows = conn.execute(
        """
        WITH attempted AS (
            SELECT date(s.practiced_at) AS day, a.question_id,
                   MAX(s.practiced_at) AS practiced_at,
                   MAX(s.id) AS session_id,
                   MIN(CASE WHEN COALESCE(a.is_correct,0)=1 THEN 1 ELSE 0 END) AS is_correct
            FROM learning_student_question_attempts a
            JOIN learning_practice_sessions s
              ON s.student_id=a.student_id AND s.source_ref=a.submit_batch_id
            WHERE a.student_id=? AND s.entry_method='system'
              AND date(s.practiced_at) BETWEEN ? AND ?
            GROUP BY day, a.submit_batch_id, a.question_id
        ), canonical AS (
            SELECT attempted.*, CAST(attempted.question_id AS TEXT) AS canonical_qid
            FROM attempted
        ), ranked AS (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY day, canonical_qid ORDER BY practiced_at DESC, session_id DESC
            ) AS rn FROM canonical
        ), unique_daily AS (
            SELECT day, COUNT(*) AS total, SUM(is_correct) AS correct
            FROM ranked WHERE rn=1 GROUP BY day
        ), session_daily AS (
            SELECT date(practiced_at) AS day,
                   SUM(CASE WHEN entry_method='manual' THEN total_questions ELSE 0 END) AS manual_total,
                   SUM(CASE WHEN entry_method='manual' THEN correct_questions ELSE 0 END) AS manual_correct,
                   SUM(CASE WHEN entry_method='manual' THEN wrong_questions ELSE 0 END) AS manual_wrong,
                   SUM(duration_seconds) AS duration, COUNT(*) AS session_count
            FROM learning_practice_sessions
            WHERE student_id=? AND date(practiced_at) BETWEEN ? AND ?
            GROUP BY day
        )
        SELECT sd.day,
               COALESCE(ud.total,0)+COALESCE(sd.manual_total,0),
               COALESCE(ud.correct,0)+COALESCE(sd.manual_correct,0),
               COALESCE(ud.total-ud.correct,0)+COALESCE(sd.manual_wrong,0),
               sd.duration, sd.session_count
        FROM session_daily sd LEFT JOIN unique_daily ud ON ud.day=sd.day
        ORDER BY sd.day
        """,
        (student_id, trend_start.isoformat(), trend_end.isoformat(),
         student_id, trend_start.isoformat(), trend_end.isoformat()),
    ).fetchall()
    daily = []
    for row in daily_rows:
        answered = int(row[2] or 0) + int(row[3] or 0)
        daily.append({
            "date": row[0], "total_questions": int(row[1] or 0),
            "correct_questions": int(row[2] or 0),
            "wrong_questions": int(row[3] or 0),
            "accuracy_rate": round(int(row[2] or 0) / answered, 4) if answered else 0,
            "duration_minutes": round(int(row[4] or 0) / 60),
            "session_count": int(row[5] or 0),
        })

    # The month mode is a month-over-month view, not another daily list.
    # Return six natural months ending at the selected anchor month.
    selected_month_start = anchor.replace(day=1)
    month_cursor = selected_month_start
    month_keys: list[str] = []
    for _ in range(6):
        month_keys.append(month_cursor.strftime("%Y-%m"))
        month_cursor = (month_cursor - timedelta(days=1)).replace(day=1)
    month_keys.reverse()
    monthly_rows = conn.execute(
        """
        WITH attempted AS (
            SELECT strftime('%Y-%m', s.practiced_at) AS month_key, a.question_id,
                   MAX(s.practiced_at) AS practiced_at,
                   MAX(s.id) AS session_id,
                   MIN(CASE WHEN COALESCE(a.is_correct,0)=1 THEN 1 ELSE 0 END) AS is_correct
            FROM learning_student_question_attempts a
            JOIN learning_practice_sessions s
              ON s.student_id=a.student_id AND s.source_ref=a.submit_batch_id
            WHERE a.student_id=? AND s.entry_method='system'
              AND date(s.practiced_at) BETWEEN ? AND ?
            GROUP BY month_key, a.submit_batch_id, a.question_id
        ), canonical AS (
            SELECT attempted.*, CAST(attempted.question_id AS TEXT) AS canonical_qid
            FROM attempted
        ), ranked AS (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY month_key, canonical_qid ORDER BY practiced_at DESC, session_id DESC
            ) rn FROM canonical
        ), unique_monthly AS (
            SELECT month_key, COUNT(*) total, SUM(is_correct) correct
            FROM ranked WHERE rn=1 GROUP BY month_key
        ), session_monthly AS (
            SELECT strftime('%Y-%m', practiced_at) AS month_key, COUNT(*) AS session_count,
                   SUM(CASE WHEN entry_method='manual' THEN total_questions ELSE 0 END) manual_total,
                   SUM(CASE WHEN entry_method='manual' THEN correct_questions ELSE 0 END) manual_correct,
                   SUM(CASE WHEN entry_method='manual' THEN wrong_questions ELSE 0 END) manual_wrong,
                   SUM(duration_seconds) duration_seconds,
                   COUNT(DISTINCT date(practiced_at)) study_days
            FROM learning_practice_sessions
            WHERE student_id=? AND date(practiced_at) BETWEEN ? AND ?
            GROUP BY month_key
        )
        SELECT sm.month_key, sm.session_count,
               COALESCE(um.total,0)+COALESCE(sm.manual_total,0),
               COALESCE(um.correct,0)+COALESCE(sm.manual_correct,0),
               COALESCE(um.total-um.correct,0)+COALESCE(sm.manual_wrong,0),
               sm.duration_seconds, sm.study_days
        FROM session_monthly sm LEFT JOIN unique_monthly um ON um.month_key=sm.month_key
        ORDER BY sm.month_key
        """,
        (student_id, f"{month_keys[0]}-01", month_end.isoformat(),
         student_id, f"{month_keys[0]}-01", month_end.isoformat()),
    ).fetchall()
    monthly_map = {str(row[0]): row for row in monthly_rows}
    monthly = []
    for month_key in month_keys:
        row = monthly_map.get(month_key)
        total = int(row[2] or 0) if row else 0
        correct = int(row[3] or 0) if row else 0
        wrong = int(row[4] or 0) if row else 0
        answered = correct + wrong
        monthly.append({
            "month": month_key,
            "session_count": int(row[1] or 0) if row else 0,
            "total_questions": total,
            "correct_questions": correct,
            "wrong_questions": wrong,
            "accuracy_rate": round(correct / answered, 4) if answered else 0,
            "duration_minutes": round(int(row[5] or 0) / 60) if row else 0,
            "study_days": int(row[6] or 0) if row else 0,
        })

    sessions = conn.execute(
        """
        SELECT id, subject, source_type, source_name, practiced_at, total_questions,
               correct_questions, wrong_questions, unanswered_questions,
               duration_seconds, entry_method, practice_book_id
        FROM learning_practice_sessions
        WHERE student_id=? AND date(practiced_at)=?
        ORDER BY practiced_at DESC, id DESC
        """,
        (student_id, anchor.isoformat()),
    ).fetchall()
    today_sessions = [dict(row) for row in sessions]
    for item in today_sessions:
        item["duration_minutes"] = round(int(item.pop("duration_seconds") or 0) / 60)
        answered = int(item["correct_questions"] or 0) + int(item["wrong_questions"] or 0)
        item["accuracy_rate"] = round(int(item["correct_questions"] or 0) / answered, 4) if answered else 0

    plan = get_active_plan(conn, student_id=student_id, anchor=anchor)
    return {
        "anchor_date": anchor.isoformat(), "periods": periods,
        "daily_trend": daily, "monthly_trend": monthly,
        "today_sessions": today_sessions, "plan": plan,
    }


def list_remedial_books(conn: sqlite3.Connection, *, student_id: int, limit: int = 20) -> list[dict[str, Any]]:
    ensure_study_planning_tables(conn)
    table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_practice_books'").fetchone()
    if not table:
        return []
    rows = conn.execute(
        """
        SELECT pb.id, pb.name, pb.subject, pb.created_at, COUNT(pbi.id) AS question_count
        FROM learning_practice_books pb
        LEFT JOIN learning_practice_book_items pbi ON pbi.book_id=pb.id
        WHERE pb.student_id=? AND (
            pb.category LIKE ? OR pb.source LIKE ? OR pb.name LIKE ?
        )
        GROUP BY pb.id ORDER BY pb.id DESC LIMIT ?
        """,
        (student_id, "%补差%", "%补差%", "%补差%", max(1, min(limit, 50))),
    ).fetchall()
    return [dict(row) for row in rows]


def create_seven_day_plan(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_study_planning_tables(conn)
    student_id = _as_int(payload.get("student_id"))
    start = date.fromisoformat(str(payload.get("start_date") or date.today().isoformat())[:10])
    raw_ids: Iterable[Any] = payload.get("book_ids") or []
    book_ids = [_as_int(value) for value in raw_ids if _as_int(value)]
    if not book_ids:
        raise ValueError("remedial_books_required")
    if len(book_ids) > 7:
        book_ids = book_ids[:7]
    placeholders = ",".join("?" for _ in book_ids)
    rows = conn.execute(
        f"""
        SELECT pb.id, pb.name, pb.subject, COUNT(pbi.id) AS question_count
        FROM learning_practice_books pb
        LEFT JOIN learning_practice_book_items pbi ON pbi.book_id=pb.id
        WHERE pb.student_id=? AND pb.id IN ({placeholders})
        GROUP BY pb.id
        """,
        (student_id, *book_ids),
    ).fetchall()
    by_id = {int(row[0]): row for row in rows}
    selected = [by_id[value] for value in book_ids if value in by_id]
    if not selected:
        raise ValueError("remedial_books_not_found")

    end = start + timedelta(days=6)
    now = _now()
    conn.execute("UPDATE learning_study_plans SET status='ended', updated_at=? WHERE student_id=? AND status='active'", (now, student_id))
    cur = conn.execute(
        """
        INSERT INTO learning_study_plans (student_id, subject, title, start_date, end_date, source_type, status)
        VALUES (?, ?, ?, ?, ?, 'remedial', 'active')
        """,
        (student_id, str(selected[0][2] or "数学"), "七天补差学习计划", start.isoformat(), end.isoformat()),
    )
    plan_id = int(cur.lastrowid)
    for index, row in enumerate(selected):
        task_date = start + timedelta(days=index)
        questions = int(row[3] or 0)
        conn.execute(
            """
            INSERT INTO learning_study_plan_tasks (
                plan_id, student_id, scheduled_date, title, task_type,
                practice_book_id, target_questions, estimated_minutes, status
            ) VALUES (?, ?, ?, ?, 'remedial', ?, ?, ?, 'pending')
            """,
            (plan_id, student_id, task_date.isoformat(), str(row[1]), int(row[0]), questions, max(10, round(questions * 1.5))),
        )
    conn.commit()
    return get_active_plan(conn, student_id=student_id, anchor=start) or {}


def get_active_plan(conn: sqlite3.Connection, *, student_id: int, anchor: date) -> dict[str, Any] | None:
    ensure_study_planning_tables(conn)
    plan = conn.execute(
        """
        SELECT * FROM learning_study_plans
        WHERE student_id=? AND status='active'
        ORDER BY id DESC LIMIT 1
        """,
        (student_id,),
    ).fetchone()
    if not plan:
        return None
    tasks = [dict(row) for row in conn.execute(
        "SELECT * FROM learning_study_plan_tasks WHERE plan_id=? ORDER BY scheduled_date, id", (plan["id"],)
    ).fetchall()]
    completed = sum(1 for item in tasks if item["status"] == "completed")
    out = dict(plan)
    out["tasks"] = tasks
    out["completed_tasks"] = completed
    out["completion_rate"] = round(completed / len(tasks), 4) if tasks else 0
    return out
