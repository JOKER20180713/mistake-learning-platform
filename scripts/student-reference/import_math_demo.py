"""Transactional, append-only import of the approved mathematics demo subset."""
import argparse,copy,hashlib,json,re,secrets,shutil,sqlite3,subprocess,os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash
from inspect_math_source import ROOT,OUT
from migrate import BIN,pg_env

NEW_SID=10002
CID=102
OLD_SID=int(__import__("os").environ["SOURCE_STUDENT_ID"])
OFFSET=1000000
WORK=ROOT/'student-reference'
def ident(t):return sql.Identifier(*t.split('.'))
def dump(p,x):p.write_text(json.dumps(x,ensure_ascii=False,default=str,indent=2),encoding='utf8')
def main(apply=False):
    cfg=json.loads((ROOT/'data/student-reference/runtime.json').read_text(encoding='utf8'))
    url=cfg['database_url'];u=urlsplit(url)
    assert (u.hostname,u.port,u.path)==('127.0.0.1',5434,'/student_demo')
    packet=json.loads((OUT/'selected-source.json').read_text(encoding='utf8'))
    assets=json.loads((OUT/'asset-plan.json').read_text(encoding='utf8')) if (OUT/'asset-plan.json').exists() else None
    if assets is None and not apply:
        assets={'missing_papers':[],'canonical_misses':[],'paper_paths':{p['paper_id']:p['json_path'] for p in packet['tables']['question_bank_papers']}}
    assert assets is not None,'Assets not prepared'
    assert not assets['missing_papers'] and not assets['canonical_misses'],'Unresolved source assets'
    tables=packet['tables'];paths=assets['paper_paths']
    qmap={q['qid']:str(8000000000+int(q['qid'])) for q in tables['question_bank_questions']}
    aliases=packet['meta']['reference_aliases']
    nodemap={n['node_uid']:'MD-'+n['node_uid'] for n in tables['question_bank_resource_nodes']}
    uidmap={n['resource_uid']:'MD-'+n['resource_uid'] for n in tables['question_bank_resource_uids']}
    idmaps={t:{r['id']:r['id']+OFFSET for r in rows} for t,rows in tables.items() if rows and 'id' in rows[0]}
    question_ids=idmaps['question_bank_questions']
    source_to_paper={q['qid']:q['canonical_paper_id'] for q in tables['question_bank_questions']}
    def qref(value):
        if value is None:return value
        text=str(value);base=re.split(r'#|-sub',text)[0]
        # Historical source qids remain source qids. Canonicalizing them here
        # would merge separate historical rows and alter the source statistics.
        return qmap[base]+text[len(base):] if base in qmap else value
    def textrefs(value):
        if not isinstance(value,str):return value
        value=value.replace(str(OLD_SID),str(NEW_SID))
        value=re.sub(r'QB-[A-Z]+-[A-Z0-9-]+',lambda m:nodemap.get(m.group(),uidmap.get(m.group(),m.group())),value)
        return re.sub(r'(?<!\d)\d{10}(?!\d)',lambda m:qmap.get(m.group(),m.group()),value)
    def jsonrefs(value,key=''):
        if isinstance(value,list):return [jsonrefs(v,key) for v in value]
        if isinstance(value,dict):return {k:jsonrefs(v,k) for k,v in value.items()}
        if key=='student_id':return str(NEW_SID) if isinstance(value,str) else NEW_SID
        if key in {'book_id','practice_book_id'}:
            try:return idmaps['learning_practice_books'].get(int(value),value)
            except (ValueError,TypeError):pass
        return textrefs(value)
    prepared={}
    for table,rows in tables.items():
        target=[]
        for source in rows:
            r=copy.deepcopy(source)
            if 'id' in r:r['id']=idmaps[table][r['id']]
            if 'student_id' in r:r['student_id']=NEW_SID
            for f in ['qid','parent_qid','question_qid','item_key']:
                if f in r:r[f]=qref(r[f])
            if 'question_id' in r:
                r['question_id']=question_ids.get(r['question_id'],r['question_id']) if isinstance(r['question_id'],int) else qref(r['question_id'])
            for field,ref in [('mistake_id','learning_mistake_books'),('mistake_book_id','learning_mistake_books'),('practice_book_id','learning_practice_books'),('job_id','learning_paper_generation_jobs')]:
                if r.get(field) is not None:r[field]=idmaps[ref][r[field]]
            if table=='learning_practice_book_items':r['book_id']=idmaps['learning_practice_books'][r['book_id']]
            if table=='learning_paper_knowledge_selections':
                if r.get('source_book_id') is not None:r['source_book_id']=idmaps['learning_practice_books'].get(r['source_book_id'])
                r['source_task_id']=None
            if table=='learning_practice_sessions':r['plan_task_id']=None
            for k in ['submit_batch_id','source_ref','content_key','source','source_id','selection_batch_id']:
                if k in r:r[k]=textrefs(r[k])
            for k in ['request_json','result_json']:
                if r.get(k):r[k]=json.dumps(jsonrefs(json.loads(r[k])),ensure_ascii=False)
            if table=='question_bank_questions':
                r['vector_uri']=None;r['vector_ref']=None
            if table=='question_bank_papers':
                r.update(json_path=paths[r['paper_id']],bank_scope='student',owner_student_id=NEW_SID,owner_school_id=101,owner_teacher_id=None,exam_id=None)
            if table=='question_bank_paper_questions':r['source_json_path']=paths[r['paper_id']]
            for k in ['node_uid','parent_node_uid','source_node_uid']:
                if k in r:r[k]=nodemap.get(r[k])
            for k in ['resource_uid','source_resource_uid','parent_resource_uid']:
                if k in r:r[k]=uidmap.get(r[k])
            if table in {'question_bank_resource_nodes','question_bank_resource_uids'}:
                r.update(bank_scope='student',owner_type='student',owner_id=NEW_SID,visibility='private')
                if r.get('content_type')=='source_category_folder':r['content_type']='demo_math_folder'
            if table.startswith('review.'):
                # These are historical payload/provenance rows, not new student
                # uploads. Marking them as student uploads creates duplicate UI
                # materials for batches outside the selected paper closure.
                if 'owner_type' in r:r['owner_type']='platform_admin';r['owner_id']='0'
                if 'bank_scope' in r:r['bank_scope']='system'
                for k in ['created_by_id','reviewed_by_id']:
                    if k in r:r[k]=None
                for k in ['created_by_name','reviewed_by_name']:
                    if k in r:r[k]='本地历史迁移'
                if 'source_path' in r:
                    pid=r.get('paper_id') or source_to_paper.get(source.get('qid'))
                    r['source_path']=paths.get(pid,'')
                for k in ['cache_path','formal_path','processing_output_path','processing_job_id','similarity_candidates_json']:
                    if k in r:r[k]=None
            target.append(r)
        prepared[table]=target
    access_path=OUT/'local-access.json'
    if access_path.exists():access=json.loads(access_path.read_text(encoding='utf8'))
    else:
        access={'username':'source_demo','password':secrets.token_urlsafe(12),'student_id':NEW_SID,'name':'演示源学生','url':'http://127.0.0.1:8097/student/','class_id':CID}
        dump(access_path,access)
    with psycopg.connect(url,row_factory=dict_row) as c:
        if c.execute("SELECT 1 FROM learning_data_migrations WHERE migration_key='single-student-math-demo-v1' AND status='completed'").fetchone():
            print('Import already completed; no rows added.');return
        assert not c.execute('SELECT 1 FROM student_profiles WHERE id=%s',(NEW_SID,)).fetchone(),'Target student collision'
        assert not c.execute('SELECT 1 FROM school_org_classes WHERE id=%s',(CID,)).fetchone(),'Target class collision'
        # Check all unique/primary constraints by testing the actual inserts in a rollback transaction below.
        before={}
        for t in ['student_profiles','identity_accounts','school_org_classes','teacher_class_roles']+list(prepared):
            before[t]=c.execute(sql.SQL('SELECT * FROM {}').format(ident(t))).fetchall()
        dump(OUT/'target-before.json',before)
        if apply:
            snapshot=OUT/'target-before.dump'
            if not snapshot.exists():
                result=subprocess.run([str(BIN/'pg_dump.exe'),'--format=custom','--no-owner','--no-acl','--file',str(snapshot)],env=pg_env(url),capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode:raise RuntimeError('Target database snapshot failed')
            workroot=WORK.resolve()
            def install_asset(f):
                dest=Path(os.path.abspath(f['target']));src=Path(f['prepared'])
                assert dest.is_relative_to(workroot)
                if dest.exists():
                    assert hashlib.file_digest(dest.open('rb'),'sha256').hexdigest()==f['sha256'],'Existing asset differs; refuse overwrite'
                else:dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
                return 1
            with ThreadPoolExecutor(max_workers=12) as pool:
                for done,_ in enumerate(pool.map(install_asset,assets['files']),1):
                    if done%10000==0:print('Installed assets:',done,flush=True)
        def insert(t,rows):
            if not rows:return
            cols=list(rows[0])
            stmt=sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(ident(t),sql.SQL(',').join(map(sql.Identifier,cols)),sql.SQL(',').join(sql.Placeholder() for _ in cols))
            c.cursor().executemany(stmt,[tuple(r[k] for k in cols) for r in rows])
        c.execute("SET LOCAL lock_timeout='5s'")
        c.execute("SET LOCAL statement_timeout='120s'")
        c.execute('SELECT pg_advisory_xact_lock(809710002)')
        c.execute("INSERT INTO school_org_classes(id,name,school_id,grade_id,subject_id,class_size,source_type,created_by_teacher_id) VALUES(%s,'数学展示班',101,%s,82,1,'single_student_math_import',101)",(CID,packet['meta']['class']['grade_id']))
        c.execute("INSERT INTO student_profiles(id,name,class_id,base_level,learning_style,is_virtual,source_type,created_by_teacher_id) VALUES(%s,'演示源学生',%s,%s,%s,0,'single_student_math_import',101)",(NEW_SID,CID,packet['meta']['profile']['base_level'],packet['meta']['profile']['learning_style']))
        c.execute("INSERT INTO teacher_class_roles(teacher_id,class_id,role) VALUES(101,%s,'owner')",(CID,))
        aid=c.execute("INSERT INTO identity_accounts(account_type,account_key,password_hash,student_id,status,created_at,updated_at) VALUES('student',%s,%s,%s,'active',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP) RETURNING id",(access['username'],generate_password_hash(access['password'],method='pbkdf2:sha256'),NEW_SID)).fetchone()['id']
        bind='XM-'+'-'.join(secrets.token_hex(2).upper() for _ in range(4))
        c.execute('UPDATE identity_accounts SET student_bind_key=%s WHERE id=%s',(bind,aid))
        c.execute("INSERT INTO student_bind_keys(bind_key,student_id,used_by_account_id,used_at,generation_note) VALUES(%s,%s,%s,CURRENT_TIMESTAMP,'仅本地数学展示迁移')",(bind,NEW_SID,aid))
        c.execute('INSERT INTO student_class_bindings(student_id,class_id,bound_by_account_id) VALUES(%s,%s,%s)',(NEW_SID,CID,aid))
        for t,rows in prepared.items():insert(t,rows)
        unresolved=c.execute('''SELECT count(*) n FROM question_bank_questions q
            LEFT JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
            LEFT JOIN question_bank_paper_questions pq ON pq.paper_id=q.canonical_paper_id AND pq.question_id=q.id
            WHERE q.id=ANY(%s) AND (p.paper_id IS NULL OR pq.question_id IS NULL)''',(list(question_ids.values()),)).fetchone()['n']
        assert unresolved==0,'Missing canonical question placement'
        # Only this local student receives the mathematics folders; no whole-class sharing.
        roots=[r['node_uid'] for r in prepared['question_bank_resource_nodes'] if not r['parent_node_uid']]
        for n in roots:c.execute("INSERT INTO question_bank_resource_assignments(source_node_uid,assigned_by_teacher_id,target_type,target_id) VALUES(%s,101,'student',%s)",(n,NEW_SID))
        # Existing state must survive byte-for-byte (apart from PostgreSQL sequences).
        for t,old in before.items():
            current=c.execute(sql.SQL('SELECT * FROM {}').format(ident(t))).fetchall()
            current_keys={json.dumps(r,sort_keys=True,default=str) for r in current}
            assert all(json.dumps(r,sort_keys=True,default=str) in current_keys for r in old),f'Existing data changed: {t}'
        state=dict((r['judgement_state'],r['n']) for r in c.execute('SELECT judgement_state,count(*) n FROM learning_student_question_attempts WHERE student_id=%s GROUP BY judgement_state',(NEW_SID,)))
        assert state==packet['meta']['source_attempt_states']
        # Do not preserve the source cohort's class averages/ranks as local facts.
        for suffix,col,score in [('knowledge','knowledge_point_id','mastery_score'),('chapter','chapter_id','mastery_score'),('section','section_id','mastery_score'),('textbook','book_id','mastery_score')]:
            target='analytics_class_'+suffix+'_mastery';source='analytics_student_'+suffix+'_mastery'
            c.execute(sql.SQL('INSERT INTO {} (class_id,{},avg_mastery) SELECT %s,{},{} FROM {} WHERE student_id=%s').format(ident(target),sql.Identifier(col),sql.Identifier(col),sql.Identifier(score),ident(source)),(CID,NEW_SID))
        c.execute("INSERT INTO learning_data_migrations(migration_key,status,affected_rows,detail,completed_at) VALUES('single-student-math-demo-v1','completed',%s,%s,CURRENT_TIMESTAMP)",(sum(map(len,prepared.values())),json.dumps({'student_id':NEW_SID,'math_only':True,'question_count':len(qmap)})))
        if not apply:
            c.rollback();print('Dry-run inserts and checks passed; transaction rolled back.');return
    # Sequence alignment uses tuple row factory, after the successful data transaction.
    from sequences import align_sequences
    with psycopg.connect(url) as c:align_sequences(c)
    dump(OUT/'id-mapping.json',{'student_id':{str(OLD_SID):NEW_SID},'ids':idmaps,'qids':qmap,'nodes':nodemap,'resources':uidmap})
    dump(OUT/'import-complete.json',{'student_id':NEW_SID,'class_id':CID,'counts':{t:len(rows) for t,rows in prepared.items()},'attempt_states':state,'existing_rows_unchanged':True})
    print('Imported mathematics subset; existing rows preserved. Local credentials saved privately.')

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');main(ap.parse_args().apply)
