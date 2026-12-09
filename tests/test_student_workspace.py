"""Student intake / graph scenarios. Synthetic data, no network model calls."""
import hashlib
import io
import json
import uuid
from pathlib import Path
import pytest
from PIL import Image
from scripts.create_student_draft import create_draft
from server.student_workspace import create_app
from server.db import get_db
from server.learning import run_job
from server.knowledge_graph import validate_svg


def picture():
    b=io.BytesIO();Image.new('RGB',(60,80),'white').save(b,format='PNG');b.seek(0);return b

@pytest.fixture
def app(tmp_path,monkeypatch):
    monkeypatch.setattr('server.learning_model.configuration',lambda:('','https://dashscope.aliyuncs.com/compatible-mode/v1','test-model'))
    source=tmp_path/'page.png';source.write_bytes(picture().getvalue())
    directory=tmp_path/'data'
    draft=create_draft(dict(import_key='test',name='合成学生',title='合成材料',subject_label='数学',material_kind='exercise',pages=[dict(path=str(source),printed_page='1',observation='待识别')]),directory)
    setup=dict(organization_name='合成机构',grade_name='合成年级',class_name='合成数学班',subject='数学',student_id=draft['student_id'],teacher_username='teacher',student_username='student')
    (directory/'workspace-setup.json').write_text(json.dumps(setup),encoding='utf-8')
    leaves=[dict(id='sec:'+str(i),title='测试节点'+str(i),children=[]) for i in [1,2]]
    trees=[dict(id='book:8201',title='合成教材',children=[dict(id='ch:1',title='合成章',children=leaves)])]
    graph=dict(subject_id=82,subject_name='数学',granularity='display_leaf',trees=trees,evaluation_nodes=[dict(node_id=l['id'],title=l['title'],path=[dict(id='book:8201',title='合成教材'),dict(id='ch:1',title='合成章'),dict(id=l['id'],title=l['title'])]) for l in leaves])
    graph['graph_version']=hashlib.sha256(json.dumps(graph,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    (directory/'catalog').mkdir();(directory/'catalog/math-visible-graph.json').write_text(json.dumps(graph),encoding='utf-8')
    a=create_app(directory,testing=True);a.config['MODEL_PROVIDER']=lambda *args:{}
    a.config['TEST_DRAFT']=draft;a.config['TEST_GRAPH']=graph
    yield a

def auth(app,who='teacher'):
    creds=json.loads((Path(app.config['DATABASE']).parent/'local-access.json').read_text())[who]
    client=app.test_client();client.environ_base['HTTP_ORIGIN']='http://localhost'
    r=client.post('/api/v1/auth/login',json=creds);assert r.status_code==200,r.json
    client.environ_base['HTTP_X_CSRF_TOKEN']=r.json['data']['csrf_token'];return client

def post(c,path,p,method='POST',key=None):
    return c.open('/api/v1'+path,method=method,json=p,headers={'Idempotency-Key':key or uuid.uuid4().hex})

def content(**kw):
    return dict(number='1',stem='计算 $1+1$。',student_answer='3',reference_answer='',annotations='',answer_state='present',knowledge_points=[],regions=[],has_diagram=False)|kw

def add(app,c,diagram=False):
    uid=app.config['TEST_DRAFT']['material_id'];files=c.get('/api/v1/uploads/'+uid).json['data']['files']
    val=content(has_diagram=diagram,regions=[dict(file_id=files[0]['id'],box=[0,0,1,1])])
    r=post(c,f'/uploads/{uid}/items',dict(content=val));assert r.status_code==201,r.json
    iid=r.json['data']['id']
    if not diagram:assert post(c,'/items/'+iid,dict(version=1,content=val,confirmed=True),'PATCH').status_code==200
    return iid,val

def review(app,c,iid,version=2,**kw):
    payload=dict(version=version,result='incorrect',reason='核对加法',related_node_ids=['sec:1','sec:2'],error_nodes=[dict(node_id='sec:1',evidence='3')],graph_version=app.config['TEST_GRAPH']['graph_version'])|kw
    return post(c,'/items/'+iid+'/reviews',payload)

def job(app,c,kind='review',ids=None):
    r=post(c,'/uploads/'+app.config['TEST_DRAFT']['material_id']+'/jobs',dict(kind=kind,item_ids=ids or []));assert r.status_code==202,r.json
    run_job(app,r.json['data']['id']);return c.get('/api/v1/jobs/'+r.json['data']['id']).json['data']

def test_profile_multiclass_and_owner_scopes(app):
    teacher=auth(app);student=auth(app,'student');sid=app.config['TEST_DRAFT']['student_id'];uid=app.config['TEST_DRAFT']['material_id']
    with app.app_context():
        db=get_db();db.execute("INSERT INTO school_org_classes VALUES(2,1,1,'合成英语班','英语',1)")
        db.execute('INSERT INTO student_memberships VALUES(?,2,1)',(sid,))
        db.execute("INSERT INTO student_profiles(id,school_id,name,class_id) VALUES('other',1,'同班其他学生',1)")
        db.execute("INSERT INTO student_memberships VALUES('other',1,1)")
        db.execute("INSERT INTO learning_uploads(id,student_id,title,class_id,book_id) VALUES('english',?,'英语私有材料',2,'8201')",(sid,));db.commit()
    assert len(student.get('/api/v1/students/'+sid).json['data']['classes'])==2
    assert len(teacher.get('/api/v1/students/'+sid).json['data']['classes'])==1
    assert student.get('/api/v1/students/other').status_code==404
    assert student.get('/api/v1/uploads/english').status_code==200
    assert teacher.get('/api/v1/uploads/english').status_code==404
    url=student.get('/api/v1/uploads/'+uid).json['data']['files'][0]['url']
    assert app.test_client().get(url).status_code==401
    assert teacher.get(url).status_code==200
    assert teacher.get('/api/v1/learning-records?student_id='+sid).status_code==404
    with app.app_context():get_db().execute('DELETE FROM teacher_class_roles');get_db().commit()
    assert teacher.get(url).status_code==404

@pytest.mark.parametrize('related',[['ch:1'],['kp:1'],['sec:999'],[{}]])
def test_graph_rejects_non_display_leaves(app,related):
    c=auth(app);iid,_=add(app,c)
    assert review(app,c,iid,related_node_ids=related,error_nodes=[]).status_code==400
    assert c.get('/api/v1/items/'+iid).json['data']['result'] is None

def test_graph_evidence_versions_dedup_history(app):
    c=auth(app);iid,ct=add(app,c);sid=app.config['TEST_DRAFT']['student_id']
    assert review(app,c,iid,error_nodes=[dict(node_id='sec:1',evidence='made up')]).status_code==400
    assert review(app,c,iid,graph_version='old').status_code==400
    assert review(app,c,iid).status_code==200
    tree=c.get('/api/v1/graph/tree/'+sid).json['data']['root'];assert tree['practice_count']==1 and tree['rate']==0 and not tree['is_weak']
    assert review(app,c,iid,version=2).status_code==412
    assert review(app,c,iid,version=3,result='correct',error_nodes=[]).status_code==200
    d=c.get('/api/v1/items/'+iid).json['data'];assert len(d['history'])==4
    assert d['result']['error_nodes']==[]
    assert review(app,auth(app,'student'),iid,version=4).status_code==403
    assert post(c,'/items/'+iid,dict(version=4,content=ct|{'student_answer':'4'},confirmed=False),'PATCH').status_code==200
    assert c.get('/api/v1/graph/records/'+sid).json['data']['items']==[]

def test_ai_is_pending_and_cannot_overwrite_manual(app):
    c=auth(app);iid,ct=add(app,c);sid=app.config['TEST_DRAFT']['student_id']
    def provider(kind,items):return {x['id']:dict(result='incorrect',evidence='3',wrong_step='相加结果不符',related_node_ids=['sec:1'],error_nodes=[dict(node_id='sec:1',evidence='3')],graph_version=app.config['TEST_GRAPH']['graph_version']) for x in items}
    app.config['MODEL_PROVIDER']=provider
    assert json.loads(job(app,c)['summary'])['saved']==1
    root=c.get('/api/v1/graph/tree/'+sid).json['data']['root'];assert root['ai_count']==1 and root['practice_count']==0 and root['rate'] is None
    assert review(app,c,iid,result='correct',error_nodes=[]).status_code==200
    assert json.loads(job(app,c)['summary'])['stale']==1
    assert c.get('/api/v1/items/'+iid).json['data']['judge_source']=='teacher'

@pytest.mark.parametrize('state',['missing','blank','unclear'])
def test_no_answer_has_no_personal_error(app,state):
    c=auth(app);iid,ct=add(app,c)
    ct.update(student_answer='',answer_state=state)
    assert post(c,'/items/'+iid,dict(version=2,content=ct,confirmed=True),'PATCH').status_code==200
    assert review(app,c,iid,version=3).status_code==400
    assert review(app,c,iid,version=3,result='unanswered' if state=='blank' else 'pending_review',error_nodes=[]).status_code==200
    assert c.get('/api/v1/items/'+iid).json['data']['result']['error_nodes']==[]

@pytest.mark.parametrize('svg',[
    '<svg viewBox="0 0 20 20"><script>alert(1)</script></svg>',
    '<svg viewBox="0 0 20 20"><image href="file:///secret"/></svg>',
    '<svg viewBox="0 0 20 20" onload="x"/>',
    '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///secret">]><svg viewBox="0 0 20 20"/>',
    '<svg viewBox="0 0 NaN 20"/>',
    '<svg viewBox="0 0 20 20"><path fill="url(https://a)"/></svg>',
    '<svg viewBox="0 0 4 5"><text font-size="12">x</text></svg>',
])
def test_svg_active_content_rejected(svg):
    with pytest.raises(ValueError):validate_svg(svg)

def test_figure_confirmation_and_stale_content(app):
    c=auth(app);iid,ct=add(app,c,True)
    assert post(c,'/items/'+iid,dict(version=1,content=ct,confirmed=True),'PATCH').status_code==409
    app.config['MODEL_PROVIDER']=lambda *args:dict(uncertain=False,figures=[dict(svg='<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="20"/></svg>',description='合成圆')])
    assert json.loads(job(app,c,'figures')['summary'])['saved']==1
    d=c.get('/api/v1/items/'+iid).json['data'];assert d['version']==2 and not d['confirmed']
    url=d['figures'][0]['url'];assert app.test_client().get(url).status_code==401;assert c.get(url).status_code==200
    assert post(c,'/items/'+iid+'/figures/confirm',dict(version=2)).status_code==200
    assert post(c,'/items/'+iid,dict(version=2,content=ct,confirmed=True),'PATCH').status_code==200
    changed=ct|{'stem':'修改后的题干'}
    assert post(c,'/items/'+iid,dict(version=3,content=changed,confirmed=True),'PATCH').status_code==409
    assert post(c,'/items/'+iid,dict(version=3,content=changed,confirmed=False),'PATCH').status_code==200
    d=c.get('/api/v1/items/'+iid).json['data'];assert d['figures'][0]['state']=='pending'

def test_worker_rechecks_access_before_saving(app):
    c=auth(app)
    def revoked(kind,files):
        get_db().execute('DELETE FROM teacher_class_roles');get_db().commit();return [content()]
    app.config['MODEL_PROVIDER']=revoked
    r=post(c,'/uploads/'+app.config['TEST_DRAFT']['material_id']+'/jobs',dict(kind='recognize'));assert r.status_code==202
    run_job(app,r.json['data']['id'])
    with app.app_context():assert get_db().execute('SELECT count(*) FROM learning_items').fetchone()[0]==0

def test_explicit_subquestions_keep_shared_conditions_and_answer_boundaries():
    from server.knowledge_graph import split_numbered_parts
    row=content(number='9',stem='共有条件\n(1) 第一问\n(2) 第二问\n(3) 第三问',student_answer='（1）第一答\n（3）第三答')
    parts=split_numbered_parts(row)
    assert [r['number'] for r in parts]==['9(1)','9(2)','9(3)']
    assert all('共有条件' in r['stem'] for r in parts)
    assert parts[1]['answer_state']=='missing' and not parts[1]['student_answer']
    assert parts[2]['student_answer']=='第三答'
    assert split_numbered_parts(row|{'student_answer':'无小问标记的作答'})[0]['number']=='9'

def test_original_diagram_can_be_verified_without_svg(app):
    c=auth(app);iid,ct=add(app,c,True)
    ct.update(diagram_source='original')
    assert post(c,'/items/'+iid,dict(version=1,content=ct|{'regions':[]},confirmed=True),'PATCH').status_code==409
    assert post(c,'/items/'+iid,dict(version=1,content=ct,confirmed=True),'PATCH').status_code==200
    d=c.get('/api/v1/items/'+iid).json['data'];assert d['confirmed'] and not d['figures']
