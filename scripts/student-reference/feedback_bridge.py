"""Link authenticated portal identities to the existing private photo workspace.

Opaque sessions remain local; the browser never receives workspace passwords.
The existing 8095 worker consumes the same SQLite job queue (no second worker).
"""
import hashlib
import os
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from flask import request, jsonify, abort
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.exceptions import HTTPException

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('PORTAL_DATA_DIR', ROOT / 'data/student-reference'))
PHOTO = Path(os.environ.get('PHOTO_DATA_DIR', ROOT / 'data/student-platform'))
IDENTITY = 'photo_portal_identity'
GRANT = 'photo_portal_grant'
TTL = 14400


class Bridge:
    def __init__(self, app, config):
        self.app, self.database_url = app, config['database_url']
        self.session_file = DATA / 'feedback-sessions.sqlite3'
        with closing(self.sessions()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, role TEXT NOT NULL, actor INTEGER NOT NULL, student INTEGER, parent TEXT, csrf TEXT NOT NULL, expires INTEGER NOT NULL)')

    def sessions(self):
        db = sqlite3.connect(self.session_file, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def read(self, token):
        with closing(self.sessions()) as db:
            row = db.execute('SELECT * FROM sessions WHERE token_hash=? AND expires>?', (self.digest(token), int(time.time()))).fetchone()
            if row and row['parent'] and not db.execute('SELECT 1 FROM sessions WHERE token_hash=? AND expires>?', (row['parent'], int(time.time()))).fetchone():
                return None
            return dict(row) if row else None

    def revoke(self, token):
        with closing(self.sessions()) as db, db:
            key = self.digest(token)
            db.execute('DELETE FROM sessions WHERE token_hash=? OR parent=? OR expires<?', (key, key, int(time.time())))

    def issue(self, response, role, actor, student=None, parent=None, expires=None):
        token = secrets.token_urlsafe(40)
        end = min(int(time.time()) + TTL, expires or int(time.time()) + TTL)
        with closing(self.sessions()) as db, db:
            db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?)', (self.digest(token), role, actor, student, parent, secrets.token_urlsafe(32), end))
        cookie = IDENTITY if role == 'identity' else GRANT + '_' + role
        # Root path lets portal logout revoke the very same grant used by the iframe.
        response.set_cookie(cookie, token, path='/', max_age=max(0, end-int(time.time())), httponly=True, samesite='Strict', secure=request.is_secure)

    def authorized(self, role, actor, student=None):
        with psycopg.connect(self.database_url, row_factory=dict_row) as db:
            if role in {'student', 'identity'}:
                row = db.execute("SELECT student_id FROM identity_accounts WHERE id=%s AND status='active' AND account_type='student'", (actor,)).fetchone()
                sid = row['student_id'] if row else None
                if sid is None or (student is not None and int(student) != sid):
                    return None
            else:
                sid = student
                if not db.execute('''SELECT 1 FROM teacher_profiles t
                    JOIN teacher_class_roles r ON r.teacher_id=t.id
                    JOIN school_org_classes c ON c.id=r.class_id AND c.school_id=t.school_id
                    JOIN student_class_bindings b ON b.class_id=c.id
                    WHERE t.id=%s AND b.student_id=%s''', (actor, sid)).fetchone():
                    return None
            if not db.execute('SELECT 1 FROM student_profiles WHERE id=%s', (sid,)).fetchone():
                return None
            return int(sid)

    def workspace_identity(self, role, actor, sid):
        mapping = json.loads((DATA / 'student-id-map.json').read_text(encoding='utf8'))
        old_sid = next((key for key, value in mapping.items() if int(value) == sid), None)
        if not old_sid:
            abort(409, description='该学生尚未关联照片批改档案，请先完成档案接入。')
        with closing(sqlite3.connect(PHOTO / 'platform.sqlite3')) as db:
            if role == 'student':
                row = db.execute("SELECT id FROM workspace_accounts WHERE role='student' AND student_id=? AND active=1", (old_sid,)).fetchone()
            else:
                # Explicit mapping for the teacher created by seed_teacher.py;
                # never substitute the local teacher for an arbitrary portal account.
                demo = json.loads((DATA / 'teacher-local-access.json').read_text(encoding='utf8'))
                if actor != demo['teacher_id']:
                    abort(409, description='该教师尚未关联照片批改工作区。')
                row = db.execute("SELECT id FROM workspace_accounts WHERE id=1 AND role='teacher' AND active=1").fetchone()
            if not row:
                abort(403)
        return old_sid, row[0]

    def resolve(self, role):
        # Only the reused photo/PDF workflow is exposed in the embedded app.
        path = request.path
        if request.method == 'GET':
            allowed = path in {'/api/v1/auth/me', '/api/v1/students', '/api/v1/graph/catalog'} or bool(re.fullmatch(r'/api/v1/(?:students/[^/]+|uploads(?:/[^/]+(?:/feedback|/files/[^/]+)?)?|feedback/[^/]+/pdf)', path))
        else:
            allowed = request.method == 'POST' and bool(re.fullmatch(r'/api/v1/uploads(?:/[^/]+/feedback)?', path))
        if not allowed:
            abort(404)
        grant = self.read(request.cookies.get(GRANT + '_' + role, ''))
        if not grant or grant['role'] != role:
            return None
        sid = self.authorized(role, grant['actor'], grant['student'])
        if sid is None:
            return None
        old_sid, account = self.workspace_identity(role, grant['actor'], sid)
        if request.method == 'POST' and path.endswith('/feedback') and not self.app.config.get('INTEGRATED_PHOTO_WORKER'):
            import requests
            try:
                response = requests.get('http://127.0.0.1:8095/health/ready', timeout=2)
                response.raise_for_status()
            except requests.RequestException:
                abort(503, description='照片已保存，批改服务暂未启动；启动服务后可重试生成 PDF。')
        return {'role': role, 'account_id': account, 'student_id': old_sid, 'csrf': grant['csrf']}


def install(app, config):
    bridge = Bridge(app, config)

    @app.after_request
    def capture_verified_login(response):
        if request.path == '/api/auth/login' and request.method == 'POST':
            bridge.revoke(request.cookies.get(IDENTITY, ''))
            bridge.revoke(request.cookies.get(GRANT + '_student', ''))
            response.delete_cookie(IDENTITY)
            response.delete_cookie(GRANT + '_student')
            payload = response.get_json(silent=True) or {}
            if response.status_code == 200 and payload.get('ok') and request.headers.get('Origin') == request.host_url.rstrip('/'):
                account = payload.get('data', {}).get('account', {})
                if account.get('id') and account.get('account_type') == 'student':
                    bridge.issue(response, 'identity', int(account['id']))
        return response

    @app.post('/api/photo-feedback/session')
    def photo_session():
        if request.headers.get('Origin') != request.host_url.rstrip('/'):
            abort(403)
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or set(payload) - {'role', 'student_id'}:
            return jsonify(message='请求参数不正确。'), 400
        if payload.get('student_id') is not None:
            try:
                payload['student_id'] = int(payload['student_id'])
            except (TypeError, ValueError):
                return jsonify(message='学生编号不正确。'), 400
        role = payload.get('role')
        parent = None
        expires = None
        if role == 'student':
            identity = bridge.read(request.cookies.get(IDENTITY, ''))
            if not identity or identity['role'] != 'identity':
                return jsonify(message='请重新登录学生端，以启用照片批改。'), 401
            actor = identity['actor']; parent = identity['token_hash']; expires = identity['expires']
            sid = bridge.authorized(role, actor, payload.get('student_id'))
        elif role == 'teacher':
            from app.routes.authteachers import decode_jwt
            parts = request.headers.get('Authorization', '').split()
            claims = decode_jwt(parts[1]) if len(parts) == 2 and parts[0].lower() == 'bearer' else None
            if not claims or claims.get('typ') != 'access' or 'school' not in claims.get('roles', []):
                return jsonify(message='请重新登录教师端。'), 401
            actor = int(claims['uid']); expires = int(claims['exp'])
            try:
                target = int(payload.get('student_id'))
            except (ValueError, TypeError):
                return jsonify(message='请先进入一个授权学生的页面。'), 400
            sid = bridge.authorized(role, actor, target)
        else:
            abort(400)
        if sid is None:
            return jsonify(message='该学生不在当前授权范围。'), 403
        try:
            old_sid, _ = bridge.workspace_identity(role, actor, sid)
        except HTTPException as error:
            return jsonify(message=error.description), error.code
        response = jsonify(url=f'/photo-feedback/{role}/students/{old_sid}')
        # New grants revoke the previous student context, including stale tabs.
        bridge.revoke(request.cookies.get(GRANT + '_' + role, ''))
        bridge.issue(response, role, actor, sid, parent, expires)
        return response

    @app.post('/api/photo-feedback/logout')
    def photo_logout():
        if request.headers.get('Origin') != request.host_url.rstrip('/'):
            abort(403)
        payload = request.get_json(silent=True) or {}
        role = payload.get('role') if isinstance(payload, dict) else None
        if role not in {'student', 'teacher'}:
            abort(400)
        response = jsonify(ok=True)
        for cookie in ([IDENTITY, GRANT + '_student'] if role == 'student' else [GRANT + '_teacher']):
            bridge.revoke(request.cookies.get(cookie, ''))
            response.delete_cookie(cookie)
        return response

    from server.student_workspace import create_app
    mounts = {}
    for role in ('student', 'teacher'):
        mounts['/photo-feedback/' + role] = create_app(PHOTO, portal_resolver=lambda r=role: bridge.resolve(r))
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, mounts)
    app.extensions['photo_apps'] = list(mounts.values())
    return bridge
