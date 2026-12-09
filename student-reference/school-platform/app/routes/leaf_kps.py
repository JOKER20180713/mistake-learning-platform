# app/routes/leaf_kps.py
from __future__ import annotations

import sqlite3

from flask import Blueprint, jsonify, request

from ..db import _table_exists, get_db

bp = Blueprint("leaf_kps", __name__)


def _get_subject_id(db, name: str | None) -> int | None:
    if not name or name.upper() == "ALL":
        return None
    row = db.execute("SELECT id FROM curriculum_subjects WHERE name = ?", (name,)).fetchone()
    return int(row["id"]) if row else None


def _get_student_grade(db, student_id: int) -> int | None:
    r = db.execute(
        """
        SELECT c.grade_id
        FROM student_profiles s JOIN school_org_classes c ON c.id = s.class_id
        WHERE s.id = ?
    """,
        (student_id,),
    ).fetchone()
    return int(r["grade_id"]) if r else None


def _iter_leaf_kps(db, subject_id: int | None, grade_id: int | None):
    where, params = ["1=1"], []
    if subject_id:
        where.append("kp.subject_id = ?")
        params.append(subject_id)
    if grade_id:
        where.append("kp.grade_id = ?")
        params.append(grade_id)

    sql = f"""
      SELECT kp.id, kp.name, kp.parent_id
      FROM curriculum_knowledge_points kp
      WHERE {' AND '.join(where)}
        AND NOT EXISTS (SELECT 1 FROM curriculum_knowledge_points ch WHERE ch.parent_id = kp.id)
    """
    for r in db.execute(sql, params):
        yield int(r["id"]), r["name"], r["parent_id"]


def _parent_chain(db, leaf_id: int):
    names, ids = [], []
    cur = db.execute("SELECT id, name, parent_id FROM curriculum_knowledge_points WHERE id = ?", (leaf_id,)).fetchone()
    while cur and cur["parent_id"] is not None:
        p = db.execute("SELECT id, name, parent_id FROM curriculum_knowledge_points WHERE id = ?", (cur["parent_id"],)).fetchone()
        if not p:
            break
        names.append(p["name"])
        ids.append(int(p["id"]))
        cur = p
    names.reverse()
    ids.reverse()
    return names, ids


def _student_mastery(db, student_id: int, kp_id: int):
    r = db.execute(
        """
        SELECT mastery_score
        FROM analytics_student_knowledge_mastery
        WHERE student_id = ? AND knowledge_point_id = ?
    """,
        (student_id, kp_id),
    ).fetchone()
    if r and r["mastery_score"] is not None:
        try:
            return float(r["mastery_score"])
        except Exception:
            pass

    result_table = (
        "analytics_student_knowledge_question_occurrences"
        if _table_exists(db, "analytics_student_knowledge_question_occurrences")
        else "analytics_student_knowledge_question_results"
    )
    rows = db.execute(
        f"""
        SELECT score
        FROM {result_table}
        WHERE student_id = ? AND knowledge_point_id = ?
    """,
        (student_id, kp_id),
    ).fetchall()
    vals = [row["score"] for row in rows if row["score"] is not None]
    if vals:
        try:
            return sum(vals) / len(vals)
        except Exception:
            return None
    return None


def _book_info_from_kp_id(db, kp_id: int) -> tuple[int | None, str | None]:
    try:
        book_id = int(str(int(kp_id))[:4])
    except Exception:
        return None, None
    row = db.execute("SELECT id, name FROM curriculum_textbooks WHERE id = ?", (book_id,)).fetchone()
    if row:
        return int(row["id"]), row["name"]
    return book_id, None


@bp.get("/leaf_kps/by_snapshot")
def leaf_kps_by_snapshot():
    student_id = request.args.get("student_id", type=int)
    snapshot = request.args.get("snapshot_name", type=str)
    subject = (request.args.get("subject", "ALL") or "ALL").strip()
    bottom = request.args.get("bottom", type=float)

    if not (student_id and snapshot):
        return jsonify({"ok": False, "error": "student_id_and_snapshot_required"}), 400

    db = get_db()
    subject_id = _get_subject_id(db, subject)

    exam_id = None
    if subject_id:
        row = db.execute(
            """
            SELECT exam_id
            FROM analytics_student_rank_snapshots
            WHERE student_id = ? AND snapshot_name = ? AND subject_id = ?
            ORDER BY id DESC LIMIT 1
        """,
            (student_id, snapshot, subject_id),
        ).fetchone()
        exam_id = int(row["exam_id"]) if row and row["exam_id"] else None

    grade_id = _get_student_grade(db, student_id)
    try:
        leafs = list(_iter_leaf_kps(db, subject_id=subject_id, grade_id=grade_id))
    except sqlite3.OperationalError:
        leafs = list(_iter_leaf_kps(db, subject_id=subject_id, grade_id=None))

    items = []
    for kp_id, kp_name, _ in leafs:
        ms = _student_mastery(db, student_id, kp_id)
        names, ids = _parent_chain(db, kp_id)

        book_id, book_name = _book_info_from_kp_id(db, kp_id)
        if not book_name and names:
            book_name = names[0]

        items.append(
            {
                "leafKpId": kp_id,
                "leafKpName": kp_name,
                "masteryScore": ms,
                "parentPath": " / ".join(names) if names else None,
                "parentIdsPath": " / ".join(map(str, ids)) if ids else None,
                "levels": names,
                "bookId": book_id,
                "bookName": book_name,
            }
        )

    total_all = len(items)
    items = [it for it in items if it["masteryScore"] is not None]
    total_scored = len(items)

    items.sort(key=lambda it: it["masteryScore"])

    if bottom is not None and total_scored:
        keep = max(1, int(round(total_scored * float(bottom) / 100.0)))
        items = items[:keep]

    return jsonify(
        {
            "ok": True,
            "data": {
                "studentId": student_id,
                "examId": exam_id,
                "bottom": bottom,
                "meta": {
                    "mode": "fallback_student_only_no_wrong_found",
                    "counts": {"total_all": total_all, "total": total_scored},
                },
                "items": items,
            },
        }
    )
