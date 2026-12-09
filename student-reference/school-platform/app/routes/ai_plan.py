# app/routes/ai_plan.py — 数据驱动的 AI 学习规划
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from flask import Blueprint, jsonify, request

from app.algorithms.learning_planning import (
    DEFAULT_LEARNING_PLANNING_ENGINE,
    load_planning_topics,
)
from app.db import get_connection

bp = Blueprint("ai_plan", __name__)


def _parse_day(s: str | None):
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except Exception:
        return None


@bp.post("/ai-plan")
def post_ai_plan():
    """
    POST /api/ai-plan
    JSON: {
      student_id?, start_date, end_date, daily_minutes, subject, term, mode,
      textbook_chapters: [ { label_path, value_path } ]
    }
    """
    data: Dict[str, Any] = request.get_json(force=True, silent=True) or {}
    textbook_chapters: List[Dict[str, Any]] = data.get("textbook_chapters") or []
    if not textbook_chapters:
        return jsonify({"ok": False, "error": "请先选择章节/小节"}), 400

    start_d = _parse_day(data.get("start_date"))
    end_d = _parse_day(data.get("end_date"))
    if not start_d or not end_d or end_d < start_d:
        return jsonify({"ok": False, "error": "日期范围无效"}), 400

    try:
        daily_minutes = int(data.get("daily_minutes") or 90)
    except (TypeError, ValueError):
        daily_minutes = 90
    daily_minutes = max(30, min(300, daily_minutes))

    subject = str(data.get("subject") or "数学")
    mode = str(data.get("mode") or "basic")
    if not any(str(ch.get("label_path") or ch.get("labelPath") or "").strip() for ch in textbook_chapters):
        return jsonify({"ok": False, "error": "章节数据无效"}), 400
    student_id = data.get("student_id")
    try:
        student_id = int(student_id) if student_id else None
    except (TypeError, ValueError):
        student_id = None

    conn = get_connection()
    try:
        topics = load_planning_topics(
            conn,
            student_id=student_id,
            selections=textbook_chapters,
        )
        plan = DEFAULT_LEARNING_PLANNING_ENGINE.build(
            topics=topics,
            start_date=start_d,
            end_date=end_d,
            daily_minutes=daily_minutes,
            subject=subject,
            mode=mode,
        )
    finally:
        conn.close()

    # ``data`` remains the row list for existing student clients; ``meta`` is
    # the new explainable planning contract.
    return jsonify({"ok": True, "data": plan["rows"], "meta": {k: v for k, v in plan.items() if k != "rows"}})
