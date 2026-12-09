"""PDF-01..10: synthetic records, permission boundaries and failure recovery."""
import json
import io
from pathlib import Path
import pytest
from test_student_workspace import app,auth,post,picture
from server.db import get_db
from server.learning import run_job
from server.feedback import normalized_page,generate_record
from server.feedback_document import report_html,summary_rows


def question(**changes):
    return dict(number='1',question_type='solution',question_summary='计算一加一',student_answer='1+1=3',answer_state='present',result='incorrect',reference_answer='$2$',reference_source='ai_derived',evidence='1+1=3',reason='把相加结果写成3，应为2。',solution_steps=['$1+1=2$。'],suggestion='可用两个实物核对。',uncertainty='')|changes


def setup(app):
    app.config['MODEL_PROVIDER']=lambda *a:{'questions':[question()]}
    app.config['FEEDBACK_PDF_RENDERER']=lambda content:b'%PDF-1.4 synthetic'
    c=auth(app);uid=app.config['TEST_DRAFT']['material_id']
    return c,uid


def generate(app,c,uid):
    r=post(c,f'/uploads/{uid}/feedback',{});assert r.status_code==202,r.json
    run_job(app,r.json['data']['job_id'])
    return c.get(f'/api/v1/uploads/{uid}/feedback').json['data']['reports'][0]


def test_photo_only_report_and_authorized_download(app):
    c,uid=setup(app);r=generate(app,c,uid)
    assert r['state']=='ready' and r['content']['questions'][0]['result']=='incorrect'
    assert c.get(f'/api/v1/uploads/{uid}').json['data']['items']==[]
    assert c.get(r['pdf_url']).data.startswith(b'%PDF')
    assert auth(app,'student').get(r['pdf_url']).status_code==200
    assert app.test_client().get(r['pdf_url']).status_code==401
    with app.app_context():get_db().execute('DELETE FROM teacher_class_roles');get_db().commit()
    assert c.get(r['pdf_url']).status_code==404
    assert c.get(f'/api/v1/uploads/{uid}/feedback').status_code==404


def test_upload_student_binding_then_report(app):
    c,old=setup(app);c=auth(app,'student');sid=app.config['TEST_DRAFT']['student_id']
    r=c.post('/api/v1/uploads',data={'title':'上传测试','student_id':'other','class_id':'1','work':(picture(),'paper.png'),'reference':(io.BytesIO(), '')},headers={'Idempotency-Key':'upload-test-001'},content_type='multipart/form-data')
    assert r.status_code==201,r.json
    uid=r.json['data']['id'];assert c.get('/api/v1/uploads/'+uid).json['data']['student_id']==sid
    assert generate(app,c,uid)['state']=='ready'


def test_idempotency_active_task_and_versions(app):
    c,uid=setup(app);url=f'/uploads/{uid}/feedback'
    a=post(c,url,{},key='request-test-001');b=post(c,url,{},key='request-test-001')
    assert a.status_code==b.status_code==202 and a.json['data']==b.json['data']
    assert post(c,url,{}).status_code==409
    assert c.get('/api/v1/feedback/'+a.json['data']['id']+'/pdf').status_code==409
    run_job(app,a.json['data']['job_id']);first=c.get('/api/v1'+url).json['data']['reports'][0]
    run_job(app,a.json['data']['job_id'])
    second=generate(app,c,uid);assert first['id']!=second['id']
    assert len(c.get('/api/v1'+url).json['data']['reports'])==2
    assert c.get(first['pdf_url']).status_code==200


def test_pdf_failure_reuses_ai_record(app):
    c,uid=setup(app);calls=[]
    def model(*a):calls.append(1);return {'questions':[question()]}
    def broken(content):raise RuntimeError('renderer unavailable')
    app.config.update(MODEL_PROVIDER=model,FEEDBACK_PDF_RENDERER=broken)
    failed=generate(app,c,uid)
    assert failed['state']=='pdf_failed' and failed['content']['total']==1 and not failed['pdf_url']
    app.config['FEEDBACK_PDF_RENDERER']=lambda s:b'%PDF repaired'
    assert generate(app,c,uid)['state']=='ready';assert len(calls)==1


@pytest.mark.parametrize('phase',['model','renderer'])
def test_permissions_rechecked_after_external_work(app,phase):
    c,uid=setup(app)
    def revoke():get_db().execute('DELETE FROM teacher_class_roles');get_db().commit()
    if phase=='model':
        def model(*a):revoke();return {'questions':[question()]}
        app.config['MODEL_PROVIDER']=model
    else:
        def renderer(s):revoke();return b'%PDF pending'
        app.config['FEEDBACK_PDF_RENDERER']=renderer
    r=post(c,f'/uploads/{uid}/feedback',{});run_job(app,r.json['data']['job_id'])
    with app.app_context():
        row=get_db().execute('SELECT * FROM feedback_reports').fetchone();assert row['state']!='ready' and row['pdf_name'] is None
        if phase=='model':assert row['content'] is None
    assert not list(Path(app.config['PRIVATE_ROOT']).rglob('*.pdf'))


def test_student_cannot_access_other_students_or_classes(app):
    c,uid=setup(app);c=auth(app,'student');sid=app.config['TEST_DRAFT']['student_id']
    with app.app_context():
        db=get_db();db.execute("INSERT INTO student_profiles(id,school_id,name,class_id) VALUES('other',1,'另一学生',1)")
        db.execute("INSERT INTO student_memberships VALUES('other',1,1)")
        db.execute("INSERT INTO learning_uploads(id,student_id,title,class_id,book_id) VALUES('other-u','other','私有',1,'8201')");db.commit()
    assert post(c,'/uploads/other-u/feedback',{}).status_code==404
    assert c.get('/api/v1/uploads/other-u/feedback').status_code==404
    # Same student's material from a different, unauthorized class is also hidden from the teacher.
    r=generate(app,c,uid)
    with app.app_context():
        db=get_db();db.execute("INSERT INTO school_org_classes VALUES(2,1,1,'其他班','数学',1)")
        db.execute('INSERT INTO student_memberships VALUES(?,2,1)',(sid,))
        db.execute('UPDATE learning_uploads SET class_id=2 WHERE id=?',(uid,));db.commit()
    assert auth(app).get(r['pdf_url']).status_code==404
    assert c.get(r['pdf_url']).status_code==200


@pytest.mark.parametrize('state,expected',[('blank','unanswered'),('missing','pending_review'),('unclear','pending_review')])
def test_no_answer_never_asserts_personal_error(state,expected):
    row=normalized_page({'questions':[question(answer_state=state)]},1)[0]
    assert row['result']==expected and not row['evidence']
    assert '把相加结果写成' not in row['reason']


def test_evidence_and_uncertainty_override_false_certainty():
    for q in [question(evidence='invented'),question(uncertainty='原图模糊')]:
        row=normalized_page({'questions':[q]},1)[0]
        assert row['result']=='pending_review' and not row['reference_answer'] and not row['solution_steps']


def test_self_contradicting_output_cannot_be_presented_as_correct():
    for q in [question(result='correct',reason='学生作答错误，应选A。'),question(solution_steps=['等等，重新核对后结论不同'])]:
        row=normalized_page({'questions':[q]},1)[0]
        assert row['result']=='pending_review' and not row['reference_answer']
        assert '前后不一致' in row['reason']


def test_subparts_inventory_must_match_and_remain_separate(app,monkeypatch,tmp_path):
    path=tmp_path/'p.png';path.write_bytes(picture().getvalue())
    def completion(j,s,u,**kw):
        if '题号清单' in s:return {'questions':[{'number':'9','parts':['1','2','3']}]}
        return {'questions':[question(number=f'9（{i}）') for i in range(1,4)]}
    monkeypatch.setattr('server.learning_model.completion',completion)
    with app.app_context():r=generate_record({'id':'test'},[dict(role='work',path=path)],None)
    assert [q['number'] for q in r['questions']]==['9(1)','9(2)','9(3)']


def test_optional_null_fields_are_empty_not_schema_failure():
    r=normalized_page({'questions':[question(result='correct',evidence=None,uncertainty=None,suggestion=None,solution_steps=None)]},1)[0]
    assert r['uncertainty']=='' and r['evidence']=='' and r['solution_steps']==[]
    assert normalized_page({'questions':[question(number=6)]},1)[0]['number']=='6'


def test_model_retry_resumes_completed_questions(app,monkeypatch):
    c,uid=setup(app);app.config.pop('MODEL_PROVIDER');calls=[];failing=[True]
    monkeypatch.setattr('server.learning_model.model_ready',lambda:True)
    def completion(j,s,u,**kw):
        if '题号清单' in s:calls.append('outline');return {'questions':[{'number':'1','parts':[]},{'number':'2','parts':[]}]}
        number='1' if '["1"]' in u[-1]['text'] else '2';calls.append(number)
        if number=='2' and failing[0]:raise ValueError('合成临时故障')
        return {'questions':[question(number=number)]}
    monkeypatch.setattr('server.learning_model.completion',completion)
    assert generate(app,c,uid)['state']=='failed'
    failing[0]=False
    r=generate(app,c,uid);assert r['state']=='ready' and r['content']['total']==2
    assert calls==['outline','1','2','2']


@pytest.mark.parametrize('raw',[{}, {'questions':[]},{'questions':[question(),question()]},{'questions':[question(solution_steps=[])]}])
def test_missing_unreadable_or_incomplete_result_rejected(raw):
    with pytest.raises(ValueError):normalized_page(raw,1)


def test_record_has_no_student_identity_in_model_messages(app,monkeypatch,tmp_path):
    path=tmp_path/'photo.png';path.write_bytes(picture().getvalue());calls=[]
    def completion(j,s,u,**kw):
        calls.append((s,u))
        return {'questions':[{'number':'1','parts':[]}]} if '题号清单' in s else {'questions':[question()]}
    monkeypatch.setattr('server.learning_model.completion',completion)
    with app.app_context():
        data=generate_record({'id':'synthetic'},[dict(role='work',path=path),dict(role='work',path=path)],None)
    content=json.dumps(calls,ensure_ascii=False)
    assert all(v not in content for v in ['合成学生','合成机构','student_id','teacher','password',str(path)])
    assert [q['number'] for q in data['questions']]==['第1页·1','第2页·1']


def test_html_matches_table_details_contract_and_escapes():
    rows=normalized_page({'questions':[question(number='1',result='correct',reference_answer='B',question_type='choice'),question(number='2',result='correct',reference_answer='C',question_type='choice'),question(number='3',student_answer='<script>alert(1)</script>',evidence='<script>',reason='<img src=x>') ,question(number='4',answer_state='blank'),question(number='5',answer_state='unclear')]},1)
    summaries=summary_rows(rows);assert summaries[0]['number']=='1—2' and 'B、C' in summaries[0]['html']
    h=report_html({'questions':rows},{'student':'合成学生','grade':'年级','class_name':'班级','organization':'机构','title':'材料'},'2026-12-08 00:00:00')
    assert h.index('批改速查表')<h.index('错题详解与未完成题指导')<h.index('待确认事项</h2>')
    assert '第 1 题｜正确' not in h and '第 3 题｜错误' in h and '第 4 题｜未完成' in h
    assert '解题提示' in h and '正确解法' in h and '订正提醒' in h
    assert '<script>alert(1)</script>' not in h and '&lt;script&gt;' in h and '<img src=x>' not in h


def test_all_correct_has_no_invented_details():
    rows=normalized_page({'questions':[question(result='correct')]},1)
    h=report_html({'questions':rows},dict(student='学生',grade='',class_name='',organization='',title='合成'), '2026-12-08 00:00:00')
    assert '本次没有需要展开的错题' in h and 'class="question-feedback"' not in h


@pytest.mark.parametrize('finish',['stop','length',None])
def test_stream_requires_complete_json_and_records_usage(app,monkeypatch,finish):
    from types import SimpleNamespace as NS
    from server import learning_model
    c,uid=setup(app);j=post(c,f'/uploads/{uid}/feedback',{}).json['data']['job_id']
    closed=[]
    class Stream:
        def __iter__(self):
            yield NS(usage=None,choices=[NS(delta=NS(content='{"questions":'),finish_reason=None)])
            yield NS(usage=None,choices=[NS(delta=NS(content='[]}'),finish_reason=finish)])
            yield NS(usage=NS(prompt_tokens=12,completion_tokens=8),choices=[])
        def close(self):closed.append('stream')
    class Client:
        def __init__(self,**kw):self.chat=NS(completions=NS(create=self.create))
        def create(self,**kw):assert kw['stream'] and kw['response_format']['type']=='json_object';return Stream()
        def close(self):closed.append('client')
    monkeypatch.setattr(learning_model,'OpenAI',Client)
    monkeypatch.setattr(learning_model,'configuration',lambda:('synthetic','https://dashscope.aliyuncs.com/compatible-mode/v1','test'))
    with app.app_context():
        if finish=='stop':assert learning_model.completion(j,'JSON',[],streaming=True)=={'questions':[]}
        else:
            with pytest.raises(ValueError):learning_model.completion(j,'JSON',[],streaming=True)
        row=get_db().execute('SELECT input_tokens,output_tokens FROM learning_model_calls').fetchone();assert tuple(row)==(12,8)
    assert closed==['stream','client']


def test_prior_calls_do_not_block_new_request(app,monkeypatch):
    from types import SimpleNamespace as NS
    from server import learning_model
    c,uid=setup(app);jid=post(c,f'/uploads/{uid}/feedback',{}).json['data']['job_id']
    requests=[]
    class Client:
        def __init__(self,**kw):self.chat=NS(completions=NS(create=self.create))
        def create(self,**kw):
            requests.append(kw)
            return NS(usage=NS(prompt_tokens=12,completion_tokens=8),choices=[NS(finish_reason='stop',message=NS(content='{"questions":[]}'))])
        def close(self):pass
    monkeypatch.setattr(learning_model,'OpenAI',Client)
    monkeypatch.setattr(learning_model,'configuration',lambda:('synthetic','https://dashscope.aliyuncs.com/compatible-mode/v1','test'))
    with app.app_context():
        db=get_db();db.executemany('INSERT INTO learning_model_calls(model,job_id) VALUES(?,?)',[('test',jid)]*30);db.commit()
        assert learning_model.completion(jid,'JSON',[])=={'questions':[]}
        assert len(requests)==1
        assert db.execute('SELECT COUNT(*) FROM learning_model_calls').fetchone()[0]==31
        assert tuple(db.execute('SELECT input_tokens,output_tokens FROM learning_model_calls ORDER BY id DESC LIMIT 1').fetchone())==(12,8)


@pytest.mark.parametrize('still_invalid',[False,True])
def test_resume_refetches_only_invalid_cached_group(app,monkeypatch,tmp_path,still_invalid):
    from server.feedback import PROMPT_VERSION
    photo=tmp_path/'photo.png';photo.write_bytes(picture().getvalue());calls=[]
    good={'questions':[question(number='1')]};bad={'questions':[{'number':'2'},'error_message']}
    checkpoint={'prompt_version':PROMPT_VERSION,'pages':{'1':{'groups':[{'number':'1','parts':[]},{'number':'2','parts':[]}],'raw':{'1':good,'2':bad}}}}
    def model(*args,**kw):
        calls.append(args)
        return bad if still_invalid else {'questions':[question(number='2')]}
    monkeypatch.setattr('server.learning_model.completion',model)
    with app.app_context():
        if still_invalid:
            with pytest.raises(ValueError):generate_record({'id':'synthetic','input':json.dumps(checkpoint)},[dict(role='work',path=photo)],None)
        else:
            record=generate_record({'id':'synthetic','input':json.dumps(checkpoint)},[dict(role='work',path=photo)],None)
            assert [q['number'] for q in record['questions']]==['1','2']
    assert len(calls)==1
