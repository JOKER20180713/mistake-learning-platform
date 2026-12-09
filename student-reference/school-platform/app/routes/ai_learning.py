# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date, datetime
from urllib.parse import quote

from flask import Blueprint, abort, current_app, jsonify, make_response, request, send_file

from ..db import get_db
from app.algorithms.paper_generation import (
    ADVANCED,
    COVERAGE,
    REMEDIAL,
    get_paper_engine,
)
from app.services.ailearning.paper_queue import run_persisted_strategy
from app.services.ailearning.common import as_int, subject_id
from app.services.ailearning.mastery_report import build_stage_learning_report
from app.services.ailearning.report_pdf import generate_stage_report_pdf
from app.services.ailearning.remedial_training import (
    build_remedial_training_batch_preview,
    build_remedial_training_preview,
)
from app.services.ailearning.advanced_training import (
    build_advanced_simple_plan,
)
from app.services.ailearning.study_planning import (
    create_manual_session,
    create_seven_day_plan,
    delete_manual_session,
    ensure_study_planning_tables,
    get_planning_overview,
    list_remedial_books,
    submit_plan_task,
)
from app.services.ailearning.teacher_tasks import (
    build_task_pdf_zip,
    delete_teacher_task,
    list_teacher_tasks,
    publish_teacher_task,
)
from app.services.ailearning.class_study_planning import (
    create_class_study_plan,
    delete_class_study_plan,
    get_class_study_plan_detail,
    list_class_study_plans,
)
from app.routes.authteachers import decode_jwt
from app.routes.school_teacher.classes import _ensure_tables as _ensure_school_tables, _teacher_owns_class

bp = Blueprint("ai_learning", __name__)


def _teacher_claim():
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    claim = decode_jwt(parts[1])
    if not claim or "school" not in claim.get("roles", []):
        return None
    return claim


@bp.get("/ai-learning/teacher/tasks")
def get_teacher_ai_tasks():
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    class_id = as_int(request.args.get("class_id"))
    tasks = list_teacher_tasks(int(claim.get("uid") or 0), int(class_id) if class_id else None)
    return jsonify({"ok": True, "data": {"tasks": tasks}})


@bp.post("/ai-learning/teacher/tasks")
def create_teacher_ai_task():
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        task = publish_teacher_task(int(claim.get("uid") or 0), request.get_json(silent=True) or {})
        return jsonify({"ok": True, "data": task}), 201
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "task_publish_failed", "detail": str(exc)}), 500


@bp.delete("/ai-learning/teacher/tasks/<int:task_id>")
def remove_teacher_ai_task(task_id: int):
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    if not delete_teacher_task(int(claim.get("uid") or 0), task_id):
        return jsonify({"ok": False, "error": "task_not_found"}), 404
    return jsonify({"ok": True, "data": {"task_id": task_id, "deleted": True}})


@bp.get("/ai-learning/teacher/tasks/<int:task_id>/pdf-zip")
def download_teacher_ai_task_zip(task_id: int):
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        archive, filename = build_task_pdf_zip(int(claim.get("uid") or 0), task_id)
        return send_file(archive, mimetype="application/zip", as_attachment=True, download_name=filename)
    except LookupError:
        return jsonify({"ok": False, "error": "task_not_found"}), 404
    except Exception as exc:
        return jsonify({"ok": False, "error": "task_pdf_zip_failed", "detail": str(exc)}), 500


@bp.get("/ai-learning/teacher/plans")
def get_teacher_study_plans():
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    class_id = as_int(request.args.get("class_id"))
    plans = list_class_study_plans(int(claim.get("uid") or 0), int(class_id) if class_id else None)
    return jsonify({"ok": True, "data": {"plans": plans}})


@bp.post("/ai-learning/teacher/plans")
def create_teacher_study_plan():
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        payload = request.get_json(silent=True) or {}
        teacher_id = int(claim.get("uid") or 0)
        class_id = as_int(payload.get("class_id"))
        conn = get_db()
        _ensure_school_tables(conn)
        if not class_id or not _teacher_owns_class(conn, teacher_id, int(class_id)):
            return jsonify({"ok": False, "error": "class_forbidden"}), 403
        plan = create_class_study_plan(teacher_id, payload)
        return jsonify({"ok": True, "data": plan}), 201
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        current_app.logger.exception("teacher study plan creation failed")
        return jsonify({"ok": False, "error": "study_plan_creation_failed", "detail": str(exc)}), 500


@bp.get("/ai-learning/teacher/plans/<int:plan_id>")
def get_teacher_study_plan_detail(plan_id: int):
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    detail = get_class_study_plan_detail(int(claim.get("uid") or 0), plan_id)
    if not detail:
        return jsonify({"ok": False, "error": "study_plan_not_found"}), 404
    return jsonify({"ok": True, "data": detail})


@bp.delete("/ai-learning/teacher/plans/<int:plan_id>")
def delete_teacher_study_plan(plan_id: int):
    claim = _teacher_claim()
    if not claim:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        result = delete_class_study_plan(int(claim.get("uid") or 0), plan_id)
        if not result:
            return jsonify({"ok": False, "error": "study_plan_not_found"}), 404
        return jsonify({"ok": True, "data": result})
    except Exception as exc:
        current_app.logger.exception("teacher study plan deletion failed")
        return jsonify({"ok": False, "error": "study_plan_deletion_failed", "detail": str(exc)}), 500


def _planning_student_id(value):
    student_id = as_int(value)
    if not student_id:
        abort(make_response(jsonify(ok=False, error="missing_student_id"), 400))
    authorize = current_app.extensions.get("authorize_planning_student")
    if authorize is None:
        abort(make_response(jsonify(ok=False, error="authentication_required"), 401))
    denial = authorize(student_id)
    if denial is not None:
        abort(make_response(denial))
    return student_id


@bp.get("/ai-learning/planning/overview")
def get_study_planning_overview():
    student_id = _planning_student_id(request.args.get("student_id"))
    try:
        anchor = date.fromisoformat(str(request.args.get("date") or date.today().isoformat())[:10])
    except ValueError:
        return jsonify({"ok": False, "error": "invalid_date"}), 400
    conn = get_db()
    ensure_study_planning_tables(conn)
    conn.commit()
    return jsonify({"ok": True, "data": get_planning_overview(conn, student_id=int(student_id), anchor=anchor)})


@bp.post("/ai-learning/planning/sessions")
def add_study_planning_session():
    data = request.get_json(silent=True) or {}
    data["student_id"] = _planning_student_id(data.get("student_id"))
    conn = get_db()
    try:
        result = create_manual_session(conn, data)
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.delete("/ai-learning/planning/sessions/<int:session_id>")
def remove_study_planning_session(session_id: int):
    student_id = _planning_student_id(request.args.get("student_id"))
    deleted = delete_manual_session(get_db(), student_id=int(student_id), session_id=session_id)
    return jsonify({"ok": True, "deleted": deleted})


@bp.get("/ai-learning/planning/remedial-books")
def get_study_planning_remedial_books():
    student_id = _planning_student_id(request.args.get("student_id"))
    books = list_remedial_books(get_db(), student_id=int(student_id))
    return jsonify({"ok": True, "data": {"books": books}})


@bp.post("/ai-learning/planning/seven-day-plan")
def add_study_planning_seven_day_plan():
    data = request.get_json(silent=True) or {}
    data["student_id"] = _planning_student_id(data.get("student_id"))
    try:
        plan = create_seven_day_plan(get_db(), data)
        return jsonify({"ok": True, "data": {"plan": plan}})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.post("/ai-learning/planning/tasks/<int:task_id>/submit")
def submit_study_planning_task(task_id: int):
    data = request.get_json(silent=True) or {}
    student_id = _planning_student_id(data.get("student_id") or request.args.get("student_id"))
    try:
        plan = submit_plan_task(get_db(), student_id=int(student_id), task_id=task_id)
        return jsonify({"ok": True, "data": {"plan": plan}})
    except ValueError as exc:
        status = 404 if str(exc) == "plan_task_not_found" else 400
        return jsonify({"ok": False, "error": str(exc)}), status


@bp.post("/ai-learning/test/preview")
def preview_mastery_test():
    """AI掌握测试预览。"""
    data = request.get_json(silent=True) or {}
    result = get_paper_engine().execute(COVERAGE, data, persist=False)
    return jsonify({"ok": result.status < 400, "data": result.payload}), result.status


@bp.post("/ai-learning/test/generate")
def generate_mastery_test():
    """AI掌握测试生成并写入练习本。"""
    data = request.get_json(silent=True) or {}
    result = run_persisted_strategy(COVERAGE, data)
    return jsonify(result.payload), result.status


@bp.post("/ai-learning/remedial/preview")
def preview_remedial_training():
    """补差训练预览。"""
    data = request.get_json(silent=True) or {}
    try:
        result = get_paper_engine().execute(REMEDIAL, data, persist=False).payload
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        if str(exc) == "missing_student_id":
            return jsonify({"ok": False, "error": "missing_student_id", "detail": "缺少 student_id"}), 400
        return jsonify({"ok": False, "error": "remedial_preview_failed", "detail": str(exc)}), 500
    except Exception as exc:
        return jsonify({"ok": False, "error": "remedial_preview_failed", "detail": str(exc)}), 500


@bp.post("/ai-learning/remedial/preview-batch")
def preview_remedial_training_batch():
    """最多十名学生共享一次候选题矩阵，批量生成个性化预览。"""
    data = request.get_json(silent=True) or {}
    try:
        result = build_remedial_training_batch_preview(data)
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        current_app.logger.exception("remedial batch preview value error")
        error = str(exc)
        status = 413 if error == "student_batch_too_large" else 400
        return jsonify({"ok": False, "error": error}), status
    except Exception as exc:
        current_app.logger.exception("remedial batch preview failed")
        return jsonify({"ok": False, "error": "remedial_batch_preview_failed", "detail": str(exc)}), 500


@bp.post("/ai-learning/remedial/generate")
def generate_remedial_training():
    """补差训练生成并写入练习本。"""
    data = request.get_json(silent=True) or {}
    try:
        result = run_persisted_strategy(REMEDIAL, data).payload
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        if str(exc) == "missing_student_id":
            return jsonify({"ok": False, "error": "missing_student_id", "detail": "缺少 student_id"}), 400
        return jsonify({"ok": False, "error": "remedial_generate_failed", "detail": str(exc)}), 500
    except Exception as exc:
        return jsonify({"ok": False, "error": "remedial_generate_failed", "detail": str(exc)}), 500


@bp.post("/ai-learning/advanced/preview")
def preview_advanced_training():
    """培优训练预览，使用统一组卷引擎的培优策略。"""
    data = request.get_json(silent=True) or {}
    try:
        result = get_paper_engine().execute(ADVANCED, data, persist=False).payload
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        status = 400 if str(exc) == "missing_student_id" else 422
        return jsonify({"ok": False, "error": "advanced_preview_failed", "detail": str(exc)}), status
    except Exception as exc:
        current_app.logger.exception("advanced preview failed")
        return jsonify({"ok": False, "error": "advanced_preview_failed", "detail": str(exc)}), 500


@bp.post("/ai-learning/advanced/simple-plan")
def advanced_simple_plan():
    """学习报告 / PDF 用培优简易计划：不写入练习本，不生成真实题目。"""
    data = request.get_json(silent=True) or {}
    try:
        result = build_advanced_simple_plan(data)
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        if str(exc) == "missing_student_id":
            return jsonify({"ok": False, "error": "missing_student_id", "detail": "缺少 student_id"}), 400
        return jsonify({"ok": False, "error": "advanced_simple_plan_failed", "detail": str(exc)}), 500
    except Exception as exc:
        return jsonify({"ok": False, "error": "advanced_simple_plan_failed", "detail": str(exc)}), 500


@bp.post("/ai-learning/advanced/generate")
def generate_advanced_training():
    """培优训练生成并写入学生练习本。"""
    data = request.get_json(silent=True) or {}
    try:
        result = run_persisted_strategy(ADVANCED, data).payload
        return jsonify({"ok": True, "data": result})
    except ValueError as exc:
        status = 400 if str(exc) == "missing_student_id" else 422
        return jsonify({"ok": False, "error": "advanced_generate_failed", "detail": str(exc)}), status
    except Exception as exc:
        current_app.logger.exception("advanced generate failed")
        return jsonify({"ok": False, "error": "advanced_generate_failed", "detail": str(exc)}), 500


@bp.get("/ai-learning/paper/strategies")
def list_paper_generation_strategies():
    return jsonify({"ok": True, "data": get_paper_engine().available_strategies()})


@bp.post("/ai-learning/paper/<strategy_name>/preview")
def preview_paper_strategy(strategy_name: str):
    try:
        result = get_paper_engine().execute(strategy_name, request.get_json(silent=True) or {}, persist=False)
        return jsonify({"ok": result.status < 400, "data": result.payload}), result.status
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.post("/ai-learning/paper/<strategy_name>/generate")
def generate_paper_strategy(strategy_name: str):
    try:
        result = run_persisted_strategy(strategy_name, request.get_json(silent=True) or {})
        return jsonify({"ok": result.status < 400, "data": result.payload}), result.status
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.get("/ai-learning/report/stage/print-data")
def get_stage_learning_report_print_data():
    """
    浏览器打印版报告数据。

    新 PDF 生成方案：后端只返回结构化 JSON 和 AI 评论文字；
    前端 Vue 打印页负责 A4 排版，浏览器 print / 另存为 PDF 负责最终 PDF。
    """
    student_id = as_int(request.args.get("student_id"))
    sid = subject_id(request.args.get("subject_id") or request.args.get("subject") or 82)
    start_date = str(request.args.get("start_date") or "").strip() or None
    end_date = str(request.args.get("end_date") or "").strip() or None

    if not student_id:
        return jsonify({"ok": False, "error": "missing_student_id"}), 400
    if not sid:
        return jsonify({"ok": False, "error": "missing_subject_id"}), 400

    conn = get_db()
    try:
        report_data = build_stage_learning_report(
            conn=conn,
            student_id=int(student_id),
            subject_id=int(sid),
            include_diagnosis=True,
            start_date=start_date,
            end_date=end_date,
        )
        return jsonify({"ok": True, "data": report_data})
    except Exception as exc:
        return jsonify(
            {
                "ok": False,
                "error": "stage_report_print_data_failed",
                "detail": str(exc),
            }
        ), 500


@bp.get("/ai-learning/report/stage/pdf")
def download_stage_learning_report_pdf():
    """下载三页版阶段学情诊断 PDF。"""
    student_id = as_int(request.args.get("student_id"))
    sid = subject_id(request.args.get("subject_id") or request.args.get("subject") or 82)
    start_date = str(request.args.get("start_date") or "").strip() or None
    end_date = str(request.args.get("end_date") or "").strip() or None

    if not student_id:
        return jsonify({"ok": False, "error": "missing_student_id"}), 400
    if not sid:
        return jsonify({"ok": False, "error": "missing_subject_id"}), 400

    try:
        import reportlab  # noqa: F401
    except Exception:
        return jsonify(
            {
                "ok": False,
                "error": "missing_reportlab",
                "detail": "服务器未安装 reportlab，请先执行：pip install reportlab",
            }
        ), 500

    conn = get_db()
    try:
        report_data = build_stage_learning_report(
            conn=conn,
            student_id=int(student_id),
            subject_id=int(sid),
            include_diagnosis=True,
            start_date=start_date,
            end_date=end_date,
        )
        if not report_data.get("has_report"):
            return jsonify({"ok": False, "error": "empty_report", "detail": "暂无可生成 PDF 的阶段学习数据"}), 404

        # PDF 第三页需要展示真实的七天补差训练题目安排。
        # 这里调用完整补差训练的预览逻辑：使用真实选题与混排算法，但不写入练习本，避免重复下载 PDF 时反复创建练习本。
        remedial_result = None
        try:
            remedial_result = build_remedial_training_preview(
                {
                    "student_id": int(student_id),
                    "subject_id": int(sid),
                    "paper_count": 7,
                    "paperCount": 7,
                    "exclude_practiced": True,
                    "excludePracticed": True,
                    "exclude_generated": False,
                    "excludeGenerated": False,
                    "auto_expand": False,
                    "autoExpand": False,
                }
            )
        except Exception as remedial_exc:
            # 学习报告应独立可用。某一学科暂时无法完成真实补差选题时，
            # PDF 内退回到报告数据生成的七天建议，不能让整份报告报 500。
            current_app.logger.warning(
                "stage report remedial preview fallback: student=%s subject=%s error=%s",
                student_id,
                sid,
                remedial_exc,
            )
        pdf_buffer = generate_stage_report_pdf(
            report_data,
            remedial_plan=remedial_result,
            advanced_plan=None,
        )
        subject_name = str(report_data.get("subject_name") or sid).strip()
        filename = f"{subject_name}AI阶段学情诊断报告_{student_id}_{datetime.now().strftime('%Y%m%d')}.pdf"
        ascii_name = f"ai_stage_report_{sid}_{student_id}_{datetime.now().strftime('%Y%m%d')}.pdf"
        response = send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
            max_age=0,
        )
        response.headers["Content-Disposition"] = f"attachment; filename={ascii_name}; filename*=UTF-8''{quote(filename)}"
        return response
    except Exception as exc:
        return jsonify(
            {
                "ok": False,
                "error": "stage_report_pdf_failed",
                "detail": str(exc),
            }
        ), 500


@bp.get("/ai-learning/report/stage")
def get_stage_learning_report():
    """网页端阶段学习报告数据。"""
    student_id = as_int(request.args.get("student_id"))
    sid = subject_id(request.args.get("subject_id") or request.args.get("subject") or 82)
    start_date = str(request.args.get("start_date") or "").strip() or None
    end_date = str(request.args.get("end_date") or "").strip() or None
    include_diagnosis_raw = request.args.get("include_diagnosis")
    if include_diagnosis_raw is None:
        include_diagnosis = True
    else:
        include_diagnosis = str(include_diagnosis_raw).strip().lower() not in {"0", "false", "no", "off"}

    if not student_id:
        return jsonify({"ok": False, "error": "missing_student_id"}), 400
    if not sid:
        return jsonify({"ok": False, "error": "missing_subject_id"}), 400

    conn = get_db()
    try:
        report_data = build_stage_learning_report(
            conn=conn,
            student_id=int(student_id),
            subject_id=int(sid),
            include_diagnosis=include_diagnosis,
            start_date=start_date,
            end_date=end_date,
        )
        return jsonify({"ok": True, "data": report_data})
    except Exception as exc:
        return jsonify(
            {
                "ok": False,
                "error": "stage_report_failed",
                "detail": str(exc),
            }
        ), 500
