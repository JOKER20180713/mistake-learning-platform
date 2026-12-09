"""Idempotently create a fresh local teacher for the approved new demo class."""
from pathlib import Path
import json,secrets
from urllib.parse import urlsplit
import psycopg
from werkzeug.security import generate_password_hash
from sequences import align_sequences

ROOT=Path(__file__).resolve().parents[2]
DATA=ROOT/'data/student-reference'

def main():
    access=DATA/'teacher-local-access.json'
    if access.exists():
        print('Local teacher already configured; no data reset.');return
    cfg=json.loads((DATA/'runtime.json').read_text(encoding='utf8'))
    url=cfg['database_url'];u=urlsplit(url)
    assert u.hostname=='127.0.0.1' and u.port==5434 and u.path=='/student_demo'
    password=secrets.token_urlsafe(12)
    with psycopg.connect(url) as c:
        assert c.execute('SELECT count(*) FROM teacher_profiles').fetchone()[0]==0
        assert c.execute('SELECT name FROM school_org_schools WHERE id=101').fetchone()[0]=='新苗北京'
        assert c.execute('SELECT name FROM school_org_classes WHERE id=101').fetchone()[0]=='数学1班'
        c.execute('''INSERT INTO teacher_profiles(id,teacher_code,name,school_id,subject_id,password_hash,created_at,updated_at)
          VALUES(101,'teacher_demo','演示教师',101,82,%s,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)''',
          (generate_password_hash(password,method='pbkdf2:sha256'),))
        c.execute("INSERT INTO teacher_class_roles(id,teacher_id,class_id,role,created_at) VALUES(1,101,101,'owner',CURRENT_TIMESTAMP)")
        c.execute('UPDATE school_org_classes SET created_by_teacher_id=101 WHERE id=101 AND created_by_teacher_id IS NULL')
        align_sequences(c)
    info={'url':'http://127.0.0.1:8097/teacher/','username':'teacher_demo','password':password,
          'teacher_id':101,'school_id':101,'class_id':101,'scope':'新苗北京／数学1班'}
    access.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8')
    (DATA/'教师端本地登录信息.txt').write_text(
        f"教师端：{info['url']}\n账号：{info['username']}\n密码：{password}\n授权范围：{info['scope']}\n仅本机精简演示库，不是源项目账号。\n",encoding='utf8')
    print('Created one fresh local teacher and owner grant for class 101. Credentials saved privately.')

if __name__=='__main__':main()
