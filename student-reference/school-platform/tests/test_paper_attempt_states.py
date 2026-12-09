import sqlite3

from app.services.real_paper.catalog import (
    _load_paper_attempt_states,
    _load_paper_mistake_qids,
)
from app.routes.exercise import (
    ensure_student_question_attempts_table,
    normalize_attempt_items,
    record_student_question_attempts,
)


def attempt_connection():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE learning_student_question_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            question_id TEXT NOT NULL,
            sub_question TEXT NOT NULL DEFAULT '',
            judgement_state TEXT NOT NULL,
            is_correct INTEGER NOT NULL,
            submit_batch_id TEXT,
            created_at TEXT
        )
        """
    )
    return conn


def test_attempt_states_keep_explicit_correct_and_wrong_across_partial_batches():
    conn = attempt_connection()
    conn.executemany(
        """
        INSERT INTO learning_student_question_attempts
            (student_id, paper_id, question_id, sub_question, judgement_state, is_correct, submit_batch_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (7, "paper-1", "101", "", "wrong", 0, "first", "2026-09-14 10:00:00"),
            (7, "paper-1", "102", "", "correct", 1, "second", "2026-09-14 10:05:00"),
            (7, "paper-1", "103", "label:3-1", "correct", 1, "second", "2026-09-14 10:05:00"),
        ],
    )

    states = _load_paper_attempt_states(conn, 7, "paper-1")

    assert [(item["item_key"], item["state"]) for item in states] == [
        ("101", "wrong"),
        ("102", "correct"),
        ("103#3-1", "correct"),
    ]
    assert _load_paper_mistake_qids(conn, 7, "ignored title", "paper-1") == ["101"]


def test_attempt_storage_backfills_old_rows_and_writes_explicit_state():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE learning_student_question_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            paper_id TEXT,
            question_id TEXT NOT NULL,
            sub_question TEXT NOT NULL DEFAULT '',
            attempt_no INTEGER NOT NULL,
            is_correct INTEGER NOT NULL
        );
        INSERT INTO learning_student_question_attempts
            (student_id, paper_id, question_id, sub_question, attempt_no, is_correct)
        VALUES
            (7, 'paper-legacy', '101', '', 1, 1),
            (7, 'paper-legacy', '102', '', 1, 0);
        CREATE TABLE question_bank_questions (qid TEXT PRIMARY KEY);
        INSERT INTO question_bank_questions(qid) VALUES ('101'), ('102');
        CREATE TABLE question_bank_source_qid_mappings (source_qid TEXT, qid TEXT);
        """
    )

    ensure_student_question_attempts_table(conn)
    migrated = conn.execute(
        "SELECT question_id, judgement_state FROM learning_student_question_attempts ORDER BY question_id"
    ).fetchall()
    assert [tuple(row) for row in migrated] == [("101", "correct"), ("102", "wrong")]

    normalized = normalize_attempt_items({
        "attempt_items": [
            {"qid": "101", "item_key": "101", "judgement_state": "wrong"},
            {"qid": "102", "item_key": "102", "judgement_state": "correct"},
        ]
    })
    record_student_question_attempts(
        conn,
        student_id=7,
        paper_id="paper-legacy",
        attempt_items=normalized,
        submit_batch_id="explicit-state",
    )
    updated = conn.execute(
        "SELECT question_id, judgement_state, is_correct FROM learning_student_question_attempts ORDER BY question_id"
    ).fetchall()
    assert [tuple(row) for row in updated] == [
        ("101", "wrong", 0),
        ("102", "correct", 1),
    ]

    try:
        normalize_attempt_items({"attempt_items": [{"qid": "101", "item_key": "101"}]})
    except ValueError as exc:
        assert str(exc) == "judgement_state_must_be_correct_or_wrong"
    else:
        raise AssertionError("missing judgement_state must be rejected")
