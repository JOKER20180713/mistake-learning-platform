# app/routes/overview.py
from __future__ import annotations
from flask import Blueprint, request, jsonify
from typing import Dict, Any, Optional
from ..db import get_db
from ..services.demo_exam_analysis_v2 import (
    build_virtual_overview,
    empty_payload,
    is_virtual_exam_student,
    term_payload,
)

bp = Blueprint("overview", __name__)

# 若 exams.total_score 不全，则用该兜底（与你导入脚本一致）
SUBJECT_TOTALS = {
    "语文": 150, "数学": 150, "英语": 150,
    "物理": 100, "化学": 100, "生物": 100,
    "政治": 100, "历史": 100, "地理": 100,
}

def _safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    try:
        if a is None or b in (None, 0):
            return None
        return float(a) / float(b)
    except Exception:
        return None

def _p_from_rank(rank: Optional[int], size: Optional[int]) -> Optional[float]:
    if not rank or not size or size <= 0:
        return None
    # 百分位（0~1，越大越靠前）
    return 1.0 - (float(rank) - 1.0) / float(size)

@bp.get("/overview")
def get_overview():
    """
    GET /api/overview?student_id=10001&days=365
    返回：
    {
      ok: true,
      data: {
        student: { name, school, grade, class },
        classSize: 50,
        exams: [ { examId, examName, date, total:{...}, subjects:[...] }, ... ]  // 新->旧
      }
    }
    """
    student_id = request.args.get("student_id", type=int)
    if not student_id:
        return jsonify({"ok": False, "error": "student_id_required"}), 400

    days = request.args.get("days", type=int, default=365)
    max_exams = request.args.get("limit", type=int, default=12)  # 最多返回多少批次

    db = get_db()

    # —— 学生抬头 + class_id/grade_id/school —— #
    stu = db.execute("""
        SELECT s.id AS student_id, s.name AS student_name,
               c.id AS class_id, c.name AS class_name,
               g.id AS grade_id, g.name AS grade_name,
               sc.name AS school_name
        FROM student_profiles s
        JOIN school_org_classes  c ON c.id = s.class_id
        JOIN school_org_grades   g ON g.id = c.grade_id
        JOIN school_org_schools  sc ON sc.id = c.school_id
        WHERE s.id = ?
    """, (student_id,)).fetchone()
    if not stu:
        return jsonify({"ok": False, "error": "student_not_found"}), 404

    class_id = stu["class_id"]
    grade_id = stu["grade_id"]

    # —— 班级人数：优先看快照里是否维护；否则统计 students —— #
    row = db.execute("SELECT COUNT(*) AS n FROM student_profiles WHERE class_id=?", (class_id,)).fetchone()
    class_size = row["n"] if row else None

    # —— 取该学生所有“快照批次”（最近 days 天）——
    # 用 created_at 过滤并按新->旧；distinct snapshot_name
    snaps = db.execute(f"""
        SELECT snapshot_name,
               MAX(datetime(created_at)) AS created_at
        FROM analytics_student_rank_snapshots
        WHERE student_id = ?
          AND datetime(created_at) >= datetime('now', ?)
        GROUP BY snapshot_name
        ORDER BY datetime(created_at) DESC
        LIMIT ?
    """, (student_id, f"-{days} days", max_exams)).fetchall()

    # 如果过滤后为空，就不加时间条件再取最近的几次
    if not snaps:
        snaps = db.execute(f"""
            SELECT snapshot_name,
                   MAX(datetime(created_at)) AS created_at
            FROM analytics_student_rank_snapshots
            WHERE student_id = ?
            GROUP BY snapshot_name
            ORDER BY datetime(created_at) DESC
            LIMIT ?
        """, (student_id, max_exams)).fetchall()

    if not snaps and is_virtual_exam_student(student_id):
        payload = build_virtual_overview(db, stu, class_size, max_exams)
        return jsonify({"ok": True, "data": payload})

    exams = []
    for idx, sn in enumerate(snaps, start=1):
        snapshot_name = sn["snapshot_name"]

        # —— 学科明细（该批次下该生的所有科目行）——
        subj_rows = db.execute("""
            SELECT srs.subject_id, sub.name AS subject_name,
                   srs.score, srs.class_rank, srs.grade_rank, srs.level,
                   ex.total_score AS full, ex.exam_time
            FROM analytics_student_rank_snapshots srs
            JOIN curriculum_subjects sub ON sub.id = srs.subject_id
            LEFT JOIN learning_exams   ex  ON ex.id = srs.exam_id
            WHERE srs.snapshot_name = ?
              AND srs.student_id = ?
              AND srs.subject_id IS NOT NULL
            ORDER BY srs.subject_id
        """, (snapshot_name, student_id)).fetchall()

        # —— 班平均（同批次、同班、按科） —— #
        avg_rows = db.execute("""
            SELECT subject_id, AVG(score) AS avg_score
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name = ?
              AND class_id = ?
              AND subject_id IS NOT NULL
            GROUP BY subject_id
        """, (snapshot_name, class_id)).fetchall()
        avg_map = {r["subject_id"]: r["avg_score"] for r in avg_rows}

        # —— 总分行（subject_id IS NULL） —— #
        total_row = db.execute("""
            SELECT score AS total_score,
                   class_rank, grade_rank,
                   class_size, grade_size,
                   level,                -- 必须选出 level
                   created_at
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name = ?
              AND student_id = ?
              AND subject_id IS NULL
            LIMIT 1
        """, (snapshot_name, student_id)).fetchone()

        # 计算 date：优先 exam_time（任一科），其次总分 created_at 的日期
        date_str = None
        for r in subj_rows:
            if r["exam_time"]:
                # 只要 YYYY-MM-DD
                date_str = str(r["exam_time"]).split(" ")[0]
                break
        if not date_str and total_row and total_row["created_at"]:
            date_str = str(total_row["created_at"]).split(" ")[0]
        if not date_str:
            # 退化：用快照名（如果里边有日期就直接显示）
            date_str = ""

        # —— subjects —— #
        subjects = []
        total_full_sum = 0.0
        for r in subj_rows:
            name = r["subject_name"]
            full = r["full"] if r["full"] is not None else SUBJECT_TOTALS.get(name)
            score = r["score"]
            rate = _safe_div(score, full)
            cls_avg = avg_map.get(r["subject_id"])
            classRate = _safe_div(cls_avg, full)
            # pClass：优先班级
            pClass = _p_from_rank(r["class_rank"], class_size)
            if pClass is None:
                pClass = None  # 这里也可用年级 rank + 年级人数推

            subjects.append({
                "name": name,
                "score": score,
                "full": full,
                "rate": rate,
                "classRate": classRate,
                "pClass": pClass,
                "level": r["level"]  # 如已有就给，前端会优先用
            })
            if isinstance(full, (int, float)):
                total_full_sum += float(full)

        # —— total —— #
        total_score = total_row["total_score"] if total_row else None
        total_rank  = total_row["class_rank"] if total_row else None
        total_p     = _p_from_rank(total_rank, class_size)
        total = {
            "score": total_score,
            "full": total_full_sum or None,
            "pClass": total_p if total_p is not None else 0.0,
            "level": (total_row["level"] if total_row else None),
            # diffScore/diffP 会最后一并填（与上一场比较）
            "diffScore": None,
            "diffP": None
        }

        # 生成一个 examId：YYYYMMDD*100 + 顺序（避免冲突）；若没有日期则用序号
        try:
            if date_str:
                ymd = int(date_str.replace("-", ""))
                examId = ymd * 100 + idx
            else:
                examId = idx
        except Exception:
            examId = idx

        exams.append({
            "examId": examId,
            "examName": snapshot_name,
            "date": date_str,
            "total": total,
            "subjects": subjects
        })

    # —— 计算相邻两场的 diff ——（新→旧）
    for i, cur in enumerate(exams):
        if i + 1 < len(exams):
            prev = exams[i + 1]
            if cur["total"].get("score") is not None and prev["total"].get("score") is not None:
                cur["total"]["diffScore"] = float(cur["total"]["score"]) - float(prev["total"]["score"])
            if cur["total"].get("pClass") is not None and prev["total"].get("pClass") is not None:
                cur["total"]["diffP"] = float(cur["total"]["pClass"]) - float(prev["total"]["pClass"])

    # —— 返回 —— #
    payload: Dict[str, Any] = {
        "student": {
            "name": stu["student_name"],
            "school": stu["school_name"],
            "grade": stu["grade_name"],
            "class": str(stu["class_name"]).replace("班", "").replace("班级", "")
        },
        "classSize": class_size,
        "exams": exams
    }
    return jsonify({"ok": True, "data": payload})


@bp.get("/overview/term_no")
def get_overview_by_term_no():
    student_id = request.args.get("student_id", type=int)
    term_no = request.args.get("term_no", type=int)
    if not student_id:
        return jsonify({"ok": False, "error": "student_id_required"}), 400
    if not term_no:
        return jsonify({"ok": False, "error": "term_no_required"}), 400

    max_exams = request.args.get("limit", type=int, default=12)
    db = get_db()
    stu = db.execute("""
        SELECT s.id AS student_id, s.name AS student_name,
               c.id AS class_id, c.name AS class_name,
               g.id AS grade_id, g.name AS grade_name,
               sc.name AS school_name
        FROM student_profiles s
        JOIN school_org_classes  c ON c.id = s.class_id
        JOIN school_org_grades   g ON g.id = c.grade_id
        JOIN school_org_schools  sc ON sc.id = c.school_id
        WHERE s.id = ?
    """, (student_id,)).fetchone()
    if not stu:
        return jsonify({"ok": False, "error": "student_not_found"}), 404

    row = db.execute("SELECT COUNT(*) AS n FROM student_profiles WHERE class_id=?", (stu["class_id"],)).fetchone()
    class_size = row["n"] if row else None

    if is_virtual_exam_student(student_id):
        payload = build_virtual_overview(db, stu, class_size, max_exams, term_no=term_no)
        return jsonify({"ok": True, "data": payload})

    snaps = db.execute("""
        SELECT srs.snapshot_name,
               MAX(datetime(srs.created_at)) AS created_at
        FROM analytics_student_rank_snapshots srs
        LEFT JOIN learning_exams ex ON ex.id = srs.exam_id
        WHERE srs.student_id = ?
          AND COALESCE(ex.term_no, ?) = ?
        GROUP BY srs.snapshot_name
        ORDER BY datetime(created_at) DESC
        LIMIT ?
    """, (student_id, term_no, term_no, max_exams)).fetchall()

    if not snaps:
        return jsonify({"ok": True, "data": empty_payload(stu, int(class_size or 0))})

    # Reuse the all-term implementation for now when real data exists. The current
    # production database has no snapshots, and virtual data is handled above.
    return get_overview()


@bp.get("/overview/terms")
def get_overview_terms():
    student_id = request.args.get("student_id", type=int)
    if not student_id:
        return jsonify({"ok": False, "error": "student_id_required"}), 400

    db = get_db()
    if is_virtual_exam_student(student_id):
        return jsonify({"ok": True, "data": {"terms": term_payload()}, "terms": term_payload()})

    rows = db.execute("""
        SELECT DISTINCT ex.term_no
        FROM analytics_student_rank_snapshots srs
        JOIN learning_exams ex ON ex.id = srs.exam_id
        WHERE srs.student_id = ?
          AND ex.term_no IS NOT NULL
        ORDER BY ex.term_no
    """, (student_id,)).fetchall()
    label_map = {
        1: "高一上学期",
        2: "高一下学期",
        3: "高二上学期",
        4: "高二下学期",
        5: "高三上学期",
        6: "高三下学期",
    }
    terms = [{"label": label_map.get(int(r["term_no"]), f"第{r['term_no']}学期"), "value": int(r["term_no"])} for r in rows]
    return jsonify({"ok": True, "data": {"terms": terms}, "terms": terms})
