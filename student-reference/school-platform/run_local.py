import logging, sys

from app import create_app  # 如果你是工厂；否则直接 from app import app
from app.postgres_runtime import ensure_local_postgres_running


logging.basicConfig(level=logging.INFO, handlers=[logging.StreamHandler(sys.stdout)], force=True)
logging.getLogger("werkzeug").setLevel(logging.INFO)

ensure_local_postgres_running()
app = create_app()


def _should_skip_req_log(path: str) -> bool:
    path = str(path or "")
    if path.startswith(("/static/", "/favicon.ico")):
        return True
    lower = path.lower().split("?", 1)[0]
    return lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js", ".ico", ".woff", ".woff2"))

from flask import request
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
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False, threaded=True)
