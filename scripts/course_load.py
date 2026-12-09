"""Run the same k6 workload on independent synthetic datasets with and without the existing indexes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from werkzeug.serving import make_server, WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.bench_course import INDEXES
from server.application import create_app
from server.db import get_db


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def run(variant, k6):
    evidence = ROOT / 'reports/evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        app = create_app(directory, testing=True)
        with app.app_context():
            db = get_db()
            db.executemany('INSERT INTO learning_uploads(id,student_id,title) VALUES (?,101,?)',
                           [('target', 'synthetic'), ('other', 'synthetic')])
            db.executemany('INSERT INTO learning_files(id,upload_id,role,ordinal,name,mime) VALUES (?,?,?,?,?,?)',
                           ((str(i), 'target' if i == 0 else 'other', 'work', i, 'page.png', 'image/png') for i in range(50000)))
            if variant == 'before':
                for index in INDEXES:
                    db.execute('DROP INDEX IF EXISTS ' + index)
            db.commit()
            plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN SELECT * FROM learning_files WHERE upload_id='target' ORDER BY ordinal")]
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        import requests
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(base + '/api/v1/auth/login', headers={'Origin': base},
                                        json={'role': 'student', 'username': 'student_a1', 'password': 'StudentDemo123!'})
                response.raise_for_status()
                cookie = response.headers['Set-Cookie'].split(';', 1)[0]
            env = dict(os.environ, COURSE_URL=base, COURSE_COOKIE=cookie, NO_PROXY='127.0.0.1,localhost', K6_NO_USAGE_REPORT='true')
            result = subprocess.run([k6, 'run', '--quiet', '--summary-export', str(evidence / f'k6-{variant}.json'),
                                     str(ROOT / 'scripts/course_load.js')], env=env)
            (evidence / f'k6-{variant}-plan.json').write_text(json.dumps(plan, indent=2))
            return result.returncode
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            app.extensions['monitor'].close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('variant', choices=['before', 'after'])
    parser.add_argument('--k6', default='k6')
    args = parser.parse_args()
    raise SystemExit(run(args.variant, args.k6))
