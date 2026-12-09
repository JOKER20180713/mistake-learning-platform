# app/routes/grade_levels.py
# -*- coding: utf-8 -*-
from __future__ import annotations

from flask import Blueprint, jsonify, request
from typing import Dict, List, Optional

from ..db import get_db

bp = Blueprint("grade_levels", __name__)

STD_BUCKETS: List[str] = [
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5",
    "C1", "C2", "C3", "C4", "C5",
    "D1", "D2", "D3", "D4", "D5",
    "E",
]
STD_SET = set(STD_BUCKETS)


def to_ascii(s: str) -> str:
    return "".join(
        chr(ord(ch) - 0xFEE0) if "\uFF01" <= ch <= "\uFF5E" else ch
        for ch in s
    )


def norm_key(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    s = to_ascii(str(raw)).strip().upper().replace(" ", "")
    return s if s in STD_SET else None


def _scope_where(scope: str, class_id: int, grade_id: int) -> str:
    s = (scope or "").strip().lower()
    if s == "grade" or s == "学校" or s == "年级":
        return "AND srs.grade_id = :grade_id"
    if s == "school":
        return "AND srs.grade_id = :grade_id"
    return "AND srs.class_id = :class_id"


@bp.get("/grade_levels/distribution")
def grade_levels_distribution():
    student_id = request.args.get("student_id", type=int)
    snapshot = request.args.get("snapshot", type=str) or request.args.get("snapshot_name", type=str)

    raw_subject = request.args.get("subject", None)
    subject = (raw_subject or "").strip()
    scope = (request.args.get("scope", "class") or "class").strip()

    if not (student_id and snapshot):
        return jsonify({"ok": False, "error": "student_id_and_snapshot_required"}), 400

    is_all = (subject == "") or (subject.upper() == "ALL") or (subject == "全科")

    db = get_db()

    stu = db.execute(
        """
        SELECT s.id AS student_id, c.id AS class_id, g.id AS grade_id
        FROM student_profiles s
        JOIN school_org_classes  c ON c.id = s.class_id
        JOIN school_org_grades   g ON g.id = c.grade_id
        WHERE s.id = ?
    """,
        (student_id,),
    ).fetchone()

    if not stu:
        empty_counts = [0 for _ in STD_BUCKETS]
        return jsonify(
            {
                "ok": True,
                "data": {
                    "snapshot": snapshot,
                    "subject": subject if subject else "ALL",
                    "scope": scope,
                    "buckets": STD_BUCKETS,
                    "counts": empty_counts,
                    "countsMap": {k: 0 for k in STD_BUCKETS},
                    "myLevel": None,
                },
            }
        )

    class_id = int(stu["class_id"])
    grade_id = int(stu["grade_id"])
    where_scope = _scope_where(scope, class_id, grade_id)

    if is_all:
        where_subj = "AND srs.subject_id IS NULL"
        join_subj = ""
        subj_param: Dict[str, object] = {}
    else:
        where_subj = "AND srs.subject_id IS NOT NULL AND srs.subject_name = :subj_name"
        join_subj = ""
        subj_param = {"subj_name": subject}

    sql = f"""
        SELECT srs.level AS lvl, COUNT(*) AS cnt
        FROM analytics_student_rank_snapshots srs
        {join_subj}
        WHERE srs.snapshot_name = :snap
          {where_subj}
          {where_scope}
        GROUP BY lvl
    """
    params = {"snap": snapshot, "class_id": class_id, "grade_id": grade_id, **subj_param}
    rows = db.execute(sql, params).fetchall()

    counts_map: Dict[str, int] = {k: 0 for k in STD_BUCKETS}
    for r in rows:
        key = norm_key(r["lvl"])
        if not key:
            continue
        n = int(r["cnt"] or 0)
        counts_map[key] += n

    counts_arr = [counts_map[b] for b in STD_BUCKETS]

    if is_all:
        my_row = db.execute(
            """
            SELECT level
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name = ?
              AND student_id = ?
              AND subject_id IS NULL
            LIMIT 1
        """,
            (snapshot, student_id),
        ).fetchone()
    else:
        my_row = db.execute(
            """
            SELECT level
            FROM analytics_student_rank_snapshots
            WHERE snapshot_name = ?
              AND subject_name = ?
              AND student_id = ?
            LIMIT 1
        """,
            (snapshot, subject, student_id),
        ).fetchone()

    my_level: Optional[str] = norm_key(my_row["level"]) if my_row else None

    return jsonify(
        {
            "ok": True,
            "data": {
                "snapshot": snapshot,
                "subject": subject if subject else "ALL",
                "scope": scope,
                "buckets": STD_BUCKETS,
                "counts": counts_arr,
                "countsMap": counts_map,
                "myLevel": my_level,
            },
        }
    )
