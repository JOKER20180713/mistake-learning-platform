# app/routes/school_teacher/knowledge.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from flask import Blueprint, jsonify, request

from app.algorithms.mastery import (
    DEFAULT_MASTERY_POLICY,
    average_mastery,
    layer_label,
    summarize_class,
    weighted_mastery,
)
from app.db import get_connection
from app.routes.report import _as_int, _get_subject_id, _rate01

bp = Blueprint("school_teacher_knowledge", __name__)


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table_name,),
    ).fetchone()
    return bool(row)


def _table_columns(conn, table_name: str) -> set[str]:
    try:
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    except Exception:
        return set()


def _date_filter(cols: set[str], aliases: tuple[str, ...] = ("created_at", "updated_at", "assigned_date"), prefix: str = "") -> str:
    parts = [f"{prefix}{col}" for col in aliases if col in cols]
    if not parts:
        return ""
    expr = parts[0] if len(parts) == 1 else "COALESCE(" + ", ".join(parts) + ")"
    # Stored timestamps use sortable ISO text in both SQLite and PostgreSQL.
    # Avoid wrapping a nested COALESCE in SQLite's datetime(), which cannot be
    # translated reliably by the PostgreSQL compatibility layer.
    return f"AND ({expr} IS NULL OR CAST({expr} AS TEXT) >= datetime('now', ?))"


def _count_table_by_student(conn, table_name: str, student_id: int, days: int) -> int:
    if not _table_exists(conn, table_name):
        return 0
    cols = _table_columns(conn, table_name)
    if "student_id" not in cols:
        return 0
    time_filter = _date_filter(cols)
    params: list[Any] = [student_id]
    if time_filter:
        params.append(f"-{days} days")
    row = conn.execute(
        f"SELECT COUNT(*) AS n FROM {table_name} WHERE student_id=? {time_filter}",
        params,
    ).fetchone()
    return int(row["n"] if isinstance(row, sqlite3.Row) else row[0]) if row else 0


def _count_generated_books(conn, student_id: int, days: int = 180) -> int:
    return _count_table_by_student(conn, "learning_practice_books", student_id, days) + _count_table_by_student(conn, "learning_mistake_books", student_id, days)


def _count_mistake_questions(conn, student_id: int, days: int = 180) -> int:
    if _table_exists(conn, "learning_mistake_books") and _table_exists(conn, "learning_mistake_book_items"):
        b_cols = _table_columns(conn, "learning_mistake_books")
        q_cols = _table_columns(conn, "learning_mistake_book_items")
        if {"id", "student_id"}.issubset(b_cols) and ("mistake_id" in q_cols):
            id_expr = (
                "COALESCE(CAST(q.question_id AS TEXT), CAST(q.qid AS TEXT))"
                if {"question_id", "qid"}.issubset(q_cols)
                else "CAST(q.question_id AS TEXT)"
                if "question_id" in q_cols
                else "CAST(q.qid AS TEXT)"
            )
            time_filter = _date_filter(b_cols, prefix="b.")
            params: list[Any] = [student_id]
            if time_filter:
                params.append(f"-{days} days")
            row = conn.execute(
                f"""
                SELECT COUNT(DISTINCT {id_expr}) AS n
                FROM learning_mistake_books b
                JOIN learning_mistake_book_items q ON q.mistake_id=b.id
                WHERE b.student_id=?
                  AND {id_expr} IS NOT NULL
                  AND CAST({id_expr} AS TEXT) <> ''
                  {time_filter}
                """,
                params,
            ).fetchone()
            count = int(row["n"] if isinstance(row, sqlite3.Row) else row[0]) if row else 0
            if count:
                return count

    if _table_exists(conn, "learning_student_question_attempts"):
        cols = _table_columns(conn, "learning_student_question_attempts")
        if {"student_id", "question_id", "is_correct"}.issubset(cols):
            time_filter = _date_filter(cols)
            params = [student_id]
            if time_filter:
                params.append(f"-{days} days")
            row = conn.execute(
                f"""
                SELECT COUNT(DISTINCT question_id) AS n
                FROM learning_student_question_attempts
                WHERE student_id=?
                  AND COALESCE(is_correct, 0)=0
                  {time_filter}
                """,
                params,
            ).fetchone()
            count = int(row["n"] if isinstance(row, sqlite3.Row) else row[0]) if row else 0
            if count:
                return count

    if _table_exists(conn, "analytics_student_knowledge_question_results"):
        cols = _table_columns(conn, "analytics_student_knowledge_question_results")
        if {"student_id", "question_id", "score"}.issubset(cols):
            time_filter = _date_filter(cols, aliases=("last_updated", "assigned_at", "created_at"))
            params = [student_id]
            if time_filter:
                params.append(f"-{days} days")
            row = conn.execute(
                f"""
                SELECT COUNT(DISTINCT question_id) AS n
                FROM analytics_student_knowledge_question_results
                WHERE student_id=?
                  AND COALESCE(score, 0) < 1
                  {time_filter}
                """,
                params,
            ).fetchone()
            return int(row["n"] if isinstance(row, sqlite3.Row) else row[0]) if row else 0

    return 0


def _latest_exam_score(conn, student_id: int) -> tuple[float | None, str | None]:
    if not _table_exists(conn, "learning_student_exam_records"):
        return None, None
    record_cols = _table_columns(conn, "learning_student_exam_records")
    if not {"student_id", "exam_id", "total_score"}.issubset(record_cols):
        return None, None

    has_exams = _table_exists(conn, "learning_exams")
    if has_exams:
        row = conn.execute(
            """
            SELECT r.total_score AS score, e.exam_name AS exam_name
            FROM learning_student_exam_records r
            LEFT JOIN learning_exams e ON e.id = r.exam_id
            WHERE r.student_id=?
              AND r.total_score IS NOT NULL
              AND COALESCE(r.is_completed, 1)=1
            ORDER BY COALESCE(e.exam_time, e.created_at) DESC, r.id DESC
            LIMIT 1
            """,
            (student_id,),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT total_score AS score, NULL AS exam_name
            FROM learning_student_exam_records
            WHERE student_id=?
              AND total_score IS NOT NULL
              AND COALESCE(is_completed, 1)=1
            ORDER BY id DESC
            LIMIT 1
            """,
            (student_id,),
        ).fetchone()

    if not row or row["score"] is None:
        return None, None
    return float(row["score"]), str(row["exam_name"] or "")


def _textbook_mastery(conn, student_id: int, book_id: int | None) -> float | None:
    if not book_id or not _table_exists(conn, "analytics_student_textbook_mastery"):
        return None
    cols = _table_columns(conn, "analytics_student_textbook_mastery")
    if not {"student_id", "book_id", "mastery_score"}.issubset(cols):
        return None
    row = conn.execute(
        """
        SELECT mastery_score
        FROM analytics_student_textbook_mastery
        WHERE student_id=? AND book_id=?
        LIMIT 1
        """,
        (student_id, book_id),
    ).fetchone()
    if not row or row["mastery_score"] is None:
        return None
    return _rate01(row["mastery_score"])


def _textbook_mastery_summary(conn, student_id: int, book_id: int | None) -> dict[str, Any]:
    if not book_id:
        return {"weak_count": 0, "practice_count": 0, "class_average": None}
    row = conn.execute("SELECT class_id FROM student_profiles WHERE id=?", (student_id,)).fetchone()
    class_id = int(row[0]) if row and row[0] is not None else None
    mastery_row = conn.execute(
        """
        SELECT COALESCE(weak_count, 0), COALESCE(practice_count, 0)
        FROM analytics_student_textbook_mastery
        WHERE student_id=? AND book_id=?
        """,
        (student_id, book_id),
    ).fetchone()
    class_average = None
    if class_id:
        avg_row = conn.execute(
            """
            SELECT avg_mastery
            FROM analytics_class_textbook_mastery
            WHERE class_id=? AND book_id=?
            """,
            (class_id, book_id),
        ).fetchone()
        if avg_row and avg_row[0] is not None:
            class_average = _rate01(avg_row[0])
    return {
        "weak_count": int(mastery_row[0] or 0) if mastery_row else 0,
        "practice_count": int(mastery_row[1] or 0) if mastery_row else 0,
        "class_average": class_average,
    }


def _weighted_mean(pairs: list[tuple[float, float]]) -> float:
    return weighted_mastery(pairs)


def _node_numeric_id(node_id: str | None) -> int | None:
    text = str(node_id or "").strip()
    if ":" in text:
        text = text.split(":", 1)[1]
    return _as_int(text)


def _descendant_kp_ids(conn, *, root_id: int, subject_id: int) -> list[int]:
    rows = conn.execute(
        """
        SELECT id, parent_id
        FROM curriculum_knowledge_points
        WHERE subject_id = ?
        """,
        (subject_id,),
    ).fetchall()
    children: dict[int, list[int]] = defaultdict(list)
    kp_ids: set[int] = set()
    for row in rows:
        kid = int(row["id"])
        kp_ids.add(kid)
        if row["parent_id"] is not None:
            children[int(row["parent_id"])].append(kid)

    if root_id not in kp_ids:
        return [root_id]

    out: list[int] = []
    stack = [root_id]
    seen: set[int] = set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        out.append(cur)
        stack.extend(children.get(cur, []))
    return out


def _student_layer(mastery: float) -> str:
    return layer_label(mastery)


def _layer_tone(layer: str) -> str:
    if layer.startswith("A"):
        return "ok"
    if layer.startswith("C"):
        return "danger"
    return "warn"


def _avg(values: list[float]) -> float:
    return average_mastery(values)


@bp.get("/school/student-profile-summary")
def student_profile_summary():
    student_id = _as_int(request.args.get("student_id"))
    book_id = _as_int(request.args.get("book_id"))
    days = _as_int(request.args.get("days")) or 180
    days = max(1, min(days, 730))
    if not student_id:
        return jsonify({"ok": False, "error": "missing_student_id"}), 400

    conn = get_connection()
    try:
        conn.row_factory = sqlite3.Row
        score, exam_name = _latest_exam_score(conn, student_id)
        textbook_mastery = _textbook_mastery(conn, student_id, book_id)
        mastery_summary = _textbook_mastery_summary(conn, student_id, book_id)
        layer = layer_label(textbook_mastery) if textbook_mastery is not None else "暂无层级"
        return jsonify({"ok": True, "data": {
            "student_id": str(student_id),
            "window_days": days,
            "latest_score": score,
            "latest_exam_name": exam_name,
            "has_latest_score": score is not None,
            "textbook_mastery": textbook_mastery,
            "has_textbook_mastery": textbook_mastery is not None,
            "mistake_count_6m": _count_mistake_questions(conn, student_id, days),
            "mistake_count_30d": _count_mistake_questions(conn, student_id, days),
            "practice_book_count": _count_generated_books(conn, student_id, days),
            "layer": layer,
            "mastery_policy": DEFAULT_MASTERY_POLICY.payload(),
            **mastery_summary,
        }})
    finally:
        conn.close()


@bp.get("/school/knowledge/class-node-ranking")
def class_node_ranking():
    class_id = _as_int(request.args.get("class_id"))
    subject_id = _get_subject_id(request.args.get("subject") or request.args.get("subject_id"))
    book_id = _as_int(request.args.get("book_id"))
    node_id = request.args.get("node_id")
    root_id = _node_numeric_id(node_id)

    if not (class_id and subject_id and book_id and root_id):
        return jsonify({"ok": False, "error": "missing_params"}), 400

    conn = get_connection()
    try:
        # Keep row access consistent even if app.db returns a plain connection.
        conn.row_factory = sqlite3.Row

        students = conn.execute(
            """
            SELECT id, name, class_id
            FROM student_profiles
            WHERE class_id = ?
            ORDER BY id
            """,
            (class_id,),
        ).fetchall()
        if not students:
            return jsonify({"ok": True, "data": {
                "class_id": str(class_id),
                "subject_id": subject_id,
                "book_id": str(book_id),
                "node_id": str(node_id),
                "class_avg": 0.0,
                "layer_avg": {"A": 0.0, "B": 0.0, "C": 0.0},
                "students": [],
            }})

        student_ids = [int(row["id"]) for row in students]
        target_kp_ids = _descendant_kp_ids(conn, root_id=root_id, subject_id=int(subject_id))
        if not target_kp_ids:
            target_kp_ids = [root_id]

        student_pairs: dict[int, list[tuple[float, float]]] = defaultdict(list)
        placeholders_students = ",".join("?" for _ in student_ids)
        placeholders_kps = ",".join("?" for _ in target_kp_ids)
        rows = conn.execute(
            f"""
            SELECT student_id, mastery_score, COALESCE(practice_count, 1) AS weight
            FROM analytics_student_knowledge_mastery
            WHERE student_id IN ({placeholders_students})
              AND knowledge_point_id IN ({placeholders_kps})
            """,
            (*student_ids, *target_kp_ids),
        ).fetchall()
        for row in rows:
            student_pairs[int(row["student_id"])].append(
                (_rate01(row["mastery_score"]), float(row["weight"] or 1))
            )

        result_students: list[dict[str, Any]] = []
        for student in students:
            sid = int(student["id"])
            pairs = student_pairs.get(sid, [])
            mastery = _weighted_mean(pairs) if pairs else None
            layer = _student_layer(mastery) if mastery is not None else "暂无层级"
            result_students.append({
                "student_id": str(sid),
                "student_name": student["name"],
                "class_id": str(student["class_id"]),
                "class_name": f"{student['class_id']}班",
                "mastery": mastery,
                "wrong_ratio": (
                    round(max(0.0, min(1.0, 1.0 - mastery)), 4)
                    if mastery is not None else None
                ),
                "layer": layer,
                "layer_tone": _layer_tone(layer) if mastery is not None else "muted",
            })

        result_students.sort(key=lambda row: (
            row["mastery"] is None,
            -float(row["mastery"] or 0),
            row["student_id"],
        ))

        summary = summarize_class(result_students)

        return jsonify({"ok": True, "data": {
            "class_id": str(class_id),
            "subject_id": int(subject_id),
            "book_id": str(book_id),
            "node_id": str(node_id),
            "target_knowledge_point_count": len(target_kp_ids),
            "student_count": len(result_students),
            "measured_count": summary["measured_count"],
            "unmeasured_count": summary["unmeasured_count"],
            "class_avg": summary["class_avg"],
            "layer_avg": summary["layer_avg"],
            "layer_count": summary["layer_count"],
            "mastery_policy": summary["mastery_policy"],
            "students": summary["students"],
        }})
    finally:
        conn.close()
