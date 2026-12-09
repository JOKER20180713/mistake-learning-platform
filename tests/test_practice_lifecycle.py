import json,uuid,concurrent.futures
import pytest
from test_identity import app,seeded
from test_learning import auth,post
from server.db import get_db
from server.learning_store import dumps

@pytest.fixture
def lifecycle(app):
    with app.app_context():
        db=get_db()
        for i in range(1,6):
            q={'id':f'I{i}','stem':f'合成练习第{i}题：计算 {i}+1','options':[],'knowledge_tags':['KP1'],'answer':'PRIVATE_ANSWER','version':1}
            db.execute('INSERT INTO learning_bank VALUES(?,1,?)',(q['id'],dumps(q)))
        db.commit()
    t=auth(app,'teacher','teacher_a');s=auth(app)
    d=post(t,'/practice-sets/drafts',{'title':'合成验收练习','question_ids':[f'I{i}' for i in range(1,6)]})
    assert d.status_code==201,d.json
    pid=d.json['data']['id']
    return app,t,s,pid

def publication(t,pid,key=None,students=None,version=1):
    return post(t,f'/practice-sets/{pid}/publications',{'student_ids':students or [101,102],'expected_version':version},key)

def mixed():
    return [{'item_id':f'I{i+1}','answer':'' if r=='unanswered' else str(i),'result':r} for i,r in enumerate(['correct','incorrect','partial','unanswered','pending_review'])]

def submit(s,pid,key=None,items=None):
    return post(s,f'/practice-sets/{pid}/submissions',{'items':mixed() if items is None else items,'round':1,'reason':'首次作答'},key)

def revise(s,sid,items=None):
    values=items or mixed();values[1]['result']='correct'
    return post(s,f'/submissions/{sid}/revisions',{'items':values,'expected_version':1,'reason':'订正计算错误'})

@pytest.mark.parametrize('scenario',range(1,20),ids=lambda n:f'SC-PF-{n:02d}')
def test_practice_scenarios(lifecycle,scenario):
    app,t,s,pid=lifecycle
    if scenario==1:
        r=publication(t,pid);assert r.status_code==201
        with app.app_context():
            db=get_db();assert db.execute('SELECT COUNT(*) FROM learning_assignments WHERE practice_id=?',(pid,)).fetchone()[0]==2
            assert db.execute("SELECT COUNT(*) FROM practice_events WHERE practice_id=? AND kind='published'",(pid,)).fetchone()[0]==1
        assert s.get('/api/v1/practice-sets/'+pid).json['data']['state']=='published'
    elif scenario==2:
        key=uuid.uuid4().hex;r=publication(t,pid,key);r2=publication(t,pid,key)
        assert r.status_code==r2.status_code==201;assert r.json['data']==r2.json['data']
        with app.app_context():assert get_db().execute("SELECT COUNT(*) FROM practice_events WHERE kind='published'").fetchone()[0]==1
    elif scenario==3:
        assert publication(t,pid,students=[101,201]).status_code==404
        with app.app_context():
            assert get_db().execute('SELECT COUNT(*) FROM learning_assignments').fetchone()[0]==0
            assert get_db().execute('SELECT state FROM learning_practices WHERE id=?',(pid,)).fetchone()[0]=='draft'
        from pathlib import Path
        app.extensions['monitor'].close()
        events=[json.loads(line) for line in (Path(app.config['DATABASE']).parent/'logs/runtime.jsonl').read_text(encoding='utf8').splitlines()]
        assert any(e['event']=='write_denied' and e['result']==404 for e in events)
    elif scenario==4:assert publication(auth(app,'teacher','teacher_other'),pid).status_code==404
    elif scenario==5:assert publication(s,pid).status_code==403
    elif scenario==6:
        r=post(t,f'/practice-sets/{pid}/draft',{'title':'新版','question_ids':['I1'],'expected_version':1},method='PATCH');assert r.status_code==200
        assert publication(t,pid).status_code==412
    else:
        assert publication(t,pid).status_code==201
        if scenario==7:
            r=submit(s,pid);assert r.status_code==201
            k=s.get('/api/v1/learning-records').json['data']['knowledge'][0]
            assert (k['total'],k['incorrect'],k['accuracy'],k['unanswered'],k['pending'])==(3,1,1/3,1,1)
            history=s.get('/api/v1/submissions/'+r.json['data']['submission_id']).json['data']['revisions'];assert len(history)==1 and len(history[0]['snapshot'])==5
            wrong=s.get('/api/v1/learning-records').json['data']['items']
            assert len(wrong)==5 and sum(i['result']=='incorrect' for i in wrong)==1
            assert all(i['practice_id']==pid and 'PRIVATE_ANSWER' not in json.dumps(i) for i in wrong)
        elif scenario==8:
            invalid=submit(s,pid,items=mixed()[:-1]);assert invalid.status_code==400
            assert invalid.json['data']['errors'][0]['field']=='items.I5.result'
            with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM learning_answers').fetchone()[0]==0
        elif scenario==9:assert submit(auth(app,'student','student_other'),pid).status_code==404
        elif scenario==10:
            key=uuid.uuid4().hex;r=submit(s,pid,key);rr=submit(s,pid,key);assert r.status_code==rr.status_code==201;assert r.json['data']==rr.json['data']
            with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM learning_answers').fetchone()[0]==5
        elif scenario==11:
            key=uuid.uuid4().hex;assert submit(s,pid,key).status_code==201;items=mixed();items[1]['result']='correct'
            assert submit(s,pid,key,items).status_code==409
        elif scenario==12:
            assert post(t,f'/practice-sets/{pid}/close',{'expected_version':2}).status_code==200
            assert submit(s,pid).status_code==409
            with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM practice_submissions').fetchone()[0]==0
        elif scenario in (13,14,15):
            sid=submit(s,pid).json['data']['submission_id']
            if scenario==13:
                assert revise(s,sid).status_code==201
                detail=s.get('/api/v1/submissions/'+sid).json['data'];assert len(detail['revisions'])==2
                assert detail['revisions'][0]['snapshot'][1]['result']=='incorrect'
                k=s.get('/api/v1/learning-records').json['data']['knowledge'][0];assert k['accuracy']==2/3 and k['total']==3
                item=s.get('/api/v1/learning-records').json['data']['items'][1]
                assert item['result']=='correct' and item['history'][0]['result']=='incorrect'
            elif scenario==14:
                clients=[auth(app),auth(app)]
                with concurrent.futures.ThreadPoolExecutor(2) as pool:codes=list(pool.map(lambda c:revise(c,sid).status_code,clients))
                assert sorted(codes)==[201,412]
                with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM practice_revisions').fetchone()[0]==2
            else:
                assert post(t,f'/practice-sets/{pid}/reviews',{'student_id':101,'item_id':'I2','round':1,'revision':1,'result':'incorrect','reason':'教师核验'}).status_code==200
                assert revise(s,sid).status_code==403
                with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM practice_revisions').fetchone()[0]==1
        elif scenario in (16,17,18):
            r=post(s,f'/practice-sets/{pid}/exports',{});assert r.status_code==201,r.json
            url=r.json['data']['url'];client=s if scenario==16 else auth(app,'student','student_b1') if scenario==17 else app.test_client()
            f=client.get(url);assert f.status_code=={16:200,17:404,18:401}[scenario]
            if scenario==16:
                import fitz
                assert f.mimetype=='application/pdf' and f.headers['X-Request-Id']
                doc=fitz.open(stream=f.data,filetype='pdf');txt=''.join(page.get_text() for page in doc)
                assert pid in txt and 'PRIVATE_ANSWER' not in txt
            else:assert not f.data.startswith(b'%PDF')
        elif scenario==19:
            assert submit(s,pid).status_code==201
            with app.app_context():get_db().execute('DELETE FROM learning_requests');get_db().commit()
            assert submit(s,pid).status_code==409
            with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM practice_submissions').fetchone()[0]==1
