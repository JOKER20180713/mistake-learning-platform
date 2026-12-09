"""Embedded photo workflow: synthetic students/images, real local PDF rendering."""
import uuid
from pathlib import Path
import fitz
import pytest
from flask import Flask, request
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from test_student_workspace import app, picture
from test_feedback import question
from server.student_workspace import create_app
from server.learning import run_job


@pytest.mark.parametrize('role,account', [('student', 2), ('teacher', 1)])
def test_mounted_upload_feedback_pdf_and_scope(app, role, account):
    sid = app.config['TEST_DRAFT']['student_id']
    prefix = '/photo-feedback/' + role
    scope = {'valid': True, 'sid': sid}

    def resolve():
        if not scope['valid']:
            return None
        return {'role': role, 'account_id': account, 'student_id': scope['sid'], 'csrf': 'test-csrf'}

    photo = create_app(Path(app.config['DATABASE']).parent, testing=True, portal_resolver=resolve)
    photo.config['MODEL_PROVIDER'] = lambda *args: {'questions': [question()]}
    gateway = Flask('test_portal')
    gateway.wsgi_app = DispatcherMiddleware(gateway.wsgi_app, {prefix: photo})
    client = gateway.test_client()
    client.environ_base.update(HTTP_ORIGIN='http://localhost', HTTP_X_CSRF_TOKEN='test-csrf')
    page = client.get(prefix + '/students/' + sid)
    assert page.status_code == 200
    assert (prefix + '/assets/workspace.js').encode() in page.data
    assert "frame-ancestors 'self'" in page.headers['Content-Security-Policy']
    assert client.get(prefix + '/api/v1/students/not-authorized').status_code == 404
    bad = client.post(prefix + '/api/v1/uploads', data={'title': '合成上传', 'class_id': '1', 'student_id': sid, 'work': (picture(), 'test.png')}, headers={'X-CSRF-Token': 'wrong', 'Idempotency-Key': uuid.uuid4().hex})
    assert bad.status_code == 403
    response = client.post(prefix + '/api/v1/uploads', data={'title': '门户批改合成测试', 'class_id': '1', 'student_id': sid, 'work': (picture(), 'test.png')}, headers={'Idempotency-Key': uuid.uuid4().hex})
    assert response.status_code == 201, response.json
    uid = response.json['data']['id']
    detail = client.get(prefix + '/api/v1/uploads/' + uid).json['data']
    assert detail['student_id'] == sid
    image_url = detail['files'][0]['url']
    assert image_url.startswith(prefix + '/api/v1/')
    assert client.get(image_url).status_code == 200
    response = client.post(prefix + '/api/v1/uploads/' + uid + '/feedback', json={}, headers={'Idempotency-Key': uuid.uuid4().hex})
    assert response.status_code == 202, response.json
    run_job(photo, response.json['data']['job_id'])
    report = client.get(prefix + '/api/v1/uploads/' + uid + '/feedback').json['data']['reports'][0]
    assert report['state'] == 'ready', report.get('error')
    assert report['pdf_url'].startswith(prefix + '/api/v1/')
    pdf = client.get(report['pdf_url'])
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
    with fitz.open(stream=pdf.data, filetype='pdf') as document:
        text = ''.join(page.get_text() for page in document)
        assert '合成学生' in text and '核对结果' in text and '具体说明' in text
    scope['sid'] = 'another-student'
    assert client.get(image_url).status_code == 404
    assert client.get(report['pdf_url']).status_code == 404
    scope['valid'] = False
    assert client.get(image_url).status_code == 401
    assert client.get(report['pdf_url']).status_code == 401
