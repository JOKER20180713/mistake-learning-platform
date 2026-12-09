"""Replace this migration's temporary full clone with the approved small demo.

Only structure and explicit public curriculum dictionaries are retained. No
legacy students, accounts, learning records, question bank or review data.
"""
from pathlib import Path
import json, secrets, sqlite3
from urllib.parse import urlsplit
import psycopg
from psycopg import sql
from werkzeug.security import generate_password_hash
from migrate import ROOT, DATA, BASELINE, BIN, save, run, pg_env, inventory

DICTIONARIES = [
    'curriculum_subjects','curriculum_knowledge_points','curriculum_textbooks',
    'curriculum_textbook_chapters','curriculum_textbook_sections',
    'curriculum_textbook_section_knowledge_points','school_org_grades',
    'school_org_regions_provinces','school_org_regions_cities',
    'school_org_regions_counties',
]

def main():
    marker=DATA/'demo-created.json'
    if marker.exists():
        print('Small demo already exists; refusing to reset user data.');return
    cfg=json.loads((DATA/'runtime.json').read_text(encoding='utf8'))
    old_url=cfg['database_url'];u=urlsplit(old_url)
    assert u.hostname=='127.0.0.1' and u.port==5434 and u.path=='/student_reference'
    new_url=old_url.rsplit('/',1)[0]+'/student_demo'
    admin=old_url.rsplit('/',1)[0]+'/postgres'
    schema=BASELINE/'structure-only.dump'
    run([BIN/'pg_dump.exe','--schema-only','--format=custom','--no-owner',
         '--no-privileges','--file',schema],pg_env(old_url),log='demo-structure.log')
    public={}
    with psycopg.connect(old_url,options='-c default_transaction_read_only=on') as c:
        for table in DICTIONARIES:
            result=c.execute(sql.SQL('SELECT * FROM public.{}').format(sql.Identifier(table)))
            public[table]={'columns':[r.name for r in result.description],'rows':result.fetchall()}
        original_tables=set(inventory(c)['counts'])
    save(BASELINE/'public-curriculum.json',public)
    # Explicit source identity mapping, read-only access to the existing new workspace.
    local=ROOT/'data/student-platform/platform.sqlite3'
    with sqlite3.connect(local.as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        row=c.execute('''SELECT s.id AS workspace_id,s.name,sc.name AS school_name,
          g.name AS grade_name,cl.name AS class_name FROM student_profiles s
          JOIN school_org_schools sc ON sc.id=s.school_id
          JOIN school_org_classes cl ON cl.id=s.class_id
          JOIN school_org_grades g ON g.id=cl.grade_id
          WHERE s.active=1 AND s.name=?''',(__import__('os').environ['DEMO_PROFILE_NAME'],)).fetchone()
        if row is None:raise RuntimeError('Expected new student profile missing')
        profile=dict(row)
    with psycopg.connect(admin,autocommit=True) as c:
        if c.execute("SELECT 1 FROM pg_database WHERE datname='student_demo'").fetchone():
            raise RuntimeError('Demo database exists without completion marker; inspect before continuing.')
        c.execute('CREATE DATABASE student_demo')
    run([BIN/'pg_restore.exe','--no-owner','--no-privileges','--exit-on-error',
         '--dbname=student_demo',schema],pg_env(new_url),log='demo-restore.log')
    student_id=10001; school_id=101; class_id=101
    password=secrets.token_urlsafe(12)
    bind_key='XM-'+'-'.join(secrets.token_hex(2).upper() for _ in range(4))
    with psycopg.connect(new_url) as c:
        for table,content in public.items():
            q=sql.SQL('INSERT INTO public.{} ({}) VALUES ({})').format(
                sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,content['columns'])),
                sql.SQL(',').join(sql.Placeholder() for _ in content['columns']))
            c.cursor().executemany(q,content['rows'])
        grade=c.execute('SELECT id FROM school_org_grades WHERE name=%s',(profile['grade_name'],)).fetchone()
        if grade:grade_id=grade[0]
        else:
            grade_id=101;c.execute('INSERT INTO school_org_grades(id,name,order_num) VALUES(%s,%s,1)',(grade_id,profile['grade_name']))
        c.execute('''INSERT INTO school_org_schools(id,name,province_code,city_code,county_code,source_type)
          VALUES(%s,%s,'110000','110100','110101','local_demo')''',(school_id,profile['school_name']))
        c.execute('''INSERT INTO school_org_classes(id,name,school_id,grade_id,subject_id,class_size,source_type)
          VALUES(%s,%s,%s,%s,82,1,'local_demo')''',(class_id,profile['class_name'],school_id,grade_id))
        c.execute('INSERT INTO student_profiles(id,name,class_id,source_type) VALUES(%s,%s,%s,%s)',
                  (student_id,profile['name'],class_id,'new_workspace_demo'))
        c.execute('''INSERT INTO identity_accounts(id,account_type,account_key,password_hash,student_bind_key,student_id,status,created_at,updated_at)
          VALUES(1,'student','demo_student_1',%s,%s,%s,'active',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)''',
                  (generate_password_hash(password,method='pbkdf2:sha256'),bind_key,student_id))
        c.execute('''INSERT INTO student_bind_keys(id,bind_key,student_id,used_by_account_id,used_at,generation_note)
          VALUES(1,%s,%s,1,CURRENT_TIMESTAMP,'新学生本地演示绑定')''',(bind_key,student_id))
        c.execute('''INSERT INTO student_class_bindings(id,student_id,class_id,bound_by_account_id,created_at)
          VALUES(1,%s,%s,1,CURRENT_TIMESTAMP)''',(student_id,class_id))
        # Original unbound-experience code reads its template in the virtual schema.
        c.execute('''INSERT INTO virtual.student_profiles(id,name,class_id,is_virtual,source_type)
          VALUES(%s,'新学生体验模板',%s,1,'local_demo_template')''',(student_id,class_id))
        from sequences import align_sequences
        align_sequences(c)
        counts=inventory(c)['counts']
        assert set(counts)==original_tables
        permitted={'public.'+x for x in DICTIONARIES}|{'public.school_org_schools','public.school_org_classes',
          'public.student_profiles','public.identity_accounts','public.student_bind_keys','public.student_class_bindings',
          'virtual.student_profiles'}
        unexpected={k:v for k,v in counts.items() if v and k not in permitted}
        assert not unexpected,unexpected
    cfg.update(database_url=new_url,dataset='new-student-demo',demo_student_id=student_id)
    save(DATA/'runtime.json',cfg)
    save(DATA/'local-access.json',{'url':'http://127.0.0.1:8097/student/','username':'demo_student_1','password':password,
       'bind_key':bind_key,'student_id':student_id,'profile':profile})
    save(DATA/'student-id-map.json',{profile['workspace_id']:student_id})
    save(DATA/'verification/demo-initial.json',{'table_count':len(counts),'counts':counts,
      'legacy_students_imported':0,'legacy_question_bank_imported':0,'learning_history_imported':0})
    # Reversible quarantine only. Deletion requires the separate pending approval.
    with psycopg.connect(admin,autocommit=True) as c:
        c.execute('ALTER DATABASE student_reference ALLOW_CONNECTIONS false')
    save(marker,{'student_count':1,'student_id':student_id,'tables':len(counts),
      'dictionary_tables':DICTIONARIES,'temporary_full_clone':'quarantined_no_connections',
      'deletion_approval':'pending'})
    print('Created small demo: 159 table structures; 1 new student; 0 legacy students/questions/history.')
    print('Temporary full clone quarantined. Deletion pending approval. Existing photo/PDF workspace untouched.')

if __name__=='__main__':main()
