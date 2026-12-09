from flask import Blueprint, request, jsonify

from app.algorithms.mastery import DEFAULT_MASTERY_POLICY, layer_code, layer_label, mastery_status
from app.db import get_connection
from app.xuexiao.kp_ids import kp_int, kp_str, student_int

student_mastery_api = Blueprint("student_mastery_api", __name__)


def build_kp_tree_for_student(conn, root_uid, student_id):
    root_id = kp_int(root_uid)
    sid = student_int(student_id)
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
            SELECT mastery_score, practice_count FROM analytics_student_knowledge_mastery
            WHERE student_id = ? AND knowledge_point_id = ?
            """,
            (sid, kid),
        )
        row = cursor.fetchone()
        node_dict[kid]["mastery"] = (
            round(float(row[0]), 4) if row and row[0] is not None else 0.0
        )
        node_dict[kid]["question_count"] = int(row[1] or 0) if row else 0
        node_dict[kid]["mastery_status"] = mastery_status(node_dict[kid]["mastery"])
        node_dict[kid]["layer_code"] = layer_code(node_dict[kid]["mastery"])
        node_dict[kid]["layer"] = layer_label(node_dict[kid]["mastery"])

    root = None
    for kid, parent_id, _ in rows:
        if parent_id is not None and parent_id in node_dict:
            node_dict[parent_id]["children"].append(node_dict[kid])
        if kid == root_id:
            root = node_dict[kid]

    return root


@student_mastery_api.route("/student-knowledge-mastery", methods=["POST"])
def get_student_knowledge_mastery():
    data = request.get_json()
    student_id = data.get("student_id")
    kp_uids = data.get("kp_uids", [])

    if not student_id or not kp_uids:
        return jsonify({"error": "参数不完整"}), 400

    conn = get_connection()
    try:
        results = [build_kp_tree_for_student(conn, uid, student_id) for uid in kp_uids]
    finally:
        conn.close()

    return jsonify({
        "code": 200,
        "message": "操作成功",
        "data": results,
        "mastery_policy": DEFAULT_MASTERY_POLICY.payload(),
    })
