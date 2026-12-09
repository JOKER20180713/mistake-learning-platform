"""Move the local mathematics demo to the existing student; source is untouched."""
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from inspect_math_source import ROOT
from migrate import BIN, pg_env

OLD, NEW = 10002, 10001
DATA = ROOT / 'data/student-reference'
OUT = DATA / 'math-merge'
KEY = 'merge-math-demo-into-existing-student-v1'

def dump(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf8')

def hashes():
    folder = ROOT/'data/student-platform/private'
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob('*') if p.is_file()}

def main(apply=False):
    OUT.mkdir(exist_ok=True)
    cfg = json.loads((DATA/'runtime.json').read_text(encoding='utf8'))
    url = cfg['database_url']; u = urlsplit(url)
    assert (u.hostname, u.port, u.path) == ('127.0.0.1', 5434, '/student_demo')
    photo = ROOT/'data/student-platform/platform.sqlite3'
    mapping = json.loads((DATA/'student-id-map.json').read_text(encoding='utf8'))
    ren = next(k for k,v in mapping.items() if v == NEW)
    if apply and not (OUT/'before.dump').exists():
        result = subprocess.run([str(BIN/'pg_dump.exe'), '--format=custom', '--no-owner', '--no-acl', '--file', str(OUT/'before.dump')], env=pg_env(url), capture_output=True)
        assert result.returncode == 0, 'PostgreSQL backup failed'
    if apply and not (OUT/'photo-before.sqlite3').exists():
        with sqlite3.connect(photo) as src, sqlite3.connect(OUT/'photo-before.sqlite3') as dest: src.backup(dest)
        dump('private-files-before.json', hashes())
    with psycopg.connect(url, row_factory=dict_row) as c:
        if not c.execute('SELECT 1 FROM learning_data_migrations WHERE migration_key=%s', (KEY,)).fetchone():
            c.execute("SET LOCAL lock_timeout='5s'")
            c.execute('SELECT pg_advisory_xact_lock(809710002)')
            original = c.execute('SELECT * FROM student_profiles WHERE id=%s',(NEW,)).fetchone()
            account = c.execute('SELECT * FROM identity_accounts WHERE student_id=%s',(NEW,)).fetchone()
            old_account = c.execute('SELECT id FROM identity_accounts WHERE student_id=%s',(OLD,)).fetchone()
            assert original and account and old_account
            assert c.execute('SELECT class_id FROM student_profiles WHERE id=%s',(OLD,)).fetchone()['class_id']==102
            moved = {}
            columns = c.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public'").fetchall()
            tables = {}
            for row in columns: tables.setdefault(row['table_name'],set()).add(row['column_name'])
            for table, cols in tables.items():
                if 'student_id' not in cols or table in {'identity_accounts','student_bind_keys','student_class_bindings'}: continue
                count = c.execute(sql.SQL('SELECT count(*) n FROM {} WHERE student_id=%s').format(sql.Identifier(table)),(OLD,)).fetchone()['n']
                if not count: continue
                assert table.startswith(('learning_','analytics_student_')), f'Unexpected personal data: {table}'
                assert c.execute(sql.SQL('SELECT count(*) n FROM {} WHERE student_id=%s').format(sql.Identifier(table)),(NEW,)).fetchone()['n']==0, f'Existing target data requires conflict resolution: {table}'
                c.execute(sql.SQL('UPDATE {} SET student_id=%s WHERE student_id=%s').format(sql.Identifier(table)),(NEW,OLD))
                moved[table]=count
            for table in ('question_bank_resource_nodes','question_bank_resource_uids','question_bank_resource_nodes_legacy_unique'):
                if table not in tables: continue
                c.execute(sql.SQL("UPDATE {} SET owner_id=%s WHERE owner_type='student' AND owner_id=%s").format(sql.Identifier(table)),(NEW,OLD))
                # Generated grouping keys encode the student; preserve node IDs and children.
                for field in ('resource_id','source_ref_id'):
                    if field in tables[table]:
                        c.execute(sql.SQL("UPDATE {} SET {}=regexp_replace({}, '(^|:)10002(:|$)', '\\110001\\2') WHERE owner_type='student' AND owner_id=%s AND {} ~ '(^|:)10002(:|$)'").format(*[sql.Identifier(x) for x in (table,field,field,field)]),(NEW,))
            c.execute('UPDATE question_bank_papers SET owner_student_id=%s WHERE owner_student_id=%s',(NEW,OLD))
            c.execute("UPDATE question_bank_resource_assignments SET target_id=%s WHERE target_type='student' AND target_id=%s",(NEW,OLD))
            def replace_refs(value):
                if isinstance(value,list): return [replace_refs(v) for v in value]
                if isinstance(value,dict): return {k: (str(NEW) if isinstance(v,str) else NEW) if k=='student_id' and str(v)==str(OLD) else replace_refs(v) for k,v in value.items()}
                return value
            for table in ('learning_paper_generation_jobs',):
                for row in c.execute(sql.SQL('SELECT id,request_json,result_json FROM {} WHERE student_id=%s').format(sql.Identifier(table)),(NEW,)).fetchall():
                    for field in ('request_json','result_json'):
                        if row[field]: c.execute(sql.SQL('UPDATE {} SET {}=%s WHERE id=%s').format(sql.Identifier(table),sql.Identifier(field)),(json.dumps(replace_refs(json.loads(row[field])),ensure_ascii=False),row['id']))
            for table in tables:
                if table.startswith('analytics_class_') and 'class_id' in tables[table]:
                    assert c.execute(sql.SQL('SELECT count(*) n FROM {} WHERE class_id=101').format(sql.Identifier(table))).fetchone()['n']==0
                    c.execute(sql.SQL('UPDATE {} SET class_id=101 WHERE class_id=102').format(sql.Identifier(table)))
            c.execute('DELETE FROM student_bind_keys WHERE student_id=%s',(OLD,))
            c.execute('DELETE FROM student_class_bindings WHERE student_id=%s',(OLD,))
            c.execute('DELETE FROM identity_accounts WHERE student_id=%s',(OLD,))
            c.execute('DELETE FROM student_profiles WHERE id=%s',(OLD,))
            for table in ('teacher_class_roles','school_org_class_student_bind_keys','school_org_class_teacher_bind_keys'):
                c.execute(sql.SQL('DELETE FROM {} WHERE class_id=102').format(sql.Identifier(table)))
            # Refuse deletion of the demo class if any other association remains.
            for table,cols in tables.items():
                if 'class_id' in cols:
                    assert c.execute(sql.SQL('SELECT count(*) n FROM {} WHERE class_id=102').format(sql.Identifier(table))).fetchone()['n']==0, table
            c.execute('DELETE FROM school_org_classes WHERE id=102')
            assert original==c.execute('SELECT * FROM student_profiles WHERE id=%s',(NEW,)).fetchone()
            assert account==c.execute('SELECT * FROM identity_accounts WHERE student_id=%s',(NEW,)).fetchone()
            states={r['judgement_state']:r['n'] for r in c.execute('SELECT judgement_state,count(*) n FROM learning_student_question_attempts WHERE student_id=%s GROUP BY judgement_state',(NEW,))}
            assert states=={'correct':3470,'wrong':442}
            detail={'from_student_id':OLD,'to_student_id':NEW,'old_account_id':old_account['id'],'purpose':'demonstration history only; original provenance retained','moved':moved,'attempt_states':states}
            c.execute("INSERT INTO learning_data_migrations(migration_key,status,affected_rows,detail,completed_at) VALUES(%s,'completed',%s,%s,CURRENT_TIMESTAMP)",(KEY,sum(moved.values()),json.dumps(detail)))
            if not apply:
                c.rollback();print('Dry-run passed; all PostgreSQL changes rolled back.');return
            dump('postgres-transfer.json',detail)
    if not apply:
        print('PostgreSQL merge already complete.');return
    with sqlite3.connect(photo) as c:
        c.execute('PRAGMA foreign_keys=ON')
        old = c.execute("SELECT id FROM workspace_accounts WHERE student_id='math-demo-source_demo'").fetchone()
        original = c.execute('SELECT * FROM student_profiles WHERE id=?',(ren,)).fetchone()
        account = c.execute('SELECT * FROM workspace_accounts WHERE student_id=?',(ren,)).fetchone()
        assert original and account
        if old:
            for table in [x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]:
                cols={x[1] for x in c.execute(f'PRAGMA table_info("{table}")')}
                if 'student_id' in cols and table not in {'workspace_accounts','student_memberships'}:
                    assert c.execute(f'SELECT count(*) FROM "{table}" WHERE student_id=?',('math-demo-source_demo',)).fetchone()[0]==0, f'New photo data needs transfer: {table}'
            c.execute('DELETE FROM workspace_sessions WHERE account_id=?',(old[0],))
            c.execute("DELETE FROM workspace_accounts WHERE student_id='math-demo-source_demo'")
            c.execute("DELETE FROM student_memberships WHERE student_id='math-demo-source_demo'")
            c.execute("DELETE FROM student_profiles WHERE id='math-demo-source_demo'")
            c.execute('DELETE FROM teacher_class_roles WHERE class_id=102')
            c.execute('DELETE FROM school_org_classes WHERE id=102')
            c.execute("INSERT INTO workspace_audit(actor_id,action,resource_id,details) VALUES(1,'merge_math_demo',?,?)",(ren,json.dumps({'from':'math-demo-source_demo','portal_student_id':NEW,'existing_photos_preserved':True})))
        assert original==c.execute('SELECT * FROM student_profiles WHERE id=?',(ren,)).fetchone()
        assert account==c.execute('SELECT * FROM workspace_accounts WHERE student_id=?',(ren,)).fetchone()
        assert not list(c.execute('PRAGMA foreign_key_check'))
    detail=json.loads((OUT/'postgres-transfer.json').read_text(encoding='utf8'))
    with sqlite3.connect(DATA/'feedback-sessions.sqlite3') as c:
        # Only sessions belonging to the deleted student account/profile are revoked.
        parents=[x[0] for x in c.execute("SELECT token_hash FROM sessions WHERE (role='identity' AND actor=?) OR student=?",(detail['old_account_id'],OLD))]
        for token in parents:c.execute('DELETE FROM sessions WHERE token_hash=? OR parent=?',(token,token))
    mapping.pop('math-demo-source_demo',None)
    (DATA/'student-id-map.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf8')
    assert hashes()==json.loads((OUT/'private-files-before.json').read_text(encoding='utf8'))
    dump('complete.json',{'student_id':NEW,'class_id':101,'removed_student_id':OLD,'removed_account':'source_demo','attempt_states':detail['attempt_states'],'original_photo_files_unchanged':True,'original_account_unchanged':True})
    print('Merged mathematics into existing student; old local account/profile/class removed; original photo files and account preserved.')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');main(parser.parse_args().apply)
