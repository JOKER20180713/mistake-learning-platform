# -*- coding: utf-8 -*-
"""
供 school-feature 前端 fetch 端点使用（与 public/api/*.js 结构对齐）。
数据来自 education.db：exams / student_rank_snapshots / subjects。
"""
from __future__ import annotations

from collections import defaultdict

from flask import Blueprint, jsonify

from app.db import get_connection

bp = Blueprint("front_school_data", __name__)


def _subject_full_score_by_name(name: str | None) -> int:
    """
    按学科名称：语文、数学、英语满分 150；物理、化学、生物及政史地等其余学科满分 100。
    （不依赖 subjects.id，避免库中 id 与 81/82/83 不一致导致满分错误。）
    """
    n = (name or "").strip()
    if n in ("语文", "数学", "英语"):
        return 150
    return 100


@bp.get("/exam")
def list_exams():
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT snapshot_name
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name IS NOT NULL AND snapshot_name != ''
            ORDER BY snapshot_name
            """
        ).fetchall()
    finally:
        conn.close()
    data = [{"id": r[0], "title": r[0]} for r in rows]
    return jsonify({"code": 200, "message": "操作成功", "data": data})


@bp.get("/subject")
def list_subjects():
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, name FROM curriculum_subjects ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    data = [
        {
            "id": str(r[0]),
            "title": r[1],
            "fullScore": _subject_full_score_by_name(r[1]),
        }
        for r in rows
    ]
    return jsonify({"code": 200, "message": "操作成功", "data": data})


@bp.get("/ranking")
def list_ranking():
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT srs.id, srs.snapshot_name, srs.student_id, srs.student_name,
                   srs.class_id, COALESCE(cl.name, '') AS class_name,
                   srs.grade_id, COALESCE(gr.name, '') AS grade_name,
                   srs.subject_id, srs.score, srs.class_rank, srs.grade_rank
            FROM analytics_student_rank_snapshots srs
            LEFT JOIN school_org_classes cl ON cl.id = srs.class_id
            LEFT JOIN school_org_grades gr ON gr.id = srs.grade_id
            ORDER BY srs.snapshot_name, srs.student_id,
                     (CASE WHEN srs.subject_id IS NULL THEN 0 ELSE 1 END), srs.subject_id
            """
        ).fetchall()
    finally:
        conn.close()

    groups: dict[tuple[str, int], list] = defaultdict(list)
    for r in rows:
        snapshot = r[1]
        sid = int(r[2])
        groups[(snapshot, sid)].append(r)

    out = []
    for (snapshot, student_id), lst in sorted(
        groups.items(), key=lambda x: (x[0][0], x[0][1])
    ):
        first = lst[0]
        row: dict = {
            "id": f"{snapshot}_{student_id}",
            "examId": snapshot,
            "examName": snapshot,
            "studentId": str(student_id),
            "studentName": first[3] or "",
            "classId": str(first[4]),
            "className": first[5],
            "gradeId": str(first[6]),
            "gradeName": first[7],
        }
        for r in lst:
            subj = r[8]
            score = r[9]
            cr = r[10]
            gr = r[11]
            sv = float(score) if score is not None else 0.0
            if subj is None:
                row["total"] = sv
                row["total_classRanking"] = cr
                row["total_gradeRanking"] = gr
            else:
                sk = str(int(subj))
                row[sk] = sv
                row[f"{sk}_classRanking"] = cr
                row[f"{sk}_gradeRanking"] = gr
        out.append(row)

    return jsonify({"code": 200, "message": "操作成功", "data": out})


@bp.get("/score")
def list_score():
    """
    与 public/api/score.js 结构对齐：一行 = 某次考试 × 某学生 × 某学科 的总分。
    数据来自 student_rank_snapshots（subject_id 非空），用于考试分析雷达图/表格聚合。
    questions 暂空；柱状图依赖小题结构时可再扩展。
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT srs.snapshot_name, srs.student_id, srs.student_name,
                   srs.class_id, COALESCE(cl.name, '') AS class_name,
                   srs.grade_id, COALESCE(gr.name, '') AS grade_name,
                   srs.subject_id, srs.score
            FROM analytics_student_rank_snapshots srs
            LEFT JOIN school_org_classes cl ON cl.id = srs.class_id
            LEFT JOIN school_org_grades gr ON gr.id = srs.grade_id
            WHERE srs.subject_id IS NOT NULL
            ORDER BY srs.snapshot_name, srs.class_id, srs.student_id, srs.subject_id
            """
        ).fetchall()
    finally:
        conn.close()
    data = []
    for r in rows:
        snapshot = r[0]
        stu_id = r[1]
        subj = r[7]
        if subj is None:
            continue
        sid = int(subj)
        data.append(
            {
                "id": f"{snapshot}_{stu_id}_{sid}",
                "score": float(r[8]) if r[8] is not None else 0.0,
                "examId": snapshot,
                "examName": snapshot,
                "subjectId": str(sid),
                "classId": str(int(r[3])),
                "className": r[4] or "",
                "studentId": str(int(stu_id)),
                "studentName": r[2] or "",
                "gradeId": str(int(r[5])) if r[5] is not None else "",
                "gradeName": r[6] or "",
                "questions": {},
            }
        )
    return jsonify({"code": 200, "message": "操作成功", "data": data})


@bp.get("/question")
def list_question_types():
    """题型列表；题库侧未对接时返回空数组。"""
    return jsonify({"code": 200, "message": "操作成功", "data": []})
