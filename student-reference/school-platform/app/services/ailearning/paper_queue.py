"""Persistent orchestration and selection ledger for every paper strategy."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

from app.db import get_db


STRATEGY_COOLDOWN_DAYS = {
    "coverage": 7,
    "remedial": 3,
    "advanced": 14,
    "targeted": 7,
    "layered": 7,
    "retention": 30,
}


def _positive_int(value: Any) -> int:
    try:
        parsed = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return parsed if parsed > 0 else 0


def ensure_paper_queue_tables(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_paper_generation_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            student_id INTEGER,
            subject_id INTEGER,
            source_type TEXT NOT NULL DEFAULT 'api',
            source_id TEXT,
            request_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}',
            error_text TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            started_at TEXT,
            completed_at TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_paper_knowledge_selections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER,
            strategy TEXT NOT NULL,
            student_id INTEGER NOT NULL,
            subject_id INTEGER NOT NULL,
            knowledge_point_id BIGINT NOT NULL,
            selection_batch_id TEXT NOT NULL,
            source_task_id INTEGER,
            source_book_id INTEGER,
            selected_at TEXT NOT NULL,
            cooldown_days INTEGER NOT NULL DEFAULT 0,
            next_eligible_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_id, knowledge_point_id, strategy, selection_batch_id)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_paper_jobs_status
        ON learning_paper_generation_jobs(status, strategy, id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_paper_kp_selection_due
        ON learning_paper_knowledge_selections(
            student_id, subject_id, strategy, next_eligible_at, knowledge_point_id
        )
        """
    )
    if getattr(conn, "backend", None) == "postgresql":
        column = conn.execute(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema=current_schema()
              AND table_name='learning_paper_knowledge_selections'
              AND column_name='knowledge_point_id'
            LIMIT 1
            """
        ).fetchone()
        if column and str(column[0]).lower() != "bigint":
            conn.execute(
                """
                ALTER TABLE learning_paper_knowledge_selections
                ALTER COLUMN knowledge_point_id TYPE BIGINT
                USING knowledge_point_id::BIGINT
                """
            )


def begin_generation_job(
    conn: Any,
    *,
    strategy: str,
    data: Mapping[str, Any],
    source_type: str = "api",
    source_id: str = "",
) -> int:
    ensure_paper_queue_tables(conn)
    cur = conn.execute(
        """
        INSERT INTO learning_paper_generation_jobs (
            strategy, status, student_id, subject_id, source_type, source_id,
            request_json, updated_at
        ) VALUES (?, 'queued', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (
            str(strategy), _positive_int(data.get("student_id")) or None,
            _positive_int(data.get("subject_id") or data.get("subject")) or None,
            str(source_type or "api"), str(source_id or "") or None,
            json.dumps(dict(data), ensure_ascii=False, default=str),
        ),
    )
    return int(cur.lastrowid)


def mark_generation_job_running(conn: Any, job_id: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE learning_paper_generation_jobs
        SET status='running', started_at=?, updated_at=?
        WHERE id=? AND status='queued'
        """,
        (now, now, int(job_id)),
    )


def finish_generation_job(conn: Any, job_id: int, result: Mapping[str, Any]) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE learning_paper_generation_jobs
        SET status='completed', result_json=?, completed_at=?, updated_at=?
        WHERE id=?
        """,
        (json.dumps(dict(result), ensure_ascii=False, default=str), now, now, int(job_id)),
    )


def fail_generation_job(conn: Any, job_id: int, error: Exception | str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE learning_paper_generation_jobs
        SET status='failed', error_text=?, completed_at=?, updated_at=?
        WHERE id=?
        """,
        (str(error), now, now, int(job_id)),
    )


def selection_state(
    conn: Any,
    *,
    student_id: int,
    subject_id: int,
    strategy: str,
) -> dict[int, dict[str, Any]]:
    ensure_paper_queue_tables(conn)
    rows = conn.execute(
        """
        SELECT knowledge_point_id, COUNT(*) AS selection_count,
               MAX(next_eligible_at) AS next_eligible_at
        FROM learning_paper_knowledge_selections
        WHERE student_id=? AND subject_id=? AND strategy=?
        GROUP BY knowledge_point_id
        """,
        (student_id, subject_id, strategy),
    ).fetchall()
    return {
        int(row[0]): {
            "selection_count": int(row[1] or 0),
            "next_eligible_at": str(row[2] or ""),
        }
        for row in rows
    }


def record_knowledge_selections(
    conn: Any,
    *,
    strategy: str,
    student_id: int,
    subject_id: int,
    knowledge_point_ids: Iterable[int],
    selection_batch_id: str,
    job_id: int | None = None,
    source_task_id: int | None = None,
    source_book_id: int | None = None,
    selected_at: datetime | None = None,
) -> int:
    ensure_paper_queue_tables(conn)
    now = selected_at or datetime.now()
    inserted = 0
    normalized_ids = {_positive_int(value) for value in knowledge_point_ids}
    for kp_id in sorted(normalized_ids - {0}):
        exists = conn.execute(
            """
            SELECT 1 FROM learning_paper_knowledge_selections
            WHERE student_id=? AND knowledge_point_id=? AND strategy=? AND selection_batch_id=?
            LIMIT 1
            """,
            (student_id, kp_id, strategy, selection_batch_id),
        ).fetchone()
        if exists:
            continue
        prior = conn.execute(
            """
            SELECT COUNT(*) FROM learning_paper_knowledge_selections
            WHERE student_id=? AND subject_id=? AND knowledge_point_id=? AND strategy=?
            """,
            (student_id, subject_id, kp_id, strategy),
        ).fetchone()
        prior_count = int(prior[0] or 0) if prior else 0
        cooldown = (
            (30, 60, 120, 180)[min(prior_count, 3)]
            if strategy == "retention"
            else int(STRATEGY_COOLDOWN_DAYS.get(strategy, 0))
        )
        next_eligible = now + timedelta(days=cooldown)
        conn.execute(
            """
            INSERT INTO learning_paper_knowledge_selections (
                job_id, strategy, student_id, subject_id, knowledge_point_id,
                selection_batch_id, source_task_id, source_book_id,
                selected_at, cooldown_days, next_eligible_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id, strategy, student_id, subject_id, kp_id,
                selection_batch_id, source_task_id, source_book_id,
                now.strftime("%Y-%m-%d %H:%M:%S"), cooldown,
                next_eligible.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        inserted += 1
    return inserted


def extract_knowledge_point_ids(payload: Any) -> set[int]:
    found: set[int] = set()

    def walk(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                if key in {"knowledge_point_ids", "hit_kp_ids"} and isinstance(child, (list, tuple, set)):
                    for item in child:
                        try:
                            if int(item) > 0:
                                found.add(int(item))
                        except (TypeError, ValueError):
                            pass
                else:
                    walk(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk(child)

    walk(payload)
    return found


def run_persisted_strategy(strategy: str, data: Mapping[str, Any]):
    """Run one strategy with a durable lifecycle record and selection ledger."""
    from app.algorithms.paper_generation import StrategyResult, get_paper_engine

    conn = get_db()
    request_id = str(data.get("generation_request_id") or "").strip()[:128]
    if request_id:
        ensure_paper_queue_tables(conn)
        previous = conn.execute(
            """
            SELECT id, result_json
            FROM learning_paper_generation_jobs
            WHERE strategy=? AND source_type='api' AND source_id=? AND status='completed'
            ORDER BY id DESC
            LIMIT 1
            """,
            (str(strategy), request_id),
        ).fetchone()
        if previous:
            try:
                payload = json.loads(str(previous["result_json"] or "{}"))
            except (TypeError, ValueError, KeyError):
                payload = {}
            payload["queue_job_id"] = int(previous["id"])
            payload["deduplicated"] = True
            return StrategyResult(payload=payload, status=200)

    job_id = begin_generation_job(
        conn,
        strategy=strategy,
        data=data,
        source_id=request_id,
    )
    conn.commit()
    try:
        mark_generation_job_running(conn, job_id)
        conn.commit()
        strategy_data = dict(data)
        strategy_data["_defer_commit"] = True
        result = get_paper_engine().execute(strategy, strategy_data, persist=True)
        payload = result.payload
        student_id = _positive_int(data.get("student_id"))
        subject_id = _positive_int(data.get("subject_id") or data.get("subject"))
        if student_id and subject_id:
            record_knowledge_selections(
                conn,
                strategy=strategy,
                student_id=student_id,
                subject_id=subject_id,
                knowledge_point_ids=extract_knowledge_point_ids(payload),
                selection_batch_id=f"job:{job_id}",
                job_id=job_id,
            )
        finish_generation_job(conn, job_id, payload)
        conn.commit()
        payload["queue_job_id"] = job_id
        return result
    except Exception as exc:
        conn.rollback()
        fail_generation_job(conn, job_id, exc)
        conn.commit()
        raise
