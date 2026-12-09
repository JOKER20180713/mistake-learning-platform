# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional
from urllib.parse import quote

from .common import *
from .catalog import _database_paper
from app.services.question_subitems import (
    build_fallback_sub_questions,
    build_question_mistake_items,
)
from app.services.formal_question_canonical import formal_canonical_source
from app.services.ailearning.training_writer import resolve_stored_practice_item_identity
from app.services.ailearning.paper_format import question_type_rank
from app.services.ailearning.question_time_estimator import question_type_for_item


_TYPE_ORDERED_PRACTICE_SOURCES = {"专项训练", "AI补差", "掌握测试", "培优训练"}


def _sort_practice_questions_by_type(questions: list[dict], source_type: str) -> list[dict]:
    """Group generated training questions by type while preserving order within each type."""
    if source_type not in _TYPE_ORDERED_PRACTICE_SOURCES:
        return questions
    return sorted(
        questions,
        key=lambda question: question_type_rank(question.get("qtype")),
    )


def _adapt_record(rec: dict, paper_id: str, asset_base: str, subject: str = "") -> dict:
    options = []
    for option in rec.get("options") or []:
        if isinstance(option, dict):
            options.append({
                "label": option.get("label") or "",
                "html": _sanitize_html_no_zujuan_links(option.get("html") or ""),
            })
        elif isinstance(option, str):
            options.append({"label": "", "html": _sanitize_html_no_zujuan_links(option)})

    images_map = {
        str(k): _normalize_rel_path(str(v))
        for k, v in (rec.get("images_map") or {}).items()
        if str(k).strip() and str(v).strip() and not _is_forbidden_zujuan_url(str(v))
    }
    images_index = _normalize_images_index(rec.get("images_index") or [])
    sub_questions = []
    for idx, sub in enumerate(rec.get("sub_questions") or [], 1):
        if isinstance(sub, str):
            # Standard upload JSON also permits a simple list of sub-question
            # text. Preserve those prompts and give each its visible number.
            stem = sub.strip()
            if not stem:
                continue
            if not stem.startswith((f"（{idx}）", f"({idx})")):
                stem = f"（{idx}）{stem}"
            sub = {"no": idx, "stem_html": stem}
        if not isinstance(sub, dict):
            continue
        sub_no = str(sub.get("no") or sub.get("qno") or idx)
        sub_options = []
        for option in sub.get("options") or []:
            if isinstance(option, dict):
                sub_options.append({
                    "label": option.get("label") or "",
                    "html": _sanitize_html_no_zujuan_links(option.get("html") or ""),
                })
            elif isinstance(option, str):
                sub_options.append({"label": "", "html": _sanitize_html_no_zujuan_links(option)})
        sub_images_map = {
            str(k): _normalize_rel_path(str(v))
            for k, v in (sub.get("images_map") or {}).items()
            if str(k).strip() and str(v).strip() and not _is_forbidden_zujuan_url(str(v))
        }
        if sub_images_map:
            images_map.update(sub_images_map)
        images_index.extend(_normalize_images_index(sub.get("images_index") or []))
        sub_answer_record = {
            **rec,
            "answer_images": sub.get("answer_images") or rec.get("answer_images") or [],
            "answer_inline_images": sub.get("answer_inline_images") or rec.get("answer_inline_images") or [],
        }
        sub_questions.append({
            "qid": str(sub.get("qid") or f"{rec.get('qid') or rec.get('question_id')}-sub{sub_no}"),
            "qno": sub_no,
            "label": f"{rec.get('qno') or rec.get('question_no') or rec.get('index')}-{sub_no}",
            "stem": _sanitize_html_no_zujuan_links(sub.get("stem_html") or sub.get("stem") or sub.get("question_content") or ""),
            "options": sub_options,
            "answer": _rewrite_answer_images(
                sub.get("answer_html") or sub.get("answer") or sub.get("answer_text") or "",
                sub_answer_record,
                asset_base,
                paper_id,
            ),
            "analysis": _rewrite_answer_images(
                sub.get("analysis_html") or sub.get("analysis") or "",
                sub_answer_record,
                asset_base,
                paper_id,
            ),
        })
    if not sub_questions:
        sub_questions = build_fallback_sub_questions(rec, subject)

    mistake_items = build_question_mistake_items(
        rec,
        subject=subject,
        structured_sub_questions=sub_questions,
    )

    return {
        "qid": str(rec.get("qid") or rec.get("question_id") or ""),
        "paper_id": paper_id,
        "source_paper_id": paper_id,
        "qno": str(rec.get("qno") or rec.get("question_no") or rec.get("index") or ""),
        "index": rec.get("index") or 0,
        "section": rec.get("section") or "",
        "qtype": rec.get("qtype") or "",
        "difficulty": rec.get("difficulty") or "",
        "source": _strip_forbidden_zujuan_urls_from_text(rec.get("source") or ""),
        "stem": _sanitize_html_no_zujuan_links(rec.get("stem_html") or rec.get("stem") or rec.get("question_content") or ""),
        "options": options,
        "answer": _rewrite_answer_images(
            rec.get("answer_html") or rec.get("answer") or rec.get("answer_text") or "",
            rec,
            asset_base,
            paper_id,
        ),
        "analysis": _rewrite_answer_images(
            rec.get("analysis_html") or rec.get("analysis") or "",
            rec,
            asset_base,
            paper_id,
        ),
        "knowledge_tags": rec.get("knowledge_tags") or [],
        "sub_questions": sub_questions,
        "mistake_items": mistake_items,
        "images_map": images_map,
        "images_index": images_index,
        "assets_base": asset_base,
    }

def _find_record_by_qid(records: list[Any], qid: str) -> Optional[dict]:
    key = str(qid or "").strip()
    if not key:
        return None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        if str(rec.get("qid") or rec.get("question_id") or "").strip() == key:
            return rec
    return None

def _row_value(row: Any, key: str) -> Any:
    """Read sqlite3.Row, PostgreSQL CompatRow, or dict values uniformly."""
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return row.get(key) if isinstance(row, dict) else None


def _load_book_source_type(book: sqlite3.Row | dict) -> str:
    text = " ".join(str(_row_value(book, k) or "") for k in ("category", "source", "name"))
    if "试卷生成" in text or "generated_real_paper" in text:
        return "试卷生成"
    if "补差" in text or "remedial" in text.lower():
        return "AI补差"
    if "掌握" in text or "mastery" in text.lower():
        return "掌握测试"
    if "培优" in text or "advanced" in text.lower():
        return "培优训练"
    if "专项训练" in text or "special_training" in text.lower():
        return "专项训练"
    if "AI搜题" in text or "搜题" in text:
        return "AI搜题"
    category = str(_row_value(book, "category") or "").strip()
    if category:
        return category
    return "练习卷"


def _loads_src(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    raw = str(value or "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _pick_from_src(src: dict, *keys: str) -> str:
    for key in keys:
        val = str(src.get(key) or "").strip()
        if val:
            return val
    return ""


def _find_record_by_qid_or_no(records: list[Any], qid: str, question_no: str = "") -> Optional[dict]:
    found = _find_record_by_qid(records, qid)
    if found:
        return found
    no = str(question_no or "").strip()
    if not no:
        return None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        values = {
            str(rec.get("qno") or "").strip(),
            str(rec.get("question_no") or "").strip(),
            str(rec.get("index") or "").strip(),
        }
        if no in values:
            return rec
    return None


def _lookup_paper_question(conn: sqlite3.Connection, qid: str, paper_id: str = "") -> dict:
    qid = str(qid or "").strip()
    paper_id = str(paper_id or "").strip()
    if not qid:
        return {}
    formal = conn.execute(
        "SELECT 1 FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1",
        (qid,),
    ).fetchone()
    if formal:
        canonical = formal_canonical_source(conn, qid)
        if not canonical:
            return {}
        canonical["canonical"] = True
        return canonical
    if paper_id:
        row = conn.execute(
            """
            SELECT pq.paper_id, pq.question_id, pq.question_no, pq.question_order,
                   pq.qid, pq.question_type, p.paper_title, p.subject_name
            FROM question_bank_paper_questions AS pq
            LEFT JOIN question_bank_papers AS p ON p.paper_id = pq.paper_id
            WHERE pq.paper_id = ?
              AND pq.qid = ?
            ORDER BY COALESCE(pq.question_order, 9999), pq.paper_id ASC
            LIMIT 1
            """,
            (paper_id, qid),
        ).fetchone()
        if row:
            return {k: row[k] for k in row.keys()}
    row = conn.execute(
        """
        SELECT pq.paper_id, pq.question_id, pq.question_no, pq.question_order,
               pq.qid, pq.question_type, p.paper_title, p.subject_name
        FROM question_bank_paper_questions AS pq
        LEFT JOIN question_bank_papers AS p ON p.paper_id = pq.paper_id
        WHERE pq.qid = ?
        ORDER BY COALESCE(pq.question_order, 9999), pq.paper_id ASC
        LIMIT 1
        """,
        (qid,),
    ).fetchone()
    return {k: row[k] for k in row.keys()} if row else {}


def _load_generated_book_detail(book_id: int) -> Optional[dict]:
    """
    统一读取练习本详情。

    这个接口虽然历史上叫 generated，但现在承担“试卷列表查看答案”的统一入口：
    - 试卷生成
    - AI补差
    - 掌握测试
    - 专项训练
    - 自主练习 / AI搜题加入的练习本

    关键规则：题面和答案只能通过 practice_book_items.paper_id + qid 回到 paper_questions / paper.json。
    如果历史数据缺 paper_id，才用 paper_questions 按 qid 反查一次。
    """
    with _db_connect() as conn:
        conn.row_factory = sqlite3.Row
        book = conn.execute(
            """
            SELECT id, student_id, category, subject, term, name, source, status, created_at
            FROM learning_practice_books
            WHERE id = ?
            """,
            (book_id,),
        ).fetchone()
        if not book:
            return None

        item_cols = {str(row["name"]) for row in conn.execute("PRAGMA table_info(learning_practice_book_items)").fetchall()}
        paper_expr = "paper_id" if "paper_id" in item_cols else "'' AS paper_id"
        item_rows = conn.execute(
            f"""
            SELECT id, book_id, ord, qid, qtype, src, {paper_expr}
            FROM learning_practice_book_items
            WHERE book_id = ?
            ORDER BY COALESCE(ord, id), id
            """,
            (book_id,),
        ).fetchall()

        resolved_rows: list[dict] = []
        for row in item_rows:
            qid = str(row["qid"] or "").strip()
            if not qid:
                continue
            src = _loads_src(row["src"])
            paper_id = (
                str(row["paper_id"] or "").strip()
                or _pick_from_src(src, "source_paper_id", "paper_id", "sourcePaperId")
            )
            identity = resolve_stored_practice_item_identity(conn, qid, paper_id)
            if identity:
                qid = identity["qid"]
                paper_id = identity["paper_id"]
            pq = _lookup_paper_question(conn, qid, paper_id)
            if pq.get("canonical"):
                paper_id = str(pq.get("paper_id") or "").strip()
            elif not paper_id:
                paper_id = str(pq.get("paper_id") or "").strip()
            resolved_rows.append({
                "row": row,
                "src": src,
                "qid": qid,
                "paper_id": paper_id,
                "paper_question": pq,
            })

    questions: list[dict] = []
    groups_seen: dict[str, bool] = {}
    groups: list[dict] = []
    source_titles: list[str] = []
    source_type = _load_book_source_type(book)

    for item in resolved_rows:
        row = item["row"]
        src = item["src"]
        pq = item["paper_question"] or {}
        qid = str(item.get("qid") or row["qid"] or "").strip()
        source_paper_id = str(item.get("paper_id") or "").strip()
        if not qid or not source_paper_id:
            continue

        question_no = (
            _pick_from_src(src, "question_no", "paper_question_no")
            or str(pq.get("question_no") or "").strip()
            or str(row["ord"] or "").strip()
        )
        source_title = (
            _pick_from_src(src, "source_paper_title", "paper_title", "sourcePaperTitle")
            or str(pq.get("paper_title") or "").strip()
        )
        question: Optional[dict] = None
        paper_item = _database_paper(source_paper_id)
        if paper_item:
            paper_json = _paper_json_file(paper_item)
            if paper_json.is_file():
                data = _read_json(paper_json)
                records = data.get("records") if isinstance(data, dict) else []
                record_lookup_qid = str(
                    pq.get("canonical_source_qid")
                    or pq.get("question_id")
                    or qid
                ).strip()
                rec = _find_record_by_qid_or_no(records, record_lookup_qid, question_no) if isinstance(records, list) else None
                if rec:
                    # Generated papers may mix questions from many source papers.
                    # Always serve formal-paper assets through that question's own route.
                    asset_base = f"/api/real-papers/{quote(source_paper_id, safe='')}/assets/"
                    subject = str(paper_item.get("subject") or paper_item.get("subject_dir") or book["subject"] or pq.get("subject_name") or "")
                    canonical_record = dict(rec)
                    canonical_record["qid"] = qid
                    canonical_record["question_id"] = qid
                    question = _adapt_record(canonical_record, source_paper_id, asset_base, subject)
                    source_title = source_title or str(paper_item.get("title") or "").strip()

        if question is None:
            # Virtual sources such as chapter_practice:: and premium_album:: do
            # have a registered source id, but they do not live in the formal
            # paper catalog. Resolve them through the universal question-detail
            # loader so generated books use the same images/answers as the
            # chapter bank and premium-album detail pages.
            from app.routes.questions import build_question_payload

            payload = build_question_payload(qid, paper_id=source_paper_id)
            if payload:
                question = {
                    "qid": qid,
                    "paper_id": str(payload.get("paper_id") or source_paper_id),
                    "source_paper_id": source_paper_id,
                    "qno": str(payload.get("question_no") or question_no),
                    "index": int(row["ord"] or 0),
                    "section": str(payload.get("section") or ""),
                    "qtype": str(payload.get("question_type") or row["qtype"] or ""),
                    "difficulty": "",
                    "source": str(payload.get("source") or ""),
                    "stem": str(payload.get("stem") or payload.get("stem_resolved") or ""),
                    "options": payload.get("options") or payload.get("options_resolved") or [],
                    "answer": str(payload.get("answer") or ""),
                    "analysis": str(payload.get("analysis") or ""),
                    "knowledge_tags": payload.get("knowledge_tags") or [],
                    "sub_questions": payload.get("sub_questions") or [],
                    "mistake_items": payload.get("mistake_items") or [],
                    "images_map": payload.get("images_map") or {},
                    "images_map_full": payload.get("images_map_full") or {},
                    "images_index": payload.get("images_index") or [],
                    "assets_base": str(payload.get("assets_base") or ""),
                }
                source_title = source_title or str(payload.get("paper") or payload.get("source") or "").strip()

        if question is None:
            continue

        if source_title and source_title not in source_titles:
            source_titles.append(source_title)

        question["source"] = source_title or str(book["source"] or "")
        question["source_type"] = source_type
        question["book_id"] = book_id
        question["qid"] = qid
        question["index"] = int(row["ord"] or question.get("index") or len(questions) + 1)
        question["qno"] = question_no or str(question.get("qno") or row["ord"] or len(questions) + 1)
        question["qtype"] = question_type_for_item({
            "qtype": row["qtype"] or pq.get("question_type") or question.get("qtype"),
            "section": question.get("section"),
        })
        questions.append(question)

    questions = _sort_practice_questions_by_type(questions, source_type)
    for question in questions:
        section = str(question.get("section") or question.get("qtype") or "试题")
        if section and section not in groups_seen:
            groups_seen[section] = True
            groups.append({"section": section, "title": section})

    title = str(book["name"] or f"练习卷 #{book_id}")
    source_text = str(book["source"] or "").strip()
    return {
        "paper": {
            "id": f"book-{book_id}",
            "paper_id": f"book-{book_id}",
            "title": title,
            "subject": str(book["subject"] or ""),
            "region": source_type,
            "province": "",
            "city": "",
            "year": "",
            "school_year": "",
            "grade": "",
            "semester": "",
            "grade_term": str(book["term"] or ""),
            "exam_type": source_type,
            "source": source_text,
            "source_titles": source_titles[:20],
            "question_count": len(questions),
            "views": 0,
            "level": "",
            "difficulty": "",
            "captured_at": str(book["created_at"] or ""),
            "updated_at": str(book["created_at"] or ""),
            "has_json": True,
            "is_generated": source_type == "试卷生成",
            "is_practice_book": True,
            "book_id": book_id,
        },
        "groups": groups,
        "questions": questions,
        "mistake_qids": [],
    }


__all__ = [name for name in globals() if not name.startswith("__")]
