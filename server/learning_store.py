"""Isolated learning data. The source school's databases are never opened for writing."""
import json, uuid
from .db import get_db

SCHEMA = '''
CREATE TABLE IF NOT EXISTS learning_migrations(version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_uploads(id TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES student_profiles(id), title TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_files(id TEXT PRIMARY KEY, upload_id TEXT REFERENCES learning_uploads(id), role TEXT NOT NULL, ordinal INTEGER NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_items(id TEXT PRIMARY KEY, upload_id TEXT REFERENCES learning_uploads(id), ordinal INTEGER NOT NULL, content TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, confirmed INTEGER NOT NULL DEFAULT 0, result TEXT, judge_source TEXT, result_version INTEGER, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS learning_history(id INTEGER PRIMARY KEY, item_id TEXT REFERENCES learning_items(id), kind TEXT NOT NULL, snapshot TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_jobs(id TEXT PRIMARY KEY, upload_id TEXT REFERENCES learning_uploads(id), kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued', input TEXT NOT NULL, actor_role TEXT NOT NULL, actor_id INTEGER NOT NULL, error TEXT, summary TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS learning_active_job ON learning_jobs(upload_id,kind) WHERE state IN ('queued','running');
CREATE TABLE IF NOT EXISTS learning_requests(actor TEXT NOT NULL, key TEXT NOT NULL, path TEXT NOT NULL, digest TEXT NOT NULL, response TEXT NOT NULL, status INTEGER NOT NULL, PRIMARY KEY(actor,key));
CREATE TABLE IF NOT EXISTS learning_model_calls(id INTEGER PRIMARY KEY, model TEXT NOT NULL, job_id TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_bank(id TEXT PRIMARY KEY, school_id INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learning_practices(id TEXT PRIMARY KEY, teacher_id INTEGER NOT NULL, school_id INTEGER NOT NULL, title TEXT NOT NULL, items TEXT NOT NULL, state TEXT DEFAULT 'published', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS learning_assignments(practice_id TEXT REFERENCES learning_practices(id), student_id INTEGER REFERENCES student_profiles(id), PRIMARY KEY(practice_id,student_id));
CREATE TABLE IF NOT EXISTS learning_answers(practice_id TEXT NOT NULL, student_id INTEGER NOT NULL, item_id TEXT NOT NULL, round INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 1, answer TEXT NOT NULL, result TEXT NOT NULL, source TEXT NOT NULL, reason TEXT NOT NULL, history TEXT NOT NULL, PRIMARY KEY(practice_id,student_id,item_id,round));
CREATE INDEX IF NOT EXISTS learning_upload_student ON learning_uploads(student_id);
CREATE INDEX IF NOT EXISTS learning_items_upload ON learning_items(upload_id,ordinal);
CREATE INDEX IF NOT EXISTS learning_files_upload_order ON learning_files(upload_id,ordinal);
CREATE INDEX IF NOT EXISTS learning_history_item_order ON learning_history(item_id,id DESC);
CREATE INDEX IF NOT EXISTS learning_jobs_upload_order ON learning_jobs(upload_id,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS learning_jobs_queue_order ON learning_jobs(state,created_at,id);
INSERT OR IGNORE INTO learning_migrations(version) VALUES(1);
INSERT OR IGNORE INTO learning_migrations(version) VALUES(2);
'''

def initialize_learning():
    get_db().executescript(SCHEMA)
    from .practice_lifecycle import SCHEMA as PRACTICE_SCHEMA
    get_db().executescript(PRACTICE_SCHEMA)

def uid():
    return uuid.uuid4().hex

def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',',':'))

def history(item_id, kind, snapshot, actor):
    get_db().execute('INSERT INTO learning_history(item_id,kind,snapshot,actor) VALUES(?,?,?,?)',
                     (item_id,kind,dumps(snapshot),actor))

def item_payload(row, include_history=False):
    from flask import current_app
    out={**dict(row),'content':json.loads(row['content']),'result':json.loads(row['result']) if row['result'] else None}
    out['current_result']=bool(out['result'] and row['confirmed'] and row['result_version']==row['version'])
    if current_app.config.get('STUDENT_WORKSPACE'):
        out['figures']=[{'id':f['id'],'description':f['description'],'state':f['state'],
                        'url':f"/api/v1/items/{row['id']}/figures/{f['id']}"} for f in get_db().execute(
                        'SELECT * FROM learning_figures WHERE item_id=? AND input_version=? ORDER BY created_at,id',(row['id'],row['version']))]
    if include_history:
        out['history']=[{**dict(h),'snapshot':json.loads(h['snapshot'])} for h in get_db().execute('SELECT * FROM learning_history WHERE item_id=? ORDER BY id DESC LIMIT 100',(row['id'],))]
    return out
