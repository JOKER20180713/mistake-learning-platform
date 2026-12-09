from flask import Blueprint, jsonify, request

from app.db import get_connection

knowledge_api_blueprint = Blueprint("knowledge_api", __name__)


@knowledge_api_blueprint.route("/knowledge-mastery", methods=["POST"])
def post_knowledge_mastery():
    _ = request.get_json() or {}
    return jsonify(
        {
            "code": 200,
            "message": "操作成功",
            "data": {
                "mastery": 0.0,
                "results": [],
            },
        }
    )


@knowledge_api_blueprint.route("/knowledge-tree", methods=["GET"])
def get_knowledge_tree():
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, name, parent_id FROM curriculum_knowledge_points ORDER BY id"
        )
        rows = cursor.fetchall()
        conn.close()
    except Exception as e:
        return jsonify(
            {
                "code": 500,
                "message": f"数据库读取失败: {str(e)}",
                "data": [],
            }
        )

    node_map = {}
    for kid, title, parent_id in rows:
        node_map[kid] = {
            "id": str(kid),
            "title": title,
            "children": [],
        }

    root_nodes = []
    for kid, _title, parent_id in rows:
        node = node_map[kid]
        if parent_id is not None and parent_id in node_map:
            node_map[parent_id]["children"].append(node)
        else:
            root_nodes.append(node)

    for node in root_nodes:
        node["weight"] = "15%"

    return jsonify({"code": 200, "message": "操作成功", "data": root_nodes})
