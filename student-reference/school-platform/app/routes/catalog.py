# -*- coding: utf-8 -*-
"""教材目录：书本 → 章节 → 知识点（education.db：textbooks / textbook_chapters / textbook_sections / knowledge_points）"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from app.db import get_connection

bp = Blueprint("catalog", __name__)


@bp.get("/catalog/books")
def list_books():
    subject_id = request.args.get("subject_id", type=int)
    grade_id = request.args.get("grade_id", type=int)
    conn = get_connection()
    try:
        if subject_id is not None and grade_id is not None:
            rows = conn.execute(
                """
                SELECT id, name FROM curriculum_textbooks
                WHERE subject_id = ? AND grade_id = ?
                ORDER BY id
                """,
                (subject_id, grade_id),
            ).fetchall()
            # 年级与书本表不一致时（如班级年级与教材年级不同步），回退为仅按学科查书
            if not rows:
                rows = conn.execute(
                    """
                    SELECT id, name FROM curriculum_textbooks WHERE subject_id = ? ORDER BY id
                    """,
                    (subject_id,),
                ).fetchall()
        elif subject_id is not None:
            rows = conn.execute(
                """
                SELECT id, name FROM curriculum_textbooks WHERE subject_id = ? ORDER BY id
                """,
                (subject_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name FROM curriculum_textbooks ORDER BY id"
            ).fetchall()
    finally:
        conn.close()
    data = [{"id": str(r[0]), "title": r[1]} for r in rows]
    return jsonify({"code": 200, "message": "操作成功", "data": data})


@bp.get("/catalog/chapters")
def list_chapters():
    book_id = request.args.get("book_id", type=int)
    if book_id is None:
        return jsonify({"code": 400, "message": "缺少 book_id", "data": []}), 400
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, name FROM curriculum_textbook_chapters
            WHERE book_id = ?
            ORDER BY COALESCE(order_num, id), id
            """,
            (book_id,),
        ).fetchall()
    finally:
        conn.close()
    data = [{"id": str(r[0]), "title": r[1]} for r in rows]
    return jsonify({"code": 200, "message": "操作成功", "data": data})


def _build_kp_forest(rows):
    """rows: (id, name, parent_id) 仅包含本章涉及的知识点"""
    by_id: dict[int, dict] = {}
    for kid, name, pid in rows:
        by_id[kid] = {
            "id": str(kid),
            "title": name,
            "children": [],
        }
    roots: list[dict] = []
    for kid, name, pid in rows:
        node = by_id[kid]
        if pid is not None and pid in by_id:
            by_id[pid]["children"].append(node)
        else:
            roots.append(node)
    for node in roots:
        node["weight"] = "15%"
    return roots


@bp.get("/catalog/knowledge-tree")
def knowledge_tree_by_chapter():
    chapter_id = request.args.get("chapter_id", type=int)
    if chapter_id is None:
        return jsonify({"code": 400, "message": "缺少 chapter_id", "data": []}), 400
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT kp.id, kp.name, kp.parent_id
            FROM curriculum_textbook_sections sec
            JOIN curriculum_textbook_section_knowledge_points skp ON skp.section_id = sec.id
            JOIN curriculum_knowledge_points kp ON kp.id = skp.knowledge_point_id
            WHERE sec.chapter_id = ?
            """,
            (chapter_id,),
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        return jsonify({"code": 200, "message": "操作成功", "data": []})
    forest = _build_kp_forest(rows)
    return jsonify({"code": 200, "message": "操作成功", "data": forest})


@bp.get("/catalog/section-kp-ids")
def section_kp_ids():
    """按小节 id 列表返回关联的知识点 id（字符串），供个性化出题等将教材树勾选映射到 kp_uids。"""
    raw = (request.args.get("section_ids") or "").strip()
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    ids: list[int] = []
    for p in parts:
        try:
            ids.append(int(p))
        except ValueError:
            continue
    if not ids:
        return jsonify({"code": 200, "message": "操作成功", "data": {"kp_uids": []}})
    conn = get_connection()
    try:
        q = (
            "SELECT DISTINCT knowledge_point_id FROM curriculum_textbook_section_knowledge_points "
            "WHERE section_id IN ({})".format(",".join("?" * len(ids)))
        )
        rows = conn.execute(q, ids).fetchall()
    finally:
        conn.close()
    kp_uids = [str(int(r[0])) for r in rows]
    return jsonify({"code": 200, "message": "操作成功", "data": {"kp_uids": kp_uids}})
