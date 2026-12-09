import io,json,uuid,ast,hashlib
from pathlib import Path
import pytest
from PIL import Image
from test_identity import app,seeded,login
from server.db import get_db
from server.learning import run_job,normalize_result
from server.learning_store import dumps

def auth(app,role='student',name='student_a1'):
    c=app.test_client();me=login(c,role,name)
    c.environ_base['HTTP_ORIGIN']='http://localhost';c.environ_base['HTTP_X_CSRF_TOKEN']=me['csrf_token']
    return c
def post(c,path,data,key=None,method='POST'):
    return c.open('/api/v1'+path,method=method,json=data,headers={'Idempotency-Key':key or uuid.uuid4().hex})
def image():
    b=io.BytesIO();Image.new('RGB',(200,300),'white').save(b,format='PNG');b.seek(0);return b
def upload(c):
    r=c.post('/api/v1/uploads',data={'title':'多题练习','work':(image(),'../../bad.png')},headers={'Idempotency-Key':uuid.uuid4().hex});assert r.status_code==201,r.json
    return r.json['data']['id']
def content(**kwargs):return dict(number='1',stem='掷一枚均匀骰子，出现1点的概率？',student_answer='1/6',reference_answer='',annotations='',answer_state='present',knowledge_points=['概率'],regions=[],**kwargs)
def add(c,up,cnt=None):
    cnt=cnt or content();r=post(c,f'/uploads/{up}/items',{'content':cnt});assert r.status_code==201,r.json
    iid=r.json['data']['id'];r=post(c,'/items/'+iid,{'version':1,'content':cnt,'confirmed':True},method='PATCH');assert r.status_code==200,r.json
    return iid
def job(c,up,kind='review'):
    r=post(c,f'/uploads/{up}/jobs',{'kind':kind,'item_ids':[]});assert r.status_code==202,r.json;return r.json['data']['id']
def review(c,iid,result='incorrect',version=2):return post(c,f'/items/{iid}/reviews',{'version':version,'result':result,'reason':'依据原作答核对','knowledge_points':['概率'],'wrong_step':'','evidence':'','suggestion':'重新核对概率分母'})

def test_upload_reuse_hashes():
    root=Path(__file__).parents[1];records=json.loads((root/'server/legacy/review-reuse-manifest.json').read_text(encoding='utf-8'))
    for r in records:
        path=root/r['target'];s=path.read_text(encoding='utf-8')
        if r.get('mode')=='byte-copy':actual=path.read_bytes()
        elif path.suffix=='.py':
            lines=s.splitlines(keepends=True);n=next(n for n in ast.parse(s).body if isinstance(n,ast.FunctionDef) and n.name==r['function']);actual=''.join(lines[n.lineno-1:n.end_lineno]).rstrip('\r\n').encode()
        else:
            begin=s.index('function '+r['function']+'(');actual=s[begin:s.index('\n}',begin)+2].encode()
        assert hashlib.sha256(actual).hexdigest()==r['sha256'],r['target']

def test_upload_private_paths_and_reject_fake(app):
    c=auth(app);up=upload(c);detail=c.get('/api/v1/uploads/'+up).json['data'];url=detail['files'][0]['url']
    assert c.get(url).data.startswith(b'\x89PNG')
    for role,name in [('student','student_a2'),('teacher','teacher_other'),('teacher','teacher_b')]:
        other=auth(app,role,name);assert other.get(url).status_code==404;assert other.get('/api/v1/uploads/'+up).status_code==404
    assert auth(app,'teacher','teacher_a').get(url).status_code==200
    assert app.test_client().get(url).status_code==401
    r=c.post('/api/v1/uploads',data={'work':(io.BytesIO(b'<svg>bad</svg>'),'a.png')},headers={'Idempotency-Key':uuid.uuid4().hex});assert r.status_code==415

def test_versions_idempotence_history_and_counts(app):
    c=auth(app);up=upload(c);iid=add(c,up)
    key=uuid.uuid4().hex;p={'version':2,'result':'incorrect','reason':'核对','knowledge_points':['概率']}
    assert post(c,f'/items/{iid}/reviews',p,key).status_code==200
    assert post(c,f'/items/{iid}/reviews',p,key).status_code==200
    assert post(c,f'/items/{iid}/reviews',{**p,'result':'correct'},key).status_code==409
    assert review(c,iid,'correct',2).status_code==412
    assert review(c,iid,'correct',3).status_code==200
    d=c.get('/api/v1/learning-records').json['data'];assert d['knowledge'][0]['total']==1;assert d['knowledge'][0]['correct']==1
    assert len(c.get('/api/v1/items/'+iid).json['data']['history'])==4
    cnt=content();cnt['student_answer']='1/5';assert post(c,'/items/'+iid,{'version':4,'content':cnt,'confirmed':False},method='PATCH').status_code==200
    assert c.get('/api/v1/learning-records').json['data']['knowledge']==[]

@pytest.mark.parametrize('state',['missing','unclear','blank'])
def test_no_answer_never_personal_error(app,state):
    c=auth(app);up=upload(c);cnt=content();cnt.update(student_answer='',answer_state=state);iid=add(c,up,cnt)
    assert review(c,iid).status_code==400
    r=normalize_result({'result':'incorrect','wrong_step':'错误','evidence':'乱猜','suggestion':'练习','knowledge_points':['概率']},cnt)
    assert r['wrong_step']==r['evidence']==''
    assert r['result']==('unanswered' if state=='blank' else 'pending_review')

def test_ai_job_stale_manual_priority_and_reference_counts(app):
    c=auth(app);up=upload(c);iid=add(c,up)
    app.config['MODEL_PROVIDER']=lambda kind,items:{a['id']:{'result':'correct','knowledge_points':['概率']} for a in items}
    jid=job(c,up);run_job(app,jid)
    k=c.get('/api/v1/learning-records').json['data']['knowledge'][0];assert k['total']==0 and k['ai']==1
    jid=job(c,up);assert review(c,iid).status_code==200;run_job(app,jid)
    d=c.get('/api/v1/items/'+iid).json['data'];assert d['judge_source']=='student_self' and d['result']['result']=='incorrect'
    assert any(h['kind']=='ai_suggestion_superseded' for h in d['history'])
    teacher=auth(app,'teacher','teacher_a');assert review(teacher,iid,'correct',3).status_code==200
    assert review(c,iid,'incorrect',4).status_code==403

def test_ocr_queue_failure_and_manual_fallback(app):
    c=auth(app);up=upload(c);app.config['MODEL_PROVIDER']=lambda kind,files:[content()]
    jid=job(c,up,'recognize');assert post(c,f'/uploads/{up}/jobs',{'kind':'recognize'}).status_code==409
    run_job(app,jid);d=c.get('/api/v1/uploads/'+up).json['data'];assert len(d['items'])==1 and not d['items'][0]['confirmed']
    up2=upload(c)
    def broken(*args):raise RuntimeError('provider failed secret omitted')
    app.config['MODEL_PROVIDER']=broken;jid=job(c,up2,'recognize');run_job(app,jid)
    d=c.get('/api/v1/jobs/'+jid).json['data'];assert d['state']=='failed' and 'secret' not in d['error'];add(c,up2)

def test_ocr_revoked_during_call_and_unconfirmed_review(app):
    c=auth(app);up=upload(c)
    def revoked(kind,files):
        get_db().execute("UPDATE identity_accounts SET status='disabled' WHERE student_id=101");get_db().commit();return [content()]
    app.config['MODEL_PROVIDER']=revoked;jid=job(c,up,'recognize');run_job(app,jid)
    with app.app_context():assert get_db().execute('SELECT COUNT(*) FROM learning_items WHERE upload_id=?',(up,)).fetchone()[0]==0

def test_model_boxes_and_bad_box_rejection(app):
    from server.learning_model import normalize_regions
    assert normalize_regions([{'file_id':'a','box':[100,200,900,400]}],{'a'})==[{'file_id':'a','box':[.1,.2,.9,.4]}]
    assert normalize_regions([{'file_id':'b','box':[0,0,1,1]},{'file_id':'a','box':[0,0,float('nan'),1]}],{'a'})==[]
    c=auth(app);up=upload(c);cnt=content();cnt['regions']=[{'file_id':'other','box':[0,0,1,1]}]
    assert post(c,f'/uploads/{up}/items',{'content':cnt}).status_code==400

def test_split_merge_retain_provenance_and_new_ai_for_changed_content(app):
    c=auth(app);up=upload(c);iid=add(c,up);assert review(c,iid).status_code==200
    cnt=content();cnt['student_answer']='1/5'
    assert post(c,'/items/'+iid,{'content':cnt,'confirmed':True,'version':3},method='PATCH').status_code==200
    app.config['MODEL_PROVIDER']=lambda kind,items:{a['id']:{'result':'incorrect','evidence':'1/5','knowledge_points':['概率']} for a in items}
    run_job(app,job(c,up));assert c.get('/api/v1/items/'+iid).json['data']['judge_source']=='model_suggestion'
    r=post(c,f'/items/{iid}/restructure',{'version':4,'contents':[cnt,{**cnt,'number':'2'}]});assert r.status_code==200
    ids=r.json['data']['ids'];d=c.get('/api/v1/uploads/'+up).json['data'];assert len(d['items'])==2 and not any(i['confirmed'] for i in d['items'])
    assert c.get('/api/v1/learning-records').json['data']['knowledge']==[]
    r=post(c,f'/items/{ids[0]}/restructure',{'version':1,'other_id':ids[1],'other_version':1,'contents':[cnt]});assert r.status_code==200
    new=c.get('/api/v1/items/'+r.json['data']['ids'][0]).json['data'];h=next(h for h in new['history'] if h['kind']=='restructured_from');assert len(h['snapshot']['parents'])==2

def seed_bank(app):
    with app.app_context():
        for qid,school in [('q1',1),('q2',1),('q3',2)]:
            q={'id':qid,'qid':qid,'stem':'独立测试题目','options':[],'knowledge_tags':['概率'],'source_label':'测试替身'};get_db().execute('INSERT INTO learning_bank VALUES(?,?,?)',(qid,school,dumps(q)))
        get_db().commit()

def test_practice_atomic_permission_revisions_rounds(app,monkeypatch):
    seed_bank(app);t=auth(app,'teacher','teacher_a');s=auth(app);other=auth(app,'student','student_a2')
    payload={'title':'概率练习','question_ids':['q1','q2'],'student_ids':[101,201]}
    assert post(t,'/practice-sets',payload).status_code==404;assert t.get('/api/v1/practice-sets').json['data']['items']==[]
    payload['student_ids']=[101];key=uuid.uuid4().hex;r=post(t,'/practice-sets',payload,key);assert r.status_code==201,r.json;pid=r.json['data']['id'];assert post(t,'/practice-sets',payload,key).json['data']['id']==pid
    assert other.get('/api/v1/practice-sets/'+pid).status_code==404
    assert other.get('/api/v1/practice-sets/'+pid+'/file').status_code==404
    assert len(t.get('/api/v1/questions').json['data']['items'])==2
    items=[{'item_id':q,'answer':'A','result':'incorrect','revision':0} for q in ['q1','q2']]
    assert post(s,f'/practice-sets/{pid}/submissions',{'items':items,'reason':'首次作答','round':1}).status_code==200
    assert post(s,f'/practice-sets/{pid}/submissions',{'items':items,'reason':'旧版本'}).status_code==412
    assert post(t,f'/practice-sets/{pid}/reviews',{'student_id':101,'item_id':'q1','revision':1,'result':'correct','reason':'核对答案','round':1}).status_code==200
    assert s.get('/api/v1/learning-records').json['data']['knowledge'][0]['total']==2
    detail=s.get('/api/v1/practice-sets/'+pid).json['data'];a=next(x for x in detail['answers'] if x['item_id']=='q1');assert len(a['history'])==2
    assert post(s,f'/practice-sets/{pid}/submissions',{'items':items,'reason':'再练一次','round':2}).status_code==200
    assert s.get('/api/v1/learning-records').json['data']['knowledge'][0]['total']==4
    def renderer(title,questions,practice_id=None):
        assert practice_id==pid
        assert len(questions)==2
        return b'%PDF-test'
    monkeypatch.setattr('server.practice_pdf.render_pdf',renderer)
    assert s.get('/api/v1/practice-sets/'+pid+'/file').data.startswith(b'%PDF')
