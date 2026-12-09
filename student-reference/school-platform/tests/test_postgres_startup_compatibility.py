"""Regression coverage for startup, migrated virtual tables, and readiness.

Set POSTGRES_TEST_URL to run the transactional PostgreSQL integration cases.
Every integration case creates a private schema and rolls it back afterwards.
"""
import os
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pytest
import psycopg
from flask import Flask

from app import postgres_runtime
from app.postgres_db import PostgresConnection, compat_row_factory
from app.routes import health as health_routes
from app.routes.demo import _copy_practice_books
from app.routes.exercise import ensure_student_question_attempts_table
from app.routes.leaf_kps import _student_mastery


@pytest.fixture
def postgres():
    url = os.getenv("POSTGRES_TEST_URL")
    if not url:
        pytest.skip("POSTGRES_TEST_URL is required for live PostgreSQL tests")
    raw = psycopg.connect(url, row_factory=compat_row_factory)
    schema = "qa_startup_" + uuid4().hex
    conn = PostgresConnection.__new__(PostgresConnection)
    conn._conn = raw
    raw.execute(f'CREATE SCHEMA "{schema}"')
    raw.execute(f'SET search_path TO "{schema}", public')
    try:
        yield conn
    finally:
        raw.rollback()
        raw.close()


def test_metadata_preserves_defaults_primary_key_order_and_schema_changes(postgres):
    postgres.execute("CREATE TABLE example (first INTEGER, second BIGINT, label TEXT DEFAULT 'hello', PRIMARY KEY(second, first))")
    rows = {r["name"]: r for r in postgres.execute("PRAGMA table_info(example)")}
    assert rows["first"]["pk"] == 2
    assert rows["second"]["pk"] == 1
    assert rows["second"]["type"] == "bigint"
    assert rows["first"]["notnull"] == 1
    assert rows["label"]["dflt_value"] == "'hello'::text"
    postgres.execute("SAVEPOINT before_column")
    postgres.execute("ALTER TABLE example ADD COLUMN extra TEXT")
    assert "extra" in {r["name"] for r in postgres.execute("PRAGMA table_info(example)")}
    postgres.execute("ROLLBACK TO SAVEPOINT before_column")
    assert "extra" not in {r["name"] for r in postgres.execute("PRAGMA table_info(example)")}


def test_metadata_uses_search_path_and_literal_table_names(postgres):
    postgres.execute("CREATE TABLE student_profiles (id BIGINT PRIMARY KEY, qa_only TEXT)")
    assert [r["name"] for r in postgres.execute("PRAGMA table_info(student_profiles)")] == ["id", "qa_only"]
    assert postgres.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='definitely_absent_qa_table'").fetchone() is None
    assert postgres.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", ("student_profiles",)).fetchone()[0] == "student_profiles"


def test_named_bindings_preserve_casts_and_quoted_text(postgres):
    row = postgres.execute("SELECT :number::bigint AS value, ':untouched' AS literal", {"number": 42}).fetchone()
    assert tuple(row) == (42, ":untouched")


def test_demo_copy_allocates_fresh_bigint_ids_and_remaps_children(postgres):
    postgres.execute("CREATE TABLE learning_practice_books (id BIGSERIAL PRIMARY KEY, student_id BIGINT, name TEXT)")
    postgres.execute("CREATE TABLE learning_practice_book_items (id BIGSERIAL PRIMARY KEY, book_id BIGINT, qid TEXT)")
    postgres.execute("INSERT INTO learning_practice_books VALUES (117, 11, 'template')")
    postgres.execute("INSERT INTO learning_practice_book_items VALUES (77, 117, '0000000042')")
    assert _copy_practice_books(postgres, 11, 22) == 1
    book = postgres.execute("SELECT id FROM learning_practice_books WHERE student_id=22").fetchone()
    assert book[0] != 117
    items = postgres.execute("SELECT id, qid FROM learning_practice_book_items WHERE book_id=?", (book[0],)).fetchall()
    assert len(items) == 1 and items[0][0] != 77 and items[0][1] == "0000000042"


def test_legacy_virtual_attempts_gain_identity_and_own_unique_index(postgres):
    postgres.execute("CREATE TABLE learning_student_question_attempts (student_id BIGINT, paper_id TEXT, question_id BIGINT, sub_question TEXT, attempt_no BIGINT, is_correct BIGINT)")
    postgres.execute("INSERT INTO learning_student_question_attempts VALUES (22, 'paper', 42, '', 1, 0)")
    ensure_student_question_attempts_table(postgres)
    old = postgres.execute("SELECT id, question_id FROM learning_student_question_attempts").fetchone()
    assert old[0] is not None and old[1] == "42"
    postgres.execute("INSERT INTO learning_student_question_attempts (student_id,paper_id,question_id,sub_question,attempt_no,is_correct) VALUES (22,'paper','0000000043','',1,1) ON CONFLICT(student_id,paper_id,question_id,sub_question) DO UPDATE SET is_correct=excluded.is_correct")
    assert postgres.execute("SELECT COUNT(*) FROM learning_student_question_attempts").fetchone()[0] == 2
    ensure_student_question_attempts_table(postgres)
    assert postgres.execute("SELECT question_id FROM learning_student_question_attempts WHERE is_correct=1").fetchone()[0] == "0000000043"


def test_running_database_is_verified_without_launching_tools(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example@127.0.0.1:5433/example")
    monkeypatch.setattr(postgres_runtime, "_database_ready", lambda url: True)
    monkeypatch.setattr(postgres_runtime.subprocess, "run", lambda *a, **kw: pytest.fail("running DB must not spawn pg tools"))
    postgres_runtime.ensure_local_postgres_running()


def test_hierarchy_cache_accepts_imported_64_bit_ids(postgres):
    from app.services.mastery_hierarchy_cache import ensure_hierarchy_mastery_cache_schema
    postgres.execute("CREATE TABLE analytics_class_section_mastery (class_id INTEGER, section_id INTEGER, avg_mastery REAL, last_updated TEXT, PRIMARY KEY(class_id, section_id))")
    ensure_hierarchy_mastery_cache_schema(postgres)
    postgres.execute("INSERT INTO analytics_class_section_mastery(class_id,section_id) VALUES(90000000001,80000000001)")
    postgres.execute("INSERT INTO analytics_student_textbook_mastery(student_id,book_id) VALUES(90000000001,80000000001)")
    assert postgres.execute("SELECT class_id FROM analytics_class_section_mastery").fetchone()[0] == 90000000001


def test_seven_day_plan_restores_imported_timestamp_defaults(postgres, monkeypatch):
    from app.services.ailearning.study_planning import create_seven_day_plan
    monkeypatch.setattr(postgres, "commit", lambda: None)
    postgres.execute("CREATE TABLE learning_study_plans (id BIGSERIAL PRIMARY KEY, student_id BIGINT, subject TEXT, title TEXT, start_date TEXT, end_date TEXT, source_type TEXT, status TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    postgres.execute("CREATE TABLE learning_practice_books (id BIGINT PRIMARY KEY, student_id BIGINT, name TEXT, subject TEXT)")
    postgres.execute("CREATE TABLE learning_practice_book_items (id BIGINT PRIMARY KEY, book_id BIGINT)")
    postgres.execute("CREATE TABLE learning_student_question_attempts (student_id BIGINT, paper_id TEXT, submit_batch_id TEXT)")
    postgres.execute("INSERT INTO learning_practice_books VALUES(1,22,'QA training','数学')")
    postgres.execute("INSERT INTO learning_practice_book_items VALUES(1,1)")
    plan = create_seven_day_plan(postgres, {"student_id":22, "book_ids":[1], "start_date":"2026-09-23"})
    assert plan["created_at"] and plan["updated_at"]
    assert len(plan["tasks"]) == 1 and plan["tasks"][0]["status"] == "pending"


def test_cold_start_waits_and_verifies_sql(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example@127.0.0.1:5433/example")
    monkeypatch.setenv("POSTGRES_BIN", str(tmp_path))
    monkeypatch.setenv("POSTGRES_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(postgres_runtime, "_port_open", lambda *args: True)
    for filename in ("pg_isready.exe", "pg_ctl.exe", "PG_VERSION"):
        (tmp_path / filename).touch()
    states = iter([False, True])
    monkeypatch.setattr(postgres_runtime, "_database_ready", lambda url: next(states))
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=1 if "pg_isready" in args[0] else 0, stdout="", stderr="")
    monkeypatch.setattr(postgres_runtime.subprocess, "run", run)
    postgres_runtime.ensure_local_postgres_running()
    args, options = calls[-1]
    assert "-w" in args and options["timeout"] > int(args[args.index("-t") + 1])
    assert options.get("stdout") != postgres_runtime.subprocess.PIPE
    assert not options.get("capture_output")


def test_closed_port_skips_slow_database_connection_attempt(monkeypatch):
    monkeypatch.setattr(postgres_runtime, "_port_open", lambda *args: False)
    monkeypatch.setattr(postgres_runtime.psycopg, "connect", lambda *args, **kwargs: pytest.fail("closed port must not start a libpq connection retry"))
    assert postgres_runtime._database_ready("postgresql://example@127.0.0.1:5433/example") is False


def test_health_reports_sql_failure_as_503_without_error_details(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(health_routes.bp, url_prefix="/api")
    def unavailable():
        raise RuntimeError("secret connection URL must not be exposed")
    monkeypatch.setattr(health_routes, "get_db", unavailable)
    response = app.test_client().get("/api/health")
    assert response.status_code == 503
    assert response.json == {"ok": False, "status": "unhealthy", "database": "unavailable"}


def test_mastery_fallback_works_without_occurrence_table():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("CREATE TABLE analytics_student_knowledge_mastery(student_id, knowledge_point_id, mastery_score); CREATE TABLE analytics_student_knowledge_question_results(student_id, knowledge_point_id, score); INSERT INTO analytics_student_knowledge_question_results VALUES(1,2,0.5), (1,2,1.0);")
    assert _student_mastery(conn, 1, 2) == 0.75
    conn.close()


def test_demo_reset_removes_plans_that_reference_replaced_books():
    from app.routes.demo import _reset_demo_student_data
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE student_profiles(id INTEGER)")
    conn.execute("INSERT INTO student_profiles VALUES(22), (11)")
    for table in ("learning_study_plan_tasks", "learning_study_plans", "learning_practice_sessions"):
        conn.execute(f"CREATE TABLE {table}(student_id INTEGER)")
        conn.execute(f"INSERT INTO {table} VALUES(22), (11)")
    _reset_demo_student_data(conn, 22)
    for table in ("learning_study_plan_tasks", "learning_study_plans", "learning_practice_sessions"):
        assert [row[0] for row in conn.execute(f"SELECT student_id FROM {table}")] == [11]
    conn.close()
