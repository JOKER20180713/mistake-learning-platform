# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import math
import statistics
from collections import defaultdict
from typing import Any

from flask import Blueprint, jsonify, request

from app.algorithms.diagnosis import build_exam_diagnosis
from app.db import get_connection

bp = Blueprint("teacher_exams", __name__)


def _rows(conn, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _one(conn, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = _rows(conn, sql, params)
    return rows[0] if rows else None


def _table_count(conn, table: str) -> int:
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    except Exception:
        return 0


def _pack_snapshot_id(snapshot: str, class_id: Any, subject_id: Any) -> str:
    raw = f"{snapshot}|{class_id}|{subject_id}"
    token = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")
    return f"snap_{token}"


def _unpack_snapshot_id(exam_id: str) -> tuple[str, str, str] | None:
    if not exam_id.startswith("snap_"):
        return None
    token = exam_id[5:]
    token += "=" * (-len(token) % 4)
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        snapshot, class_id, subject_id = raw.split("|", 2)
        return snapshot, class_id, subject_id
    except Exception:
        return None


def _full_score(subject_name: str | None, total_score: Any = None) -> float:
    try:
        if total_score is not None and float(total_score) > 0:
            return float(total_score)
    except Exception:
        pass
    name = (subject_name or "").strip()
    if name in {"语文", "数学", "英语"}:
        return 150.0
    return 100.0


def _score_stats(scores: list[float], full_score: float) -> dict[str, Any]:
    if not scores:
        return {
            "student_count": 0,
            "average_score": 0,
            "max_score": 0,
            "min_score": 0,
            "median_score": 0,
            "standard_deviation": 0,
            "pass_rate": 0,
            "excellent_rate": 0,
            "low_score_rate": 0,
        }
    avg = sum(scores) / len(scores)
    return {
        "student_count": len(scores),
        "average_score": round(avg, 2),
        "max_score": round(max(scores), 2),
        "min_score": round(min(scores), 2),
        "median_score": round(statistics.median(scores), 2),
        "standard_deviation": round(statistics.pstdev(scores), 2) if len(scores) > 1 else 0,
        "pass_rate": round(sum(s >= full_score * 0.6 for s in scores) / len(scores), 4),
        "excellent_rate": round(sum(s >= full_score * 0.85 for s in scores) / len(scores), 4),
        "low_score_rate": round(sum(s < full_score * 0.6 for s in scores) / len(scores), 4),
    }


def _score_bands(scores: list[float], full_score: float) -> list[dict[str, Any]]:
    if not scores:
        return []
    bands = [
        ("优秀", full_score * 0.85, math.inf),
        ("良好", full_score * 0.75, full_score * 0.85),
        ("中等", full_score * 0.6, full_score * 0.75),
        ("待提升", 0, full_score * 0.6),
    ]
    out = []
    total = len(scores)
    for label, lo, hi in bands:
        count = sum((s >= lo) and (s < hi) for s in scores)
        out.append({"label": label, "count": count, "ratio": round(count / total, 4)})
    return out


def _student_tags(score: float, rank: Any, full_score: float, prev_score: float | None) -> list[str]:
    tags: list[str] = []
    if score >= full_score * 0.85:
        tags.append("优势学生")
    elif score < full_score * 0.6:
        tags.append("重点关注")
    if prev_score is not None:
        diff = score - prev_score
        if diff >= 10:
            tags.append("进步明显")
        elif diff <= -10:
            tags.append("波动下降")
    try:
        if rank and int(rank) <= 5:
            tags.append("班级前列")
    except Exception:
        pass
    return tags or ["稳定"]


def _snapshot_exam_list(conn) -> list[dict[str, Any]]:
    rows = _rows(
        conn,
        """
        SELECT
            srs.snapshot_name,
            srs.class_id,
            COALESCE(c.name, '') AS class_name,
            srs.grade_id,
            COALESCE(g.name, '') AS grade_name,
            srs.subject_id,
            COALESCE(srs.subject_name, sub.name, '') AS subject_name,
            COUNT(*) AS student_count,
            AVG(srs.score) AS average_score,
            MAX(srs.score) AS max_score,
            MIN(srs.score) AS min_score,
            MAX(srs.created_at) AS exam_date
        FROM analytics_student_rank_snapshots srs
        LEFT JOIN school_org_classes c ON c.id = srs.class_id
        LEFT JOIN school_org_grades g ON g.id = srs.grade_id
        LEFT JOIN curriculum_subjects sub ON sub.id = srs.subject_id
        WHERE srs.snapshot_name IS NOT NULL
          AND srs.snapshot_name != ''
          AND srs.subject_id IS NOT NULL
        GROUP BY
            srs.snapshot_name,
            srs.class_id,
            c.name,
            srs.grade_id,
            g.name,
            srs.subject_id,
            srs.subject_name,
            sub.name
        ORDER BY MAX(srs.created_at) DESC, srs.snapshot_name DESC
        """,
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        scores = [
            float(x["score"])
            for x in _rows(
                conn,
                """
                SELECT score FROM analytics_student_rank_snapshots
                WHERE snapshot_name=? AND class_id=? AND subject_id=?
                """,
                (r["snapshot_name"], r["class_id"], r["subject_id"]),
            )
        ]
        full = _full_score(r["subject_name"])
        out.append(
            {
                "exam_id": _pack_snapshot_id(r["snapshot_name"], r["class_id"], r["subject_id"]),
                "exam_name": r["snapshot_name"],
                "exam_type": "成绩快照",
                "exam_date": r["exam_date"] or "",
                "class_id": str(r["class_id"]),
                "class_name": r["class_name"],
                "grade_id": str(r["grade_id"] or ""),
                "grade_name": r["grade_name"],
                "subject_id": str(r["subject_id"]),
                "subject_name": r["subject_name"],
                "full_score": full,
                **_score_stats(scores, full),
                "question_count": 0,
            }
        )
    return _filter_exams(out)


def _record_exam_list(conn) -> list[dict[str, Any]]:
    rows = _rows(
        conn,
        """
        SELECT
            e.id AS exam_id,
            e.exam_name,
            COALESCE(et.type_key, '') AS exam_type,
            e.exam_time AS exam_date,
            e.class_id,
            COALESCE(c.name, '') AS class_name,
            e.grade_id,
            COALESCE(g.name, '') AS grade_name,
            e.subject_id,
            COALESCE(s.name, '') AS subject_name,
            e.total_score AS full_score,
            COALESCE(stats.student_count, 0) AS student_count,
            stats.average_score,
            stats.max_score,
            stats.min_score,
            (SELECT COUNT(*) FROM learning_exam_questions eq WHERE eq.exam_id=e.id) AS question_count
        FROM learning_exams e
        LEFT JOIN (
            SELECT exam_id,
                   COUNT(id) AS student_count,
                   AVG(total_score) AS average_score,
                   MAX(total_score) AS max_score,
                   MIN(total_score) AS min_score
            FROM learning_student_exam_records
            GROUP BY exam_id
        ) stats ON stats.exam_id=e.id
        LEFT JOIN school_org_classes c ON c.id = e.class_id
        LEFT JOIN school_org_grades g ON g.id = e.grade_id
        LEFT JOIN curriculum_subjects s ON s.id = e.subject_id
        LEFT JOIN learning_exam_types et ON et.id = e.exam_type_id
        ORDER BY e.exam_time DESC, e.id DESC
        """,
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        scores = [
            float(x["total_score"])
            for x in _rows(conn, "SELECT total_score FROM learning_student_exam_records WHERE exam_id=?", (r["exam_id"],))
        ]
        full = _full_score(r["subject_name"], r["full_score"])
        out.append(
            {
                **r,
                "exam_id": str(r["exam_id"]),
                "class_id": str(r["class_id"]),
                "grade_id": str(r["grade_id"] or ""),
                "subject_id": str(r["subject_id"]),
                "full_score": full,
                **_score_stats(scores, full),
            }
        )
    return _filter_exams(out)


def _filter_exams(exams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    class_id = (request.args.get("class_id") or "").strip()
    subject_id = (request.args.get("subject_id") or "").strip()
    keyword = (request.args.get("keyword") or "").strip().lower()
    if class_id:
        exams = [e for e in exams if str(e.get("class_id") or "") == class_id]
    if subject_id:
        exams = [e for e in exams if str(e.get("subject_id") or "") == subject_id]
    if keyword:
        exams = [
            e
            for e in exams
            if keyword in str(e.get("exam_name") or "").lower()
            or keyword in str(e.get("class_name") or "").lower()
            or keyword in str(e.get("subject_name") or "").lower()
        ]
    return exams


@bp.get("/teacher/exams")
def teacher_exams():
    conn = get_connection()
    try:
        if _table_count(conn, "learning_exams") > 0:
            exams = _record_exam_list(conn)
        else:
            exams = _snapshot_exam_list(conn)
    finally:
        conn.close()
    return jsonify({"ok": True, "data": exams})


def _snapshot_analysis(conn, packed_id: str) -> dict[str, Any] | None:
    unpacked = _unpack_snapshot_id(packed_id)
    if not unpacked:
        return None
    snapshot, class_id, subject_id = unpacked
    current = _rows(
        conn,
        """
        SELECT srs.*, COALESCE(c.name, '') AS class_name, COALESCE(g.name, '') AS grade_name,
               COALESCE(srs.subject_name, sub.name, '') AS subject_name
        FROM analytics_student_rank_snapshots srs
        LEFT JOIN school_org_classes c ON c.id=srs.class_id
        LEFT JOIN school_org_grades g ON g.id=srs.grade_id
        LEFT JOIN curriculum_subjects sub ON sub.id=srs.subject_id
        WHERE srs.snapshot_name=? AND srs.class_id=? AND srs.subject_id=?
        ORDER BY COALESCE(srs.class_rank, 999999), srs.student_id
        """,
        (snapshot, class_id, subject_id),
    )
    if not current:
        return None
    subject_name = current[0]["subject_name"]
    full = _full_score(subject_name)
    scores = [float(r["score"]) for r in current]
    exam = {
        "exam_id": packed_id,
        "exam_name": snapshot,
        "exam_type": "成绩快照",
        "exam_date": current[0].get("created_at") or "",
        "class_id": str(class_id),
        "class_name": current[0]["class_name"],
        "grade_id": str(current[0]["grade_id"] or ""),
        "grade_name": current[0]["grade_name"],
        "subject_id": str(subject_id),
        "subject_name": subject_name,
        "full_score": full,
        **_score_stats(scores, full),
        "question_count": 0,
    }
    snapshots = _rows(
        conn,
        """
        SELECT snapshot_name, MAX(created_at) AS exam_date, AVG(score) AS avg_score
        FROM analytics_student_rank_snapshots
        WHERE class_id=? AND subject_id=?
        GROUP BY snapshot_name
        ORDER BY MAX(created_at), snapshot_name
        """,
        (class_id, subject_id),
    )
    prev_by_student: dict[str, dict[str, Any]] = {}
    names = [r["snapshot_name"] for r in snapshots]
    pos = names.index(snapshot) if snapshot in names else -1
    if pos > 0:
        prev_name = names[pos - 1]
        prev_rows = _rows(
            conn,
            """
            SELECT student_id, score, class_rank
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name=? AND class_id=? AND subject_id=?
            """,
            (prev_name, class_id, subject_id),
        )
        prev_by_student = {str(r["student_id"]): r for r in prev_rows}
    students = []
    for r in current:
        sid = str(r["student_id"])
        score = float(r["score"])
        prev = prev_by_student.get(sid)
        prev_score = float(prev["score"]) if prev else None
        prev_rank = int(prev["class_rank"]) if prev and prev.get("class_rank") is not None else None
        rank = int(r["class_rank"]) if r.get("class_rank") is not None else None
        students.append(
            {
                "student_id": sid,
                "student_name": r["student_name"] or "",
                "score": score,
                "class_rank": rank,
                "grade_rank": r.get("grade_rank"),
                "score_change": round(score - prev_score, 2) if prev_score is not None else None,
                "rank_change": prev_rank - rank if prev_rank is not None and rank is not None else None,
                "tags": _student_tags(score, rank, full, prev_score),
            }
        )
    return _analysis_payload(exam, snapshots, scores, students, [], [])


def _record_analysis(conn, exam_id: str) -> dict[str, Any] | None:
    exam = _one(
        conn,
        """
        SELECT e.id AS exam_id, e.exam_name, COALESCE(et.type_key, '') AS exam_type,
               e.exam_time AS exam_date, e.class_id, COALESCE(c.name, '') AS class_name,
               e.grade_id, COALESCE(g.name, '') AS grade_name, e.subject_id,
               COALESCE(s.name, '') AS subject_name, e.total_score AS full_score,
               (SELECT COUNT(*) FROM learning_exam_questions eq WHERE eq.exam_id=e.id) AS question_count
        FROM learning_exams e
        LEFT JOIN school_org_classes c ON c.id=e.class_id
        LEFT JOIN school_org_grades g ON g.id=e.grade_id
        LEFT JOIN curriculum_subjects s ON s.id=e.subject_id
        LEFT JOIN learning_exam_types et ON et.id=e.exam_type_id
        WHERE e.id=?
        """,
        (exam_id,),
    )
    if not exam:
        return None
    full = _full_score(exam["subject_name"], exam["full_score"])
    rows = _rows(
        conn,
        """
        SELECT r.*, st.name AS student_name
        FROM learning_student_exam_records r
        LEFT JOIN student_profiles st ON st.id=r.student_id
        WHERE r.exam_id=?
        ORDER BY r.total_score DESC, r.student_id
        """,
        (exam_id,),
    )
    scores = [float(r["total_score"]) for r in rows]
    rank_map = {str(r["student_id"]): i + 1 for i, r in enumerate(rows)}
    students = []
    for r in rows:
        score = float(r["total_score"])
        rank = rank_map[str(r["student_id"])]
        students.append(
            {
                "student_id": str(r["student_id"]),
                "student_name": r["student_name"] or "",
                "score": score,
                "class_rank": rank,
                "grade_rank": None,
                "score_change": None,
                "rank_change": None,
                "tags": _student_tags(score, rank, full, None),
            }
        )
    exam = {
        **exam,
        "exam_id": str(exam["exam_id"]),
        "class_id": str(exam["class_id"]),
        "grade_id": str(exam["grade_id"] or ""),
        "subject_id": str(exam["subject_id"]),
        "full_score": full,
        **_score_stats(scores, full),
    }
    trend = _rows(
        conn,
        """
        SELECT e.id AS exam_id, e.exam_name AS snapshot_name, e.exam_time AS exam_date,
               AVG(r.total_score) AS avg_score
        FROM learning_exams e
        LEFT JOIN learning_student_exam_records r ON r.exam_id=e.id
        WHERE e.class_id=? AND e.subject_id=?
        GROUP BY e.id
        ORDER BY e.exam_time, e.id
        """,
        (exam["class_id"], exam["subject_id"]),
    )
    questions = _question_stats(conn, exam_id)
    knowledge = _knowledge_stats(conn, exam_id)
    return _analysis_payload(exam, trend, scores, students, questions, knowledge)


def _question_stats(conn, exam_id: str) -> list[dict[str, Any]]:
    if _table_count(conn, "learning_student_exam_question_results") <= 0:
        return []
    rows = _rows(
        conn,
        """
        SELECT eq.id AS exam_question_id, eq.question_id, eq.question_order, eq.score AS full_score,
               AVG(r.score_obtained) AS average_score,
               SUM(CASE WHEN r.is_correct=1 THEN 1 ELSE 0 END) AS correct_count,
               COUNT(r.id) AS answer_count
        FROM learning_exam_questions eq
        LEFT JOIN learning_student_exam_question_results r ON r.exam_question_id=eq.id
        WHERE eq.exam_id=?
        GROUP BY eq.id
        ORDER BY eq.question_order
        """,
        (exam_id,),
    )
    out = []
    for r in rows:
        total = int(r["answer_count"] or 0)
        full = float(r["full_score"] or 0)
        avg = float(r["average_score"] or 0)
        out.append(
            {
                "exam_question_id": r["exam_question_id"],
                "qid": str(r["question_id"]),
                "question_no": str(r["question_order"]),
                "full_score": full,
                "average_score": round(avg, 2),
                "score_rate": round(avg / full, 4) if full else 0,
                "correct_rate": round(float(r["correct_count"] or 0) / total, 4) if total else 0,
                "answer_count": total,
            }
        )
    return out


def _knowledge_stats(conn, exam_id: str) -> list[dict[str, Any]]:
    if _table_count(conn, "learning_student_exam_question_results") <= 0:
        return []
    rows = _rows(
        conn,
        """
        SELECT kp.id AS knowledge_id, kp.name AS knowledge_name,
               COUNT(DISTINCT eq.question_id) AS question_count,
               AVG(CASE WHEN eq.score > 0 THEN r.score_obtained / eq.score ELSE NULL END) AS score_rate
        FROM learning_exam_questions eq
        JOIN question_bank_question_knowledge_points qkp ON qkp.question_id=eq.question_id
        JOIN curriculum_knowledge_points kp ON kp.id=qkp.knowledge_point_id
        LEFT JOIN learning_student_exam_question_results r ON r.exam_question_id=eq.id
        WHERE eq.exam_id=?
        GROUP BY kp.id
        ORDER BY score_rate ASC, question_count DESC
        LIMIT 80
        """,
        (exam_id,),
    )
    return [
        {
            "knowledge_id": str(r["knowledge_id"]),
            "knowledge_name": r["knowledge_name"],
            "question_count": int(r["question_count"] or 0),
            "score_rate": round(float(r["score_rate"] or 0), 4),
        }
        for r in rows
    ]


def _analysis_payload(
    exam: dict[str, Any],
    trend_rows: list[dict[str, Any]],
    scores: list[float],
    students: list[dict[str, Any]],
    questions: list[dict[str, Any]],
    knowledge: list[dict[str, Any]],
) -> dict[str, Any]:
    full = float(exam.get("full_score") or 100)
    exam["score_bands"] = _score_bands(scores, full)
    trend = [
        {
            "exam_id": r.get("exam_id") or "",
            "exam_name": r.get("snapshot_name") or r.get("exam_name") or "",
            "exam_date": r.get("exam_date") or "",
            "average_score": round(float(r.get("avg_score") or 0), 2),
        }
        for r in trend_rows
    ]
    diagnosis = build_exam_diagnosis(exam, questions, knowledge, students)
    return {
        "exam": exam,
        "trend": trend,
        "students": students,
        "questions": questions,
        "knowledge_points": knowledge,
        "diagnosis": diagnosis,
    }


def _diagnosis_summary(exam: dict[str, Any], questions: list[dict[str, Any]], knowledge: list[dict[str, Any]]) -> str:
    if not exam.get("student_count"):
        return "当前考试暂无学生成绩明细，已完成接口接入，导入成绩后会自动生成分析。"
    avg = exam.get("average_score", 0)
    if not questions and not knowledge:
        return f"本次考试班级均分 {avg}，已有总分分析；题目得分和知识点得分明细尚未入库。"
    return f"本次考试班级均分 {avg}，系统已识别低得分题目和薄弱知识点，可用于后续分层讲评。"


def _suggestions(
    exam: dict[str, Any],
    weak_questions: list[dict[str, Any]],
    weak_kps: list[dict[str, Any]],
    focus_students: list[dict[str, Any]],
) -> list[str]:
    out: list[str] = []
    if weak_questions:
        qs = "、".join(str(q["question_no"]) for q in weak_questions[:3])
        out.append(f"优先讲评第 {qs} 题，重点关注得分率最低的题目。")
    if weak_kps:
        names = "、".join(k["knowledge_name"] for k in weak_kps[:3])
        out.append(f"围绕 {names} 安排一次针对性巩固。")
    if focus_students:
        out.append(f"对 {len(focus_students)} 名低于及格线学生下发基础补差任务。")
    if not out:
        out.append("导入题目得分或知识点映射后，可生成更细的讲评和补救建议。")
    return out


@bp.get("/teacher/exams/<exam_id>/analysis")
def teacher_exam_analysis(exam_id: str):
    conn = get_connection()
    try:
        if exam_id.startswith("snap_"):
            data = _snapshot_analysis(conn, exam_id)
        else:
            data = _record_analysis(conn, exam_id)
    finally:
        conn.close()
    if not data:
        return jsonify({"ok": False, "error": "exam_not_found"}), 404
    return jsonify({"ok": True, "data": data})


@bp.get("/teacher/exams/<exam_id>/questions/<qid>/lost-students")
def teacher_question_lost_students(exam_id: str, qid: str):
    conn = get_connection()
    try:
        rows = _rows(
            conn,
            """
            SELECT st.id AS student_id, st.name AS student_name, r.score_obtained, eq.score AS full_score
            FROM learning_exam_questions eq
            JOIN learning_student_exam_question_results r ON r.exam_question_id=eq.id
            JOIN learning_student_exam_records rec ON rec.id=r.record_id
            JOIN student_profiles st ON st.id=rec.student_id
            WHERE eq.exam_id=? AND CAST(eq.question_id AS TEXT)=?
              AND r.score_obtained < eq.score
            ORDER BY r.score_obtained ASC, st.id
            """,
            (exam_id, qid),
        )
    except Exception:
        rows = []
    finally:
        conn.close()
    return jsonify({"ok": True, "data": rows})
