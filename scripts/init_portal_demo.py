"""Create synthetic CI data in an EMPTY PostgreSQL database; never reset a user DB."""
import json, os, shutil, sys
from pathlib import Path
import psycopg
from psycopg import sql
from werkzeug.security import generate_password_hash

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def initialize():
    url=os.environ['DATABASE_URL']; password=os.environ['DEMO_PASSWORD']
    if len(password)<12:raise ValueError('DEMO_PASSWORD must have at least 12 characters')
    data=Path(os.environ['PORTAL_DATA_DIR']).resolve();photo=Path(os.environ['PHOTO_DATA_DIR']).resolve()
    with psycopg.connect(url) as db:
        if db.execute("SELECT to_regclass('public.portal_demo_marker')").fetchone()[0]:
            if not (photo/'platform.sqlite3').is_file():raise RuntimeError('Demo photo database missing; restore matching data')
            print('Existing synthetic portal retained; no reset');return
        if db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')").fetchone()[0]:
            raise RuntimeError('Refusing to initialize a non-empty database')
        schema=(ROOT/'deploy/seed/portal-schema.sql').read_text(encoding='utf8')
        db.execute('\n'.join(line for line in schema.splitlines() if not line.startswith('\\')),prepare=False)
        db.execute('SET search_path TO public')
        dictionaries=json.loads((ROOT/'deploy/seed/public-curriculum.json').read_text(encoding='utf8'))
        for table,content in dictionaries.items():
            query=sql.SQL('INSERT INTO public.{} ({}) VALUES ({})').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,content['columns'])),sql.SQL(',').join(sql.Placeholder() for _ in content['columns']))
            db.cursor().executemany(query,content['rows'])
        grade=db.execute("SELECT id FROM school_org_grades WHERE name='高一' LIMIT 1").fetchone()[0]
        db.execute("INSERT INTO school_org_schools(id,name,province_code,city_code,county_code,source_type) VALUES(101,'CI合成学校','110000','110100','110101','synthetic')")
        db.execute("INSERT INTO school_org_classes(id,name,school_id,grade_id,subject_id,class_size,source_type) VALUES(101,'合成数学班',101,%s,82,3,'synthetic')",(grade,))
        hashed=generate_password_hash(password,method='pbkdf2:sha256')
        for i,sid in enumerate((10001,10003,10004),1):
            db.execute("INSERT INTO student_profiles(id,name,class_id,source_type) VALUES(%s,%s,101,'synthetic')",(sid,f'合成学生{i}'))
            db.execute("INSERT INTO identity_accounts(id,account_type,account_key,password_hash,student_id,status,created_at,updated_at) VALUES(%s,'student',%s,%s,%s,'active',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",(i,f'student_{i}',hashed,sid))
            db.execute("INSERT INTO student_class_bindings(id,student_id,class_id,bound_by_account_id,created_at) VALUES(%s,%s,101,%s,CURRENT_TIMESTAMP)",(i,sid,i))
        db.execute("INSERT INTO teacher_profiles(id,teacher_code,name,school_id,subject_id,password_hash,created_at,updated_at) VALUES(101,'teacher_demo','合成教师',101,82,%s,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",(hashed,))
        db.execute("INSERT INTO teacher_class_roles(id,teacher_id,class_id,role,created_at) VALUES(1,101,101,'owner',CURRENT_TIMESTAMP)")
        db.execute("UPDATE school_org_classes SET created_by_teacher_id=101 WHERE id=101")
        db.execute("INSERT INTO virtual.student_profiles(id,name,class_id,is_virtual,source_type) VALUES(10001,'合成体验模板',101,1,'synthetic')")
        sys.path.insert(0,str(ROOT/'scripts/student-reference'))
        from sequences import align_sequences
        align_sequences(db)
        data.mkdir(parents=True,exist_ok=True);(photo/'catalog').mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'deploy/seed/math-visible-graph.json',photo/'catalog/math-visible-graph.json')
        from server.student_workspace import create_app
        from server.db import get_db
        from server.legacy.auth import make_password_hash
        app=create_app(photo,testing=True)
        with app.app_context():
            local=get_db()
            if local.execute('SELECT count(*) FROM workspace_accounts').fetchone()[0]:raise RuntimeError('Photo accounts already exist without portal marker')
            local.execute("INSERT INTO school_org_schools VALUES(1,'CI合成学校',1)")
            local.execute("INSERT INTO school_org_grades VALUES(1,'高一')")
            local.execute("INSERT INTO school_org_classes VALUES(1,1,1,'合成数学班','数学',1)")
            local.execute("INSERT INTO workspace_accounts VALUES(1,'teacher_demo','合成教师','teacher',NULL,1,?,1,1)",(make_password_hash(password),))
            local.execute('INSERT INTO teacher_class_roles VALUES(1,1)')
            mapping={}
            for i,sid in enumerate((10001,10003,10004),1):
                key=f'ci-student-{i}';mapping[key]=sid
                local.execute('INSERT INTO student_profiles(id,school_id,name,class_id) VALUES(?,1,?,1)',(key,f'合成学生{i}'))
                local.execute('INSERT INTO student_memberships VALUES(?,1,1)',(key,))
                local.execute("INSERT INTO workspace_accounts VALUES(?,?,?,'student',?,1,?,1,0)",(i+1,f'student_{i}',f'合成学生{i}',key,make_password_hash(password)))
            local.commit()
        app.extensions['monitor'].close()
        (data/'student-id-map.json').write_text(json.dumps(mapping),encoding='utf8')
        (data/'teacher-local-access.json').write_text(json.dumps({'teacher_id':101}),encoding='utf8')
        db.execute('CREATE TABLE portal_demo_marker(version integer PRIMARY KEY)')
        db.execute('INSERT INTO portal_demo_marker VALUES(1)')
    print('Initialized 3 synthetic students and 1 synthetic teacher; no private source data')

if __name__=='__main__':initialize()
