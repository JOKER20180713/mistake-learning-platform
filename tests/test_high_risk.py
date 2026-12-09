"""RISK-C/T/A: real SQLite and filesystem, synthetic images, no paid model calls."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from pathlib import Path
import sqlite3
import pytest
from test_student_workspace import app, auth, post, picture
from test_feedback import setup, question, generate
from server.db import get_db
from server.learning import run_job


def counts(app):
    with app.app_context():
        db=get_db()
        return {t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in
                ['learning_uploads','learning_files','learning_requests','learning_jobs','feedback_reports']}


def upload_request(c, key):
    return c.post('/api/v1/uploads',data={'title':'事务故障注入','class_id':'1',
        'work':[(picture(),'one.png'),(picture(),'two.png')]},
        headers={'Idempotency-Key':key},content_type='multipart/form-data')


@pytest.mark.parametrize('partial',[False,True])
def test_transaction_upload_write_failure_leaves_no_orphans(app,monkeypatch,partial):
    c=auth(app,'student');root=Path(app.config['PRIVATE_ROOT'])
    before_files={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()};before=counts(app)
    original=Path.write_bytes; calls=[]
    def fail_second(path,body):
        if path.parent==root:
            calls.append(path)
            if len(calls)==2:
                if partial:original(path,body[:10])
                raise OSError('synthetic disk write failure')
        return original(path,body)
    monkeypatch.setattr(Path,'write_bytes',fail_second)
    response=upload_request(c,'disk-failure-001')
    assert response.status_code==500
    assert counts(app)==before
    after={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert after==before_files, 'failed upload left orphan files'


def test_transaction_database_failure_rolls_back_files_and_rows(app):
    c=auth(app,'student');root=Path(app.config['PRIVATE_ROOT'])
    before=set(root.rglob('*'));snapshot=counts(app)
    with app.app_context():
        db=get_db();db.execute("CREATE TRIGGER injected_file_failure AFTER INSERT ON learning_files BEGIN SELECT RAISE(ABORT,'synthetic database failure'); END");db.commit()
    response=upload_request(c,'db-failure-001')
    assert response.status_code==500
    assert counts(app)==snapshot
    assert set(root.rglob('*'))==before


def test_transaction_pdf_registration_failure_cleans_file(app):
    c,uid=setup(app)
    with app.app_context():
        db=get_db();db.execute("CREATE TRIGGER injected_pdf_failure BEFORE UPDATE OF state ON feedback_reports WHEN NEW.state='ready' BEGIN SELECT RAISE(ABORT,'synthetic report failure'); END");db.commit()
    report=generate(app,c,uid)
    assert report['state']=='pdf_failed' and report['content']['total']==1 and report['pdf_url'] is None
    assert not list(Path(app.config['PRIVATE_ROOT']).rglob('*.pdf'))
    with app.app_context():assert get_db().execute('SELECT pdf_name FROM feedback_reports').fetchone()[0] is None


@pytest.mark.parametrize('same_key',[True,False])
def test_concurrency_feedback_submission_is_single_task(app,same_key):
    _,uid=setup(app);clients=[auth(app,'student') for _ in range(4)];barrier=Barrier(4)
    def submit(i):
        barrier.wait(timeout=10)
        return post(clients[i],f'/uploads/{uid}/feedback',{},key='parallel-key-'+('same' if same_key else str(i)))
    with ThreadPoolExecutor(max_workers=4) as pool:responses=list(pool.map(submit,range(4)))
    codes=sorted(r.status_code for r in responses)
    assert codes==([202]*4 if same_key else [202,409,409,409]),codes
    accepted=[r.json['data'] for r in responses if r.status_code==202]
    assert len({r['job_id'] for r in accepted})==1
    result=counts(app);assert result['learning_jobs']==result['feedback_reports']==1
    assert result['learning_requests']==1


def test_concurrency_worker_claim_calls_model_once(app):
    c,uid=setup(app);calls=[];lock=Lock()
    def model(*args):
        with lock:calls.append(1)
        return {'questions':[question()]}
    app.config['MODEL_PROVIDER']=model
    jid=post(c,f'/uploads/{uid}/feedback',{}).json['data']['job_id'];barrier=Barrier(4)
    def execute(_):
        barrier.wait(timeout=10);run_job(app,jid)
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(execute,range(4)))
    assert calls==[1]
    with app.app_context():
        assert get_db().execute('SELECT state FROM learning_jobs WHERE id=?',(jid,)).fetchone()[0]=='succeeded'
        assert get_db().execute("SELECT COUNT(*) FROM feedback_reports WHERE state='ready'").fetchone()[0]==1


def test_authz_file_pdf_and_grant_revocation(app):
    teacher,uid=setup(app);student=auth(app,'student');report=generate(app,teacher,uid)
    image=student.get('/api/v1/uploads/'+uid).json['data']['files'][0]['url']
    for url in [image,report['pdf_url']]:
        assert student.get(url).status_code==200
        assert teacher.get(url).status_code==200
        assert app.test_client().get(url).status_code==401
    with app.app_context():get_db().execute('DELETE FROM teacher_class_roles');get_db().commit()
    for url in [image,report['pdf_url']]:
        assert teacher.get(url).status_code==404
        assert student.get(url).status_code==200
