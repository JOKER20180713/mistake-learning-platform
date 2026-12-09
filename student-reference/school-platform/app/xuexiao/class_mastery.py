from flask import Blueprint, request, jsonify

from app.algorithms.mastery import decorate_mastery_row, summarize_class
from app.db import get_connection
from app.xuexiao.kp_ids import class_int, kp_int, kp_str

class_mastery_api = Blueprint("class_mastery_api", __name__)


def build_kp_tree_for_class(conn, root_uid, class_id):
    root_id = kp_int(root_uid)
    cid = class_int(class_id)
    cursor = conn.cursor()
    cursor.execute(
        """
        WITH RECURSIVE all_kps(id, parent_id, name) AS (
            SELECT id, parent_id, name FROM curriculum_knowledge_points WHERE id = ?
            UNION ALL
            SELECT kp.id, kp.parent_id, kp.name
            FROM curriculum_knowledge_points kp
            JOIN all_kps ON kp.parent_id = all_kps.id
        )
        SELECT id, parent_id, name FROM all_kps
        """,
        (root_id,),
    )
    rows = cursor.fetchall()

    node_dict = {
        kid: {"kp_uid": kp_str(kid), "kp_name": title, "children": []}
        for kid, _pid, title in rows
    }

    for kid in node_dict:
        cursor.execute(
            """
            SELECT avg_mastery FROM analytics_class_knowledge_mastery
            WHERE class_id = ? AND knowledge_point_id = ?
            """,
            (cid, kid),
        )
        row = cursor.fetchone()
        node_dict[kid]["mastery"] = round(row[0], 4) if row and row[0] is not None else None

    root = None
    for kid, parent_id, _ in rows:
        if parent_id is not None and parent_id in node_dict:
            node_dict[parent_id]["children"].append(node_dict[kid])
        if kid == root_id:
            root = node_dict[kid]

    return root


@class_mastery_api.route("/class-knowledge-mastery", methods=["POST"])
def get_class_knowledge_mastery():
    data = request.get_json()
    class_id = data.get("class_id")
    kp_uids = data.get("kp_uids", [])

    if not class_id or not kp_uids:
        return jsonify({"error": "参数不完整"}), 400

    conn = get_connection()
    try:
        results = [build_kp_tree_for_class(conn, uid, class_id) for uid in kp_uids]
    finally:
        conn.close()

    return jsonify({"code": 200, "message": "操作成功", "data": results})


@class_mastery_api.route("/class-student-mastery", methods=["POST"])
def get_student_mastery():
    data = request.get_json()
    class_id = data.get("class_id")
    kp_uids = data.get("kp_uids")
    single_kp = data.get("kp_uid")

    if not class_id or (not kp_uids and not single_kp):
        return jsonify({"error": "参数不完整"}), 400

    cid = class_int(class_id)
    conn = get_connection()
    cursor = conn.cursor()
    results = []

    try:
        if kp_uids:
            all_kps = set()
            for root in kp_uids:
                rid = kp_int(root)
                cursor.execute(
                    """
                    WITH RECURSIVE all_kps(id) AS (
                        SELECT id FROM curriculum_knowledge_points WHERE id = ?
                        UNION ALL
                        SELECT kp.id FROM curriculum_knowledge_points kp
                        JOIN all_kps ON kp.parent_id = all_kps.id
                    )
                    SELECT id FROM all_kps
                    """,
                    (rid,),
                )
                all_kps.update(row[0] for row in cursor.fetchall())

            if not all_kps:
                return jsonify({"code": 200, "message": "操作成功", "data": []})

            placeholders = ",".join(["?"] * len(all_kps))
            cursor.execute(
                f"""
                SELECT s.id, sks.knowledge_point_id, sks.mastery_score
                FROM analytics_student_knowledge_mastery sks
                JOIN student_profiles s ON s.id = sks.student_id
                WHERE s.class_id = ?
                  AND sks.knowledge_point_id IN ({placeholders})
                """,
                (cid, *all_kps),
            )
            rows = cursor.fetchall()

            mastery_map = {}
            for sid, _kp, m in rows:
                mastery_map.setdefault(sid, []).append(m)

            student_ids = list(mastery_map.keys())
            if not student_ids:
                return jsonify({"code": 200, "message": "操作成功", "data": []})

            placeholders_s = ",".join(["?"] * len(student_ids))
            cursor.execute(
                f"""
                SELECT id, name FROM student_profiles
                WHERE id IN ({placeholders_s})
                """,
                student_ids,
            )
            name_map = {sid: name for sid, name in cursor.fetchall()}

            for sid, mastery_list in mastery_map.items():
                avg = round(sum(mastery_list) / len(mastery_list), 4)
                results.append(decorate_mastery_row(
                    {
                        "student_id": str(sid),
                        "student_name": name_map.get(sid, ""),
                        "mastery": avg,
                    }
                ))

        elif single_kp:
            skp = kp_int(single_kp)
            cursor.execute(
                """
                SELECT s.id, sks.mastery_score
                FROM analytics_student_knowledge_mastery sks
                JOIN student_profiles s ON s.id = sks.student_id
                WHERE s.class_id = ? AND sks.knowledge_point_id = ?
                """,
                (cid, skp),
            )
            rows = cursor.fetchall()

            student_ids = [sid for sid, _ in rows]
            if student_ids:
                placeholders_s = ",".join(["?"] * len(student_ids))
                cursor.execute(
                    f"""
                    SELECT id, name FROM student_profiles
                    WHERE id IN ({placeholders_s})
                    """,
                    student_ids,
                )
                name_map = {sid: name for sid, name in cursor.fetchall()}
            else:
                name_map = {}

            results = [
                decorate_mastery_row({
                    "student_id": str(sid),
                    "student_name": name_map.get(sid, ""),
                    "mastery": round(m, 4),
                })
                for sid, m in rows
            ]
    finally:
        conn.close()

    summary = summarize_class(results)
    return jsonify({
        "code": 200,
        "message": "操作成功",
        "data": summary["students"],
        "summary": {key: value for key, value in summary.items() if key != "students"},
    })
