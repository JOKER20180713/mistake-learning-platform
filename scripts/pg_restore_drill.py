from pathlib import Path
import json,os,subprocess,hashlib,time,uuid
from urllib.parse import urlsplit,unquote
import psycopg
from psycopg import sql
root=Path.cwd();cfg=json.loads((root/'data/student-reference/runtime.json').read_text(encoding='utf8'));url=cfg['database_url'];u=urlsplit(url)
assert u.hostname=='127.0.0.1' and u.port==5434 and u.path=='/student_demo'
admin=url.rsplit('/',1)[0]+'/postgres';name='course_restore_'+uuid.uuid4().hex[:12];target=url.rsplit('/',1)[0]+'/'+name
folder=root/'data/student-reference/verification/restore';folder.mkdir(parents=True,exist_ok=True);dump=folder/(name+'.dump')
env=os.environ.copy();env.update(PGHOST=u.hostname,PGPORT=str(u.port),PGUSER=unquote(u.username or 'postgres'),PGPASSWORD=unquote(u.password or ''))
bin=Path('C:/Program Files/PostgreSQL/17/bin');tables=['student_profiles','identity_accounts','student_class_bindings','teacher_class_roles','curriculum_textbook_sections','learning_student_question_attempts','learning_mistake_books','learning_mistake_book_items','question_bank_questions']
def snapshot(conn):
 out={}
 for table in tables:
  if not conn.execute('SELECT to_regclass(%s)',(table,)).fetchone()[0]:continue
  rows=conn.execute(sql.SQL('SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text').format(sql.Identifier(table))).fetchall()
  out[table]={'rows':len(rows),'sha256':hashlib.sha256('\n'.join(r[0] for r in rows).encode()).hexdigest()}
 return out
with psycopg.connect(url,options='-c default_transaction_read_only=on') as c:before=snapshot(c)
start=time.perf_counter();created=False
try:
 subprocess.run([str(bin/'pg_dump.exe'),'-Fc','--no-owner','--no-privileges','-d','student_demo','-f',str(dump)],env=env,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 with psycopg.connect(admin,autocommit=True) as c:c.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)));created=True
 subprocess.run([str(bin/'pg_restore.exe'),'--exit-on-error','--no-owner','--no-privileges','-d',name,str(dump)],env=env,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 with psycopg.connect(target,options='-c default_transaction_read_only=on') as c:after=snapshot(c)
 assert before==after
 result={'passed':True,'database':'isolated temporary PostgreSQL 17','seconds':round(time.perf_counter()-start,3),'tables':after,'backup_sha256':hashlib.sha256(dump.read_bytes()).hexdigest(),'scope':'current demo PostgreSQL schema/data restore; no production availability claim; private backup retained locally'}
 Path('reports/evidence/postgres-restore.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
finally:
 if created:
  assert name.startswith('course_restore_')
  with psycopg.connect(admin,autocommit=True) as c:c.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
