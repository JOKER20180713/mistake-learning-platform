# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.algorithms.diagnosis import rank_strong_items, rank_weak_items
from app.algorithms.mastery import DEFAULT_MASTERY_POLICY, mastery_status, normalize_rate
from .common import table_columns as _table_columns


def _chunked(values: Sequence[Any], size: int = 800) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]

def _stage_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type='table' AND name=?
        LIMIT 1
        """,
        (table_name,),
    ).fetchone()
    return row is not None


def _stage_subject_name(conn: sqlite3.Connection, subject_id: int) -> str:
    row = conn.execute(
        "SELECT name FROM curriculum_subjects WHERE id=? LIMIT 1",
        (subject_id,),
    ).fetchone()
    return str(row["name"]) if row else str(subject_id)


def _stage_parse_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    m = re.search(r"\d+", text)
    if not m:
        return None
    try:
        return int(m.group(0))
    except Exception:
        return None


def _stage_clamp01(value: Any) -> float:
    return normalize_rate(value)


def _stage_normalize_question_type(raw: Any) -> str:
    text = str(raw or "").strip()
    normalized_key = re.sub(r"[\s-]+", "_", text.lower())

    if "多选" in text or "多项" in text or normalized_key in {"multiple_choice", "multi_choice"}:
        return "多选题"
    if "单选" in text or "单项" in text or "选择题" in text or normalized_key in {"single_choice", "choice"}:
        return "单选题"
    if "填空" in text or normalized_key in {"fill_blank", "blank"}:
        return "填空题"
    if (
        "解答" in text
        or "问答" in text
        or "证明" in text
        or "计算" in text
        or "实验" in text
        or "材料" in text
        or "综合" in text
        or normalized_key in {"answer", "short_answer", "essay", "calculation"}
    ):
        return "解答题"

    # album/source 等内部场景标识不是面向学生的题型，避免原样泄漏到报告。
    if re.fullmatch(r"[a-z][a-z0-9_]*", normalized_key):
        return "其他"

    return text or "其他"


def _stage_rate(value: float, total: float) -> float:
    if not total:
        return 0.0
    return round(float(value) / float(total), 4)


def _stage_overview_level(rate: float) -> str:
    return mastery_status(rate)


def _stage_status(rate: float) -> str:
    return mastery_status(rate)


def _stage_submit_datetime(created_at: Any, submit_batch_id: Any) -> str:
    text = str(created_at or "").strip()
    if text:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    match = re.search(r"(?:^|:)(20\d{12})(?:\d{1,6})?$", str(submit_batch_id or "").strip())
    if not match:
        return ""
    try:
        return datetime.strptime(match.group(1), "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""


def _stage_load_score_rules(conn: sqlite3.Connection, subject_id: int) -> Dict[str, Any]:
    """
    阶段报告的分值优先级：
    1. paper_questions.score
    2. exam_question_score_rules
    3. subject_question_no_score_rules
    4. subject_question_type_score_rules
    5. 兜底估算
    """
    by_no: Dict[int, Dict[str, Any]] = {}
    by_type: Dict[str, float] = {}

    if _stage_table_exists(conn, "question_bank_exam_question_score_rules"):
        cols = _table_columns(conn, "question_bank_exam_question_score_rules")
        score_col = "default_score" if "default_score" in cols else "score"
        subject_filter = "subject_id=?" if "subject_id" in cols else "subject_name=?"
        subject_value: Any = subject_id if "subject_id" in cols else _stage_subject_name(conn, subject_id)
        rows = conn.execute(
            f"""
            SELECT question_no, question_type, {score_col} AS default_score
            FROM question_bank_exam_question_score_rules
            WHERE {subject_filter}
            """,
            (subject_value,),
        ).fetchall()
        for row in rows:
            qno = _stage_parse_int(row["question_no"])
            if qno is None:
                continue
            by_no[qno] = {
                "question_type": _stage_normalize_question_type(row["question_type"]),
                "default_score": float(row["default_score"] or 0),
            }

    if _stage_table_exists(conn, "question_bank_subject_question_no_score_rules"):
        rows = conn.execute(
            """
            SELECT question_no, question_type, default_score
            FROM question_bank_subject_question_no_score_rules
            WHERE subject_id=?
            """,
            (subject_id,),
        ).fetchall()
        for row in rows:
            qno = _stage_parse_int(row["question_no"])
            if qno is None or qno in by_no:
                continue
            by_no[qno] = {
                "question_type": _stage_normalize_question_type(row["question_type"]),
                "default_score": float(row["default_score"] or 0),
            }

    if _stage_table_exists(conn, "question_bank_subject_question_type_score_rules"):
        rows = conn.execute(
            """
            SELECT question_type, default_score
            FROM question_bank_subject_question_type_score_rules
            WHERE subject_id=?
            """,
            (subject_id,),
        ).fetchall()
        for row in rows:
            raw_type = str(row["question_type"] or "").strip()
            norm_type = _stage_normalize_question_type(raw_type)
            score = float(row["default_score"] or 0)
            if raw_type:
                by_type[raw_type] = score
            if norm_type:
                by_type[norm_type] = score

    return {
        "by_no": by_no,
        "by_type": by_type,
    }


def _stage_resolve_question_score(
    row: sqlite3.Row,
    score_rules: Dict[str, Any],
    subject_id: int,
) -> Tuple[float, str]:
    paper_score = row["paper_score"] if "paper_score" in row.keys() else None
    if paper_score is not None and str(paper_score).strip() != "":
        try:
            v = float(paper_score)
            if v > 0:
                return v, _stage_normalize_question_type(row["question_type_raw"])
        except Exception:
            pass

    qno = _stage_parse_int(row["question_no"])
    raw_type = str(row["question_type_raw"] or "").strip()
    norm_type = _stage_normalize_question_type(raw_type)

    by_no = score_rules.get("by_no") or {}
    by_type = score_rules.get("by_type") or {}

    if qno in by_no:
        item = by_no[qno]
        return float(item["default_score"] or 0), str(item["question_type"] or norm_type)

    if raw_type in by_type:
        return float(by_type[raw_type]), norm_type

    if norm_type in by_type:
        return float(by_type[norm_type]), norm_type

    # 最后兜底。数学按当前标准卷估计；其他科目先给保守值。
    if subject_id == 82:
        if norm_type == "单选题":
            return 5.0, norm_type
        if norm_type == "多选题":
            return 6.0, norm_type
        if norm_type == "填空题":
            return 5.0, norm_type
        if norm_type == "解答题":
            return 15.0, norm_type

    if norm_type in ("单选题", "多选题"):
        return 3.0, norm_type
    if norm_type == "填空题":
        return 5.0, norm_type
    if norm_type == "解答题":
        return 10.0, norm_type

    return 5.0, norm_type or "其他"


def _stage_load_attempt_questions(
    conn: sqlite3.Connection,
    student_id: int,
    subject_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    从 student_question_attempts 读取阶段内做题记录。

    先按提交批次切片，再对同一道题的多个小问记录折算得分。
    历史 created_at 缺失时优先从标准 submit_batch_id 恢复提交时间。
    """
    if not _stage_table_exists(conn, "learning_student_question_attempts"):
        return []

    score_rules = _stage_load_score_rules(conn, subject_id)

    rows = conn.execute(
        """
        WITH grouped_attempts AS (
            SELECT
                student_id,
                paper_id,
                question_id,
                AVG(CASE WHEN COALESCE(is_correct, 0) = 1 THEN 1.0 ELSE 0.0 END) AS correctness,
                COUNT(*) AS attempt_part_count,
                MAX(submit_batch_id) AS submit_batch_id,
                MAX(created_at) AS created_at,
                MAX(source) AS source,
                MAX(scene_type) AS scene_type
            FROM learning_student_question_attempts
            WHERE student_id = ?
            GROUP BY student_id, paper_id, question_id, submit_batch_id
        )
        SELECT
            ga.student_id,
            ga.paper_id AS attempt_paper_id,
            -- PostgreSQL does not implicitly resolve bigint/text in COALESCE;
            -- attempt question ids are stored as text while paper metadata may
            -- expose a numeric question_id.  Normalize the joined value to the
            -- same text representation used by the attempt record.
            COALESCE(CAST(MAX(pq.question_id) AS TEXT), CAST(ga.question_id AS TEXT)) AS question_id,
            ga.correctness,
            ga.attempt_part_count,
            ga.submit_batch_id,
            ga.created_at,
            ga.source,
            ga.scene_type,

            COALESCE(MAX(pq.paper_id), CAST(ga.paper_id AS TEXT)) AS bank_paper_id,
            MIN(COALESCE(pq.question_order, 9999)) AS question_order,
            MIN(CAST(NULLIF(pq.question_no, '') AS INTEGER)) AS question_no,
            MAX(COALESCE(pq.question_type, '')) AS question_type_raw,
            MAX(pq.score) AS paper_score,
            MAX(pq.section) AS section_name,

            MAX(p.subject_id) AS subject_id,
            MAX(p.subject_name) AS subject_name,
            MAX(p.paper_title) AS paper_title
        FROM grouped_attempts ga
        LEFT JOIN question_bank_resource_nodes qbn
          ON qbn.node_uid = ga.paper_id
         AND qbn.status = 'active'
        LEFT JOIN question_bank_paper_questions pq
          ON pq.qid = CAST(ga.question_id AS TEXT)
         AND (
                pq.paper_id = COALESCE(qbn.resource_id, CAST(ga.paper_id AS TEXT))
                OR ga.paper_id IS NULL
             )
        LEFT JOIN question_bank_papers p
          ON p.paper_id = pq.paper_id
        GROUP BY
            ga.student_id,
            ga.paper_id,
            ga.question_id,
            ga.correctness,
            ga.attempt_part_count,
            ga.submit_batch_id,
            ga.created_at,
            ga.source,
            ga.scene_type
        HAVING MAX(p.subject_id) = ?
        ORDER BY
            ga.created_at,
            ga.paper_id,
            question_order,
            ga.question_id
        """,
        (student_id, subject_id),
    ).fetchall()

    out: List[Dict[str, Any]] = []

    for row in rows:
        submitted_at = _stage_submit_datetime(row["created_at"], row["submit_batch_id"])
        submitted_day = submitted_at[:10] if submitted_at else ""
        if start_date and (not submitted_day or submitted_day < str(start_date)[:10]):
            continue
        if end_date and (not submitted_day or submitted_day > str(end_date)[:10]):
            continue
        full_score, question_type = _stage_resolve_question_score(
            row=row,
            score_rules=score_rules,
            subject_id=subject_id,
        )

        correctness = _stage_clamp01(row["correctness"])
        score_obtained = round(full_score * correctness, 2)
        lost_score = round(full_score - score_obtained, 2)

        qno = _stage_parse_int(row["question_no"])
        qid = str(row["question_id"])

        out.append(
            {
                "student_id": int(row["student_id"]),
                "paper_id": str(row["attempt_paper_id"] or ""),
                "bank_paper_id": str(row["bank_paper_id"] or ""),
                "paper_title": str(row["paper_title"] or ""),
                "question_id": qid,
                "question_no": qno,
                "question_order": _stage_parse_int(row["question_order"]) or qno or 9999,
                "question_type": question_type,
                "question_type_raw": str(row["question_type_raw"] or ""),
                "total_score": round(full_score, 2),
                "score": score_obtained,
                "lost_score": lost_score,
                "correctness": correctness,
                "attempt_part_count": int(row["attempt_part_count"] or 1),
                "source": str(row["source"] or ""),
                "scene_type": str(row["scene_type"] or ""),
                "submit_batch_id": str(row["submit_batch_id"] or ""),
                "submitted_at": submitted_at,
            }
        )

    return out


def _stage_load_question_kps(
    conn: sqlite3.Connection,
    question_ids: Sequence[str],
) -> Dict[str, List[Dict[str, Any]]]:
    if not question_ids:
        return {}

    if not _stage_table_exists(conn, "question_bank_question_knowledge_points") or not _stage_table_exists(conn, "curriculum_knowledge_points"):
        return {}

    qids = sorted({str(qid) for qid in question_ids if str(qid).strip()})
    result: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for chunk in _chunked(qids, 800):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT
                CAST(qkp.question_id AS TEXT) AS question_id,
                qkp.knowledge_point_id,
                COALESCE(qkp.weight, 1.0) AS weight,
                kp.name AS knowledge_name,
                kp.parent_id,
                kp.subject_id
            FROM question_bank_question_knowledge_points qkp
            JOIN curriculum_knowledge_points kp
              ON kp.id = qkp.knowledge_point_id
            WHERE CAST(qkp.question_id AS TEXT) IN ({placeholders})
            ORDER BY qkp.question_id, COALESCE(qkp.detail_order, 9999), qkp.knowledge_point_id
            """,
            tuple(chunk),
        ).fetchall()

        for row in rows:
            qid = str(row["question_id"])
            result[qid].append(
                {
                    "knowledge_id": int(row["knowledge_point_id"]),
                    "knowledge_name": str(row["knowledge_name"] or ""),
                    "weight": float(row["weight"] or 1.0),
                }
            )

    return result


def _stage_build_question_type_stats(question_items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}

    for item in question_items:
        qtype = item["question_type"] or "其他"
        box = grouped.setdefault(
            qtype,
            {
                "question_type": qtype,
                "question_count": 0,
                "total_score": 0.0,
                "score": 0.0,
                "lost_score": 0.0,
            },
        )
        box["question_count"] += 1
        box["total_score"] += float(item["total_score"] or 0)
        box["score"] += float(item["score"] or 0)
        box["lost_score"] += float(item["lost_score"] or 0)

    order_map = {
        "单选题": 1,
        "多选题": 2,
        "填空题": 3,
        "解答题": 4,
        "其他": 99,
    }

    out: List[Dict[str, Any]] = []
    for stat in grouped.values():
        total = round(float(stat["total_score"] or 0), 2)
        score = round(float(stat["score"] or 0), 2)
        lost = round(float(stat["lost_score"] or 0), 2)
        rate = _stage_rate(score, total)
        out.append(
            {
                "question_type": stat["question_type"],
                "question_count": int(stat["question_count"]),
                "total_score": total,
                "score": score,
                "lost_score": lost,
                "score_rate": rate,
                "status": _stage_status(rate),
            }
        )

    out.sort(key=lambda x: order_map.get(x["question_type"], 50))
    return out


def _stage_build_knowledge_stats(
    question_items: Sequence[Dict[str, Any]],
    question_kps: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    grouped: Dict[int, Dict[str, Any]] = {}

    for item in question_items:
        qid = str(item["question_id"])
        kps = question_kps.get(qid) or []
        if not kps:
            continue

        weight_sum = sum(max(float(kp.get("weight") or 1.0), 0.0) for kp in kps) or float(len(kps))

        for kp in kps:
            kid = int(kp["knowledge_id"])
            weight = max(float(kp.get("weight") or 1.0), 0.0) / weight_sum

            box = grouped.setdefault(
                kid,
                {
                    "knowledge_id": kid,
                    "knowledge_name": kp["knowledge_name"],
                    "question_ids": set(),
                    "question_nos": set(),
                    "total_score": 0.0,
                    "score": 0.0,
                    "lost_score": 0.0,
                },
            )

            box["question_ids"].add(qid)
            if item.get("question_no") is not None:
                box["question_nos"].add(int(item["question_no"]))

            box["total_score"] += float(item["total_score"] or 0) * weight
            box["score"] += float(item["score"] or 0) * weight
            box["lost_score"] += float(item["lost_score"] or 0) * weight

    out: List[Dict[str, Any]] = []
    for box in grouped.values():
        total = round(float(box["total_score"] or 0), 2)
        score = round(float(box["score"] or 0), 2)
        lost = round(float(box["lost_score"] or 0), 2)
        rate = _stage_rate(score, total)
        out.append(
            {
                "knowledge_id": int(box["knowledge_id"]),
                "knowledge_name": str(box["knowledge_name"]),
                "question_count": len(box["question_ids"]),
                "question_nos": sorted(box["question_nos"]),
                "total_score": total,
                "score": score,
                "lost_score": lost,
                "score_rate": rate,
                "status": _stage_status(rate),
            }
        )

    out.sort(key=lambda x: (-float(x["lost_score"] or 0), float(x["score_rate"] or 0), x["knowledge_id"]))
    return out


def _stage_load_cached_knowledge_stats(
    conn: sqlite3.Connection,
    student_id: int,
    subject_id: int,
) -> List[Dict[str, Any]]:
    """读取知识图谱正在使用的学生知识点掌握度缓存。

    累计学习报告必须与 ``/report/tree`` 保持同源，不能再从
    ``question_bank_question_knowledge_points`` 临时反推掌握度。后者只覆盖
    部分题库题，会造成总览使用全部答题、章节诊断却只使用少量题目的混合口径。
    """
    required_tables = {
        "analytics_student_knowledge_mastery",
        "curriculum_knowledge_points",
    }
    if any(not _stage_table_exists(conn, table) for table in required_tables):
        return []

    rows = conn.execute(
        """
        SELECT
            mastery.knowledge_point_id,
            kp.name AS knowledge_name,
            mastery.mastery_score,
            COALESCE(mastery.practice_count, 0) AS practice_count,
            mastery.last_practiced
        FROM analytics_student_knowledge_mastery AS mastery
        JOIN curriculum_knowledge_points AS kp
          ON kp.id = mastery.knowledge_point_id
        WHERE mastery.student_id = ?
          AND kp.subject_id = ?
          AND mastery.mastery_score IS NOT NULL
          AND COALESCE(mastery.practice_count, 0) > 0
        ORDER BY mastery.mastery_score, mastery.practice_count DESC, mastery.knowledge_point_id
        """,
        (student_id, subject_id),
    ).fetchall()

    out: List[Dict[str, Any]] = []
    for row in rows:
        practice_count = int(row["practice_count"] or 0)
        rate = normalize_rate(row["mastery_score"])
        total = float(practice_count)
        score = round(total * rate, 2)
        lost = round(max(total - score, 0.0), 2)
        out.append(
            {
                "knowledge_id": int(row["knowledge_point_id"]),
                "knowledge_name": str(row["knowledge_name"] or ""),
                # mastery_score / practice_count / last_practiced are the
                # canonical fields exposed by the knowledge graph cache.
                # score_rate and the score-shaped fields below remain only as
                # compatibility aliases for the existing PDF/diagnosis code.
                "mastery_score": rate,
                "question_count": practice_count,
                "practice_count": practice_count,
                "question_nos": [],
                "total_score": total,
                "score": score,
                "lost_score": lost,
                "score_rate": rate,
                "status": _stage_status(rate),
                "last_practiced": str(row["last_practiced"] or ""),
                "data_source": "knowledge_graph_mastery_cache",
            }
        )

    return out






def _stage_section_number_prefix(name: Any) -> str:
    """提取教材小节名前面的编号，例如 7.1.1、4.5、2。"""
    text = str(name or "").strip()
    # 兼容“7.1. 2 复数的几何意义”“9.2.5补 绘制茎叶图”等写法。
    m = re.match(r"^\s*(\d+(?:\s*\.\s*\d+)*)(?:\s*补)?", text)
    if not m:
        return ""
    prefix = re.sub(r"\s+", "", m.group(1))
    prefix = re.sub(r"\.+", ".", prefix).strip(".")
    return prefix


def _stage_direct_child_prefix(section_name: Any) -> str:
    """
    将具体小节编号折叠为“章下面的直接子节”编号。

    例：
    - 7.1.1 -> 7.1
    - 4.5.3 -> 4.5
    - 9.2.12 -> 9.2
    - 2 -> 2

    之前代码用 section_id 的 12 位层级推断，但当前数据库 textbook_sections.id
    实际是顺序号，例如 82002000116，并不是层级号，所以会查不到
    820207010000 这类虚构 ID，最终又回退到 7.1.1。这里改为按小节名称编号匹配。
    """
    prefix = _stage_section_number_prefix(section_name)
    if not prefix:
        return ""
    parts = [part for part in prefix.split(".") if part != ""]
    if len(parts) >= 2:
        return ".".join(parts[:2])
    return parts[0] if parts else ""


def _stage_load_direct_child_section_meta(
    conn: sqlite3.Connection,
    chapter_ids: Sequence[int],
) -> Dict[Tuple[int, str], Dict[str, Any]]:
    """
    按 chapter_id + 直接子节编号，找到章下面真正的一级子节。

    例如当前具体挂载到“7.1.1 数系的扩充和复数的概念”，
    这里会在同章所有 textbook_sections 里找到“7.1 复数的概念”。
    """
    out: Dict[Tuple[int, str], Dict[str, Any]] = {}
    ids = sorted({int(cid) for cid in chapter_ids if cid})
    if not ids:
        return out

    for chunk in _chunked(ids, 300):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT
                id,
                chapter_id,
                name,
                COALESCE(order_num, 0) AS order_num
            FROM curriculum_textbook_sections
            WHERE chapter_id IN ({placeholders})
            ORDER BY chapter_id, order_num, id
            """,
            tuple(chunk),
        ).fetchall()

        for row in rows:
            name = str(row["name"] or "")
            prefix = _stage_section_number_prefix(name)
            direct_prefix = _stage_direct_child_prefix(name)
            if not direct_prefix:
                continue

            # 只把本身就是“章下直接子节”的行作为目标。
            # 7.1 可以作为 7.1.1/7.1.2 的父级；7.1.1 不可以反过来当父级。
            if prefix != direct_prefix:
                continue

            key = (int(row["chapter_id"]), direct_prefix)
            current = out.get(key)
            candidate = {
                "id": int(row["id"]),
                "name": name,
                "order_num": int(row["order_num"] or 0),
                "prefix": direct_prefix,
            }
            if current is None or (candidate["order_num"], candidate["id"]) < (int(current.get("order_num") or 0), int(current.get("id") or 0)):
                out[key] = candidate

    return out


def _stage_load_knowledge_section_contexts(
    conn: sqlite3.Connection,
    subject_id: int,
    knowledge_ids: Sequence[int],
) -> Dict[int, List[Dict[str, Any]]]:
    """
    读取知识点所属教材章节/小节。

    数据库中 textbook_section_knowledge_points 可能挂的是某个父级知识点，
    而学生练习记录里经常是叶子知识点。这里用递归向上找祖先，
    只要某个祖先挂到了教材小节，就认为该叶子知识点来自这个章节小节。
    """
    if not knowledge_ids:
        return {}

    required_tables = [
        "curriculum_knowledge_points",
        "curriculum_textbook_section_knowledge_points",
        "curriculum_textbook_sections",
        "curriculum_textbook_chapters",
        "curriculum_textbooks",
    ]
    if any(not _stage_table_exists(conn, table) for table in required_tables):
        return {}

    ids = sorted({int(kid) for kid in knowledge_ids if kid is not None})
    result: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    seen: Dict[int, Set[int]] = defaultdict(set)
    raw_contexts: List[Dict[str, Any]] = []
    chapter_ids_for_direct_child: Set[int] = set()

    for chunk in _chunked(ids, 300):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            WITH RECURSIVE kp_ancestors(kid, ancestor_id) AS (
                SELECT id AS kid, id AS ancestor_id
                FROM curriculum_knowledge_points
                WHERE id IN ({placeholders})
                UNION
                SELECT ka.kid, kp.parent_id AS ancestor_id
                FROM kp_ancestors ka
                JOIN curriculum_knowledge_points kp
                  ON kp.id = ka.ancestor_id
                WHERE kp.parent_id IS NOT NULL
            )
            SELECT DISTINCT
                ka.kid AS knowledge_id,
                tb.id AS book_id,
                tb.name AS book_name,
                ch.id AS chapter_id,
                ch.name AS chapter_name,
                COALESCE(ch.order_num, 0) AS chapter_order,
                sec.id AS section_id,
                sec.name AS section_name,
                COALESCE(sec.order_num, 0) AS section_order
            FROM kp_ancestors ka
            JOIN curriculum_textbook_section_knowledge_points tskp
              ON tskp.knowledge_point_id = ka.ancestor_id
            JOIN curriculum_textbook_sections sec
              ON sec.id = tskp.section_id
            JOIN curriculum_textbook_chapters ch
              ON ch.id = sec.chapter_id
            JOIN curriculum_textbooks tb
              ON tb.id = ch.book_id
            WHERE tb.subject_id = ?
              AND COALESCE(tb.name, '') NOT LIKE ?
            ORDER BY
                ka.kid,
                tb.id,
                chapter_order,
                ch.id,
                section_order,
                sec.id
            """,
            (*tuple(chunk), subject_id, "%竞赛%"),
        ).fetchall()

        for row in rows:
            kid = int(row["knowledge_id"])
            section_id = int(row["section_id"])
            if section_id in seen[kid]:
                continue
            seen[kid].add(section_id)

            chapter_id = int(row["chapter_id"])
            chapter_ids_for_direct_child.add(chapter_id)

            raw_contexts.append(
                {
                    "knowledge_id": kid,
                    "book_id": int(row["book_id"]),
                    "book_name": str(row["book_name"] or ""),
                    "chapter_id": chapter_id,
                    "chapter_name": str(row["chapter_name"] or ""),
                    "chapter_order": int(row["chapter_order"] or 0),
                    "section_id": section_id,
                    "section_name": str(row["section_name"] or ""),
                    "section_order": int(row["section_order"] or 0),
                }
            )

    direct_child_meta = _stage_load_direct_child_section_meta(conn, sorted(chapter_ids_for_direct_child))

    for ctx in raw_contexts:
        kid = int(ctx["knowledge_id"])
        section_id = int(ctx["section_id"])
        section_name_for_prefix = str(ctx.get("section_name") or "")
        direct_prefix = _stage_direct_child_prefix(section_name_for_prefix)
        meta = direct_child_meta.get((int(ctx.get("chapter_id") or 0), direct_prefix)) or {}

        direct_child_id = int(meta.get("id") or section_id)
        direct_child_name = str(meta.get("name") or "").strip() or section_name_for_prefix
        direct_child_order = int(meta.get("order_num") or ctx.get("section_order") or 0)

        book_name = str(ctx.get("book_name") or "")
        chapter_name = str(ctx.get("chapter_name") or "")
        section_name = str(ctx.get("section_name") or "")
        # 详细知识点页需要展示完整层级：教材 / 章节 / 章下直接子节 / 具体挂载小节。
        # 例如：必修二 / 第七章 复数 / 7.1 复数的概念 / 7.1.1 数系的扩充和复数的概念。
        # 如果直接子节与具体挂载小节相同，则自动去重，避免重复显示。
        section_path_parts = [book_name, chapter_name]
        if direct_child_name:
            section_path_parts.append(direct_child_name)
        if section_name and section_name != direct_child_name:
            section_path_parts.append(section_name)
        section_path = " / ".join(part for part in section_path_parts if part)
        direct_child_path = " / ".join(part for part in [book_name, chapter_name, direct_child_name] if part)

        result[kid].append(
            {
                "book_id": int(ctx["book_id"]),
                "book_name": book_name,
                "chapter_id": int(ctx["chapter_id"]),
                "chapter_name": chapter_name,
                "chapter_order": int(ctx.get("chapter_order") or 0),

                # 具体挂载小节：详细知识点页使用。
                "section_id": section_id,
                "section_name": section_name,
                "section_order": int(ctx.get("section_order") or 0),
                "section_path": section_path,
                "section_full_path": section_path,

                # 章下面第一层子节：总览页汇总使用。
                "direct_child_section_id": direct_child_id,
                "direct_child_section_name": direct_child_name,
                "direct_child_section_order": direct_child_order,
                "direct_child_section_path": direct_child_path,
            }
        )

    return result


def _stage_attach_knowledge_section_contexts(
    conn: sqlite3.Connection,
    subject_id: int,
    knowledge_stats: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """给详细知识点补充所属章节/小节，并按掌握度从低到高排序。"""
    ids = [int(item.get("knowledge_id")) for item in knowledge_stats if item.get("knowledge_id") is not None]
    contexts_map = _stage_load_knowledge_section_contexts(conn, subject_id, ids)

    out: List[Dict[str, Any]] = []
    for item in knowledge_stats:
        row = dict(item)
        kid = int(row.get("knowledge_id") or 0)
        contexts = contexts_map.get(kid) or []
        section_paths: List[str] = []
        for ctx in contexts:
            path = str(ctx.get("section_path") or "").strip()
            if path and path not in section_paths:
                section_paths.append(path)

        row["section_contexts"] = contexts
        row["section_paths"] = section_paths
        row["section_path"] = section_paths[0] if section_paths else "未关联章节小节"
        out.append(row)

    out.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("question_count") or 0),
            str(x.get("knowledge_name") or ""),
        )
    )
    return out


def _stage_build_knowledge_section_overview(
    knowledge_stats: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    将详细知识点汇总到章节/小节维度。

    一个知识点如果对应多个小节，会按小节数量均分该知识点的得分/满分/失分，
    避免总览层面重复累计。
    """
    grouped: Dict[str, Dict[str, Any]] = {}

    for item in knowledge_stats:
        contexts = item.get("section_contexts") or []
        if not contexts:
            contexts = [
                {
                    "book_id": 0,
                    "book_name": "",
                    "chapter_id": 0,
                    "chapter_name": "未关联章节",
                    "chapter_order": 999999,
                    "section_id": 0,
                    "section_name": "未关联小节",
                    "section_order": 999999,
                    "section_path": "未关联章节小节",
                }
            ]

        weight = 1.0 / max(len(contexts), 1)
        for ctx in contexts:
            direct_child_id = int(ctx.get("direct_child_section_id") or ctx.get("section_id") or 0)
            direct_child_name = str(ctx.get("direct_child_section_name") or ctx.get("section_name") or "")
            direct_child_order = int(ctx.get("direct_child_section_order") or ctx.get("section_order") or 999999)
            direct_child_path = str(ctx.get("direct_child_section_path") or ctx.get("section_path") or "未关联章节小节")

            key = f"{int(ctx.get('book_id') or 0)}:{int(ctx.get('chapter_id') or 0)}:{direct_child_id}"
            box = grouped.setdefault(
                key,
                {
                    "section_key": key,
                    "book_id": int(ctx.get("book_id") or 0),
                    "book_name": str(ctx.get("book_name") or ""),
                    "chapter_id": int(ctx.get("chapter_id") or 0),
                    "chapter_name": str(ctx.get("chapter_name") or ""),
                    "chapter_order": int(ctx.get("chapter_order") or 999999),
                    "section_id": direct_child_id,
                    "section_name": direct_child_name,
                    "section_order": direct_child_order,
                    "section_path": direct_child_path,
                    "child_section_ids": set(),
                    "knowledge_ids": set(),
                    "question_nos": set(),
                    "practice_count": 0.0,
                    "last_practiced": "",
                    "total_score": 0.0,
                    "score": 0.0,
                    "lost_score": 0.0,
                },
            )
            box["child_section_ids"].add(int(ctx.get("section_id") or 0))

            box["knowledge_ids"].add(int(item.get("knowledge_id") or 0))
            for qno in item.get("question_nos") or []:
                try:
                    box["question_nos"].add(int(qno))
                except Exception:
                    pass
            box["practice_count"] += float(
                item.get("practice_count") or item.get("question_count") or 0
            ) * weight
            last_practiced = str(item.get("last_practiced") or "").strip()
            if last_practiced and last_practiced > str(box.get("last_practiced") or ""):
                box["last_practiced"] = last_practiced
            box["total_score"] += float(item.get("total_score") or 0) * weight
            box["score"] += float(item.get("score") or 0) * weight
            box["lost_score"] += float(item.get("lost_score") or 0) * weight

    out: List[Dict[str, Any]] = []
    for box in grouped.values():
        total = round(float(box["total_score"] or 0), 2)
        score = round(float(box["score"] or 0), 2)
        lost = round(float(box["lost_score"] or 0), 2)
        rate = _stage_rate(score, total)
        practice_count = int(round(float(box.get("practice_count") or 0)))
        question_count = len(box["question_nos"]) or practice_count
        out.append(
            {
                "section_key": box["section_key"],
                "book_id": int(box["book_id"]),
                "book_name": str(box["book_name"]),
                "chapter_id": int(box["chapter_id"]),
                "chapter_name": str(box["chapter_name"]),
                "section_id": int(box["section_id"]),
                "section_name": str(box["section_name"]),
                "section_path": str(box["section_path"]),
                "knowledge_count": len(box["knowledge_ids"]),
                "child_section_count": len(box.get("child_section_ids") or []),
                "question_count": question_count,
                "practice_count": practice_count,
                "mastery_score": rate,
                "last_practiced": str(box.get("last_practiced") or ""),
                "question_nos": sorted(box["question_nos"]),
                "total_score": total,
                "score": score,
                "lost_score": lost,
                "score_rate": rate,
                "status": _stage_status(rate),
                "data_source": "knowledge_graph_mastery_cache",
            }
        )

    out.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )
    return out

def _stage_build_lost_questions(
    question_items: Sequence[Dict[str, Any]],
    question_kps: Dict[str, List[Dict[str, Any]]],
    limit: int = 10,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    for item in question_items:
        if float(item.get("lost_score") or 0) <= 0:
            continue

        kps = question_kps.get(str(item["question_id"])) or []
        knowledge_names = []
        for kp in kps:
            name = str(kp.get("knowledge_name") or "").strip()
            if name and name not in knowledge_names:
                knowledge_names.append(name)

        out.append(
            {
                "question_id": str(item["question_id"]),
                "paper_id": item.get("paper_id") or "",
                "paper_title": item.get("paper_title") or "",
                "question_no": item.get("question_no"),
                "question_type": item.get("question_type") or "其他",
                "total_score": float(item.get("total_score") or 0),
                "score": float(item.get("score") or 0),
                "lost_score": float(item.get("lost_score") or 0),
                "correctness": float(item.get("correctness") or 0),
                "knowledge_names": knowledge_names,
            }
        )

    out.sort(
        key=lambda x: (
            -float(x["lost_score"] or 0),
            -float(x["total_score"] or 0),
            int(x["question_no"] or 9999),
        )
    )
    return out[:limit]


STAGE_TRAINING_THRESHOLD = DEFAULT_MASTERY_POLICY.weak_max_exclusive


def _stage_compact_training_target(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    下一步建议里只返回训练生成需要的核心字段。

    注意：这里不再根据整张报告得分率只给一个总方向，而是按每个知识点的掌握度分流：
    - 低于阈值：补差
    - 达到或高于阈值：培优
    """
    return {
        "knowledge_id": item.get("knowledge_id"),
        "knowledge_name": item.get("knowledge_name") or "未命名知识点",
        "score_rate": float(item.get("score_rate") or 0),
        "score": float(item.get("score") or 0),
        "total_score": float(item.get("total_score") or 0),
        "lost_score": float(item.get("lost_score") or 0),
        "question_count": int(item.get("question_count") or 0),
        "practice_count": int(item.get("practice_count") or item.get("question_count") or 0),
        "question_nos": item.get("question_nos") or [],
        "section_contexts": item.get("section_contexts") or [],
    }


def _stage_build_next_suggestions(
    overview: Dict[str, Any],
    knowledge_stats: Sequence[Dict[str, Any]],
    threshold: float = STAGE_TRAINING_THRESHOLD,
) -> Dict[str, Any]:
    """
    生成下一步训练建议。

    规则：不再用“整张报告得分率”决定只做补差或只做培优。
    对每个知识点单独判断：
    - 掌握度 < threshold：进入补差训练池
    - 掌握度 >= threshold：进入培优训练池
    """
    threshold = float(threshold or STAGE_TRAINING_THRESHOLD)
    threshold_percent = round(threshold * 100, 1)

    valid_points = [
        item for item in knowledge_stats
        if item.get("knowledge_id") is not None and int(item.get("question_count") or 0) > 0
    ]

    remedial_all = [
        item for item in valid_points
        if float(item.get("score_rate") or 0) < threshold
    ]
    remedial_all.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("question_count") or 0),
            str(x.get("knowledge_name") or ""),
        )
    )

    advanced_all = [
        item for item in valid_points
        if float(item.get("score_rate") or 0) >= threshold
    ]
    advanced_all.sort(
        key=lambda x: (
            -float(x.get("score_rate") or 0),
            -int(x.get("question_count") or 0),
            -float(x.get("score") or 0),
            str(x.get("knowledge_name") or ""),
        )
    )

    remedial_targets = [_stage_compact_training_target(item) for item in remedial_all[:12]]
    advanced_targets = [_stage_compact_training_target(item) for item in advanced_all[:12]]

    if remedial_targets and advanced_targets:
        main_mode = "mixed"
        main_mode_name = "补差 + 培优"
        reason = f"按知识点掌握度分流：低于{threshold_percent:g}%的知识点先补差，达到或高于{threshold_percent:g}%的知识点进入培优。"
    elif remedial_targets:
        main_mode = "remedial"
        main_mode_name = "补差训练"
        reason = f"当前主要存在低于{threshold_percent:g}%的知识点，建议先补差。"
    else:
        main_mode = "advanced"
        main_mode_name = "培优训练"
        reason = f"当前知识点基本达到{threshold_percent:g}%以上，可以以培优训练为主。"

    return {
        "mode": "knowledge_threshold",
        "threshold_rate": threshold,
        "threshold_percent": threshold_percent,
        "main_mode": main_mode,
        "main_mode_name": main_mode_name,
        "reason": reason,
        "remedial": {
            "title": "补差训练",
            "threshold_text": f"掌握度 < {threshold_percent:g}%",
            "target_count": len(remedial_all),
            "reason": f"低于{threshold_percent:g}%的知识点优先补差，先补齐概念、方法和基础题型。",
            "targets": remedial_targets,
        },
        "advanced": {
            "title": "培优训练",
            "threshold_text": f"掌握度 ≥ {threshold_percent:g}%",
            "target_count": len(advanced_all),
            "reason": f"达到或高于{threshold_percent:g}%的知识点进入培优，重点做综合迁移、压轴变式和跨章节应用。",
            "targets": advanced_targets,
        },
        # 兼容旧前端字段
        "remedial_targets": remedial_targets,
        "advanced_targets": advanced_targets,
    }


def _stage_generate_ai_diagnosis(report_data: Dict[str, Any]) -> Tuple[str, str]:
    """
    调用文本大模型生成阶段学习报告的 AI 诊断结论。

    API Key、base_url、model、temperature、max_tokens、timeout 统一配置在：
        app/services/model_api_config.py

    如果没配置或调用失败，不影响其他报告数据展示。
    """
    import json
    import requests

    try:
        from app.services.model_api_config import get_text_model_config
        model_cfg = get_text_model_config()
    except Exception as exc:
        return f"AI诊断暂未生成：模型配置文件读取失败：{exc}", "config_error"

    api_key = str(model_cfg.get("api_key") or "").strip()
    if not api_key:
        return (
            "AI诊断暂未生成：服务器尚未配置文本模型 API Key。请在 "
            "app/services/model_api_config.py 的 TEXT_MODEL_CONFIG['api_key'] 中填写。",
            "missing_api_key",
        )

    base_url = str(model_cfg.get("base_url") or "https://api.deepseek.com").strip().rstrip("/")
    model = str(model_cfg.get("model") or "deepseek-chat").strip()
    temperature = float(model_cfg.get("temperature") or 0.2)
    max_tokens = int(model_cfg.get("max_tokens") or 800)
    timeout = int(model_cfg.get("timeout") or 45)

    subject_name = str(report_data.get("subject_name") or "当前学科")
    compact_data = {
        "subject_name": subject_name,
        "overview": report_data.get("overview"),
        "question_type_stats": report_data.get("question_type_stats", [])[:10],
        "knowledge_section_overview": report_data.get("knowledge_section_overview", [])[:8],
        "weak_knowledge_points": report_data.get("weak_knowledge_points", [])[:8],
        "lost_questions": report_data.get("lost_questions", [])[:8],
        "next_suggestions": report_data.get("next_suggestions"),
    }

    prompt = (
        f"你是一名高中{subject_name}学习诊断老师。请根据下面的阶段学习报告数据，"
        "生成一段简洁、具体、面向学生的 AI 诊断结论。\n\n"
        "要求：\n"
        "1. 不要编造数据，所有分数、题型、知识点必须来自输入数据。\n"
        "2. 不要写空泛鼓励语，要指出主要问题。\n"
        "3. 重点分析题型表现、薄弱知识点和主要失分题。\n"
        "4. 最后给出下一阶段训练方向。\n"
        "5. 字数控制在150到250字。\n"
        "6. 使用中文。\n\n"
        "阶段学习报告数据：\n"
        + json.dumps(compact_data, ensure_ascii=False)
    )

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是严谨的高中学习诊断老师，只能基于输入数据进行分析。",
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        text = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not text:
            return "AI诊断生成失败：模型返回内容为空。", "empty_response"
        return text, "ok"

    except Exception as exc:
        return f"AI诊断生成失败：{exc}", "llm_error"


# ============================================================
# 阶段学习报告打印版数据：大模型只负责评论内容，排版交给前端浏览器
# ============================================================


def _stage_percent_text(value: Any, digits: int = 1) -> str:
    try:
        return f"{float(value or 0) * 100:.{digits}f}%"
    except Exception:
        return "0.0%"


def _stage_num_text(value: Any, digits: int = 1) -> str:
    try:
        n = float(value or 0)
    except Exception:
        return "0"
    if abs(n - int(n)) < 1e-9:
        return str(int(n))
    return f"{n:.{digits}f}"


def _stage_unique_texts(values: Iterable[Any], limit: Optional[int] = None) -> List[str]:
    out: List[str] = []
    for value in values:
        text = re.sub(r"\s+", " ", str(value or "").strip())
        if text and text not in out:
            out.append(text)
        if limit is not None and len(out) >= limit:
            break
    return out


def _stage_compact_path(value: Any, max_parts: int = 3) -> str:
    parts = [part.strip() for part in str(value or "").split("/") if part.strip()]
    if not parts:
        return "未关联模块"
    return " / ".join(parts[-max_parts:])


def _stage_module_keyword_profile(
    module_name: Any,
    module_path: Any,
    knowledge_names: Sequence[str],
    subject_name: str = "数学",
) -> Dict[str, str]:
    """根据模块名称和知识点生成稳定的考法/问题/训练方向文案。"""
    text = " ".join([
        str(module_name or ""),
        str(module_path or ""),
        " ".join(str(x or "") for x in knowledge_names),
    ])
    kp_text = "、".join(_stage_unique_texts(knowledge_names, limit=5)) or "本模块核心知识点"

    if subject_name != "数学":
        subject_profiles = {
            "物理": {
                "exam_focus": f"高中物理中通常围绕{kp_text}考查物理过程分析、规律选择、模型建立、量纲单位和计算推理。",
                "problem_summary": f"学生在{kp_text}上的掌握不够稳定，需要区分物理情境、已知条件、适用规律和求解目标之间的关系。",
                "training_direction": "先复盘核心概念和适用条件，再训练过程分析、模型建立与规范计算，最后用综合情境题回测迁移能力。",
            },
            "化学": {
                "exam_focus": f"高中化学中通常围绕{kp_text}考查物质性质、反应原理、方程式、条件控制、实验现象和定量关系。",
                "problem_summary": f"学生在{kp_text}上的问题主要体现为概念、反应条件、现象证据与计算关系之间的连接不够稳定。",
                "training_direction": "先梳理核心概念、反应条件和典型现象，再训练方程式表达、实验推理和定量计算，最后完成综合应用回测。",
            },
            "生物": {
                "exam_focus": f"高中生物中通常围绕{kp_text}考查概念辨析、生命过程、结构功能联系、实验变量和材料信息分析。",
                "problem_summary": f"学生在{kp_text}上的掌握不够稳定，需要加强概念边界、过程链条、实验依据和结论表达之间的联系。",
                "training_direction": "先梳理概念和过程主线，再训练图表信息、实验变量与证据推理，最后用综合材料题检查迁移和表达。",
            },
        }
        return subject_profiles.get(subject_name, {
            "exam_focus": f"高中{subject_name}中通常围绕{kp_text}考查概念理解、条件分析、方法选择和综合应用。",
            "problem_summary": f"学生在{kp_text}上的掌握不够稳定，需要同时关注概念边界、典型方法和错题复盘。",
            "training_direction": "先补核心概念和基础题型，再做同类变式题，最后通过混合训练检查是否真正达标。",
        })

    profiles = [
        (
            ["函数", "零点", "最值", "周期", "对称", "指数", "对数"],
            {
                "exam_focus": "高中数学中常以函数模型、零点与方程根、最值应用、单调性、周期性或对称性综合考查，常见于选择填空压轴和解答题前两问。",
                "problem_summary": f"学生在{kp_text}上的问题，通常不是单个公式记忆不足，而是从题干抽象函数关系、选择函数性质并完成转化的能力不够稳定。",
                "training_direction": "先补函数模型识别和基本性质，再专项训练零点、最值、周期性、对称性，最后用实际应用题和综合题回测迁移能力。",
            },
        ),
        (
            ["复数", "复平面", "共轭", "模", "轨迹"],
            {
                "exam_focus": "高中数学中常考复数代数形式、实部虚部、共轭复数、复数模、复平面几何意义和参数约束。",
                "problem_summary": f"学生在{kp_text}上的失分，多半来自概念边界、代数运算与几何意义之间的连接不稳。",
                "training_direction": "先稳定复数基本概念和运算，再训练复数模、复平面、轨迹问题和参数约束变式题。",
            },
        ),
        (
            ["统计", "样本", "方差", "标准差", "平均", "均值", "频率"],
            {
                "exam_focus": "高中数学中常结合统计图表、平均数、方差、标准差、百分位数和样本估计总体考查数据读取、计算和解释。",
                "problem_summary": f"学生在{kp_text}上的问题，主要体现为统计量含义理解不深、公式使用和图表读取不够稳定。",
                "training_direction": "先回到平均数、方差、标准差的定义和意义，再做统计图表读取、数据波动解释和综合应用题。",
            },
        ),
        (
            ["随机变量", "二项分布", "超几何", "概率分布", "概率"],
            {
                "exam_focus": "高中数学中常考随机变量分布列、期望、方差、二项分布、超几何分布和实际情境中的概率模型识别。",
                "problem_summary": f"学生在{kp_text}上的失分，往往不是单纯计算问题，而是没有先判断抽取方式、独立重复试验和模型适用条件。",
                "training_direction": "先训练二项分布与超几何分布的模型识别，再做分布列、期望方差和实际应用题对比训练。",
            },
        ),
        (
            ["双曲线", "椭圆", "抛物线", "圆锥曲线", "离心率", "渐近线", "焦点"],
            {
                "exam_focus": "高中数学中常考圆锥曲线标准方程、焦点、离心率、渐近线、直线与曲线联立以及参数关系。",
                "problem_summary": f"学生在{kp_text}上的问题，通常体现为图形性质、参数关系和代数联立之间的转换不够熟练。",
                "training_direction": "先整理标准方程和核心参数关系，再训练性质小题、离心率与渐近线题，最后进入直线联立和综合变式。",
            },
        ),
        (
            ["立体", "空间", "棱柱", "棱锥", "线面", "面面", "向量垂直", "空间向量"],
            {
                "exam_focus": "高中数学中常考空间线面关系、棱柱棱锥体积表面积、平行垂直证明、空间角距离以及向量法求参。",
                "problem_summary": f"学生在{kp_text}上的问题，主要是空间图形关系识别和向量代数表达之间的转化还不稳定。",
                "training_direction": "先训练空间位置关系和基本几何量，再专项练向量建系、垂直条件、夹角距离和证明题步骤表达。",
            },
        ),
        (
            ["导数", "极值", "单调", "切线", "恒成立"],
            {
                "exam_focus": "高中数学中常考导数求切线、单调区间、极值最值、零点、不等式恒成立和参数讨论。",
                "problem_summary": f"学生在{kp_text}上的问题，多数出现在方法链不完整，例如求导、分类讨论、单调性判断和结论回扣之间存在断点。",
                "training_direction": "先补导数基本步骤，再训练极值最值、零点与恒成立问题，最后做参数分类讨论和综合题书写。",
            },
        ),
        (
            ["三角", "正弦", "余弦", "诱导", "和角", "解三角形"],
            {
                "exam_focus": "高中数学中常考三角恒等变换、图象性质、正余弦定理、角边关系和实际测量问题。",
                "problem_summary": f"学生在{kp_text}上的问题，通常来自公式选择、角度转化和图象性质迁移不稳定。",
                "training_direction": "先整理公式适用条件，再训练恒等变换、图象性质和解三角形综合题。",
            },
        ),
        (
            ["数列", "等差", "等比", "递推", "求和"],
            {
                "exam_focus": "高中数学中常考等差等比数列、递推关系、通项公式、前 n 项和以及数列与函数、不等式的综合。",
                "problem_summary": f"学生在{kp_text}上的问题，多半是递推到通项、通项到求和的步骤链不够稳定。",
                "training_direction": "先补等差等比和常见求和方法，再练递推转化、错位相减、裂项和综合应用。",
            },
        ),
        (
            ["向量", "数量积", "平面向量"],
            {
                "exam_focus": "高中数学中常考向量线性运算、数量积、夹角、投影、共线垂直和向量坐标化。",
                "problem_summary": f"学生在{kp_text}上的问题，通常表现为几何条件向向量等式的转化不够熟练。",
                "training_direction": "先补向量运算和数量积意义，再训练坐标化、共线垂直、夹角投影和综合题。",
            },
        ),
    ]

    for keywords, profile in profiles:
        if any(keyword in text for keyword in keywords):
            return profile

    return {
        "exam_focus": "高中数学中通常会把本模块与概念辨析、公式选择、条件转化和综合应用结合考查。",
        "problem_summary": f"学生在{kp_text}上的掌握不够稳定，需要同时关注概念理解、典型方法和错题复盘。",
        "training_direction": "先补核心概念和基础题型，再做同类变式题，最后通过混合训练检查是否真正达标。",
    }


def _stage_module_problem_index(row: Dict[str, Any], max_lost: float, max_q: int, high_weight_hint: float = 0.0) -> float:
    rate = float(row.get("score_rate") or 0)
    lost = float(row.get("lost_score") or 0)
    q_count = int(row.get("question_count") or 0)
    low_mastery = max(0.0, 1.0 - rate)
    lost_part = lost / max(max_lost, 1.0)
    q_part = q_count / max(max_q, 1)
    return round(0.45 * low_mastery + 0.30 * lost_part + 0.15 * q_part + 0.10 * high_weight_hint, 4)


def _stage_is_same_direct_child_section(section_row: Dict[str, Any], kp_item: Dict[str, Any]) -> bool:
    section_key = str(section_row.get("section_key") or "").strip()
    section_path = str(section_row.get("section_path") or "").strip()
    section_id = int(section_row.get("section_id") or 0)
    chapter_id = int(section_row.get("chapter_id") or 0)
    book_id = int(section_row.get("book_id") or 0)

    for ctx in kp_item.get("section_contexts") or []:
        direct_id = int(ctx.get("direct_child_section_id") or ctx.get("section_id") or 0)
        key = f"{int(ctx.get('book_id') or 0)}:{int(ctx.get('chapter_id') or 0)}:{direct_id}"
        if section_key and key == section_key:
            return True
        if section_id and direct_id == section_id and chapter_id == int(ctx.get("chapter_id") or 0) and book_id == int(ctx.get("book_id") or 0):
            return True
        direct_path = str(ctx.get("direct_child_section_path") or "").strip()
        if section_path and direct_path and section_path == direct_path:
            return True
    return False


def _stage_related_knowledge_for_module(
    section_row: Dict[str, Any],
    knowledge_stats: Sequence[Dict[str, Any]],
    limit: int = 8,
) -> List[Dict[str, Any]]:
    rows = [item for item in knowledge_stats if _stage_is_same_direct_child_section(section_row, item)]
    rows.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("question_count") or 0),
            str(x.get("knowledge_name") or ""),
        )
    )
    out: List[Dict[str, Any]] = []
    for item in rows[:limit]:
        out.append({
            "knowledge_id": item.get("knowledge_id"),
            "knowledge_name": item.get("knowledge_name") or "未命名知识点",
            "score_rate": float(item.get("score_rate") or 0),
            "score_rate_text": _stage_percent_text(item.get("score_rate")),
            "lost_score": float(item.get("lost_score") or 0),
            "question_count": int(item.get("question_count") or 0),
            "question_nos": item.get("question_nos") or [],
            "status": item.get("status") or _stage_status(float(item.get("score_rate") or 0)),
        })
    return out


def _stage_compact_module_for_print(
    row: Dict[str, Any],
    rank: int,
    related_kps: Sequence[Dict[str, Any]],
    problem_index: Optional[float] = None,
    subject_name: str = "数学",
) -> Dict[str, Any]:
    module_path = str(row.get("section_path") or row.get("section_name") or "未关联模块")
    module_name = str(row.get("section_name") or _stage_compact_path(module_path, 1))
    kp_names = _stage_unique_texts([kp.get("knowledge_name") for kp in related_kps], limit=8)
    profile = _stage_module_keyword_profile(module_name, module_path, kp_names, subject_name)
    rate = float(row.get("score_rate") or 0)
    return {
        "rank": rank,
        "module_key": row.get("section_key") or f"module-{rank}",
        "module_name": module_name,
        "module_path": module_path,
        "short_path": _stage_compact_path(module_path),
        "mastery_rate": rate,
        "score_rate": rate,
        "mastery_text": _stage_percent_text(rate),
        "score": float(row.get("score") or 0),
        "total_score": float(row.get("total_score") or 0),
        "lost_score": float(row.get("lost_score") or 0),
        "question_count": int(row.get("question_count") or 0),
        "knowledge_count": int(row.get("knowledge_count") or 0),
        "question_nos": row.get("question_nos") or [],
        "status": row.get("status") or _stage_status(rate),
        "problem_index": float(problem_index if problem_index is not None else (1 - rate)),
        "related_knowledge_points": list(related_kps),
        "related_knowledge_names": kp_names,
        "exam_focus": profile["exam_focus"],
        "problem_summary": profile["problem_summary"],
        "training_direction": profile["training_direction"],
    }


def _stage_build_major_problem_modules(report_data: Dict[str, Any], limit: int = 5) -> List[Dict[str, Any]]:
    sections = list(report_data.get("knowledge_section_overview") or [])
    knowledge_stats = list(report_data.get("knowledge_stats") or [])
    candidates = [row for row in sections if float(row.get("total_score") or 0) > 0]
    if not candidates:
        return []

    max_lost = max(float(row.get("lost_score") or 0) for row in candidates) or 1.0
    max_q = max(int(row.get("question_count") or 0) for row in candidates) or 1

    subject_name = str(report_data.get("subject_name") or "数学")
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for row in candidates:
        path_text = f"{row.get('section_name') or ''} {row.get('section_path') or ''}"
        high_weight_hint = (
            1.0
            if subject_name == "数学" and any(k in path_text for k in ["函数", "导数", "圆锥", "双曲线", "概率", "统计", "立体", "空间", "向量"])
            else 0.4
        )
        index = _stage_module_problem_index(row, max_lost=max_lost, max_q=max_q, high_weight_hint=high_weight_hint)
        if float(row.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD or float(row.get("lost_score") or 0) > 0:
            scored.append((index, row))

    scored.sort(
        key=lambda pair: (
            -pair[0],
            float(pair[1].get("score_rate") or 0),
            -float(pair[1].get("lost_score") or 0),
            str(pair[1].get("section_path") or ""),
        )
    )

    out: List[Dict[str, Any]] = []
    for rank, (index, row) in enumerate(scored[:limit], start=1):
        related = _stage_related_knowledge_for_module(row, knowledge_stats, limit=8)
        if not related:
            related = [
                {
                    "knowledge_id": item.get("knowledge_id"),
                    "knowledge_name": item.get("knowledge_name") or "未命名知识点",
                    "score_rate": float(item.get("score_rate") or 0),
                    "score_rate_text": _stage_percent_text(item.get("score_rate")),
                    "lost_score": float(item.get("lost_score") or 0),
                    "question_count": int(item.get("question_count") or 0),
                    "question_nos": item.get("question_nos") or [],
                    "status": item.get("status") or _stage_status(float(item.get("score_rate") or 0)),
                }
                for item in knowledge_stats[:4]
            ]
        out.append(_stage_compact_module_for_print(row, rank, related, problem_index=index, subject_name=subject_name))
    return out


def _stage_build_weak_modules_top10(report_data: Dict[str, Any], limit: int = 10) -> List[Dict[str, Any]]:
    sections = [
        row
        for row in (report_data.get("knowledge_section_overview") or [])
        if float(row.get("total_score") or 0) > 0
        and float(row.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD
    ]
    sections.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )
    knowledge_stats = list(report_data.get("knowledge_stats") or [])
    subject_name = str(report_data.get("subject_name") or "数学")
    out = []
    for rank, row in enumerate(sections[:limit], start=1):
        related = _stage_related_knowledge_for_module(row, knowledge_stats, limit=5)
        out.append(_stage_compact_module_for_print(row, rank, related, subject_name=subject_name))
    return out


def _stage_build_weak_knowledge_top10(report_data: Dict[str, Any], limit: int = 10) -> List[Dict[str, Any]]:
    rows = [
        item
        for item in (report_data.get("knowledge_stats") or [])
        if int(item.get("question_count") or 0) > 0
        and float(item.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD
    ]
    rows.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("question_count") or 0),
            str(x.get("knowledge_name") or ""),
        )
    )
    out = []
    for rank, item in enumerate(rows[:limit], start=1):
        out.append({
            "rank": rank,
            "knowledge_id": item.get("knowledge_id"),
            "knowledge_name": item.get("knowledge_name") or "未命名知识点",
            "section_path": item.get("section_path") or "未关联章节小节",
            "section_paths": item.get("section_paths") or [],
            "short_path": _stage_compact_path(item.get("section_path") or ""),
            "mastery_rate": float(item.get("score_rate") or 0),
            "score_rate": float(item.get("score_rate") or 0),
            "mastery_text": _stage_percent_text(item.get("score_rate")),
            "score": float(item.get("score") or 0),
            "total_score": float(item.get("total_score") or 0),
            "lost_score": float(item.get("lost_score") or 0),
            "question_count": int(item.get("question_count") or 0),
            "question_nos": item.get("question_nos") or [],
            "status": item.get("status") or _stage_status(float(item.get("score_rate") or 0)),
        })
    return out


def _stage_build_seven_day_plan(report_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    major_modules = list(report_data.get("major_problem_modules") or [])
    weak_kps = list(report_data.get("weak_knowledge_top10") or report_data.get("weak_knowledge_top8") or [])
    subject_name = str(report_data.get("subject_name") or "数学")

    fallback_module = {
        "module_name": "综合薄弱模块",
        "module_path": "综合薄弱模块",
        "related_knowledge_names": [item.get("knowledge_name") for item in weak_kps[:4]],
        "training_direction": "先补核心概念和基础题型，再做变式题和错题回测。",
        "exam_focus": "围绕本阶段低掌握度知识点进行综合考查。",
    }
    modules = major_modules if major_modules else [fallback_module]

    plan: List[Dict[str, Any]] = []
    day_titles = [
        "明显薄弱模块补差",
        "概念与基础题型巩固",
        "方法识别与条件转化",
        "知识联系与迁移训练",
        "综合应用与中档题突破",
        "解答题步骤表达训练",
        "综合回测与二次诊断",
    ]

    for day in range(1, 8):
        if day == 7:
            focus_modules = modules[:5]
            module_names = [m.get("module_name") or "薄弱模块" for m in focus_modules]
            kp_names = _stage_unique_texts(
                (
                    name
                    for m in focus_modules
                    for name in (m.get("related_knowledge_names") or [])
                ),
                limit=10,
            )
            plan.append({
                "day": day,
                "title": day_titles[day - 1],
                "theme": "综合回测与二次诊断",
                "modules": module_names,
                "knowledge_points": kp_names,
                "time_total_minutes": 120,
                "time_plan": [
                    "90分钟：完成一套覆盖主要薄弱模块的混合训练卷",
                    "15分钟：按模块统计错题和失分来源",
                    "10分钟：检查是否达到85%掌握目标",
                    "5分钟：标记仍需二次讲解的知识点",
                ],
                "goal": "检查一周训练后薄弱模块是否真正改善，而不是只看整套卷总分。",
                "standard": "主要薄弱模块回测得分率达到85%以上；未达标模块进入下一轮补差。",
            })
            continue

        module = modules[(day - 1) % len(modules)]
        module_name = module.get("module_name") or "薄弱模块"
        module_path = module.get("module_path") or module_name
        kp_names = _stage_unique_texts(module.get("related_knowledge_names") or [], limit=6)
        if not kp_names:
            kp_names = _stage_unique_texts([item.get("knowledge_name") for item in weak_kps[:4]], limit=4)
        if not kp_names:
            kp_names = ["核心概念", "基础方法", "典型题型"]
        profile = _stage_module_keyword_profile(module_name, module_path, kp_names, subject_name)

        plan.append({
            "day": day,
            "title": day_titles[day - 1],
            "theme": f"{module_name}专项训练",
            "modules": [module_name],
            "module_path": module_path,
            "knowledge_points": kp_names,
            "time_total_minutes": 120,
            "time_plan": [
                f"20分钟：复盘{module_name}相关错题，标出题目考查的知识点",
                f"40分钟：训练{'、'.join(kp_names[:3])}的基础题和典型题",
                "35分钟：完成同模块变式题，重点练条件转化和方法选择",
                "15分钟：做1-2道综合题或中档题，检查迁移能力",
                "10分钟：整理错因，记录仍然说不清的方法链",
            ],
            "exam_focus": profile["exam_focus"],
            "goal": profile["training_direction"],
            "standard": "当天训练正确率达到80%以上，并能说清每道错题的关键转化方法。",
        })
    return plan


def _stage_build_parent_focus(report_data: Dict[str, Any]) -> List[str]:
    return [
        "不要只看总分，要重点看低于85%的模块是否逐步减少。",
        "每天训练后检查错题是否完成归因，尤其关注主要问题 Top 5 中的模块。",
        "第7天回测时重点看薄弱模块是否达到85%以上，而不是只看整套卷分数。",
        "如果某个模块连续两次训练后仍低于70%，说明不是刷题量问题，需要重新讲解概念和方法链。",
    ]


def _stage_enrich_stage_report_for_print(report_data: Dict[str, Any]) -> Dict[str, Any]:
    """补充前端打印 PDF 所需的结构化数据。"""
    report_data["major_problem_modules"] = _stage_build_major_problem_modules(report_data, limit=5)
    weak_modules_top10 = _stage_build_weak_modules_top10(report_data, limit=10)
    weak_knowledge_top10 = _stage_build_weak_knowledge_top10(report_data, limit=10)
    report_data["weak_modules_top10"] = weak_modules_top10
    report_data["weak_knowledge_top10"] = weak_knowledge_top10
    # 兼容旧前端字段名：旧字段不再只保留8条，而是同步返回前10条。
    report_data["weak_modules_top8"] = weak_modules_top10
    report_data["weak_knowledge_top8"] = weak_knowledge_top10
    report_data["seven_day_plan"] = _stage_build_seven_day_plan(report_data)
    report_data["parent_focus"] = _stage_build_parent_focus(report_data)
    report_data["print_report_design"] = {
        "mode": "browser_print",
        "page_count": 3,
        "llm_role": "只生成诊断评论和教学建议，不参与版式排版。",
        "layout_role": "Vue 打印页 + 浏览器 print CSS 负责 A4 分页和导出 PDF。",
    }
    return report_data


def _stage_fallback_ai_report_comments(report_data: Dict[str, Any]) -> Dict[str, Any]:
    overview = report_data.get("overview") or {}
    major = list(report_data.get("major_problem_modules") or [])
    qtypes = list(report_data.get("question_type_stats") or [])
    low_qtype = None
    if qtypes:
        low_qtype = min(qtypes, key=lambda x: float(x.get("score_rate") or 0))
    module_names = [item.get("module_name") or item.get("short_path") for item in major[:5]]
    module_text = "、".join(_stage_unique_texts(module_names, limit=5)) or "暂未形成明显集中薄弱模块"
    low_type_text = str((low_qtype or {}).get("question_type") or "综合题")
    low_type_rate = _stage_percent_text((low_qtype or {}).get("score_rate") if low_qtype else 0)

    module_comments = []
    for item in major[:5]:
        module_comments.append({
            "module_key": item.get("module_key"),
            "module_name": item.get("module_name"),
            "comment": item.get("problem_summary") or "该模块存在局部短板，需要通过概念回补、典型题训练和错题回测逐步巩固。",
        })

    return {
        "overall_diagnosis": (
            f"本阶段共完成{overview.get('question_count') or 0}题，累计得分率为{_stage_percent_text(overview.get('score_rate'))}，"
            f"综合等级为{overview.get('level') or '待评估'}。从数据看，学生并非所有内容都薄弱，主要问题集中在{module_text}等模块，后续训练应围绕这些模块定向推进。"
        ),
        "problem_summary": (
            f"当前最需要关注的是模块性短板和题型稳定性。{low_type_text}得分率约为{low_type_rate}，"
            "说明学生在综合应用、条件转化、步骤组织或关键方法迁移方面仍存在提升空间。"
        ),
        "next_strategy": (
            "下一阶段建议采用“明显薄弱模块补差 - 不稳定模块巩固 - 综合回测诊断”的三步策略。"
            "每天按2小时训练安排推进，先补概念和基础题，再做变式题，最后用混合训练检查是否达到85%掌握标准。"
        ),
        "module_comments": module_comments,
    }


def _stage_generate_ai_report_comments(report_data: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """
    为打印报告生成评论性内容。

    注意：这里让大模型只生成诊断评论，不生成 PDF、不生成 HTML、不控制排版。
    模型失败时使用规则兜底，保证报告页面永远可以打开。
    """
    fallback = _stage_fallback_ai_report_comments(report_data)

    try:
        import json
        import requests
        from app.services.model_api_config import get_text_model_config

        cfg = get_text_model_config()
        api_key = str(cfg.get("api_key") or "").strip()
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
        model = str(cfg.get("model") or "").strip()
        if not api_key or not base_url or not model:
            return fallback, "fallback_missing_model_config"

        subject_name = str(report_data.get("subject_name") or "当前学科")
        compact_data = {
            "subject_name": subject_name,
            "overview": report_data.get("overview"),
            "question_type_stats": report_data.get("question_type_stats", [])[:6],
            "major_problem_modules": report_data.get("major_problem_modules", [])[:5],
            "weak_modules_top10": report_data.get("weak_modules_top10", [])[:10],
            "weak_knowledge_top10": report_data.get("weak_knowledge_top10", [])[:10],
            "lost_questions": report_data.get("lost_questions", [])[:8],
            "seven_day_plan": report_data.get("seven_day_plan", [])[:7],
        }
        prompt = (
            f"你是一名高中{subject_name}学习诊断老师。请基于输入数据，为三页 AI 学习报告生成评论性文字。\n"
            "重要原则：你只负责评论，不负责 PDF 排版，不输出 HTML，不输出 Markdown。\n"
            "要求：\n"
            "1. 严格基于输入数据，不编造分数、模块、题号。\n"
            "2. 输出严格 JSON。\n"
            "3. 字段包括 overall_diagnosis、problem_summary、next_strategy、module_comments。\n"
            "4. module_comments 是数组，每项包含 module_key、module_name、comment，并对应输入中的 major_problem_modules。\n"
            "5. overall_diagnosis 120-180字，problem_summary 120-180字，next_strategy 120-180字，每个 comment 80-130字。\n"
            "6. 语言要像正式学习报告，具体说明问题和训练方向。\n\n"
            "输入数据：\n" + json.dumps(compact_data, ensure_ascii=False)
        )
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": float(cfg.get("temperature") or 0.2),
                "max_tokens": min(int(cfg.get("max_tokens") or 1600), 2200),
                "messages": [
                    {"role": "system", "content": f"你是严谨的高中{subject_name}学习诊断老师，只输出 JSON。"},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=int(cfg.get("timeout") or 45),
        )
        resp.raise_for_status()
        data = resp.json()
        content = str(data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content).strip()
        content = re.sub(r"\s*```$", "", content).strip()
        obj = json.loads(content)
        merged = dict(fallback)
        for key in ["overall_diagnosis", "problem_summary", "next_strategy"]:
            value = re.sub(r"\s+", " ", str(obj.get(key) or "").strip())
            if value:
                merged[key] = value
        module_comments = obj.get("module_comments")
        if isinstance(module_comments, list) and module_comments:
            cleaned_comments = []
            for item in module_comments:
                if not isinstance(item, dict):
                    continue
                cleaned_comments.append({
                    "module_key": item.get("module_key"),
                    "module_name": item.get("module_name"),
                    "comment": re.sub(r"\s+", " ", str(item.get("comment") or "").strip()),
                })
            if cleaned_comments:
                merged["module_comments"] = cleaned_comments
        return merged, "ok"
    except Exception as exc:
        fallback["error"] = str(exc)
        return fallback, "fallback_llm_error"


def _build_stage_learning_report(
    conn: sqlite3.Connection,
    student_id: int,
    subject_id: int,
    include_diagnosis: bool = True,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    subject_name = _stage_subject_name(conn, subject_id)

    question_items = _stage_load_attempt_questions(
        conn=conn,
        student_id=student_id,
        subject_id=subject_id,
        start_date=start_date,
        end_date=end_date,
    )

    if not question_items:
        return {
            "report_type": "stage",
            "has_report": False,
            "message": "当前学生暂无可用于生成阶段学习报告的练习记录。",
            "student_id": student_id,
            "subject_id": subject_id,
            "subject_name": subject_name,
        }

    question_ids = [item["question_id"] for item in question_items]
    # 失分题仍需要题库标签来展示题目关联知识点；掌握度本身不再使用这张
    # 稀疏关联表计算，而是直接复用知识图谱缓存。
    question_kps = _stage_load_question_kps(conn, question_ids)

    total_score = round(sum(float(item["total_score"] or 0) for item in question_items), 2)
    score = round(sum(float(item["score"] or 0) for item in question_items), 2)
    lost_score = round(max(total_score - score, 0.0), 2)
    score_rate = _stage_rate(score, total_score)

    overview = {
        "question_count": len(question_items),
        "score": score,
        "total_score": total_score,
        "lost_score": lost_score,
        "score_rate": score_rate,
        "level": _stage_overview_level(score_rate),
    }

    question_type_stats = _stage_build_question_type_stats(question_items)
    knowledge_stats = _stage_load_cached_knowledge_stats(
        conn=conn,
        student_id=student_id,
        subject_id=subject_id,
    )
    knowledge_stats = _stage_attach_knowledge_section_contexts(
        conn=conn,
        subject_id=subject_id,
        knowledge_stats=knowledge_stats,
    )
    knowledge_section_overview = _stage_build_knowledge_section_overview(knowledge_stats)

    weak_knowledge_points = rank_weak_items(knowledge_stats, limit=10)
    advantage_knowledge_points = rank_strong_items(knowledge_stats, limit=10)

    lost_questions = _stage_build_lost_questions(
        question_items=question_items,
        question_kps=question_kps,
        limit=10,
    )

    next_suggestions = _stage_build_next_suggestions(
        overview=overview,
        knowledge_stats=knowledge_stats,
    )

    report_data = {
        "report_type": "stage",
        "has_report": True,
        "student_id": student_id,
        "subject_id": subject_id,
        "subject_name": subject_name,
        "date_range": {
            "mode": "custom" if (start_date or end_date) else "all",
            "start_date": start_date or "",
            "end_date": end_date or "",
            "label": (
                f"{start_date or '开始'} 至 {end_date or '当前'}"
                if (start_date or end_date)
                else "全部累计数据"
            ),
        },
        "diagnosis_engine": "diagnosis-v1",
        "knowledge_data_source": "knowledge_graph_mastery_cache",
        "knowledge_scope": "cumulative",
        "knowledge_scope_note": (
            "知识点、章节与教材掌握度直接复用知识图谱累计缓存。"
            if not (start_date or end_date)
            else "答题总览按日期筛选；知识点、章节与教材掌握度仍使用知识图谱累计缓存。"
        ),
        "knowledge_graph_summary": {
            "knowledge_point_count": len(knowledge_stats),
            "practice_count": sum(int(item.get("practice_count") or 0) for item in knowledge_stats),
        },
        "mastery_policy": DEFAULT_MASTERY_POLICY.payload(),
        "overview": overview,
        "question_type_stats": question_type_stats,
        "knowledge_section_overview": knowledge_section_overview,
        "knowledge_stats": knowledge_stats,
        "weak_knowledge_points": weak_knowledge_points,
        "advantage_knowledge_points": advantage_knowledge_points,
        "lost_questions": lost_questions,
        "next_suggestions": next_suggestions,
    }

    # 打印版 PDF 所需结构化数据：Top 5 主要问题、Top 10 薄弱项、7天训练计划等。
    # 这些字段全部由数据库统计和规则生成，保证稳定可控。
    _stage_enrich_stage_report_for_print(report_data)

    if include_diagnosis:
        # 大模型只生成评论性内容，不参与 PDF 排版。
        ai_comments, ai_status = _stage_generate_ai_report_comments(report_data)
        report_data["ai_report_comments"] = ai_comments
        report_data["ai_report_comment_status"] = ai_status
        report_data["diagnosis_text"] = ai_comments.get("overall_diagnosis") or ""
        report_data["diagnosis_status"] = ai_status
    else:
        # 网页版普通报告默认不调用大模型，但仍返回规则兜底评论，打印页可直接复用。
        report_data["ai_report_comments"] = _stage_fallback_ai_report_comments(report_data)
        report_data["ai_report_comment_status"] = "fallback_without_llm"
        report_data["diagnosis_text"] = ""
        report_data["diagnosis_status"] = "skipped_for_web"

    return report_data


# ============================================================
# 阶段学习报告 PDF：3 页压缩版
# ============================================================




def build_stage_learning_report(
    conn: sqlite3.Connection,
    student_id: int,
    subject_id: int,
    include_diagnosis: bool = True,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """生成阶段学习报告网页数据。"""
    return _build_stage_learning_report(
        conn=conn,
        student_id=student_id,
        subject_id=subject_id,
        include_diagnosis=include_diagnosis,
        start_date=start_date,
        end_date=end_date,
    )


def stage_status(rate: float) -> str:
    return _stage_status(rate)


def generate_ai_diagnosis(report_data: Dict[str, Any]) -> Tuple[str, str]:
    return _stage_generate_ai_diagnosis(report_data)
