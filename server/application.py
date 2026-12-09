"""Small integration boundary around reused login, profile and class-authority code."""
import hashlib
import hmac
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from .db import get_db, initialize
from .legacy import auth, authteachers, students
from .legacy.classes import _teacher_owns_class

COOKIE = 'mistake_session'
ROOT = Path(__file__).parents[1]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def reply(data=None, status=200, code='OK', message='操作成功'):
    return jsonify(code=code, message=message, data=data, request_id=g.request_id), status


def denied(status=404):
    code, message = {
        401: ('AUTH_UNAUTHENTICATED','会话无效，请重新登录'),
        403: ('ACCESS_DENIED','当前账号无此操作权限'),
        404: ('RESOURCE_NOT_FOUND','资源不存在'),
        400: ('VALIDATION_FAILED','输入不符合要求，请检查标记字段'),
        429: ('RATE_LIMITED','请求次数超过限制，请稍后重试'),
    }[status]
    return reply(status=status, code=code, message=message)


def identity(role, subject_id):
    from flask import current_app
    if current_app.config.get('IDENTITY_RESOLVER'):
        return current_app.config['IDENTITY_RESOLVER'](role, subject_id)
    db = get_db()
    if role == 'teacher':
        row = db.execute('''SELECT t.id AS subject_id,t.id AS teacher_id,t.teacher_code AS username,
            t.name,t.password_hash,t.school_id,s.name AS school_name
            FROM teacher_profiles t JOIN school_org_schools s ON s.id=t.school_id
            WHERE t.id=? AND t.active=1 AND s.active=1''', (subject_id,)).fetchone()
    elif role == 'student':
        row = db.execute('''SELECT a.id AS subject_id,a.account_key AS username,a.password_hash,
            p.id AS student_id,p.name,p.class_id,c.name AS class_name,c.school_id,s.name AS school_name
            FROM identity_accounts a JOIN student_profiles p ON p.id=a.student_id
            JOIN school_org_classes c ON c.id=p.class_id JOIN school_org_schools s ON s.id=c.school_id
            WHERE a.id=? AND a.account_type='student' AND a.status='active'
            AND p.active=1 AND c.active=1 AND s.active=1''', (subject_id,)).fetchone()
    else:
        return None
    return {**dict(row), 'role': role} if row else None


def public_identity(user):
    return {key: value for key, value in user.items() if key not in ('password_hash','subject_id')}


def can_class(class_id):
    from flask import current_app
    if current_app.config.get('CLASS_AUTHORIZER'):
        return current_app.config['CLASS_AUTHORIZER'](class_id)
    u = g.user
    c = get_db().execute('SELECT school_id FROM school_org_classes WHERE id=? AND active=1', (class_id,)).fetchone()
    return bool(c and c['school_id'] == u['school_id'] and u['role'] == 'teacher'
                and _teacher_owns_class(get_db(), u['teacher_id'], class_id))


def can_student(student_id):
    from flask import current_app
    if current_app.config.get('STUDENT_AUTHORIZER'):
        return current_app.config['STUDENT_AUTHORIZER'](student_id)
    s = get_db().execute('SELECT class_id FROM student_profiles WHERE id=? AND active=1', (student_id,)).fetchone()
    if not s:
        return False
    if g.user['role'] == 'student':
        return g.user['student_id'] == student_id
    return can_class(s['class_id'])


def scope_sql():
    if g.user['role'] == 'student':
        return 'p.id=? AND p.active=1 AND c.active=1 AND c.school_id=?', [g.user['student_id'],g.user['school_id']]
    return '''p.active=1 AND c.active=1 AND c.school_id=? AND EXISTS(
        SELECT 1 FROM teacher_class_roles r WHERE r.class_id=c.id AND r.teacher_id=?)''', [g.user['school_id'],g.user['teacher_id']]


def create_app(data_dir=None, testing=False):
    directory = Path(data_dir or ROOT / 'data/local-auth').resolve()
    directory.mkdir(parents=True, exist_ok=True)
    secret_file = directory / 'session-signing.key'
    if not secret_file.exists():
        try:
            with secret_file.open('x', encoding='ascii') as fh:
                fh.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    app = Flask(__name__, static_folder=None)
    app.config.update(DATABASE=str(directory / 'demo.sqlite3'), PRIVATE_ROOT=str(directory / 'private'),
                      SECRET_KEY=secret_file.read_text(encoding='ascii'), TESTING=testing, MAX_CONTENT_LENGTH=31*1024*1024)
    attempts = {}

    @app.teardown_appcontext
    def close_db(error):
        db = g.pop('db', None)
        if db:
            db.close()

    with app.app_context():
        initialize()

    @app.before_request
    def protect():
        g.request_id = uuid.uuid4().hex
        if request.path != '/api/v1/uploads' and request.content_length and request.content_length > 256*1024:
            return reply(status=413,code='PAYLOAD_TOO_LARGE',message='请求内容过大')
        # This is a local integration build, explicitly bound to loopback.
        if request.host.split(':')[0] not in {'127.0.0.1','localhost'}:
            return denied(403)
        if request.method not in {'GET','HEAD','OPTIONS'}:
            origin = request.headers.get('Origin')
            if origin != request.host_url.rstrip('/') or request.headers.get('Sec-Fetch-Site') == 'cross-site':
                return denied(403)
        if not request.path.startswith('/api/'):
            return None
        if request.endpoint == 'login':
            return None
        token = request.cookies.get(COOKIE, '')
        decoded = authteachers.decode_jwt(token) if len(token) < 4096 else None
        now = int(time.time())
        if not decoded or decoded.get('typ') != 'access' or decoded.get('exp',0) <= now:
            return denied(401)
        session = get_db().execute('SELECT * FROM local_sessions WHERE token_hash=? AND expires_at>?', (digest(token),now)).fetchone()
        if not session:
            return denied(401)
        user = identity(session['role'],session['subject_id'])
        if not user or user['school_id'] != session['school_id'] or not hmac.compare_digest(digest(user['password_hash']),session['password_version']):
            return denied(401)
        g.user, g.session = user, session
        if request.method not in {'GET','HEAD','OPTIONS'} and not hmac.compare_digest(request.headers.get('X-CSRF-Token',''), session['csrf']):
            return denied(403)

    @app.after_request
    def headers(response):
        response.headers['X-Request-Id'] = g.request_id
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        if error.code in {401,403,404,400}:
            return denied(error.code)
        return reply(status=error.code, code='VALIDATION_FAILED', message='请求无法处理')

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.error('Unhandled request failure request_id=%s type=%s',g.request_id,type(error).__name__)
        return reply(status=500, code='INTERNAL_ERROR', message='处理失败，请提供请求编号联系支持')

    @app.get('/')
    def index():
        return send_from_directory(ROOT / 'web','index.html')

    @app.get('/assets/<name>')
    def static_asset(name):
        if name not in {'legacy.css','app.css','app.js','login-source.js','ai-xinmiao-logo.png','learning.js','learning.css','mathjax-config.js'}:
            return denied()
        return send_from_directory(ROOT / 'web',name)

    @app.get('/learning')
    def learning_page():
        return send_from_directory(ROOT / 'web','learning.html')

    @app.get('/mathjax/<path:name>')
    def mathjax_asset(name):
        return send_from_directory(ROOT / 'web/mathjax',name)

    @app.get('/health/live')
    def live():
        return reply({'status':'ok'})

    @app.get('/health/ready')
    def ready():
        try:get_db().execute('SELECT 1 FROM identity_accounts LIMIT 1')
        except Exception:return reply({'status':'unavailable'},503,'DEPENDENCY_UNAVAILABLE','数据库暂不可用')
        return reply({'status':'ready'})

    @app.post('/api/v1/auth/login')
    def login():
        p = request.get_json(silent=True)
        if not isinstance(p, dict) or set(p) - {'role','username','password'}:
            return denied(400)
        role, name, password = p.get('role'),p.get('username'),p.get('password')
        if role not in {'teacher','student'} or not isinstance(name,str) or not isinstance(password,str) or not 1 <= len(name) <= 80 or not 1 <= len(password) <= 128:
            return denied(400)
        key = (request.remote_addr, role, name.strip().casefold())
        now = int(time.time())
        if len(attempts) > 1000:
            attempts.clear()
        failures = [stamp for stamp in attempts.get(key,[]) if stamp > now-60]
        if len(failures) >= 8:
            response, status = denied(429)
            response.headers['Retry-After'] = '60'
            return response,status
        account = (authteachers._get_teacher_by_account(get_db(),name) if role == 'teacher' else auth._find_account(get_db(),name))
        # Retain original PBKDF2 verifier, but do not enable its legacy plaintext/SHA256 fallback.
        user = identity(role,account['id']) if account else None
        if not user or not user['password_hash'].startswith(('pbkdf2:sha256:', 'pbkdf2_sha256$')):
            attempts[key] = failures + [now]
            return denied(401)
        source_result = app.make_response(authteachers.login() if role == 'teacher' else auth.login())
        if source_result.status_code != 200:
            attempts[key] = failures + [now]
            return denied(401)
        attempts.pop(key,None)
        # Both roles use the source project's access-token function; tokens never enter frontend storage.
        token = authteachers.create_jwt({'typ':'access','uid':user['subject_id'],'role':role,'jti':secrets.token_hex(16)},3600)
        csrf = secrets.token_urlsafe(32)
        db = get_db()
        old = request.cookies.get(COOKIE)
        if old:
            db.execute('DELETE FROM local_sessions WHERE token_hash=?',(digest(old),))
        db.execute('DELETE FROM local_sessions WHERE expires_at<=?',(now,))
        db.execute('INSERT INTO local_sessions VALUES(?,?,?,?,?,?,?)',
                   (digest(token),role,user['subject_id'],user['school_id'],digest(user['password_hash']),csrf,now+3600))
        db.commit()
        response,status = reply({'user':public_identity(user),'csrf_token':csrf})
        response.set_cookie(COOKIE,token,max_age=3600,httponly=True,samesite='Strict',secure=request.is_secure,path='/')
        return response,status

    @app.get('/api/v1/auth/me')
    def me():
        return reply({'user':public_identity(g.user),'csrf_token':g.session['csrf']})

    @app.post('/api/v1/auth/logout')
    def logout():
        get_db().execute('DELETE FROM local_sessions WHERE token_hash=?',(g.session['token_hash'],))
        get_db().commit()
        response,status = reply()
        response.delete_cookie(COOKIE,httponly=True,samesite='Strict',secure=request.is_secure,path='/')
        return response,status

    @app.get('/api/v1/classes')
    def classes():
        if g.user['role'] != 'teacher':
            return denied(403)
        rows = get_db().execute('''SELECT c.id,c.name,c.school_id FROM school_org_classes c
            JOIN teacher_class_roles r ON r.class_id=c.id WHERE r.teacher_id=? AND c.school_id=? AND c.active=1 ORDER BY c.id''',
            (g.user['teacher_id'],g.user['school_id'])).fetchall()
        return reply({'items':[dict(row) for row in rows]})

    @app.get('/api/v1/classes/<int:class_id>/students')
    def class_students(class_id):
        if g.user['role'] != 'teacher':
            return denied(403)
        if not can_class(class_id):
            return denied()
        source_result = app.make_response(students.list_students_by_class(class_id)).get_json()
        active_ids = {r['id'] for r in get_db().execute('SELECT id FROM student_profiles WHERE class_id=? AND active=1',(class_id,))}
        return reply({'items':[r for r in source_result['data'] if r['id'] in active_ids]})

    @app.get('/api/v1/students/<int:student_id>')
    def student_profile(student_id):
        if not can_student(student_id):
            return denied()
        source_result = app.make_response(students.get_student(student_id)).get_json()
        return reply(source_result['data'])

    @app.get('/api/v1/materials')
    def materials():
        if set(request.args) - {'q','page','page_size','student_id'}:
            return denied(400)
        try:
            page, size = int(request.args.get('page',1)),int(request.args.get('page_size',20))
            sid = int(request.args['student_id']) if 'student_id' in request.args else None
        except ValueError:
            return denied(400)
        q = request.args.get('q','').strip()
        if page < 1 or not 1 <= size <= 100 or len(q) > 100:
            return denied(400)
        if sid is not None and not can_student(sid):
            return denied()
        scope, args = scope_sql()
        sql = ' FROM demo_materials m JOIN student_profiles p ON p.id=m.student_id JOIN school_org_classes c ON c.id=p.class_id WHERE ' + scope
        if sid is not None:
            sql += ' AND p.id=?'
            args.append(sid)
        if q:
            sql += " AND (instr(m.title,?)>0 OR instr(m.body,?)>0)"
            args.extend([q,q])
        count = get_db().execute('SELECT COUNT(*)' + sql,args).fetchone()[0]
        rows = get_db().execute('SELECT m.id,m.student_id,m.title,m.body,p.name AS student_name' + sql + ' ORDER BY m.id LIMIT ? OFFSET ?',args + [size,(page-1)*size]).fetchall()
        return reply({'items':[dict(r) for r in rows],'total':count,'page':page,'page_size':size,'search_type':'keyword'})

    @app.get('/api/v1/materials/<int:material_id>/<kind>')
    def material_file(material_id,kind):
        if kind not in {'image','file'}:
            return denied()
        row = get_db().execute('SELECT * FROM demo_materials WHERE id=?',(material_id,)).fetchone()
        if not row or not can_student(row['student_id']):
            return denied()
        filename = row['image_name' if kind == 'image' else 'file_name']
        return send_from_directory(app.config['PRIVATE_ROOT'],filename,as_attachment=kind=='file',
                                   download_name='练习文件权限演示.txt' if kind=='file' else filename,conditional=False,max_age=0)

    from .learning import register_learning
    register_learning(app)
    from .observability import install as install_observability
    install_observability(app)
    return app
