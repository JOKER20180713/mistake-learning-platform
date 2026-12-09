from flask import Blueprint, jsonify

from app.db import get_connection

grade_api = Blueprint("grade_api", __name__)


@grade_api.route("/grade", methods=["GET"])
def get_grade_list():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT id, name FROM school_org_grades")
    grade_rows = cursor.fetchall()
    conn.close()

    result = []
    for gid, gname in grade_rows:
        result.append(
            {
                "id": str(gid),
                "title": gname,
            }
        )

    return jsonify(
        {
            "code": 200,
            "message": "操作成功",
            "data": result,
        }
    )
