# app/routes/health.py
from flask import Blueprint, current_app, jsonify
from ..db import get_db

bp = Blueprint("health", __name__)

@bp.get("/health")
def health():
    try:
        db = get_db()
        if db.execute("SELECT 1").fetchone()[0] != 1:
            raise RuntimeError("database readiness check failed")
    except Exception:
        current_app.logger.warning("Database readiness check failed")
        return jsonify({"ok": False, "status": "unhealthy", "database": "unavailable"}), 503
    return jsonify({"ok": True, "status": "healthy", "database": "ready"})

@bp.get("/health/db")
def health_db():
    db = get_db()
    # 简单检查：student_rank_snapshots 是否存在
    row = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        ("analytics_student_rank_snapshots",),
    ).fetchone()
    result = {
        "ok": True,
        "has_snapshot_table": bool(row),
    }
    if getattr(db, "backend", None) == "postgresql":
        result.update(backend="postgresql", database=db.execute("SELECT current_database()").fetchone()[0])
    else:
        result.update(backend="sqlite", sqlite_path=db.execute("PRAGMA database_list").fetchone()["file"])
    return jsonify(result)
