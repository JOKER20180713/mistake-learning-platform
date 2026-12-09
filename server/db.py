"""Database adapter for reused school-platform functions; never opens the source database."""
import sqlite3
from pathlib import Path
from flask import current_app, g


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
        # Keep durable commits; WAL removes rollback-journal creation/sync overhead.
        g.db.execute('PRAGMA synchronous=FULL')
    return g.db


def ensure_user_account_tables(conn):
    # Original login calls this on every request. Migration is performed at startup only.
    conn.execute('SELECT id FROM identity_accounts LIMIT 0')


SCHEMA = '''
CREATE TABLE IF NOT EXISTS school_org_schools(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, is_virtual INTEGER DEFAULT 1,
 source_type TEXT DEFAULT 'admin_import', created_by_teacher_id INTEGER,
 verified_at TEXT, bind_key TEXT UNIQUE, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS school_org_grades(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS school_org_classes(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, grade_id INTEGER NOT NULL REFERENCES school_org_grades(id),
 school_id INTEGER NOT NULL REFERENCES school_org_schools(id), active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS teacher_profiles(
 id INTEGER PRIMARY KEY, teacher_code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 school_id INTEGER NOT NULL REFERENCES school_org_schools(id), subject_id INTEGER DEFAULT 1,
 password_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS student_profiles(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, class_id INTEGER NOT NULL REFERENCES school_org_classes(id),
 password_hash TEXT, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS teacher_class_roles(
 id INTEGER PRIMARY KEY, teacher_id INTEGER NOT NULL REFERENCES teacher_profiles(id),
 class_id INTEGER NOT NULL REFERENCES school_org_classes(id), role TEXT DEFAULT 'owner',
 UNIQUE(teacher_id,class_id));
CREATE TABLE IF NOT EXISTS local_sessions(
 token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, subject_id INTEGER NOT NULL,
 school_id INTEGER NOT NULL, password_version TEXT NOT NULL, csrf TEXT NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS demo_materials(
 id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES student_profiles(id),
 title TEXT NOT NULL, body TEXT NOT NULL, image_name TEXT NOT NULL, file_name TEXT NOT NULL);
'''


def initialize():
    from .legacy.auth import make_password_hash
    db = get_db()
    version = sqlite3.sqlite_version_info
    wal_safe = version >= (3, 51, 3) or (version[:2] == (3, 50) and version[2] >= 7) or (version[:2] == (3, 44) and version[2] >= 6)
    # Older SQLite releases have a WAL-reset race; keep rollback journaling there.
    requested = 'WAL' if wal_safe else 'DELETE'
    mode = db.execute('PRAGMA journal_mode=' + requested).fetchone()[0]
    if mode.upper() != requested:
        raise RuntimeError('The local database does not support the required journal mode')
    db.executescript(SCHEMA)
    db.executescript((Path(__file__).parent / 'legacy/identity.sql').read_text(encoding='utf-8'))
    if db.execute('SELECT 1 FROM school_org_schools LIMIT 1').fetchone():
        return
    db.executemany('INSERT INTO school_org_schools(id,name,bind_key) VALUES(?,?,?)',
                   [(1, '演示机构 A', 'DEMO-SCHOOL-A'), (2, '演示机构 B', 'DEMO-SCHOOL-B')])
    db.execute("INSERT INTO school_org_grades VALUES(1,'演示年级')")
    db.executemany('INSERT INTO school_org_classes(id,name,grade_id,school_id) VALUES(?,?,1,?)',
                   [(11, 'A 班', 1), (12, '同机构其他班', 1), (21, 'B 班', 2)])
    teacher_hash = make_password_hash('TeacherDemo123!')
    student_hash = make_password_hash('StudentDemo123!')
    db.executemany('INSERT INTO teacher_profiles(id,teacher_code,name,school_id,password_hash) VALUES(?,?,?,?,?)',
                   [(1, 'teacher_a', '演示教师 A', 1, teacher_hash),
                    (2, 'teacher_other', '其他班教师', 1, teacher_hash),
                    (3, 'teacher_b', '演示教师 B', 2, teacher_hash)])
    db.executemany('INSERT INTO teacher_class_roles(teacher_id,class_id) VALUES(?,?)', [(1,11),(2,12),(3,21)])
    students = [(101,'student_a1','演示学生 A1',11),(102,'student_a2','演示学生 A2',11),
                (103,'student_other','其他班学生',12),(201,'student_b1','演示学生 B1',21)]
    root = Path(current_app.config['PRIVATE_ROOT'])
    root.mkdir(parents=True, exist_ok=True)
    for sid, username, name, cid in students:
        db.execute('INSERT INTO student_profiles(id,name,class_id,password_hash) VALUES(?,?,?,?)', (sid,name,cid,student_hash))
        db.execute("INSERT INTO identity_accounts(account_type,account_key,password_hash,student_id,status) VALUES('student',?,?,?,'active')", (username,student_hash,sid))
        title = f'{name}的练习资料'
        body = f'合成权限测试资料。检索标记：仅属于{username}。本文件用于验证登录和下载权限，不是真实学生材料。'
        image_name, file_name = f'{sid}.png', f'{sid}.txt'
        # Reuse the supplied project logo as a harmless image permission fixture.
        (root / image_name).write_bytes((Path(__file__).parents[1] / 'web/ai-xinmiao-logo.png').read_bytes())
        (root / file_name).write_text(title + '\n\n' + body, encoding='utf-8-sig')
        db.execute('INSERT INTO demo_materials VALUES(?,?,?,?,?,?)', (sid,sid,title,body,image_name,file_name))
    db.commit()
