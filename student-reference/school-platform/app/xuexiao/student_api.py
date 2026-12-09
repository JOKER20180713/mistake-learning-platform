# -*- coding: utf-8 -*-
from flask import Blueprint, jsonify, request

from app.algorithms.mastery import decorate_mastery_row
from app.db import get_connection
from app.routes.authteachers import decode_jwt
from app.routes.school_teacher.classes import _ensure_tables
from app.services.student_roster_mastery import load_scoped_mastery_map

student_api = Blueprint("student_api", __name__)


def _positive_int_arg(*names):
    for name in names:
        raw = request.args.get(name)
        if raw in (None, ""):
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None
    return None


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


@student_api.route("/student", methods=["GET"])
def get_student_list():
    conn = get_connection()
    conn.row_factory = None
    cursor = conn.cursor()
    _ensure_tables(conn)
    teacher_id = _teacher_id_from_request()
    if teacher_id:
        school_id = _teacher_school_id(cursor, teacher_id)
        cursor.execute(
            """
            WITH links AS (
                SELECT id AS student_id, class_id FROM student_profiles WHERE class_id IS NOT NULL
                UNION
                SELECT student_id, class_id FROM student_class_bindings WHERE status = 'active'
            )
            SELECT s.id, s.name, links.class_id, c.name AS class_name,
                   g.id AS grade_id, g.name AS grade_name,
                   bk.bind_key AS student_bind_key,
                   bk.used_by_account_id,
                   ua.id AS account_id,
                   COALESCE(s.is_virtual, 0) AS is_virtual,
                   COALESCE(s.source_type, 'admin_import') AS source_type,
                   s.created_by_teacher_id
            FROM links
            JOIN student_profiles s ON s.id = links.student_id
            JOIN school_org_classes c ON c.id = links.class_id
            JOIN school_org_grades g ON g.id = c.grade_id
            LEFT JOIN teacher_class_roles tcb ON tcb.class_id = c.id AND tcb.teacher_id = ?
            LEFT JOIN student_bind_keys bk ON bk.student_id = s.id AND bk.is_active = 1
            LEFT JOIN identity_accounts ua ON ua.student_id = s.id AND ua.account_type = 'student'
            WHERE c.school_id = ? OR tcb.id IS NOT NULL
            GROUP BY s.id, s.name, links.class_id, c.id, c.name, g.id, g.name,
                     bk.bind_key, bk.used_by_account_id, ua.id, s.is_virtual,
                     s.source_type, s.created_by_teacher_id
            ORDER BY c.id, s.id
            """,
            (teacher_id, school_id),
        )
    else:
        cursor.execute(
            """
            WITH links AS (
                SELECT id AS student_id, class_id FROM student_profiles WHERE class_id IS NOT NULL
                UNION
                SELECT student_id, class_id FROM student_class_bindings WHERE status = 'active'
            )
            SELECT s.id, s.name, links.class_id, c.name AS class_name,
                   g.id AS grade_id, g.name AS grade_name,
                   bk.bind_key AS student_bind_key,
                   bk.used_by_account_id,
                   ua.id AS account_id,
                   COALESCE(s.is_virtual, 0) AS is_virtual,
                   COALESCE(s.source_type, 'admin_import') AS source_type,
                   s.created_by_teacher_id
            FROM links
            JOIN student_profiles s ON s.id = links.student_id
            JOIN school_org_classes c ON c.id = links.class_id
            JOIN school_org_grades g ON g.id = c.grade_id
            LEFT JOIN student_bind_keys bk ON bk.student_id = s.id AND bk.is_active = 1
            LEFT JOIN identity_accounts ua ON ua.student_id = s.id AND ua.account_type = 'student'
            GROUP BY s.id, s.name, links.class_id, c.id, c.name, g.id, g.name,
                     bk.bind_key, bk.used_by_account_id, ua.id, s.is_virtual,
                     s.source_type, s.created_by_teacher_id
            ORDER BY c.id, s.id
            """
        )
    student_rows = cursor.fetchall()
    # A/B/C belongs to the selected learning scope.  Without both filters the
    # roster remains ungraded instead of silently mixing unrelated subjects.
    subject_id = _positive_int_arg("subject_id", "subject")
    book_id = _positive_int_arg("book_id")
    mastery_map = {}
    student_ids = [int(row[0]) for row in student_rows]
    if student_ids and subject_id and book_id:
        try:
            mastery_map = load_scoped_mastery_map(
                cursor, student_ids, subject_id, book_id
            )
        except Exception:
            mastery_map = {}
    conn.close()

    result = []
    for (
        sid,
        sname,
        class_id,
        class_name,
        gid,
        gname,
        bind_key,
        used_by_account_id,
        account_id,
        is_virtual,
        source_type,
        created_by_teacher_id,
    ) in student_rows:
        is_bound = used_by_account_id is not None
        has_account = account_id is not None
        can_delete = bool(is_virtual) and source_type == "teacher_created"
        result.append(decorate_mastery_row(
            {
                "id": str(sid),
                "title": sname,
                "classId": str(class_id),
                "className": class_name,
                "gradeId": str(gid),
                "gradeName": gname,
                "student_bind_key": bind_key or "",
                "bind_key": bind_key or "",
                "bind_status": "已绑定" if is_bound else "未绑定",
                "is_bound": 1 if is_bound else 0,
                "account_status": "已开通" if has_account else "未开通",
                "student_status": "在读",
                "is_virtual": bool(is_virtual),
                "source_type": source_type,
                "created_by_teacher_id": created_by_teacher_id,
                "can_delete": can_delete,
                "mastery": mastery_map.get(int(sid)),
            }
        ))

    return jsonify({"code": 200, "message": "ok", "data": result})
