# Extracted unchanged functions from user-owned source. See reuse-manifest.json.
from flask import Blueprint, jsonify
from ..db import get_db
bp = Blueprint("students", __name__)

@bp.get("/students/<int:student_id>")
def get_student(student_id: int):
    db = get_db()
    row = db.execute(
        """
        SELECT s.id, s.name,
               s.class_id,
               c.name   AS class_name,
               c.grade_id,
               g.name   AS grade_name,
               sc.name  AS school_name
        FROM student_profiles s
        JOIN school_org_classes  c  ON c.id = s.class_id
        JOIN school_org_grades   g  ON g.id = c.grade_id
        JOIN school_org_schools  sc ON sc.id = c.school_id
        WHERE s.id = ?
        """,
        (student_id,)
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "student_not_found"}), 404
    return jsonify({"ok": True, "data": dict(row)})


@bp.get("/classes/<int:class_id>/students")
def list_students_by_class(class_id: int):
    db = get_db()
    rows = db.execute(
        "SELECT id, name FROM student_profiles WHERE class_id=? ORDER BY id",
        (class_id,)
    ).fetchall()
    return jsonify({"ok": True, "count": len(rows), "data": [dict(r) for r in rows]})

