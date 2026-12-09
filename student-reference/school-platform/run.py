"""统一后端开发入口：家校 + 学情 / 推荐。"""
import logging
import os
import sys
import time

_startup_started = time.perf_counter()

from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

logging.basicConfig(
    level=logging.INFO,
    handlers=[logging.StreamHandler(sys.stdout)],
    force=True,
)
logging.getLogger("werkzeug").setLevel(logging.INFO)

from app.postgres_runtime import ensure_local_postgres_running

ensure_local_postgres_running()

from app import create_app
from flask import request

app = create_app()
logging.getLogger(__name__).info("[startup] Backend initialized in %.3fs", time.perf_counter() - _startup_started)


def _should_skip_req_log(path: str) -> bool:
    path = str(path or "")
    if path.startswith(("/static/", "/favicon.ico")):
        return True
    lower = path.lower().split("?", 1)[0]
    return lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js", ".ico", ".woff", ".woff2"))


@app.before_request
def _log_req():
    if _should_skip_req_log(request.path):
        return
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    app.logger.info(">> %s %s %s", ip, request.method, request.path)


@app.after_request
def _log_resp(resp):
    if not _should_skip_req_log(request.path):
        app.logger.info("<< %s %s %s", resp.status_code, request.method, request.path)
    return resp


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(
        host="0.0.0.0",
        port=port,
        debug=os.environ.get("FLASK_DEBUG", "1") == "1",
        use_reloader=False,
        threaded=True,
    )
