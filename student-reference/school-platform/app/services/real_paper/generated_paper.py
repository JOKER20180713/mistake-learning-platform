# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import random
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from typing import Any, Dict

from .common import *
from .catalog import _database_papers, _filter_match
from app.services.ailearning.question_time_estimator import question_type_for_item


PAPER_TEMPLATE_PROVINCES: Dict[str, set[str]] = {
    "全国卷一": {"河北", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东"},
    "全国卷二": {"山西", "内蒙古", "辽宁", "吉林", "黑龙江", "广西", "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆"},
    "北京卷": {"北京"},
    "天津卷": {"天津"},
    "上海卷": {"上海"},
}

PAPER_TEMPLATE_ALIASES: Dict[str, str] = {
    "全国一卷": "全国卷一",
    "新高考一卷": "全国卷一",
    "新课标一卷": "全国卷一",
    "全国卷I": "全国卷一",
    "全国卷Ⅰ": "全国卷一",
    "全国卷1": "全国卷一",
    "全国二卷": "全国卷二",
    "新高考二卷": "全国卷二",
    "新课标二卷": "全国卷二",
    "全国卷II": "全国卷二",
    "全国卷Ⅱ": "全国卷二",
    "全国卷2": "全国卷二",
}


PAPER_TEMPLATE_ORDER: list[str] = ["全国卷一", "全国卷二", "北京卷", "天津卷", "上海卷"]

# 兜底固定题数只用于数据库暂时没有规则的科目/模板。
# 优先级始终是：模板规则 -> 学科标准卷规则 -> 固定兜底 -> 已有试卷众数 -> 默认题数。
FALLBACK_FIXED_QUESTION_COUNTS: Dict[str, Dict[str, int]] = {
    "数学": {"全国卷一": 19, "全国卷二": 19, "北京卷": 21, "天津卷": 20, "上海卷": 21},
    "物理": {"全国卷一": 15, "全国卷二": 15, "北京卷": 15, "天津卷": 15, "上海卷": 15},
    "化学": {"全国卷一": 18, "全国卷二": 18, "北京卷": 18, "天津卷": 18, "上海卷": 18},
    "生物": {"全国卷一": 21, "全国卷二": 21, "北京卷": 21, "天津卷": 21, "上海卷": 21},
}

SUBJECT_ORDER: list[str] = ["语文", "数学", "英语", "物理", "化学", "生物"]


def _fixed_question_count_from_exam_rules(
    conn: sqlite3.Connection,
    subject: str,
    template: str,
) -> tuple[int | None, str]:
    """从 exam_question_score_rules 读取模板固定题数。"""
    if not subject or not template:
        return None, ""
    try:
        rows = conn.execute(
            """
            SELECT year, COUNT(DISTINCT question_no) AS question_count
            FROM question_bank_exam_question_score_rules
            WHERE subject_name = ?
              AND paper_type = ?
            GROUP BY year
            ORDER BY year DESC
            LIMIT 1
            """,
            (subject, template),
        ).fetchall()
    except sqlite3.OperationalError:
        return None, ""
    if not rows:
        return None, ""
    count = int(rows[0]["question_count"] or 0)
    return (count if count > 0 else None), "exam_question_score_rules"


def _fixed_question_count_from_subject_rules(
    conn: sqlite3.Connection,
    subject: str,
) -> tuple[int | None, str]:
    """从 subject_question_no_score_rules 读取学科标准卷固定题数。"""
    if not subject:
        return None, ""
    try:
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT question_no) AS question_count
            FROM question_bank_subject_question_no_score_rules
            WHERE subject_name = ?
            """,
            (subject,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None, ""
    count = int((row or {})["question_count"] or 0) if row else 0
    return (count if count > 0 else None), "subject_question_no_score_rules"


def _fixed_question_count_from_existing_papers(
    subject: str,
    template: str,
) -> tuple[int | None, str]:
    """数据库规则缺失时，从已入库同类试卷题量众数兜底。"""
    papers = [
        item for item in _database_papers()
        if (not subject or str(item.get("subject") or "") == subject)
        and (not template or _paper_matches_template(item, template))
    ]
    paper_ids = {str(item.get("paper_id") or item.get("id") or "").strip() for item in papers}
    paper_ids = {pid for pid in paper_ids if pid}
    if not paper_ids:
        return None, ""
    try:
        with _db_connect() as conn:
            conn.row_factory = sqlite3.Row
            placeholders = ",".join("?" for _ in paper_ids)
            rows = conn.execute(
                f"""
                SELECT cnt, COUNT(*) AS n
                FROM (
                    SELECT paper_id, COUNT(*) AS cnt
                    FROM question_bank_paper_questions
                    WHERE paper_id IN ({placeholders})
                    GROUP BY paper_id
                )
                GROUP BY cnt
                ORDER BY n DESC, cnt DESC
                LIMIT 1
                """,
                tuple(paper_ids),
            ).fetchall()
    except Exception:
        return None, ""
    if not rows:
        return None, ""
    count = int(rows[0]["cnt"] or 0)
    return (count if count > 0 else None), "paper_questions_mode"


def _fixed_question_count_from_loaded_papers(
    papers: list[dict],
    subject: str,
    template: str,
) -> tuple[int | None, str]:
    """Return the same paper-count mode without reloading the full catalog.

    ``_database_papers`` already includes the grouped question count used by
    ``_fixed_question_count_from_existing_papers``.  Reusing those counts keeps
    the options endpoint from repeating the full papers/questions join and the
    per-paper filesystem metadata checks for every subject/template pair.
    """
    counts = Counter(
        int(item.get("question_count") or 0)
        for item in papers
        if (not subject or str(item.get("subject") or "") == subject)
        and (not template or _paper_matches_template(item, template))
        and int(item.get("question_count") or 0) > 0
    )
    if not counts:
        return None, ""
    # Match SQL's ORDER BY n DESC, cnt DESC tie-breaker.
    count, _ = max(counts.items(), key=lambda item: (item[1], item[0]))
    return int(count), "paper_questions_mode"


def _fixed_question_count(subject: str, template: str) -> tuple[int, str]:
    """试卷生成固定题数。用户传入 question_count 不再作为依据。"""
    subject = _normalize_filter_value(subject) or "数学"
    template = _normalize_paper_template(template) or _normalize_filter_value(template) or "全国卷一"

    try:
        with _db_connect() as conn:
            conn.row_factory = sqlite3.Row
            count, source = _fixed_question_count_from_exam_rules(conn, subject, template)
            if count:
                return count, source
            count, source = _fixed_question_count_from_subject_rules(conn, subject)
            if count:
                return count, source
    except Exception:
        pass

    count = (FALLBACK_FIXED_QUESTION_COUNTS.get(subject) or {}).get(template)
    if count:
        return int(count), "fallback_fixed_rules"

    count, source = _fixed_question_count_from_existing_papers(subject, template)
    if count:
        return count, source

    return 19, "default"


def _generated_option_rule_counts(
    conn: sqlite3.Connection,
) -> tuple[
    set[str],
    dict[tuple[str, str], int],
    dict[str, int],
    dict[tuple[str, str], int],
]:
    """Batch-load subjects and fixed-count rules for the options matrix."""
    db_subjects: set[str] = set()
    exam_counts: dict[tuple[str, str], int] = {}
    subject_counts: dict[str, int] = {}
    paper_mode_counts: dict[tuple[str, str], int] = {}

    try:
        rows = conn.execute(
            """
            SELECT DISTINCT subject_name
            FROM question_bank_papers
            WHERE COALESCE(subject_name, '') <> ''
            ORDER BY subject_name
            """
        ).fetchall()
    except Exception:
        rows = []
    db_subjects.update(str(row["subject_name"] or "").strip() for row in rows)

    try:
        rows = conn.execute(
            """
            SELECT subject_name, paper_type, year,
                   COUNT(DISTINCT question_no) AS question_count
            FROM question_bank_exam_question_score_rules
            WHERE COALESCE(subject_name, '') <> ''
              AND COALESCE(paper_type, '') <> ''
            GROUP BY subject_name, paper_type, year
            ORDER BY subject_name, paper_type, year DESC
            """
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        subject = str(row["subject_name"] or "").strip()
        template = str(row["paper_type"] or "").strip()
        count = int(row["question_count"] or 0)
        if subject:
            db_subjects.add(subject)
        if subject and template and count > 0:
            # Rows are ordered by newest year first, matching the single-pair
            # query's ORDER BY year DESC LIMIT 1 semantics.
            exam_counts.setdefault((subject, template), count)

    try:
        rows = conn.execute(
            """
            SELECT subject_name, COUNT(DISTINCT question_no) AS question_count
            FROM question_bank_subject_question_no_score_rules
            WHERE COALESCE(subject_name, '') <> ''
            GROUP BY subject_name
            ORDER BY subject_name
            """
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        subject = str(row["subject_name"] or "").strip()
        count = int(row["question_count"] or 0)
        if subject:
            db_subjects.add(subject)
        if subject and count > 0:
            subject_counts[subject] = count

    # Existing-paper fallback needs only title, subject, and grouped question
    # count.  Loading the full catalog here used to resolve/check 7,610 JSON
    # paths for every unresolved matrix cell and dominated the endpoint.
    try:
        rows = conn.execute(
            """
            SELECT p.paper_title, p.subject_name,
                   COUNT(pq.question_id) AS question_count
            FROM question_bank_papers AS p
            LEFT JOIN question_bank_paper_questions AS pq ON pq.paper_id = p.paper_id
            GROUP BY p.paper_id, p.paper_title, p.subject_name
            """
        ).fetchall()
    except Exception:
        rows = []
    counters: dict[tuple[str, str], Counter[int]] = {}
    for row in rows:
        subject = str(row["subject_name"] or "").strip()
        title = str(row["paper_title"] or "").strip()
        count = int(row["question_count"] or 0)
        if not subject or count <= 0:
            continue
        db_subjects.add(subject)
        item = {"subject": subject, "title": title}
        for template in PAPER_TEMPLATE_ORDER:
            if _paper_matches_template(item, template):
                counters.setdefault((subject, template), Counter())[count] += 1
    for key, counter in counters.items():
        paper_mode_counts[key] = max(counter.items(), key=lambda item: (item[1], item[0]))[0]

    return (
        {subject for subject in db_subjects if subject},
        exam_counts,
        subject_counts,
        paper_mode_counts,
    )


def _generated_paper_options() -> Dict[str, Any]:
    """提供前端试卷生成选项；题数由数据库规则计算并固定展示。"""
    db_subjects: set[str] = set()
    exam_counts: dict[tuple[str, str], int] = {}
    subject_counts: dict[str, int] = {}
    paper_mode_counts: dict[tuple[str, str], int] = {}
    try:
        # sqlite3.Connection.__exit__ commits/rolls back but does not close;
        # closing() gives both SQLite and the PostgreSQL facade one bounded
        # checkout for the complete batch.
        with closing(_db_connect()) as conn:
            conn.row_factory = sqlite3.Row
            db_subjects, exam_counts, subject_counts, paper_mode_counts = _generated_option_rule_counts(conn)
    except Exception:
        pass

    subjects = [item for item in SUBJECT_ORDER if item in db_subjects or item in FALLBACK_FIXED_QUESTION_COUNTS]
    subjects += sorted(item for item in db_subjects if item and item not in subjects)

    counts: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for subject in subjects:
        counts[subject] = {}
        for template in PAPER_TEMPLATE_ORDER:
            count = exam_counts.get((subject, template))
            source = "exam_question_score_rules" if count else ""
            if not count:
                count = subject_counts.get(subject)
                source = "subject_question_no_score_rules" if count else ""
            if not count:
                count = (FALLBACK_FIXED_QUESTION_COUNTS.get(subject) or {}).get(template)
                source = "fallback_fixed_rules" if count else ""
            if not count:
                count = paper_mode_counts.get((subject, template))
                source = "paper_questions_mode" if count else ""
            if not count:
                count, source = 19, "default"
            counts[subject][template] = {
                "question_count": int(count),
                "source": source,
            }

    return {
        "subjects": subjects,
        "templates": PAPER_TEMPLATE_ORDER,
        "question_counts": counts,
    }


def _normalize_filter_value(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text in {"全部", "全部学科", "全部学期", "all", "ALL"} else text

def _normalize_paper_template(value: Any) -> str:
    text = _normalize_filter_value(value)
    if not text:
        return ""
    normalized = (
        text.replace("Ⅰ", "I")
        .replace("Ⅱ", "II")
        .replace("１", "1")
        .replace("２", "2")
    )
    if normalized in PAPER_TEMPLATE_PROVINCES:
        return normalized
    return PAPER_TEMPLATE_ALIASES.get(normalized, "")

def _paper_matches_template(item: dict, template: str) -> bool:
    provinces = PAPER_TEMPLATE_PROVINCES.get(template) or set()
    if not provinces:
        return True
    title = str(item.get("title") or "")
    values = {
        str(item.get("region") or ""),
        str(item.get("province") or ""),
        str(item.get("city") or ""),
    }
    return any(province in values or (province and province in title) for province in provinces)

def _slot_from_question(row: sqlite3.Row, fallback: int) -> int:
    raw_no = str(row["question_no"] or "").strip()
    match = re.match(r"^(\d+)", raw_no)
    if match:
        return int(match.group(1))
    try:
        order = int(row["question_order"] or 0)
        return order if order > 0 else fallback
    except Exception:
        return fallback

def _generated_pool(payload: Dict[str, Any]) -> tuple[list[dict], list[dict]]:
    subject = _normalize_filter_value(payload.get("subject"))
    grade = _normalize_filter_value(payload.get("grade"))
    template = _normalize_paper_template(payload.get("template"))

    all_papers = _database_papers()

    def match_base(item: dict) -> bool:
        if subject and str(item.get("subject") or "") != subject:
            return False
        if grade and not _filter_match(item, "grade", grade):
            return False
        if template and not _paper_matches_template(item, template):
            return False
        return True

    pool = [item for item in all_papers if match_base(item)]
    return pool, all_papers

def _load_practiced_qids(conn: sqlite3.Connection, student_id: int) -> set[str]:
    if not student_id:
        return set()
    qids: set[str] = set()
    queries = [
        ("SELECT DISTINCT question_id FROM learning_student_question_attempts WHERE student_id = ?", (student_id,)),
        ("SELECT DISTINCT question_id FROM analytics_student_knowledge_question_results WHERE student_id = ?", (student_id,)),
        (
            """
            SELECT DISTINCT i.qid
            FROM learning_practice_book_items AS i
            JOIN learning_practice_books AS b ON b.id = i.book_id
            WHERE b.student_id = ?
            """,
            (student_id,),
        ),
    ]
    for sql, params in queries:
        try:
            for row in conn.execute(sql, params).fetchall():
                value = str(row[0] or "").strip()
                if value:
                    qids.add(value)
        except sqlite3.OperationalError:
            continue
    return qids

def _load_pool_questions(conn: sqlite3.Connection, paper_ids: list[str]) -> list[dict]:
    if not paper_ids:
        return []
    placeholders = ",".join("?" for _ in paper_ids)
    rows = conn.execute(
        f"""
        SELECT pq.paper_id, pq.question_id, pq.qid, pq.question_order, pq.question_no,
               pq.question_type, p.paper_title, p.subject_name
        FROM question_bank_paper_questions AS pq
        JOIN question_bank_papers AS p ON p.paper_id = pq.paper_id
        WHERE pq.paper_id IN ({placeholders})
          AND pq.question_id IS NOT NULL
        ORDER BY pq.question_order ASC, pq.paper_id ASC
        """,
        paper_ids,
    ).fetchall()

    out: list[dict] = []
    for idx, row in enumerate(rows, start=1):
        slot = _slot_from_question(row, idx)
        out.append({
            "slot": slot,
            "qid": str(row["qid"] or row["question_id"] or "").strip(),
            "question_no": str(row["question_no"] or slot).strip(),
            "question_type": str(row["question_type"] or "").strip(),
            "source_paper_id": str(row["paper_id"] or "").strip(),
            "source_paper_title": str(row["paper_title"] or "").strip(),
            "subject": str(row["subject_name"] or "").strip(),
        })
    return out

def _ensure_generated_practice_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_practice_books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            category TEXT,
            subject TEXT,
            term TEXT,
            name TEXT,
            source TEXT,
            status TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_practice_book_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            ord INTEGER,
            qid TEXT,
            qtype TEXT,
            src TEXT,
            paper_id TEXT
        )
        """
    )
    item_cols = {row["name"] for row in conn.execute("PRAGMA table_info(learning_practice_book_items)").fetchall()}
    if "paper_id" not in item_cols:
        conn.execute("ALTER TABLE learning_practice_book_items ADD COLUMN paper_id TEXT")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_practice_book_items_paper_qid
        ON learning_practice_book_items(paper_id, qid)
        """
    )

def _term_from_payload(payload: Dict[str, Any]) -> str:
    grade = _normalize_filter_value(payload.get("grade"))
    return grade or str(payload.get("term") or "").strip()

def _build_generated_paper(payload: Dict[str, Any], persist: bool = False) -> Dict[str, Any]:
    student_id = int(payload.get("student_id") or 0)
    subject = _normalize_filter_value(payload.get("subject")) or "数学"
    template = _normalize_paper_template(payload.get("template")) or _normalize_filter_value(payload.get("template")) or "全国卷一"
    question_count, question_count_source = _fixed_question_count(subject, template)
    exclude_practiced = bool(payload.get("exclude_practiced", True))
    term = _term_from_payload(payload)

    pool, _ = _generated_pool(payload)
    paper_ids = [str(item.get("paper_id") or item.get("id") or "").strip() for item in pool]
    paper_ids = [pid for pid in paper_ids if pid]

    if not paper_ids:
        return {
            "ok": True,
            "data": {
                "paper_pool_count": 0,
                "question_count": question_count,
                "question_count_source": question_count_source,
                "selected_count": 0,
                "missing_count": question_count,
                "status": "empty_pool",
                "slots": [],
                "book_id": None,
                "message": "当前学科、年级、试卷模板下没有候选试卷，未创建试卷。请更换筛选条件后重试。",
            },
        }

    with _db_connect() as conn:
        conn.row_factory = sqlite3.Row
        pool_questions = _load_pool_questions(conn, paper_ids)
        practiced_qids = _load_practiced_qids(conn, student_id) if exclude_practiced else set()

        buckets: dict[int, list[dict]] = {}
        for item in pool_questions:
            slot = int(item.get("slot") or 0)
            if 1 <= slot <= question_count:
                buckets.setdefault(slot, []).append(item)

        rng = random.Random()
        paper_usage: dict[str, int] = {}
        slots: list[dict] = []
        selected: list[dict] = []
        selected_qids: set[str] = set()

        for slot in range(1, question_count + 1):
            candidates = buckets.get(slot, [])
            unique_candidates: list[dict] = []
            seen_qids: set[str] = set()
            for item in candidates:
                qid = str(item.get("qid") or "").strip()
                if not qid or qid in seen_qids or qid in selected_qids:
                    continue
                seen_qids.add(qid)
                unique_candidates.append(item)

            if exclude_practiced:
                available = [
                    item for item in unique_candidates
                    if str(item.get("qid") or "") not in practiced_qids
                ]
            else:
                available = unique_candidates

            if not available:
                slots.append({
                    "slot": slot,
                    "qid": "",
                    "question_no": str(slot),
                    "question_type": "",
                    "source_paper_id": "",
                    "source_paper_title": "",
                    "candidate_count": len(candidates),
                    "available_count": 0,
                    "used_practiced_fallback": False,
                    "status": "missing_practiced_excluded" if exclude_practiced and unique_candidates else "missing",
                })
                continue

            min_usage = min(paper_usage.get(str(item["source_paper_id"]), 0) for item in available)
            balanced = [
                item for item in available
                if paper_usage.get(str(item["source_paper_id"]), 0) == min_usage
            ]
            chosen = dict(rng.choice(balanced))
            chosen["question_type"] = question_type_for_item(chosen)
            selected_qids.add(str(chosen["qid"]))
            paper_usage[str(chosen["source_paper_id"])] = paper_usage.get(str(chosen["source_paper_id"]), 0) + 1
            chosen.update({
                "candidate_count": len(candidates),
                "available_count": len(available),
                "used_practiced_fallback": False,
                "status": "selected",
            })
            selected.append(chosen)
            slots.append(chosen)

        book_id: int | None = None
        selected_count = len(selected)
        missing_count = question_count - selected_count
        is_complete = selected_count == question_count
        if persist and is_complete:
            _ensure_generated_practice_tables(conn)
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            name = str(payload.get("name") or "").strip() or f"试卷生成｜{subject}｜{template}｜{now}"
            cur = conn.execute(
                """
                INSERT INTO learning_practice_books
                    (student_id, category, subject, term, name, source, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (student_id, "AI练习题", subject, term, name, "试卷生成", "未复习", now),
            )
            book_id = int(cur.lastrowid)
            rows = []
            for idx, item in enumerate(selected, start=1):
                src = {
                    "type": "generated_real_paper",
                    "slot": item.get("slot"),
                    "question_no": item.get("question_no"),
                    "source_paper_id": item.get("source_paper_id"),
                    "source_paper_title": item.get("source_paper_title"),
                    "candidate_count": item.get("candidate_count"),
                }
                rows.append((
                    book_id,
                    idx,
                    str(item.get("qid") or ""),
                    question_type_for_item(item),
                    json.dumps(src, ensure_ascii=False),
                    str(item.get("source_paper_id") or ""),
                ))
            conn.executemany(
                """
                INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()

    selected_count = len(selected)
    missing_count = question_count - selected_count
    if selected_count == question_count:
        status = "ready"
        message = ""
    elif selected_count <= 0:
        status = "empty_pool"
        message = "当前条件下没有可用题目，未创建试卷。请更换学科、年级、试卷模板，或调整排除已练习题目设置后重试。"
    else:
        status = "insufficient_candidates"
        missing_slots = [str(item.get("slot")) for item in slots if item.get("status") != "selected"]
        missing_slots_text = "、".join(missing_slots[:20])
        if len(missing_slots) > 20:
            missing_slots_text += "……"
        extra_hint = "，或关闭“排除已练习题目”" if exclude_practiced else ""
        message = (
            f"候选题不足，未创建试卷：需要 {question_count} 题，当前条件只能匹配 {selected_count} 题，"
            f"缺少 {missing_count} 个题位"
            f"（缺少题号：{missing_slots_text}）"
            f"。请更换学科、年级、试卷模板{extra_hint}后重试。"
        )
    return {
        "ok": True,
        "data": {
            "paper_pool_count": len(paper_ids),
            "question_count": question_count,
            "question_count_source": question_count_source,
            "selected_count": selected_count,
            "missing_count": missing_count,
            "status": status,
            "slots": slots,
            "book_id": book_id,
            "message": message,
        },
    }


__all__ = [name for name in globals() if not name.startswith("__")]
