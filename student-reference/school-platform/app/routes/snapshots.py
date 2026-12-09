# -*- coding: utf-8 -*-
"""
snapshots.py

API:
- GET  /api/snapshots
    查询成绩快照；支持按 snapshot_name、student_id 过滤；
    可选参数：
      subject_total=1           -> 仅返回“总分行”（subject_id IS NULL）
      use_full_as_grade_size=1  -> 兼容：把满分(full)回填到 grade_size（仅学科行且 grade_size 为空时；不推荐）

    返回字段新增：
      full           : exams.total_score（该科满分）
      subject_total  : 与 full 相同（方便前端直接使用“满分”字段）

- POST /api/snapshots/upsert
    单行写入/覆盖

- POST /api/snapshots/bulk-upsert
    批量写入/覆盖
"""
from flask import Blueprint, request, jsonify
from ..db import get_db

bp = Blueprint("snapshots", __name__)

# 单行 UPSERT（存在则覆盖）
UPSERT_SNAPSHOT_ROW = """
INSERT INTO analytics_student_rank_snapshots
(snapshot_name, student_id, student_name, class_id, grade_id,
 subject_id, subject_name, exam_id,
 score, class_rank, grade_rank, level, class_size, grade_size)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(snapshot_name, student_id, COALESCE(subject_id, -1)) DO UPDATE SET
  student_name = excluded.student_name,
  class_id     = excluded.class_id,
  grade_id     = excluded.grade_id,
  exam_id      = COALESCE(excluded.exam_id, analytics_student_rank_snapshots.exam_id),
  score        = excluded.score,
  class_rank   = excluded.class_rank,
  grade_rank   = excluded.grade_rank,
  level        = excluded.level,
  class_size   = excluded.class_size,
  grade_size   = excluded.grade_size;
"""

@bp.get("/snapshots")
def list_snapshots():
    """
    例：
      GET /api/snapshots?snapshot_name=2025年第二学期末
      GET /api/snapshots?snapshot_name=2025年第二学期末&student_id=10001
      GET /api/snapshots?snapshot_name=2025年第二学期末&subject_total=1
      GET /api/snapshots?snapshot_name=2025年第二学期末&use_full_as_grade_size=1
    """
    name = request.args.get("snapshot_name")
    student_id = request.args.get("student_id", type=int)
    only_total = request.args.get("subject_total", type=int)  # 1=仅总分
    use_full_as_grade_size = request.args.get("use_full_as_grade_size", type=int) == 1

    if not name:
        return jsonify({"ok": False, "error": "snapshot_name_required"}), 400

    db = get_db()
    # ★ 联表 exams 取满分 total_score -> full
    sql = """
      SELECT
        srs.id, srs.snapshot_name, srs.student_id, srs.student_name,
        srs.class_id, srs.grade_id, srs.subject_id, srs.subject_name,
        srs.exam_id, srs.score, srs.class_rank, srs.grade_rank, srs.level,
        srs.class_size, srs.grade_size, srs.created_at,
        ex.total_score AS full
      FROM analytics_student_rank_snapshots AS srs
      LEFT JOIN learning_exams AS ex ON ex.id = srs.exam_id
      WHERE srs.snapshot_name = ?
    """
    params = [name]
    if student_id:
        sql += " AND srs.student_id = ?"
        params.append(student_id)
    if only_total == 1:
        sql += " AND srs.subject_id IS NULL"
    sql += " ORDER BY srs.student_id, (srs.subject_id IS NULL), srs.subject_id"

    rows = db.execute(sql, tuple(params)).fetchall()

    data = []
    for r in rows:
        d = dict(r)
        # 明确返回“满分”字段
        d["subject_total"] = d.get("full")
        # 兼容开关：把满分写进 grade_size（仅学科行 & 当前为空）
        if (
            use_full_as_grade_size
            and d.get("subject_id") is not None
            and (d.get("grade_size") is None)
            and (d.get("full") is not None)
        ):
            d["grade_size"] = d["full"]
        data.append(d)

    return jsonify({"ok": True, "count": len(data), "data": data})

@bp.post("/snapshots/upsert")
def upsert_snapshot_row():
    """
    单行写入/覆盖：
    POST /api/snapshots/upsert
    JSON:
    {
      "snapshot_name":"2025年第二学期末","student_id":10001,"student_name":"张三",
      "class_id":110000001400,"grade_id":10,"subject_id":82,"subject_name":"数学","exam_id":2025010382,
      "score":132,"class_rank":5,"grade_rank":36,"level":"A2","class_size":50,"grade_size":600
    }
    # subject_id 传 null 表示“总分行”
    """
    data = request.get_json(silent=True) or {}
    required = ["snapshot_name", "student_id", "class_id", "grade_id", "score"]
    missing = [k for k in required if data.get(k) is None]
    if missing:
        return jsonify({"ok": False, "error": "missing_fields", "fields": missing}), 400

    db = get_db()
    try:
        db.execute(
            UPSERT_SNAPSHOT_ROW,
            (
                data.get("snapshot_name"),
                data.get("student_id"),
                data.get("student_name"),
                data.get("class_id"),
                data.get("grade_id"),
                data.get("subject_id"),
                data.get("subject_name"),
                data.get("exam_id"),
                data.get("score"),
                data.get("class_rank"),
                data.get("grade_rank"),
                data.get("level"),
                data.get("class_size"),
                data.get("grade_size"),
            ),
        )
        db.commit()
        return jsonify({"ok": True})
    except Exception as e:
        db.rollback()
        return jsonify({"ok": False, "error": "upsert_failed", "detail": str(e)}), 500

@bp.post("/snapshots/bulk-upsert")
def bulk_upsert():
    """
    批量写入/覆盖：
    POST /api/snapshots/bulk-upsert
    JSON: { "rows": [ {...}, {...} ] }
    每个元素至少包含：
      snapshot_name, student_id, class_id, grade_id, score
    """
    payload = request.get_json(silent=True) or {}
    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows:
        return jsonify({"ok": False, "error": "rows_required"}), 400

    db = get_db()
    required = {"snapshot_name", "student_id", "class_id", "grade_id", "score"}
    try:
        cur = db.cursor()
        n = 0
        for r in rows:
            if not required.issubset(r.keys()):
                missing = sorted(required - set(r.keys()))
                db.rollback()
                return jsonify({"ok": False, "error": "missing_fields", "fields": missing}), 400
            cur.execute(
                UPSERT_SNAPSHOT_ROW,
                (
                    r.get("snapshot_name"),
                    r.get("student_id"),
                    r.get("student_name"),
                    r.get("class_id"),
                    r.get("grade_id"),
                    r.get("subject_id"),
                    r.get("subject_name"),
                    r.get("exam_id"),
                    r.get("score"),
                    r.get("class_rank"),
                    r.get("grade_rank"),
                    r.get("level"),
                    r.get("class_size"),
                    r.get("grade_size"),
                ),
            )
            n += 1
        db.commit()
        return jsonify({"ok": True, "written": n})
    except Exception as e:
        db.rollback()
        return jsonify({"ok": False, "error": "bulk_upsert_failed", "detail": str(e)}), 500
