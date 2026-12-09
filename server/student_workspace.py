"""Local student workspace, reusing the established review API and private storage."""
import hashlib
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

from flask import Flask, g, request, current_app, send_from_directory
from werkzeug.exceptions import HTTPException
from .db import get_db
from .application import reply, denied, digest
from .legacy.auth import make_password_hash, verify_password
from .learning import Problem, fail, text, body, mutate

ROOT = Path(__file__).parents[1]
COOKIE = 'student_workspace_session'


def migration(db, version):
    path = next((ROOT / 'server/migrations/student_platform').glob(f'{version:03d}_*.sql'))
    sql = path.read_text(encoding='utf-8')
    checksum = hashlib.sha256(sql.encode()).hexdigest()
    prior = db.execute('SELECT sha256 FROM student_platform_migrations WHERE version=?', (version,)).fetchone()
    if prior:
        if prior['sha256'] != checksum:
            raise RuntimeError('Migration checksum differs; add a forward migration')
        return
    with db:
        for statement in sql.split(';'):
            if statement.strip():
                db.execute(statement)
        db.execute('INSERT INTO student_platform_migrations VALUES(?,?,CURRENT_TIMESTAMP)', (version, checksum))


def resolve_identity(role, account_id):
    row = get_db().execute('SELECT a.*,s.name AS school_name FROM workspace_accounts a '
                          'JOIN school_org_schools s ON s.id=a.school_id '
                          'WHERE a.id=? AND a.role=? AND a.active=1 AND s.active=1', (account_id, role)).fetchone()
    if not row:
        return None
    u = dict(row)
    u.update(subject_id=u['id'], teacher_id=u['id'] if role == 'teacher' else None)
    if role == 'student':
        student = get_db().execute('SELECT * FROM student_profiles WHERE id=? AND active=1 AND school_id=?',
                                   (u['student_id'], u['school_id'])).fetchone()
        if not student:
            return None
        u.update(class_id=student['class_id'])
    return u


def can_class(cid):
    if g.user['role'] != 'teacher':
        return False
    return bool(get_db().execute('SELECT 1 FROM teacher_class_roles r JOIN school_org_classes c ON c.id=r.class_id '
                                'WHERE r.teacher_id=? AND c.id=? AND c.school_id=? AND c.active=1',
                                (g.user['subject_id'], cid, g.user['school_id'])).fetchone())


def can_student(sid):
    if g.get('portal_student_id') and str(sid) != g.portal_student_id:
        return False
    s = get_db().execute('SELECT * FROM student_profiles WHERE id=? AND school_id=? AND active=1',
                        (sid, g.user['school_id'])).fetchone()
    if not s:
        return False
    if g.user['role'] == 'student':
        return str(g.user['student_id']) == str(sid)
    return bool(get_db().execute('SELECT 1 FROM student_memberships m JOIN teacher_class_roles r ON r.class_id=m.class_id '
                                'JOIN school_org_classes c ON c.id=m.class_id '
                                'WHERE m.student_id=? AND m.active=1 AND c.active=1 AND r.teacher_id=? AND c.school_id=?',
                                (sid, g.user['subject_id'], g.user['school_id'])).fetchone())


def can_upload(row):
    if not can_student(row['student_id']):
        return False
    if g.user['role'] == 'student':
        return True
    return can_class(row['class_id']) and bool(get_db().execute(
        'SELECT 1 FROM student_memberships WHERE student_id=? AND class_id=? AND active=1',
        (row['student_id'], row['class_id'])).fetchone())


def visible_students():
    rows = get_db().execute('SELECT id,name,student_number,version FROM student_profiles WHERE school_id=? AND active=1 ORDER BY name,id',
                            (g.user['school_id'],)).fetchall()
    result = []
    for r in rows:
        if not can_student(r['id']):
            continue
        classes = [dict(c) for c in get_db().execute(
            'SELECT c.id,c.name,c.subject,gr.name AS grade FROM student_memberships m JOIN school_org_classes c ON c.id=m.class_id '
            'LEFT JOIN school_org_grades gr ON gr.id=c.grade_id WHERE m.student_id=? AND m.active=1 AND c.active=1', (r['id'],))
            if g.user['role'] == 'student' or can_class(c['id'])]
        result.append({**dict(r), 'classes': classes, 'organization': g.user['school_name']})
    return result


def upload_context(form):
    sid = str(g.user['student_id']) if g.user['role'] == 'student' else text(form.get('student_id', ''), 100, True)
    if not can_student(sid):
        fail('资源不存在', 404)
    try:
        cid = int(form.get('class_id', ''))
    except ValueError:
        fail('请选择本次材料所属班级')
    if not get_db().execute('SELECT 1 FROM student_memberships m JOIN school_org_classes c ON c.id=m.class_id '
                           'WHERE m.student_id=? AND m.class_id=? AND m.active=1 AND c.active=1 AND c.school_id=?',
                           (sid, cid, g.user['school_id'])).fetchone():
        fail('资源不存在', 404)
    if g.user['role'] == 'teacher' and not can_class(cid):
        fail('资源不存在', 404)
    from .knowledge_graph import catalog
    bid = str(form.get('book_id') or '8201')
    if not any(n['id'] == 'book:' + bid for n in catalog()['trees']):
        fail('教材范围不存在')
    return sid, cid, bid


def list_uploads():
    sid = str(request.args.get('student_id') or g.user.get('student_id') or '')
    if sid and not can_student(sid):
        fail('资源不存在', 404)
    rows = get_db().execute('SELECT u.*,p.name AS student_name,c.name AS class_name FROM learning_uploads u '
                           'JOIN student_profiles p ON p.id=u.student_id JOIN school_org_classes c ON c.id=u.class_id '
                           'WHERE p.school_id=? ORDER BY u.created_at DESC,u.id', (g.user['school_id'],)).fetchall()
    items = [dict(r) for r in rows if (not sid or r['student_id'] == sid) and can_upload(r)]
    return reply({'items': items, 'total': len(items)})


def bootstrap(db, directory):
    setup_path = directory / 'workspace-setup.json'
    if not setup_path.exists():
        return
    setup = json.loads(setup_path.read_text(encoding='utf-8'))
    sid = setup['student_id']
    if db.execute('SELECT 1 FROM workspace_accounts LIMIT 1').fetchone():
        return
    draft = db.execute('SELECT * FROM student_drafts WHERE id=?', (sid,)).fetchone()
    if not draft:
        raise RuntimeError('Requested draft does not exist')
    teacher_pw, student_pw = secrets.token_urlsafe(14), secrets.token_urlsafe(14)
    with db:
        db.execute('INSERT INTO school_org_schools VALUES(1,?,1)', (setup['organization_name'],))
        db.execute('INSERT INTO school_org_grades VALUES(1,?)', (setup['grade_name'],))
        db.execute('INSERT INTO school_org_classes VALUES(1,1,1,?,?,1)', (setup['class_name'], setup['subject']))
        db.execute('INSERT INTO student_profiles(id,school_id,name,class_id) VALUES(?,1,?,1)', (sid, draft['name']))
        db.execute('INSERT INTO student_memberships VALUES(?,1,1)', (sid,))
        db.execute("INSERT INTO workspace_accounts VALUES(1,?,'本地教师','teacher',NULL,1,?,1,1)",
                   (setup['teacher_username'], make_password_hash(teacher_pw)))
        db.execute("INSERT INTO workspace_accounts VALUES(2,?,?,'student',?,1,?,1,0)",
                   (setup['student_username'], draft['name'], sid, make_password_hash(student_pw)))
        db.execute('INSERT INTO teacher_class_roles VALUES(1,1)')
        for material in db.execute('SELECT * FROM material_drafts WHERE student_id=?', (sid,)).fetchall():
            uid = material['id']
            db.execute("INSERT INTO learning_uploads(id,student_id,title,class_id,uploaded_by,book_id) VALUES(?,?,?,1,'local_operator','8201')",
                       (uid, sid, material['title']))
            for f in db.execute('SELECT * FROM material_draft_files WHERE material_id=? ORDER BY page_order', (uid,)):
                # References existing private originals; no re-encoding or duplicate evidence.
                name = str(Path(f['storage_key']).relative_to('private')).replace('\\', '/')
                db.execute('INSERT INTO learning_files VALUES(?,?,?,?,?,?)', (f['id'], uid, f['role'], f['page_order'], name, f['mime']))
            db.execute('INSERT INTO workspace_promotions(draft_id,student_id,upload_id) VALUES(?,?,?)', (uid, sid, uid))
        db.execute('INSERT INTO workspace_audit(actor_id,action,resource_id,details) VALUES(NULL,?,?,?)',
                   ('user_confirmed_profile', sid, json.dumps({k: setup[k] for k in ['organization_name','grade_name','class_name']}, ensure_ascii=False)))
    credentials = {'teacher': {'username': setup['teacher_username'], 'password': teacher_pw},
                   'student': {'username': setup['student_username'], 'password': student_pw}}
    (directory / 'local-access.json').write_text(json.dumps(credentials, ensure_ascii=False, indent=2), encoding='utf-8')
    (directory / '本机测试账号.txt').write_text(
        '仅本机测试；不要上传此文件。\n教师入口：先进入学生，再上传/审核。\n'
        f"教师账号：{setup['teacher_username']}\n密码：{teacher_pw}\n\n学生账号：{setup['student_username']}\n密码：{student_pw}\n",
        encoding='utf-8-sig')


def create_app(data_dir=None, testing=False, portal_resolver=None):
    directory = Path(data_dir or ROOT / 'data/student-platform').resolve()
    directory.mkdir(parents=True, exist_ok=True)
    app = Flask(__name__, static_folder=None)
    app.config.update(DATABASE=str(directory / 'platform.sqlite3'), PRIVATE_ROOT=str(directory / 'private'),
                      GRAPH_PATH=str(directory / 'catalog/math-visible-graph.json'), STUDENT_WORKSPACE=True,
                      IDENTITY_RESOLVER=resolve_identity, CLASS_AUTHORIZER=can_class, STUDENT_AUTHORIZER=can_student,
                      TESTING=testing, MAX_CONTENT_LENGTH=31 * 1024 * 1024)

    @app.teardown_appcontext
    def close_db(error):
        db = g.pop('db', None)
        if db:
            db.close()

    with app.app_context():
        from scripts.create_student_draft import initialize
        from .learning_store import initialize_learning
        db = get_db()
        initialize(db)
        migration(db, 2)
        initialize_learning()
        migration(db, 3)
        migration(db, 4)
        bootstrap(db, directory)
    failures = {}

    @app.before_request
    def protect():
        g.request_id = uuid.uuid4().hex
        allowed_hosts = {'127.0.0.1', 'localhost'} | {h.strip() for h in os.environ.get('APP_ALLOWED_HOSTS', '').split(',') if h.strip()}
        if request.host.split(':')[0] not in allowed_hosts:
            return denied(403)
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            if request.headers.get('Origin') != request.host_url.rstrip('/') or request.headers.get('Sec-Fetch-Site') == 'cross-site':
                return denied(403)
            if request.path != '/api/v1/uploads' and request.content_length and request.content_length > 256 * 1024:
                return reply(status=413, code='PAYLOAD_TOO_LARGE', message='请求过大')
        if not request.path.startswith('/api/'):
            return
        if portal_resolver:
            session = portal_resolver()
            if session:
                g.portal_student_id = str(session['student_id'])
        else:
            if request.endpoint == 'login':
                return
            session = get_db().execute('SELECT s.*,a.role FROM workspace_sessions s JOIN workspace_accounts a ON a.id=s.account_id '
                                       'WHERE token_hash=? AND expires_at>?', (digest(request.cookies.get(COOKIE, '')), int(time.time()))).fetchone()
        if not session:
            return denied(401)
        g.user = resolve_identity(session['role'], session['account_id'])
        if not g.user:
            return denied(401)
        g.session = session
        # Old single-class practice endpoints belong to the separate demo app.
        if request.path.startswith(('/api/v1/practice-sets','/api/v1/questions','/api/v1/learning-records')):
            return denied(404)
        if request.method not in {'GET', 'HEAD', 'OPTIONS'} and not secrets.compare_digest(request.headers.get('X-CSRF-Token', ''), session['csrf']):
            return denied(403)

    @app.after_request
    def headers(response):
        response.headers.update({'X-Request-Id': g.request_id, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
                                 'Referrer-Policy': 'same-origin', 'Content-Security-Policy':
                                 "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"})
        if portal_resolver:
            response.headers['Content-Security-Policy'] = response.headers['Content-Security-Policy'].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
            if response.is_json:
                def mounted(value):
                    if isinstance(value, dict):
                        return {k: mounted(v) for k, v in value.items()}
                    if isinstance(value, list):
                        return [mounted(v) for v in value]
                    if isinstance(value, str) and value.startswith('/api/v1/'):
                        return request.script_root + value
                    return value
                response.set_data(app.json.dumps(mounted(response.get_json())))
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        if portal_resolver and error.code in {409, 503}:
            return reply(status=error.code, code='PHOTO_WORKSPACE_UNAVAILABLE', message=error.description)
        return denied(error.code) if error.code in {401,403,404,400} else reply(status=error.code, code='REQUEST_FAILED', message='请求无法处理')

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.error('Workspace error type=%s request=%s', type(error).__name__, g.request_id)
        return reply(status=500, code='INTERNAL_ERROR', message='处理失败，请稍后重试')

    def public_user():
        return {k: g.user.get(k) for k in ['id','name','username','role','student_id','school_name','is_admin']}

    @app.post('/api/v1/auth/login')
    def login():
        p = body({'username','password'})
        username = text(p.get('username', ''), 80, True)
        password = text(p.get('password', ''), 128, True)
        now = time.time()
        attempts = [v for v in failures.get(username, []) if v > now-60]
        if len(attempts) >= 8:
            return denied(429)
        a = get_db().execute('SELECT * FROM workspace_accounts WHERE username=? AND active=1', (username,)).fetchone()
        if not a or not verify_password(a['password_hash'], password):
            failures[username] = attempts + [now]
            return denied(401)
        g.user = resolve_identity(a['role'], a['id'])
        if not g.user:
            return denied(401)
        token, csrf = secrets.token_urlsafe(40), secrets.token_urlsafe(32)
        get_db().execute('DELETE FROM workspace_sessions WHERE token_hash=? OR expires_at<?', (digest(request.cookies.get(COOKIE, '')), int(now)))
        get_db().execute('INSERT INTO workspace_sessions VALUES(?,?,?,?)', (digest(token), a['id'], csrf, int(now)+14400))
        get_db().commit()
        response, status = reply({'user': public_user(), 'csrf_token': csrf})
        response.set_cookie(COOKIE, token, httponly=True, samesite='Strict', secure=request.is_secure, max_age=14400)
        return response, status

    @app.get('/api/v1/auth/me')
    def me():
        return reply({'user': public_user(), 'csrf_token': g.session['csrf']})

    @app.post('/api/v1/auth/logout')
    def logout():
        get_db().execute('DELETE FROM workspace_sessions WHERE token_hash=?', (g.session['token_hash'],))
        get_db().commit()
        response, status = reply()
        response.delete_cookie(COOKIE)
        return response, status

    @app.get('/api/v1/students')
    def students():
        return reply({'items': visible_students()})

    @app.get('/api/v1/students/<sid>')
    def student(sid):
        row = next((s for s in visible_students() if s['id'] == sid), None)
        if not row:
            fail('资源不存在', 404)
        return reply(row)

    @app.get('/')
    @app.get('/students')
    @app.get('/students/<sid>')
    @app.get('/review/<uid>')
    @app.get('/feedback/<uid>')
    def page(sid=None, uid=None):
        if portal_resolver:
            return (ROOT / 'web/workspace.html').read_text(encoding='utf8').replace('="/', '="' + request.script_root + '/')
        return send_from_directory(ROOT / 'web', 'workspace.html')

    @app.get('/knowledge/<sid>')
    def knowledge(sid):
        return send_from_directory(ROOT / 'web', 'knowledge.html')

    @app.get('/assets/<path:name>')
    def asset(name):
        if name not in {'workspace.js','workspace.css','knowledge.js','knowledge.css','ai-xinmiao-logo.png','mathjax-config.js'}:
            return denied(404)
        return send_from_directory(ROOT / 'web', name)

    @app.get('/mathjax/<path:name>')
    def mathjax(name):
        return send_from_directory(ROOT / 'web/mathjax', name)

    @app.get('/health/ready')
    def ready():
        try:get_db().execute('SELECT 1 FROM workspace_accounts LIMIT 1')
        except Exception:return reply({'status':'unavailable'},503,'DEPENDENCY_UNAVAILABLE','数据库暂不可用')
        return reply({'status': 'ready'})

    from .learning import register_learning
    from .knowledge_graph import register_graph
    from .feedback import register_feedback
    register_learning(app)
    register_graph(app)
    register_feedback(app)
    from .observability import install as install_observability
    install_observability(app)
    return app
