"""Exercise planning handlers with synthetic memberships and an isolated SQLite store."""
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def planning(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'student-reference/school-platform'))
    monkeypatch.syspath_prepend(str(ROOT / 'scripts/student-reference'))
    from app.routes import ai_learning
    from app.routes.authteachers import create_jwt
    from feedback_bridge import IDENTITY
    from math_demo_access import install

    db = sqlite3.connect(':memory:')
    db.execute("CREATE TABLE learning_student_question_attempts (student_id INTEGER, submit_batch_id TEXT, paper_id TEXT)")
    monkeypatch.setattr(ai_learning, 'get_db', lambda: db)
    app = Flask(__name__)
    app.register_blueprint(ai_learning.bp, url_prefix='/api')
    grants = {('student', 1, 301), ('teacher', 7, 301)}
    bridge = Mock()
    bridge.read.side_effect = lambda token: {'role': 'identity', 'actor': 1} if token == 'fixture' else None
    bridge.authorized.side_effect = lambda role, actor, sid: sid if (role, actor, sid) in grants else None
    install(app, bridge)
    with app.app_context():
        token = create_jwt({'uid': 7, 'roles': ['school'], 'typ': 'access'}, 60)
    student = app.test_client()
    student.set_cookie(IDENTITY, 'fixture')
    teacher = app.test_client()
    teacher.environ_base['HTTP_AUTHORIZATION'] = 'Bearer ' + token
    yield app.test_client(), student, teacher, grants, db
    db.close()


def test_planning_writes_require_current_student_scope(planning):
    anonymous, student, teacher, grants, db = planning
    path = '/api/ai-learning/planning/sessions'
    entry = {'student_id': 301, 'total_questions': 1, 'correct_questions': 1}
    assert anonymous.post(path, json=entry).status_code == 401
    assert student.post(path, json=dict(entry, student_id=302)).status_code == 403
    assert teacher.post(path, json=dict(entry, student_id=302)).status_code == 403
    created = student.post(path, json=entry)
    assert created.status_code == 200
    sid = created.get_json()['data']['id']
    resource = f'{path}/{sid}?student_id=301'
    assert anonymous.delete(resource).status_code == 401
    assert teacher.post(path, json=entry).status_code == 200
    grants.remove(('teacher', 7, 301))
    assert teacher.delete(resource).status_code == 403
    assert db.execute('SELECT count(*) FROM learning_practice_sessions').fetchone()[0] == 2
    assert student.delete(resource).get_json()['deleted'] is True


def test_other_planning_operations_use_the_same_scope(planning):
    _, student, _, _, _ = planning
    base = '/api/ai-learning/planning/'
    for action in ['overview', 'remedial-books']:
        assert student.get(base + action, query_string={'student_id': 302}).status_code == 403
    for action in ['seven-day-plan', 'tasks/1/submit']:
        assert student.post(base + action, json={'student_id': 302}).status_code == 403
