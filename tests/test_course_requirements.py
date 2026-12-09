"""Course contract and query regressions; all data is synthetic."""
import sqlite3
import pytest
from test_identity import app, seeded, client
from server.learning_store import SCHEMA


def test_course_invalid_login_is_400(client):
    r=client.post('/api/v1/auth/login',json={'role':'invalid'},headers={'Origin':'http://localhost'})
    assert r.status_code==400
    assert r.json['code']=='VALIDATION_FAILED'
    assert r.json['data'] is None


@pytest.mark.parametrize('query',[
    "SELECT * FROM learning_files WHERE upload_id='u' ORDER BY ordinal",
    "SELECT * FROM learning_history WHERE item_id='i' ORDER BY id DESC LIMIT 100",
    "SELECT id FROM learning_jobs WHERE upload_id='u' ORDER BY created_at DESC,id DESC LIMIT 20",
    "SELECT id FROM learning_jobs WHERE state='queued' ORDER BY created_at,id LIMIT 1",
])
def test_course_hot_queries_use_indexes(query):
    with sqlite3.connect(':memory:') as db:
        db.executescript(SCHEMA)
        plan=[row[3] for row in db.execute('EXPLAIN QUERY PLAN '+query)]
    assert any('SEARCH ' in row and 'INDEX' in row for row in plan),plan
    assert not any('USE TEMP B-TREE' in row for row in plan),plan


def test_course_index_migration_is_idempotent():
    with sqlite3.connect(':memory:') as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO learning_uploads(id,student_id,title) VALUES('u',1,'synthetic')")
        db.executescript(SCHEMA)
        assert db.execute('SELECT COUNT(*) FROM learning_uploads').fetchone()[0]==1


def test_public_validation_boundaries_without_database():
    from server.learning import integer, text, Problem
    assert integer(1)==1 and integer(100000)==100000
    for value in [None,True,0,100001,'1']:
        with pytest.raises(Problem):integer(value)
    assert text(' a ',3)=='a'
    for value in [None,'abcd']:
        with pytest.raises(Problem):text(value,3)
