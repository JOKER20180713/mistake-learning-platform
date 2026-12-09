import os
import traceback

from flask import Blueprint, jsonify, request

from app.db import get_connection
from app.xuexiao.recommend_core import run_recommendation

recommend_api = Blueprint("recommend_api", __name__)


def add_host_to_static_paths(data, host_prefix):
    if isinstance(data, dict):
        return {k: add_host_to_static_paths(v, host_prefix) for k, v in data.items()}
    if isinstance(data, list):
        return [add_host_to_static_paths(item, host_prefix) for item in data]
    if isinstance(data, str):
        if data.startswith("/static/"):
            return host_prefix + data
        return data
    return data


@recommend_api.route("/recommend", methods=["POST"])
def recommend():
    return jsonify({
        "code": 410,
        "message": "该接口已废弃，请改用 /api/recommendations/generate 或 /api/ai-learning/paper/<strategy>/preview。",
        "error": "legacy_recommend_endpoint_gone",
    }), 410


@recommend_api.route("/recommendations/generate", methods=["POST"])
def generate_recommendations():
    """新推荐入口；返回每道题的 recommendation_mode 与各模式计数。"""
    data = request.get_json(silent=True) or {}
    api_base = request.host_url.rstrip("/")
    host_prefix = (os.getenv("PUBLIC_URL_PREFIX") or "").strip() or api_base

    conn = get_connection()
    try:
        result = run_recommendation(
            target_ids=data["target_ids"],
            target_type=data["target_type"],
            target_kp_uids=data["kp_uids"],
            total_question_limit=data.get("total_question_limit", 30),
            conn=conn,
            uniform_exam=data.get("uniform_exam", False),
            personalized_by_mistakes=data.get("personalized_by_mistakes", False),
            api_base_url=api_base,
            question_type_counts=data.get("question_type_counts"),
            selected_titles=data.get("selected_titles"),
            question_bank_root=data.get("question_bank_root"),
            public_base_url=host_prefix.rstrip("/"),
        )
        result_with_full_path = add_host_to_static_paths(result, host_prefix.rstrip("/"))
        return jsonify(
            {
                "code": 200,
                "message": "推荐成功",
                "engine": "recommendation-v2",
                "data": result_with_full_path,
            }
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({"code": 500, "message": f"出题失败：{str(e)}"})
    finally:
        conn.close()
