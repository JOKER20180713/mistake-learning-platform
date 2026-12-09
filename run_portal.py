"""Standalone migrated portal. Configuration only; no source-disk or local secrets."""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent

def create_portal():
    database = os.environ.get('DATABASE_URL', '')
    if urlsplit(database).scheme not in {'postgresql', 'postgres'}:
        raise RuntimeError('DATABASE_URL must specify PostgreSQL')
    secret = os.environ.get('PORTAL_SECRET_KEY', '')
    if len(secret) < 32:
        raise RuntimeError('PORTAL_SECRET_KEY must contain at least 32 characters')
    data = Path(os.environ.get('PORTAL_DATA_DIR', ROOT/'data/standalone/portal')).resolve()
    photo = Path(os.environ.get('PHOTO_DATA_DIR', ROOT/'data/standalone/photo')).resolve()
    assets = data/'assets'
    for path in (data, photo, assets, assets/'question_bank', assets/'uploads', assets/'papers', assets/'math'):
        path.mkdir(parents=True, exist_ok=True)
    os.environ.update(PORTAL_DATA_DIR=str(data), PHOTO_DATA_DIR=str(photo),
        ALLOW_LOCAL_MODEL_CONFIG='0', PYTHON_DOTENV_DISABLED='1', SKIP_RETRIEVER='1',
        SKIP_DATA_WARMUP='1', FLASK_DEBUG='0', VIRTUAL_DB_RESET_DAILY='0',
        DEMO_TEMPLATE_STUDENT_ID='10001',
        DB_PATH=str(data/'education.db'), SQLITE_PATH=str(data/'education.db'),
        VIRTUAL_DB_PATH=str(data/'virtual.db'), VIRTUAL_SQLITE_PATH=str(data/'virtual.db'),
        QUESTION_BANK_REVIEW_DB_PATH=str(data/'review.db'),
        VIRTUAL_DB_TEMPLATE_PATH=str(data/'virtual-template.db'),
        QUESTION_BANK_ROOT=str(assets/'question_bank'), USER_UPLOAD_ROOT=str(assets/'uploads'),
        QUESTION_BANK_USER_UPLOAD_ROOT=str(assets/'question_bank/user_upload'),
        REAL_PAPER_ROOT=str(assets/'papers'), MATH_ROOT=str(assets/'math'))
    sys.path.insert(0, str(ROOT/'student-reference/school-platform'))
    sys.path.insert(0, str(ROOT/'scripts/student-reference'))
    from app import create_app
    from flask import send_from_directory, abort, redirect, jsonify
    from feedback_bridge import install
    app = create_app()
    app.config.update(SECRET_KEY=secret, INTEGRATED_PHOTO_WORKER=True)
    bridge = install(app, {'database_url': database})
    from math_demo_access import install as install_access
    install_access(app, bridge)
    from server.learning import start_worker
    start_worker(app.extensions['photo_apps'][0])
    app.extensions['photo_bridge'] = bridge
    roots = {'student': ROOT/'student-reference/AI新苗学生档案/dist',
             'teacher': ROOT/'student-reference/学校端教师端V1/dist'}
    @app.get('/')
    def home():return redirect('/student/')
    @app.get('/<side>/')
    @app.get('/<side>/<path:name>')
    def ui(side, name='index.html'):
        if side not in roots:abort(404)
        root = roots[side].resolve(); target = (root/name).resolve()
        if not target.is_relative_to(root):abort(404)
        if target.is_file():return send_from_directory(root, name)
        if name.startswith(('assets/', 'mathjax/')):abort(404)
        return send_from_directory(root, 'index.html')
    @app.get('/health/live')
    def live():return jsonify(ok=True)
    @app.get('/health/ready')
    def ready():
        import psycopg
        try:
            with psycopg.connect(database, connect_timeout=3) as db:db.execute('SELECT 1')
            for root in roots.values():
                if not (root/'index.html').is_file():raise RuntimeError('assets missing')
            return jsonify(ok=True)
        except Exception:return jsonify(ok=False),503
    return app

if __name__ == '__main__':
    from waitress import serve
    serve(create_portal(), host=os.environ.get('BIND_HOST','127.0.0.1'),
          port=int(os.environ.get('PORT','8080')), threads=24, connection_limit=200)
