# -*- coding: utf-8 -*-
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import Blueprint, abort, current_app, jsonify, request, send_file

from app.services.paper_practice import get_student_paper_practice_map
from app.services.real_paper_docx import generate_docx_for_folder
from app.services.real_paper_pdf import generate_pdf_for_folder
from app.services.real_paper.asset_handler import serve_real_paper_asset_response
from app.services.real_paper.catalog import (
    _database_paper,
    _database_papers,
    _filter_match,
    _load_paper_attempt_states,
    _load_paper_mistake_qids,
)
from app.services.real_paper.common import (
    REAL_PAPER_ROOT,
    _asset_base_for_paper,
    _db_path,
    _paper_folder,
    _paper_json_file,
    _read_json,
    _sanitize_no_zujuan_deep,
    _db_connect,
)
from app.services.real_paper.generated_paper import _build_generated_paper, _generated_paper_options
from app.services.real_paper.question_builder import _adapt_record, _load_generated_book_detail
from app.services.ailearning.teacher_tasks import build_practice_book_pdf


bp = Blueprint("real_papers", __name__)


@bp.get("/real-papers/generated/options")
def get_generated_real_paper_options():
    return jsonify({"ok": True, "data": _generated_paper_options()})


@bp.post("/real-papers/generated/preview")
def preview_generated_real_paper():
    payload = request.get_json(silent=True) or {}
    return jsonify(_build_generated_paper(payload, persist=False))


@bp.post("/real-papers/generated")
def create_generated_real_paper():
    payload = request.get_json(silent=True) or {}
    return jsonify(_build_generated_paper(payload, persist=True))


@bp.get("/real-papers/generated/<int:book_id>")
@bp.get("/real-papers/books/<int:book_id>")
def get_generated_real_paper(book_id: int):
    # 历史接口名叫 generated，但现在作为“试卷列表查看答案”的统一入口，
    # 支持试卷生成、AI补差、掌握测试、专项训练、自主练习等所有 practice_books。
    detail = _load_generated_book_detail(book_id)
    if not detail:
        return jsonify({"ok": False, "error": "practice_book_not_found"}), 404
    student_id = request.args.get("student_id", type=int)
    if student_id:
        material_id = str(detail.get("paper", {}).get("paper_id") or f"book-{book_id}")
        try:
            with _db_connect() as conn:
                attempt_states = _load_paper_attempt_states(conn, student_id, material_id)
            detail["attempt_states"] = attempt_states
            detail["mistake_qids"] = [
                item["item_key"] for item in attempt_states if item.get("state") == "wrong"
            ]
        except Exception as exc:
            current_app.logger.warning("load generated paper attempt states failed: %s", exc)
    return jsonify({"ok": True, "data": detail})


@bp.get("/real-papers/books/<int:book_id>/download-pdf")
def download_generated_practice_book_pdf(book_id: int):
    student_id = request.args.get("student_id", type=int)
    if not student_id:
        return jsonify({"ok": False, "error": "missing_student_id"}), 400
    try:
        pdf_buffer, filename = build_practice_book_pdf(student_id, book_id)
        ascii_name = f"practice_book_{book_id}.pdf"
        response = send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
            max_age=0,
        )
        response.headers["Content-Disposition"] = (
            f"attachment; filename={ascii_name}; filename*=UTF-8''{quote(filename)}"
        )
        return response
    except LookupError:
        return jsonify({"ok": False, "error": "practice_book_not_found"}), 404
    except PermissionError:
        return jsonify({"ok": False, "error": "practice_book_forbidden"}), 403
    except Exception as exc:
        current_app.logger.exception("practice book pdf generation failed for %s", book_id)
        return jsonify({"ok": False, "error": "practice_book_pdf_failed", "detail": str(exc)}), 500


@bp.get("/real-papers")
def list_real_papers():
    papers = _database_papers()
    subjects = sorted({
        str(item.get("subject") or "").strip()
        for item in papers
        if str(item.get("subject") or "").strip()
    })

    filters = {
        "subject": request.args.get("subject", "").strip(),
        "year": request.args.get("year", "").strip(),
        "region": request.args.get("region", "").strip(),
        "grade": request.args.get("grade", "").strip(),
        "level": request.args.get("level", "").strip(),
        "difficulty": request.args.get("difficulty", "").strip(),
    }
    keyword = request.args.get("title", "").strip() or request.args.get("school", "").strip()
    sort = request.args.get("sort", "latest").strip()
    scope = request.args.get("scope", "all").strip()
    student_id = request.args.get("student_id", type=int)

    practice_map: dict[str, dict[str, Any]] = {}
    if student_id:
        try:
            with _db_connect() as conn:
                practice_map = get_student_paper_practice_map(conn, student_id)
        except Exception as e:
            current_app.logger.warning("load paper practice records failed: %s", e)

    rows = []
    for item in papers:
        if any(not _filter_match(item, k, v) for k, v in filters.items()):
            continue
        if keyword and keyword not in item.get("title", ""):
            continue
        row = dict(item)
        practice = (
            practice_map.get(str(item.get("paper_id") or item.get("id") or ""), {})
            or practice_map.get(str(item.get("source_paper_id") or ""), {})
        )
        row.update({
            "has_practiced": bool(practice.get("has_practiced")),
            "practice_count": int(practice.get("practice_count") or 0),
            "last_practiced_at": practice.get("last_practiced_at") or "",
        })
        if scope == "done" and not row["has_practiced"]:
            continue
        if scope == "todo" and row["has_practiced"]:
            continue
        rows.append(row)

    if sort == "hot":
        rows.sort(key=lambda x: int(x.get("views") or 0), reverse=True)
    else:
        rows.sort(key=lambda x: x.get("updated_at") or "", reverse=True)

    return jsonify({
        "ok": True,
        "data": {
            "total": len(rows),
            "papers": rows,
            "subjects": subjects,
            "root": str(REAL_PAPER_ROOT),
        },
    })


@bp.get("/real-papers/<paper_id>")
def get_real_paper(paper_id: str):
    paper_id = str(paper_id or "").strip()
    student_id = request.args.get("student_id", type=int)
    item = _database_paper(paper_id)
    if not item:
        return jsonify({"ok": False, "error": "paper_not_found"}), 404

    paper_item = dict(item)
    mistake_qids: list[str] = []
    attempt_states: list[dict] = []
    if student_id:
        try:
            with _db_connect() as conn:
                practice_map = get_student_paper_practice_map(conn, student_id)
                practice = (
                    practice_map.get(paper_id, {})
                    or practice_map.get(str(paper_item.get("source_paper_id") or ""), {})
                )
                mistake_qids = _load_paper_mistake_qids(
                    conn,
                    student_id,
                    str(paper_item.get("title") or ""),
                    paper_id,
                )
                attempt_states = _load_paper_attempt_states(conn, student_id, paper_id)
            paper_item.update({
                "has_practiced": bool(practice.get("has_practiced")),
                "practice_count": int(practice.get("practice_count") or 0),
                "last_practiced_at": practice.get("last_practiced_at") or "",
                "mistake_qids": mistake_qids,
            })
        except Exception as e:
            current_app.logger.warning("load paper practice record failed: %s", e)

    folder = _paper_folder(item)
    if not str(folder).startswith(str(REAL_PAPER_ROOT)):
        return jsonify({"ok": False, "error": "paper_path_outside_root"}), 400

    paper_json = _paper_json_file(item)
    if not paper_json.is_file():
        return jsonify({"ok": False, "error": "paper_json_not_found"}), 404

    data = _read_json(paper_json)
    records = data.get("records") if isinstance(data, dict) else []
    asset_base = _asset_base_for_paper(paper_id, str(item.get("folder_rel") or ""))
    subject = str(paper_item.get("subject") or item.get("subject") or item.get("subject_dir") or "")
    questions = [
        _adapt_record(rec, paper_id, asset_base, subject)
        for rec in records
        if isinstance(rec, dict)
    ]
    groups = data.get("groups") if isinstance(data, dict) else []
    return jsonify({
        "ok": True,
        "data": {
            "paper": paper_item,
            "groups": groups if isinstance(groups, list) else [],
            "questions": questions,
            "mistake_qids": mistake_qids,
            "attempt_states": attempt_states,
            "raw": _sanitize_no_zujuan_deep(data),
        },
    })


@bp.get("/real-papers/<paper_id>/download-docx")
def download_real_paper_docx(paper_id: str):
    paper_id = str(paper_id or "").strip()
    force = request.args.get("force") == "1"
    item = _database_paper(paper_id)
    if not item:
        return jsonify({"ok": False, "error": "paper_not_found"}), 404
    folder = _paper_folder(item)
    if not str(folder).startswith(str(REAL_PAPER_ROOT)):
        abort(404)
    try:
        docx_path = generate_docx_for_folder(folder, force=force)
    except Exception as e:
        return jsonify({"ok": False, "error": "docx_generate_failed", "detail": str(e)}), 500

    filename = f"{item.get('title') or paper_id}.docx"
    return send_file(
        docx_path,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@bp.get("/real-papers/<paper_id>/download-pdf")
def download_real_paper_pdf(paper_id: str):
    paper_id = str(paper_id or "").strip()
    force = request.args.get("force") == "1"
    item = _database_paper(paper_id)
    if not item:
        return jsonify({"ok": False, "error": "paper_not_found"}), 404
    folder = _paper_folder(item)
    if not str(folder).startswith(str(REAL_PAPER_ROOT)):
        abort(404)
    try:
        pdf_path = generate_pdf_for_folder(folder, force=force)
    except Exception as e:
        current_app.logger.exception("pdf generation failed for %s", paper_id)
        return jsonify({"ok": False, "error": "pdf_generate_failed", "detail": str(e)}), 500

    filename = f"{item.get('title') or paper_id}.pdf"
    return send_file(
        pdf_path,
        as_attachment=False,
        download_name=filename,
        mimetype="application/pdf",
    )


@bp.get("/real-papers/<paper_id>/assets/<path:subpath>")
def serve_real_paper_asset(paper_id: str, subpath: str):
    return serve_real_paper_asset_response(paper_id, subpath)
