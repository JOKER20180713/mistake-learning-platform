# -*- coding: utf-8 -*-
from flask import Blueprint, jsonify, request

from app.db import get_connection
from app.routes.authteachers import decode_jwt
from app.routes.school_teacher.classes import _ensure_tables

class_api = Blueprint("class_api", __name__)


def _teacher_id_from_request():
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    data = decode_jwt(parts[1])
    if not data or "school" not in data.get("roles", []):
        return None
    return int(data["uid"])


def _teacher_school_id(cursor, teacher_id):
    row = cursor.execute("SELECT school_id FROM teacher_profiles WHERE id=? LIMIT 1", (teacher_id,)).fetchone()
    if not row:
        return None
    return row[0]


@class_api.route("/class", methods=["GET"])
def get_class_list():
    conn = get_connection()
    conn.row_factory = None
    cursor = conn.cursor()
    teacher_id = _teacher_id_from_request()
    if not teacher_id:
        conn.close()
        return jsonify({"code": 401, "message": "unauthorized", "data": []}), 401

    _ensure_tables(conn)
    school_id = _teacher_school_id(cursor, teacher_id)
    if school_id is None:
        conn.close()
        return jsonify({"code": 403, "message": "school_not_bound", "data": []}), 403
    cursor.execute(
        """
            SELECT c.id, c.name, g.id AS grade_id, g.name AS grade_name,
                   COALESCE(c.is_virtual, 0) AS is_virtual,
                   COALESCE(c.source_type, 'admin_import') AS source_type,
                   c.created_by_teacher_id,
                   c.school_id,
                   tcb.role AS teacher_role,
                   CASE WHEN tcb.id IS NOT NULL THEN 1 ELSE 0 END AS is_teacher_class,
                   CASE WHEN c.created_by_teacher_id = ? THEN 1 ELSE 0 END AS is_created_by_teacher,
                   tck.bind_key AS teacher_class_bind_key,
                   COUNT(DISTINCT scb.student_id) AS student_count
            FROM school_org_classes c
            JOIN school_org_grades g ON g.id = c.grade_id
            LEFT JOIN teacher_class_roles tcb ON tcb.class_id = c.id AND tcb.teacher_id = ?
            LEFT JOIN school_org_class_teacher_bind_keys tck
              ON tck.id = (
                   SELECT tk.id
                     FROM school_org_class_teacher_bind_keys tk
                    WHERE tk.class_id=c.id
                      AND tk.created_by_teacher_id=?
                      AND tk.is_active=1
                    ORDER BY tk.id DESC
                    LIMIT 1
                 )
            LEFT JOIN student_class_bindings scb ON scb.class_id = c.id AND scb.status = 'active'
            WHERE c.school_id = ?
            GROUP BY c.id, c.name, g.id, g.name, c.is_virtual, c.source_type,
                     c.created_by_teacher_id, c.school_id, tcb.role, tcb.id,
                     tck.bind_key
            ORDER BY c.id DESC
            """,
            (teacher_id, teacher_id, teacher_id, school_id),
        )
    class_rows = cursor.fetchall()
    conn.close()

    result = []
    for row in class_rows:
        cid, cname, gid, gname, is_virtual, source_type, created_by_teacher_id, school_id, teacher_role, is_teacher_class, is_created_by_teacher, teacher_class_bind_key, student_count = row
        result.append({
            "id": str(cid),
            "title": cname,
            "gradeId": str(gid),
            "gradeName": gname,
            "school_id": str(school_id) if school_id is not None else "",
            "schoolId": str(school_id) if school_id is not None else "",
            "is_virtual": bool(is_virtual),
            "source_type": source_type,
            "created_by_teacher_id": created_by_teacher_id,
            "teacher_role": teacher_role or "",
            "is_teacher_class": bool(is_teacher_class),
            "is_created_by_teacher": bool(is_created_by_teacher),
            "can_manage": bool(is_teacher_class),
            "can_add_students": bool(is_created_by_teacher),
            "teacher_class_bind_key": teacher_class_bind_key or "",
            "student_count": int(student_count or 0),
            "can_delete": bool(is_virtual) and source_type == "teacher_created",
        })

    result = sorted(result, key=lambda item: int(item["id"]))
    return jsonify({"code": 200, "message": "ok", "data": result})
