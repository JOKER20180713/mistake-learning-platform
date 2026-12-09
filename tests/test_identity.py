import ast
import hashlib
import json
import time
from pathlib import Path
import pytest
from server.application import create_app, COOKIE, digest
from server.db import get_db
from server.legacy import authteachers


@pytest.fixture(scope='session')
def seeded(tmp_path_factory):
    root = tmp_path_factory.mktemp('identity-seed')
    create_app(root,True)
    return root


@pytest.fixture
def app(tmp_path, seeded):
    import shutil
    shutil.copytree(seeded,tmp_path,dirs_exist_ok=True)
    return create_app(tmp_path,True)


@pytest.fixture
def client(app):
    return app.test_client()


def login(client,role='student',username='student_a1'):
    password = 'TeacherDemo123!' if role=='teacher' else 'StudentDemo123!'
    response=client.post('/api/v1/auth/login',json={'role':role,'username':username,'password':password},headers={'Origin':'http://localhost'})
    assert response.status_code==200
    return response.get_json()['data']


def test_reused_functions_and_assets_unchanged():
    root=Path(__file__).parents[1]
    manifest=json.loads((root/'server/legacy/reuse-manifest.json').read_text(encoding='utf-8'))
    for record in manifest:
        path=root/record['target']
        if record['mode'] in ('byte-copy','replacement-generated') or 'unchanged extraction' in record['mode']:
            assert hashlib.sha256(path.read_bytes()).hexdigest()==record['sha256']
        if record['mode']=='function-extraction':
            text=path.read_text(encoding='utf-8')
            lines=text.splitlines(keepends=True)
            nodes={n.name:n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef)}
            for fn in record['functions']:
                n=nodes[fn['name']]
                begin=min([n.lineno]+[d.lineno for d in n.decorator_list])
                segment=''.join(lines[begin-1:n.end_lineno])
                assert hashlib.sha256(segment.encode()).hexdigest()==fn['sha256'],fn['name']


@pytest.mark.parametrize('role,name',[('teacher','teacher_a'),('teacher','teacher_other'),('teacher','teacher_b'),('student','student_a1'),('student','student_a2'),('student','student_other'),('student','student_b1')])
def test_original_account_login_and_me(client,role,name):
    data=login(client,role,name)
    assert data['user']['username']==name
    assert data['user']['role']==role
    assert client.get('/api/v1/auth/me').get_json()['data']['user']==data['user']
    assert not {'token','refresh_token','password_hash','student_bind_key'} & data.keys()


def test_cookie_and_response_security(client):
    response=client.post('/api/v1/auth/login',json={'role':'student','username':'student_a1','password':'StudentDemo123!'},headers={'Origin':'http://localhost'})
    cookie=response.headers['Set-Cookie']
    assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie
    assert 'Secure' not in cookie  # Explicit loopback HTTP only.
    assert response.headers['Cache-Control']=='no-store'
    assert 'frame-ancestors' in response.headers['Content-Security-Policy']
    assert 'token' not in response.get_json()['data']['user']


def test_https_cookie_secure(client):
    response=client.post('/api/v1/auth/login',base_url='https://localhost',json={'role':'teacher','username':'teacher_a','password':'TeacherDemo123!'},headers={'Origin':'https://localhost'})
    assert response.status_code==200 and 'Secure' in response.headers['Set-Cookie']


@pytest.mark.parametrize('path',['/api/v1/students/101','/api/v1/classes','/api/v1/materials','/api/v1/materials/101/image','/api/v1/materials/101/file'])
def test_anonymous_blocked(client,path):
    response=client.get(path)
    assert response.status_code==401 and response.get_json()['data'] is None


def test_student_own_profile_and_files(client):
    login(client)
    assert client.get('/api/v1/students/101').get_json()['data']['id']==101
    assert client.get('/api/v1/materials/101/image').data.startswith(b'\x89PNG')
    response=client.get('/api/v1/materials/101/file')
    assert response.status_code==200 and 'attachment' in response.headers['Content-Disposition']


@pytest.mark.parametrize('sid',[102,103,201,999])
@pytest.mark.parametrize('suffix',['profile','image','file'])
def test_student_peer_cross_class_and_cross_school_blocked(client,sid,suffix):
    login(client)
    path=f'/api/v1/students/{sid}' if suffix=='profile' else f'/api/v1/materials/{sid}/{suffix}'
    response=client.get(path)
    assert response.status_code==404
    assert response.get_json()['code']=='RESOURCE_NOT_FOUND'
    assert response.get_json()['data'] is None


def test_teacher_reuses_class_relationship(client):
    login(client,'teacher','teacher_a')
    assert [x['id'] for x in client.get('/api/v1/classes').get_json()['data']['items']]==[11]
    assert [x['id'] for x in client.get('/api/v1/classes/11/students').get_json()['data']['items']]==[101,102]
    assert client.get('/api/v1/students/102').status_code==200
    assert client.get('/api/v1/materials/102/file').status_code==200


@pytest.mark.parametrize('path',['/api/v1/classes/12/students','/api/v1/classes/21/students','/api/v1/students/103','/api/v1/students/201','/api/v1/materials/103/image','/api/v1/materials/201/file'])
def test_teacher_cannot_access_unassigned_or_other_school(client,path):
    login(client,'teacher','teacher_a')
    assert client.get(path).status_code==404


def test_role_spoof_does_not_grant_access(client):
    login(client)
    assert client.get('/api/v1/classes',headers={'X-Role':'teacher','X-Student-Id':'201'}).status_code==403
    assert client.get('/api/v1/classes/11/students').status_code==403
    assert client.get('/api/v1/materials?student_id=102').status_code==404


@pytest.mark.parametrize('role,name,visible',[('student','student_a1',[101]),('teacher','teacher_a',[101,102]),('teacher','teacher_other',[103]),('teacher','teacher_b',[201])])
def test_search_filters_before_count_and_pagination(client,role,name,visible):
    login(client,role,name)
    data=client.get('/api/v1/materials').get_json()['data']
    assert [x['id'] for x in data['items']]==visible and data['total']==len(visible)
    data=client.get('/api/v1/materials?q=仅属于student_b1').get_json()['data']
    assert data['total']==(1 if name=='teacher_b' else 0)
    page=client.get('/api/v1/materials?page_size=1&page=2').get_json()['data']
    assert len(page['items'])==(1 if len(visible)>1 else 0)


def test_sql_injection_is_literal_search(client):
    login(client)
    assert client.get('/api/v1/materials',query_string={'q':"' OR 1=1 --"}).get_json()['data']['total']==0


@pytest.mark.parametrize('query',['page_size=101','page=0','page=oops','unknown=1','q='+'x'*101])
def test_query_boundaries(client,query):
    login(client)
    assert client.get('/api/v1/materials?'+query).status_code==400


def test_logout_revokes_replayed_cookie(client):
    data=login(client)
    old=client.get_cookie(COOKIE).value
    response=client.post('/api/v1/auth/logout',json={},headers={'Origin':'http://localhost','X-CSRF-Token':data['csrf_token']})
    assert response.status_code==200
    client.set_cookie(COOKIE,old)
    assert client.get('/api/v1/auth/me').status_code==401
    assert client.get('/api/v1/materials/101/file').status_code==401


def test_new_login_replaces_old_session(client):
    login(client)
    old=client.get_cookie(COOKIE).value
    login(client)
    assert client.get_cookie(COOKIE).value!=old
    client.set_cookie(COOKIE,old)
    assert client.get('/api/v1/auth/me').status_code==401


@pytest.mark.parametrize('mutation',[
    "UPDATE identity_accounts SET status='disabled' WHERE account_key='student_a1'",
    "UPDATE identity_accounts SET password_hash='changed' WHERE account_key='student_a1'",
    "UPDATE student_profiles SET active=0 WHERE id=101",
    "UPDATE school_org_schools SET active=0 WHERE id=1",
    "UPDATE student_profiles SET class_id=21 WHERE id=101",
    "UPDATE local_sessions SET expires_at=0",
])
def test_student_session_rechecks_database(client,app,mutation):
    login(client)
    with app.app_context():
        get_db().execute(mutation);get_db().commit()
    assert client.get('/api/v1/auth/me').status_code==401


def test_teacher_binding_revocation(client,app):
    login(client,'teacher','teacher_a')
    with app.app_context():
        get_db().execute('DELETE FROM teacher_class_roles WHERE teacher_id=1');get_db().commit()
    assert client.get('/api/v1/auth/me').status_code==200
    assert client.get('/api/v1/classes').get_json()['data']['items']==[]
    assert client.get('/api/v1/students/101').status_code==404
    assert client.get('/api/v1/materials/101/image').status_code==404
    assert client.get('/api/v1/materials').get_json()['data']['total']==0


def test_teacher_disabled_and_wrong_school_binding(client,app):
    login(client,'teacher','teacher_a')
    with app.app_context():
        get_db().execute('INSERT INTO teacher_class_roles(teacher_id,class_id) VALUES(1,21)');get_db().commit()
    assert client.get('/api/v1/classes/21/students').status_code==404
    with app.app_context():
        get_db().execute('UPDATE teacher_profiles SET active=0 WHERE id=1');get_db().commit()
    assert client.get('/api/v1/auth/me').status_code==401


def test_csrf_and_cross_origin(client):
    credentials={'role':'student','username':'student_a1','password':'StudentDemo123!'}
    assert client.post('/api/v1/auth/login',json=credentials,headers={'Origin':'https://attacker.example'}).status_code==403
    assert client.post('/api/v1/auth/login',json=credentials).status_code==403
    data=login(client)
    assert client.post('/api/v1/auth/logout',json={},headers={'Origin':'http://localhost'}).status_code==403
    assert client.post('/api/v1/auth/logout',json={},headers={'Origin':'https://attacker.example','X-CSRF-Token':data['csrf_token']}).status_code==403
    assert client.get('/api/v1/auth/me').status_code==200


def test_fake_tampered_and_expired_tokens_rejected(client,app):
    login(client)
    token=client.get_cookie(COOKIE).value
    client.set_cookie(COOKIE,token[:-12]+'xxxxxxxxxxxx')
    assert client.get('/api/v1/auth/me').status_code==401
    with app.app_context():
        fabricated=authteachers.create_jwt({'typ':'access','uid':1,'role':'teacher'},3600)
        expired=authteachers.create_jwt({'typ':'access','uid':1,'role':'teacher'},-1)
    for t in (fabricated,expired):
        client.set_cookie(COOKIE,t)
        assert client.get('/api/v1/auth/me').status_code==401


def test_private_and_source_paths_not_exposed(client):
    login(client)
    for path in ['/data/local-auth/demo.sqlite3','/private/101.png','/assets/../server/application.py','/assets/login-source.py','/api/auth/login','/api/auth/bind-student','/api/v1/materials/101/../../private/201.txt']:
        assert client.get(path).status_code==404


@pytest.mark.parametrize('payload',[[],{}, {'role':'admin','username':'a','password':'b'}, {'role':'student','username':True,'password':'b'}, {'role':'student','username':'student_a1','password':'StudentDemo123!','student_id':201}])
def test_invalid_login_payloads(client,payload):
    assert client.post('/api/v1/auth/login',json=payload,headers={'Origin':'http://localhost'}).status_code==400


def test_bad_password_enumeration_and_rate_limit(client):
    results=[]
    for name in ('not_here','student_a1'):
        response=client.post('/api/v1/auth/login',json={'role':'student','username':name,'password':'wrong'},headers={'Origin':'http://localhost'})
        assert response.status_code==401
        data=response.get_json();data.pop('request_id');results.append(data)
    assert results[0]==results[1]
    for _ in range(7):
        client.post('/api/v1/auth/login',json={'role':'student','username':'not_here','password':'wrong'},headers={'Origin':'http://localhost'})
    response=client.post('/api/v1/auth/login',json={'role':'student','username':'not_here','password':'wrong'},headers={'Origin':'http://localhost'})
    assert response.status_code==429 and response.headers['Retry-After']=='60'


def test_legacy_weak_password_format_disabled(client,app):
    with app.app_context():
        get_db().execute("UPDATE identity_accounts SET password_hash='StudentDemo123!' WHERE account_key='student_a1'");get_db().commit()
    assert client.post('/api/v1/auth/login',json={'role':'student','username':'student_a1','password':'StudentDemo123!'},headers={'Origin':'http://localhost'}).status_code==401


def test_health_and_host_boundary(client):
    assert client.get('/health/live').status_code==200
    assert client.get('/health/ready').status_code==200
    assert client.get('/health/live',base_url='http://attacker.example').status_code==403
