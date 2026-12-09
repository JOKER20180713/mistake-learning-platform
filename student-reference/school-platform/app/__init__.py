# app/__init__.py — 家校沟通 + 学情 / 推荐 统一应用

import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from flask import Flask, abort, jsonify, send_from_directory
from flask_cors import CORS

load_dotenv(find_dotenv())

from .config import Config
from .db import ensure_class_knowledge_mastery_populated, ensure_question_qids, ensure_question_upload_staging_tables, ensure_user_account_tables, get_connection, init_db_hooks
from .services.ailearning.study_planning import backfill_historical_practice_sessions, ensure_study_planning_tables
from .services.codex_upload_processor import mark_interrupted_jobs
from .services.mastery_hierarchy_cache import ensure_hierarchy_mastery_cache_populated
from .services.ailearning.candidate_cache import ensure_candidate_cache_versioning
from .services.paper_practice import canonicalize_historical_student_material_ids

from .routes.auth import bp as authstudents_bp
from .routes.authteachers import bp as authteachers_bp
from .routes.authadmins import bp as authadmins_bp, ensure_platform_admin_tables
from .routes.exercise import bp as exercise_bp, ensure_student_question_attempts_table
from .routes.front_school_data import bp as front_school_bp
from .routes.catalog import bp as catalog_bp
from .routes.grade_levels import bp as grade_levels_bp
from .routes.leaf_kps import bp as leaf_kps_bp
from .routes.practice import bp as practice_routes_bp
from .routes.questions import bp as questions_bp
from .routes.health import bp as health_bp
from .routes.ai_plan import bp as ai_plan_bp
from .routes.ai_learning import bp as ai_learning_bp
from .routes.teacher_exams import bp as teacher_exams_bp
from .routes.overview import bp as overview_bp
from .routes.report import bp as report_bp
from .routes.snapshots import bp as snapshots_bp
from .routes.students import bp as students_bp
from .routes.real_papers import bp as real_papers_bp
from .routes.video_explanations import bp as video_explanations_bp
from .routes.demo import bp as demo_bp
from .routes.school_teacher.knowledge import bp as school_teacher_knowledge_bp
from .routes.school_teacher.classes import bp as school_teacher_classes_bp
from .routes.school_teacher.question_bank import bp as school_teacher_question_bank_bp
from .routes.school_teacher.question_bank_review import (
    bp as school_teacher_question_bank_review_bp,
    _ensure_hash_review_cases,
)

from .xuexiao.class_mastery import class_mastery_api
from .xuexiao.classess_students import class_api
from .xuexiao.grade_api import grade_api
from .xuexiao.knowledge_api import knowledge_api_blueprint
from .xuexiao.recommend_api import recommend_api
from .xuexiao.student_api import student_api
from .xuexiao.student_mastery import student_mastery_api

# 题库静态：/static/qb/<path> -> data/question_bank/<path>（与 questions 蓝图题图 URL 一致）
_QUESTION_BANK_ROOT = Path(os.getenv("QUESTION_BANK_ROOT", str(Path(__file__).resolve().parents[1] / "data" / "question_bank"))).resolve()
_MATH_BANK_ROOT = Path(
    os.getenv(
        "MATH_ROOT",
        Path(__file__).resolve().parents[2] / "章节练习" / "数学",
    )
).resolve()

if not os.getenv("MATH_ROOT"):
    for _candidate in (
        Path(__file__).resolve().parents[2] / "章节练习" / "数学",
        Path(__file__).resolve().parents[2] / "数学",
        _MATH_BANK_ROOT,
    ):
        if _candidate.exists():
            _MATH_BANK_ROOT = _candidate.resolve()
            break


def _detect_latx_backend_dir(proj_root: Path) -> Path | None:
    """优先发现工作区中的 latx识别/后端 目录。"""
    try:
        work_root = proj_root.parent
        for child in work_root.iterdir():
            if child.is_dir() and child.name.lower().startswith("latx"):
                cand = (child / "后端").resolve()
                if cand.exists() and (cand / "retriever_api.py").exists():
                    return cand
    except Exception:
        pass
    return None


def _pick_existing_path(*candidates: Path | None) -> Path | None:
    for p in candidates:
        if p and p.exists():
            return p.resolve()
    return None


_STATIC_ASSET_CACHE_SECONDS = 60 * 60 * 24 * 30
_STATIC_ASSET_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".css", ".js", ".ico", ".woff", ".woff2", ".ttf",
}


def _serve_static_asset(root: Path, subpath: str):
    safe = (root / subpath).resolve()
    if (
        not str(safe).startswith(str(root))
        or not safe.exists()
        or safe.is_dir()
    ):
        abort(404)

    cache_seconds = _STATIC_ASSET_CACHE_SECONDS if safe.suffix.lower() in _STATIC_ASSET_SUFFIXES else 3600
    resp = send_from_directory(safe.parent, safe.name, max_age=cache_seconds, conditional=True)
    if safe.suffix.lower() in _STATIC_ASSET_SUFFIXES:
        # 题面公式图/题图都是静态资源，给浏览器强缓存，避免每次打开习题本重新请求大量小图。
        resp.headers["Cache-Control"] = f"public, max-age={cache_seconds}, immutable"
    return resp


def register_static_qb(app: Flask) -> None:
    @app.route("/static/qb/<path:subpath>")
    def _serve_qb(subpath: str):
        try:
            return _serve_static_asset(_QUESTION_BANK_ROOT, subpath)
        except Exception:
            abort(404)


def register_static_math(app: Flask) -> None:
    @app.route("/static/math/<path:subpath>")
    def _serve_math(subpath: str):
        try:
            return _serve_static_asset(_MATH_BANK_ROOT, subpath)
        except Exception:
            abort(404)


def create_app():
    proj_root = Path(__file__).resolve().parents[1]
    app = Flask(
        __name__,
        static_folder=str(proj_root / "static"),
        static_url_path="/static",
    )

    app.config.from_object(Config)

    # ============================================================
    # SQLite 数据库路径修复
    # ------------------------------------------------------------
    # 优先级：
    # 1. 环境变量 DB_PATH
    # 2. 项目根目录下的 education.db
    #
    # 这样可以覆盖 Config 里可能残留的旧路径，避免：
    # sqlite3.OperationalError: unable to open database file
    # ============================================================
    sqlite_path = Path(
        os.getenv("DB_PATH") or str(proj_root / "education.db")
    ).resolve()

    app.config["SQLITE_PATH"] = str(sqlite_path)
    review_sqlite_path = Path(
        os.getenv("QUESTION_BANK_REVIEW_DB_PATH")
        or os.getenv("REVIEW_DB_PATH")
        or str(proj_root / "data" / "question_bank_review.db")
    ).resolve()
    app.config["REVIEW_SQLITE_PATH"] = str(review_sqlite_path)
    virtual_sqlite_path = Path(
        os.getenv("VIRTUAL_SQLITE_PATH")
        or os.getenv("VIRTUAL_DB_PATH")
        or str(proj_root / "education_virtual.db")
    ).resolve()
    virtual_template_path = Path(
        os.getenv("VIRTUAL_DB_TEMPLATE_PATH")
        or str(proj_root / "data" / "education_virtual_template.db")
    ).resolve()
    app.config["VIRTUAL_SQLITE_PATH"] = str(virtual_sqlite_path)
    app.config["VIRTUAL_DB_TEMPLATE_PATH"] = str(virtual_template_path)
    app.config["VIRTUAL_DB_RESET_DAILY"] = os.getenv("VIRTUAL_DB_RESET_DAILY", "1")
    app.config["DEMO_STUDENT_ID"] = int(os.getenv("DEMO_STUDENT_ID", "900000000"))
    app.config["DEMO_TEMPLATE_STUDENT_ID"] = int(os.getenv("DEMO_TEMPLATE_STUDENT_ID", "10003"))
    app.config["VIRTUAL_STUDENT_ID_MIN"] = int(os.getenv("VIRTUAL_STUDENT_ID_MIN", "900000000"))

    database_url = os.getenv("DATABASE_URL", "").strip()
    using_postgres = database_url.startswith(("postgres://", "postgresql://"))
    app.config["DATABASE_URL"] = database_url
    app.config["DATABASE_BACKEND"] = "postgresql" if using_postgres else "sqlite"

    print("[init] DATABASE_BACKEND =", app.config["DATABASE_BACKEND"])
    print("[init] SQLITE_PATH =", app.config["SQLITE_PATH"])
    print("[init] REVIEW_SQLITE_PATH =", app.config["REVIEW_SQLITE_PATH"])
    print("[init] VIRTUAL_SQLITE_PATH =", app.config["VIRTUAL_SQLITE_PATH"])
    print("[init] VIRTUAL_DB_TEMPLATE_PATH =", app.config["VIRTUAL_DB_TEMPLATE_PATH"])

    if not using_postgres and not sqlite_path.exists():
        raise FileNotFoundError(
            f"数据库文件不存在：{sqlite_path}\n"
            f"请确认 education.db 是否放在项目根目录，或者先设置环境变量 DB_PATH。"
        )

    try:
        app.json.ensure_ascii = False
    except Exception:
        pass

    CORS(app)
    init_db_hooks(app)

    @app.errorhandler(400)
    def bad_request(e):
        return jsonify({"ok": False, "error": "Bad Request", "detail": str(e)}), 400

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"ok": False, "error": "Not Found"}), 404

    @app.errorhandler(500)
    def server_error(e):
        return jsonify({"ok": False, "error": "Internal Server Error"}), 500

    # —— 原 jiaxiaogoutong-flask ——
    app.register_blueprint(health_bp, url_prefix="/api")
    app.register_blueprint(students_bp, url_prefix="/api")
    app.register_blueprint(demo_bp, url_prefix="/api")
    app.register_blueprint(snapshots_bp, url_prefix="/api")
    app.register_blueprint(overview_bp, url_prefix="/api")
    app.register_blueprint(ai_plan_bp, url_prefix="/api")
    app.register_blueprint(ai_learning_bp, url_prefix="/api")
    app.register_blueprint(teacher_exams_bp, url_prefix="/api")
    app.register_blueprint(authstudents_bp, url_prefix="/api")
    # 教师 JWT 登录：/api/authteachers/login（与学生 /api/auth/login 分离）
    app.register_blueprint(authteachers_bp, url_prefix="/api/authteachers")
    app.register_blueprint(authadmins_bp, url_prefix="/api/admin/auth")
    app.register_blueprint(report_bp, url_prefix="/api")
    app.register_blueprint(exercise_bp, url_prefix="/api")
    app.register_blueprint(front_school_bp, url_prefix="/api")
    app.register_blueprint(catalog_bp, url_prefix="/api")
    app.register_blueprint(grade_levels_bp, url_prefix="/api")
    app.register_blueprint(leaf_kps_bp, url_prefix="/api")
    app.register_blueprint(practice_routes_bp, url_prefix="/api")
    app.register_blueprint(questions_bp, url_prefix="/api")
    app.register_blueprint(real_papers_bp, url_prefix="/api")
    app.register_blueprint(video_explanations_bp, url_prefix="/api")
    app.register_blueprint(school_teacher_knowledge_bp, url_prefix="/api")
    app.register_blueprint(school_teacher_classes_bp, url_prefix="/api")
    app.register_blueprint(school_teacher_question_bank_bp, url_prefix="/api")
    app.register_blueprint(school_teacher_question_bank_review_bp, url_prefix="/api")

    # —— 原 xuexiaoduan（学情 / 推荐）——
    app.register_blueprint(knowledge_api_blueprint, url_prefix="/api")
    app.register_blueprint(class_api, url_prefix="/api")
    app.register_blueprint(class_mastery_api, url_prefix="/api")
    app.register_blueprint(grade_api, url_prefix="/api")
    app.register_blueprint(student_api, url_prefix="/api")
    app.register_blueprint(student_mastery_api, url_prefix="/api")
    app.register_blueprint(recommend_api, url_prefix="/api")

    with app.app_context():
        conn = get_connection()
        try:
            ensure_user_account_tables(conn)
            ensure_platform_admin_tables(conn)
            ensure_question_qids(conn)
            ensure_question_upload_staging_tables(conn)
            ensure_student_question_attempts_table(conn)
            _ensure_hash_review_cases(conn)
            mark_interrupted_jobs(conn)
            ensure_study_planning_tables(conn)
            canonicalize_historical_student_material_ids(conn)
            from app.services.ailearning.paper_queue import ensure_paper_queue_tables
            ensure_paper_queue_tables(conn)
            ensure_candidate_cache_versioning(conn)
            backfill_historical_practice_sessions(conn)
            conn.commit()
            if os.environ.get("SKIP_DATA_WARMUP") != "1":
                ensure_class_knowledge_mastery_populated(conn)
                ensure_hierarchy_mastery_cache_populated(conn)
        finally:
            conn.close()

    if os.environ.get("SKIP_RETRIEVER") == "1":
        print("[init] SKIP_RETRIEVER=1, retriever not started")
    else:
        try:
            from .start_retriever import start_retriever_alongside_flask

            latx_backend = _detect_latx_backend_dir(proj_root)
            service_dir = Path(
                os.getenv(
                    "RETRIEVER_SERVICE_DIR",
                    str(proj_root / "retriever_service"),
                )
            ).resolve()
            module = os.getenv("RETRIEVER_MODULE", "retriever_api:app")
            default_similar_root = (proj_root / "data" / "similar-model").resolve()
            default_similiar_root = (proj_root / "data" / "similiar-model").resolve()
            project_similar_model_dir = (proj_root / "similar_model" / "相似度模型").resolve()
            project_label_model_dir = (proj_root / "similar_model" / "标签模型").resolve()
            latx_root = latx_backend.parent if latx_backend else None
            latx_embedding_dir = (latx_root / "模型" / "相似度模型").resolve() if latx_root else None
            latx_label_dir = (latx_root / "模型" / "标签模型").resolve() if latx_root else None
            preferred_embedding_dir = _pick_existing_path(
                project_similar_model_dir,
                Path(os.environ["EMBEDDING_DIR"]).resolve() if os.getenv("EMBEDDING_DIR") else None,
                (default_similar_root / "相似度模型"),
                (default_similiar_root / "相似度模型"),
                default_similar_root,
                default_similiar_root,
                latx_embedding_dir,
            )
            preferred_label_dir = _pick_existing_path(
                project_label_model_dir,
                Path(os.environ["LABEL_MODEL_DIR"]).resolve() if os.getenv("LABEL_MODEL_DIR") else None,
                (default_similar_root / "标签模型"),
                (default_similiar_root / "标签模型"),
                latx_label_dir,
            )
            if preferred_embedding_dir:
                os.environ["EMBEDDING_DIR"] = str(preferred_embedding_dir)
            if preferred_label_dir:
                os.environ["LABEL_MODEL_DIR"] = str(preferred_label_dir)
            # latx retriever_api.py 默认 MODEL_PATH 是 Linux 路径；这里统一注入本机缓存路径
            local_model_path = (
                proj_root
                / "data"
                / "hf_cache"
                / "sentence-transformers"
                / "models--BAAI--bge-m3"
                / "snapshots"
                / "5617a9f61b028005a4858fdac845db406aefb181"
            ).resolve()
            if local_model_path.exists():
                os.environ.setdefault("MODEL_PATH", str(local_model_path))
            os.environ.setdefault("HF_HOME", str((proj_root / "data" / "hf_cache").resolve()))
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            os.environ.setdefault("HF_HUB_OFFLINE", "1")

            svc = start_retriever_alongside_flask(
                proj_root=proj_root,
                service_dir=service_dir,
                host="127.0.0.1",
                port=7001,
                module=module,
                wait_secs=float(os.getenv("RETRIEVER_STARTUP_TIMEOUT", "3")),
                verbose=True,
            )
            app.config["RETRIEVER_URL"] = svc["url"]
            print("[init] retriever url =", app.config["RETRIEVER_URL"])
        except Exception as e:
            print("[init] WARN: failed to start retriever:", e)

    try:
        register_static_qb(app)
        print("[static] /static/qb/ ->", _QUESTION_BANK_ROOT)
    except Exception as e:
        print("[static] WARN: failed to register /static/qb:", e)
    try:
        register_static_math(app)
        print("[static] /static/math/ ->", _MATH_BANK_ROOT)
    except Exception as e:
        print("[static] WARN: failed to register /static/math:", e)

    return app
