# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import sqlite3
import heapq
from collections import defaultdict, deque
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.algorithms.mastery import DEFAULT_MASTERY_POLICY
from app.db import get_db
from app.postgres_db import PostgresConnection

from .common import (
    as_int as _as_int,
    subject_id as _subject_id,
    table_columns as _table_columns,
    chunked as _chunked,
    ensure_practice_book_item_paper_id,
)
from .mastery_report import (
    _build_stage_learning_report,
    _stage_status,
    _stage_subject_name,
    _stage_rate,
)
from .mastery_test import (
    _leading_qid,
    _practiced_qids,
    _section_kps,
    _section_kps_map,
    _section_scope_contains,
    build_mastery_test_selection,
)
from app.algorithms.recommendation import (
    apply_module_mistake_mastery_mix,
    student_wrong_question_ids,
)
from .paper_format import (
    build_paper_format,
    format_brief,
    normalize_question_type,
    question_type_counts,
    question_type_rank,
)

REMEDIAL_SOURCE_NAME = "AI补差训练"
STAGE_TRAINING_THRESHOLD = DEFAULT_MASTERY_POLICY.weak_max_exclusive
REMEDIAL_DEFAULT_PAPER_COUNT = 3
REMEDIAL_DEFAULT_QUESTIONS_PER_PAPER = 19
REMEDIAL_MIN_QUESTIONS_PER_MODULE = 3
REMEDIAL_MAX_PAPER_COUNT = 10

# 真实补差训练的权重与混排默认参数。
# 注意：这些参数只影响 generate_remedial_training()/preview，
# 不影响文件后半部分的 build_remedial_simple_plan()，避免覆盖学习报告/PDF里的简易建议。
REMEDIAL_STUDENT_PROBLEM_RATIO = 0.60
REMEDIAL_BANK_WEIGHT_RATIO = 0.40
REMEDIAL_MAX_SAME_CHAPTER_PER_PAPER = 8
REMEDIAL_MAX_SAME_MODULE_PER_PAPER = 5
REMEDIAL_MIN_MODULES_PER_PAPER = 4
REMEDIAL_QUESTION_TYPE_ORDER = ["单选题", "多选题", "填空题", "实验题", "解答题", "其他"]


def _remedial_truthy(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "否", "不"}


def _remedial_rate(value: Any) -> float:
    try:
        return max(0.0, min(1.0, float(value or 0)))
    except Exception:
        return 0.0


def _remedial_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value if value is not None else default)
    except Exception:
        return float(default)


def _remedial_row_value(row: Any, key: str, default: Any = "") -> Any:
    try:
        value = row[key]
    except (KeyError, TypeError, IndexError):
        value = row.get(key, default) if isinstance(row, dict) else default
    return default if value is None else value


def _remedial_module_key_from_ctx(ctx: Dict[str, Any]) -> str:
    return f"{int(ctx.get('book_id') or 0)}:{int(ctx.get('chapter_id') or 0)}:{int(ctx.get('direct_child_section_id') or ctx.get('section_id') or 0)}"


def _remedial_generated_qids(conn: sqlite3.Connection, student_id: int) -> Set[str]:
    """排除已经生成但尚未完成的 AI补差训练题，避免重复下发。"""
    if not student_id:
        return set()
    try:
        pb_cols = _table_columns(conn, "learning_practice_books")
        pbi_cols = _table_columns(conn, "learning_practice_book_items")
    except Exception:
        return set()
    if not pb_cols or not pbi_cols:
        return set()
    if "id" not in pb_cols or "book_id" not in pbi_cols or "qid" not in pbi_cols:
        return set()

    filters = ["pb.student_id=?"] if "student_id" in pb_cols else []
    params: List[Any] = [student_id] if filters else []

    # 只排除 AI补差训练来源，其他人工练习本不强行排除。
    if "source" in pb_cols:
        filters.append("COALESCE(pb.source, '')=?")
        params.append(REMEDIAL_SOURCE_NAME)
    elif "category" in pb_cols:
        filters.append("COALESCE(pb.category, '') LIKE ?")
        params.append("%补差%")

    # 已经删除/作废的练习本不参与排除；未复习、进行中、generated、assigned 等都排除。
    if "status" in pb_cols:
        filters.append("COALESCE(pb.status, '') NOT IN ('已删除', '作废', 'archived', 'deleted')")

    where = " AND ".join(filters) if filters else "1=1"
    try:
        rows = conn.execute(
            f"""
            SELECT DISTINCT pbi.qid
            FROM learning_practice_book_items pbi
            JOIN learning_practice_books pb
              ON pb.id = pbi.book_id
            WHERE {where}
            """,
            tuple(params),
        ).fetchall()
    except Exception:
        return set()
    return {str(row["qid"]).strip() for row in rows if str(row["qid"] or "").strip()}


def _remedial_build_weak_modules(
    report_data: Dict[str, Any],
    threshold: float,
) -> List[Dict[str, Any]]:
    """把薄弱知识点归并到“教材/章节/第一层子节”模块。"""
    threshold = float(threshold or STAGE_TRAINING_THRESHOLD)
    module_map: Dict[str, Dict[str, Any]] = {}

    for kp in report_data.get("knowledge_stats") or []:
        if kp.get("knowledge_id") is None:
            continue
        rate = _remedial_rate(kp.get("score_rate"))
        if rate >= threshold:
            continue

        contexts = kp.get("section_contexts") or []
        if not contexts:
            contexts = [
                {
                    "book_id": 0,
                    "book_name": "未关联教材",
                    "chapter_id": 0,
                    "chapter_name": "未关联章节",
                    "section_id": 0,
                    "section_name": "未关联子节",
                    "section_path": "未关联教材 / 未关联章节 / 未关联子节",
                    "direct_child_section_id": 0,
                    "direct_child_section_name": "未关联子节",
                    "direct_child_section_path": "未关联教材 / 未关联章节 / 未关联子节",
                }
            ]

        # 同一个知识点可能挂到多个小节，得分按小节数量均分，避免模块重复累计。
        weight = 1.0 / max(len(contexts), 1)
        for ctx in contexts:
            key = _remedial_module_key_from_ctx(ctx)
            section_id = int(ctx.get("direct_child_section_id") or ctx.get("section_id") or 0)
            section_name = str(ctx.get("direct_child_section_name") or ctx.get("section_name") or "未关联子节")
            section_path = str(ctx.get("direct_child_section_path") or ctx.get("section_path") or "未关联教材 / 未关联章节 / 未关联子节")

            box = module_map.setdefault(
                key,
                {
                    "module_key": key,
                    "book_id": int(ctx.get("book_id") or 0),
                    "book_name": str(ctx.get("book_name") or ""),
                    "chapter_id": int(ctx.get("chapter_id") or 0),
                    "chapter_name": str(ctx.get("chapter_name") or ""),
                    "section_id": section_id,
                    "section_name": section_name,
                    "section_path": section_path,
                    "knowledge_ids": set(),
                    "weak_knowledge_ids": set(),
                    "weak_knowledge_names": [],
                    "question_nos": set(),
                    "total_score": 0.0,
                    "score": 0.0,
                    "lost_score": 0.0,
                    "question_count": 0,
                    "candidate_qids": [],
                    "candidate_count": 0,
                    "available_count": 0,
                    "allocated_count": 0,
                },
            )

            kid = int(kp.get("knowledge_id") or 0)
            if kid:
                box["weak_knowledge_ids"].add(kid)
                box["knowledge_ids"].add(kid)
            name = str(kp.get("knowledge_name") or "").strip()
            if name and name not in box["weak_knowledge_names"]:
                box["weak_knowledge_names"].append(name)
            for qno in kp.get("question_nos") or []:
                try:
                    box["question_nos"].add(int(qno))
                except Exception:
                    pass
            box["total_score"] += float(kp.get("total_score") or 0) * weight
            box["score"] += float(kp.get("score") or 0) * weight
            box["lost_score"] += float(kp.get("lost_score") or 0) * weight

    modules: List[Dict[str, Any]] = []
    for box in module_map.values():
        total = round(float(box.get("total_score") or 0), 2)
        score = round(float(box.get("score") or 0), 2)
        lost = round(float(box.get("lost_score") or 0), 2)
        rate = _stage_rate(score, total)
        question_nos = sorted(box.get("question_nos") or [])
        modules.append(
            {
                **box,
                "knowledge_ids": sorted(box.get("knowledge_ids") or []),
                "weak_knowledge_ids": sorted(box.get("weak_knowledge_ids") or []),
                "knowledge_count": len(box.get("weak_knowledge_ids") or []),
                "weak_knowledge_names": list(box.get("weak_knowledge_names") or [])[:12],
                "question_nos": question_nos,
                "question_count": len(question_nos),
                "total_score": total,
                "score": score,
                "lost_score": lost,
                "score_rate": rate,
                "status": _stage_status(rate),
            }
        )

    modules.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )
    return modules


def _remedial_module_kp_ids(
    conn: sqlite3.Connection,
    subject_id: int,
    module: Dict[str, Any],
) -> List[int]:
    """优先取模块对应第一层子节下的全部知识点，兜底取薄弱知识点本身。"""
    section_id = int(module.get("section_id") or 0)
    kp_ids: List[int] = []
    if section_id > 0:
        try:
            kp_ids = _section_kps(conn, section_id)
        except Exception:
            kp_ids = []
    if not kp_ids:
        kp_ids = [int(v) for v in module.get("weak_knowledge_ids") or [] if v]
    return sorted({int(v) for v in kp_ids if v})


def _remedial_candidate_rows_for_kps(
    conn: sqlite3.Connection,
    subject_id: int,
    kp_ids: Sequence[int],
    practiced: Set[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """读取一组知识点的候选题，并排除学生已做过题。"""
    candidate_matrix = _remedial_candidate_matrix_for_kps(conn, subject_id, kp_ids)
    return _remedial_candidate_rows_from_matrix(kp_ids, candidate_matrix, practiced)


def _remedial_candidate_matrix_for_kps(
    conn: sqlite3.Connection,
    subject_id: int,
    kp_ids: Sequence[int],
) -> Dict[int, Dict[str, Dict[str, Any]]]:
    """批量读取知识点到正式题的映射。

    补差预览通常同时覆盖几十个薄弱模块。旧实现按模块执行一条带
    GROUP BY 的大表查询，真实题库上会形成明显的 N+1。这里改为先按
    知识点批量加载关系，再由各模块在内存中切片。矩阵不包含任何学生
    状态，可安全地在同一次批量预览中复用。
    """
    ids = sorted({int(v) for v in kp_ids if v})
    candidate_matrix: Dict[int, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    if not ids:
        return candidate_matrix

    for chunk in _chunked(ids, 500):
        placeholders = ",".join("?" for _ in chunk)
        if isinstance(conn, PostgresConnection):
            # A question commonly maps to several of the requested KPs. Return
            # one row per formal question and aggregate its KP hits in Postgres,
            # instead of transferring one Python row per relationship.
            rows = conn.execute(
                f"""
                SELECT
                    ARRAY_AGG(DISTINCT qkp.knowledge_point_id) AS kp_ids,
                    q.qid AS qid,
                    q.canonical_paper_id AS paper_id,
                    COALESCE(cpq.question_no, CAST(cpq.question_order AS TEXT), '') AS question_no,
                    COALESCE(cpq.question_order, 9999) AS question_order,
                    COALESCE(cpq.question_type, '') AS question_type,
                    '' AS difficulty,
                    COALESCE(cpq.source_json_path, '') AS source_json_path,
                    COALESCE(q.canonical_source_qid, '') AS canonical_source_qid,
                    COALESCE(p.json_path, '') AS paper_json_path
                FROM question_bank_question_knowledge_points qkp
                JOIN question_bank_questions q
                  ON q.id = qkp.question_id
                 AND q.status = 'active'
                 AND COALESCE(q.canonical_paper_id, '') <> ''
                 AND COALESCE(q.canonical_source_qid, '') <> ''
                JOIN question_bank_paper_questions cpq
                  ON cpq.question_id = q.id
                 AND cpq.paper_id = q.canonical_paper_id
                JOIN question_bank_papers p
                  ON p.paper_id = q.canonical_paper_id
                WHERE qkp.knowledge_point_id IN ({placeholders})
                  AND p.subject_id = ?
                GROUP BY
                    q.id, q.qid, q.canonical_paper_id,
                    cpq.question_no, cpq.question_order, cpq.question_type,
                    cpq.source_json_path, q.canonical_source_qid, p.json_path
                """,
                (*tuple(chunk), subject_id),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT
                    qkp.knowledge_point_id AS kp_id,
                    q.qid AS qid,
                    q.canonical_paper_id AS paper_id,
                    COALESCE(cpq.question_no, CAST(cpq.question_order AS TEXT), '') AS question_no,
                    COALESCE(cpq.question_order, 9999) AS question_order,
                    COALESCE(cpq.question_type, '') AS question_type,
                    '' AS difficulty,
                    COALESCE(cpq.source_json_path, '') AS source_json_path,
                    COALESCE(q.canonical_source_qid, '') AS canonical_source_qid,
                    COALESCE(p.json_path, '') AS paper_json_path
                FROM question_bank_question_knowledge_points qkp
                JOIN question_bank_questions q
                  ON q.id = qkp.question_id
                 AND q.status = 'active'
                 AND COALESCE(q.canonical_paper_id, '') <> ''
                 AND COALESCE(q.canonical_source_qid, '') <> ''
                JOIN question_bank_paper_questions cpq
                  ON cpq.question_id = q.id
                 AND cpq.paper_id = q.canonical_paper_id
                JOIN question_bank_papers p
                  ON p.paper_id = q.canonical_paper_id
                WHERE qkp.knowledge_point_id IN ({placeholders})
                  AND p.subject_id = ?
                """,
                (*tuple(chunk), subject_id),
            ).fetchall()
        for row in rows:
            qid = _leading_qid(row["qid"])
            if not qid:
                continue
            raw_kp_ids = _remedial_row_value(row, "kp_ids", None)
            if isinstance(raw_kp_ids, (list, tuple)):
                row_kp_ids = sorted({_as_int(value) for value in raw_kp_ids if _as_int(value)})
            else:
                kp_id = _as_int(_remedial_row_value(row, "kp_id"))
                row_kp_ids = [kp_id] if kp_id else []
            # A few isolated unit tests use a minimal fake row. Preserve their
            # single-KP compatibility while real queries always return kp_id.
            if not row_kp_ids and len(chunk) == 1:
                row_kp_ids = [int(chunk[0])]
            if not row_kp_ids:
                continue
            question_order = int(_remedial_row_value(row, "question_order", 9999) or 9999)
            raw_question_type = str(_remedial_row_value(row, "question_type"))
            item = {
                "qid": qid,
                "paper_id": str(_remedial_row_value(row, "paper_id")),
                "question_no": str(_remedial_row_value(row, "question_no")),
                "question_order": question_order,
                "question_type": normalize_question_type(raw_question_type),
                "raw_question_type": raw_question_type,
                "difficulty": _remedial_row_value(row, "difficulty"),
                "_source_json_path": str(_remedial_row_value(row, "source_json_path")),
                "_canonical_source_qid": str(_remedial_row_value(row, "canonical_source_qid")),
                "_paper_json_path": str(_remedial_row_value(row, "paper_json_path")),
            }
            for kp_id in row_kp_ids:
                previous = candidate_matrix[kp_id].get(qid)
                if previous is not None and int(previous.get("question_order") or 9999) <= question_order:
                    continue
                candidate_matrix[kp_id][qid] = item
    return candidate_matrix


def _remedial_candidate_rows_from_matrix(
    kp_ids: Sequence[int],
    candidate_matrix: Dict[int, Dict[str, Dict[str, Any]]],
    practiced: Set[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """从共享矩阵重建一个模块的命中数和命中知识点。"""
    by_qid: Dict[str, Dict[str, Any]] = {}
    for kp_id in sorted({int(v) for v in kp_ids if v}):
        for qid, base in candidate_matrix.get(kp_id, {}).items():
            item = by_qid.get(qid)
            if item is None:
                item = dict(base)
                item["hit_kp_ids"] = []
                by_qid[qid] = item
            item["hit_kp_ids"].append(kp_id)

    candidates: List[Dict[str, Any]] = []
    for qid, item in by_qid.items():
        hit_kp_ids = sorted(set(int(v) for v in item.get("hit_kp_ids") or [] if v))
        item["hit_kp_ids"] = hit_kp_ids
        item["hit_count"] = len(hit_kp_ids)
        item["_practiced"] = qid in practiced
        if qid not in practiced:
            candidates.append(item)
    return candidates, len(by_qid)


def _remedial_candidate_primary_kp(item: Dict[str, Any]) -> int:
    ids = item.get("hit_kp_ids") or []
    try:
        return int(ids[0]) if ids else 0
    except Exception:
        return 0


def _remedial_diverse_candidates(
    candidates: Sequence[Dict[str, Any]],
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    候选题多样性排序。

    第一版不依赖向量库，先用规则降低相似题扎堆：
    1. 尽量跨试卷来源；
    2. 尽量跨题型；
    3. 尽量跨难度；
    4. 尽量跨命中的叶子知识点。

    如果以后接入 embedding / 相似题检索，可以在这里替换为 MMR 选题。
    """
    emit_limit = len(candidates) if limit is None else max(0, min(int(limit), len(candidates)))
    if emit_limit <= 0:
        return []

    grouped: Dict[Tuple[str, str, str, int], List[Dict[str, Any]]] = defaultdict(list)
    for raw in candidates:
        item = dict(raw)
        key = (
            str(item.get("paper_id") or "unknown"),
            str(item.get("question_type") or "未分类"),
            str(item.get("difficulty") or "未标难度"),
            _remedial_candidate_primary_kp(item),
        )
        grouped[key].append(item)

    def candidate_order(item: Dict[str, Any]) -> Tuple[int, int, int]:
        return (
            -int(item.get("hit_count") or 0),
            int(item.get("question_order") or 9999),
            int(item["qid"]) if str(item.get("qid") or "").isdigit() else 0,
        )

    for key, arr in grouped.items():
        # No bucket can contribute more than the requested prefix. For preview
        # generation this replaces large full sorts with O(n log k) selection,
        # while preserving the exact first-k ordering consumed below.
        if len(arr) > emit_limit:
            grouped[key] = heapq.nsmallest(emit_limit, arr, key=candidate_order)
        else:
            arr.sort(key=candidate_order)

    # The legacy implementation rebuilt and sorted every active bucket key for
    # every emitted question, then used list.pop(0). With large modules that is
    # close to quadratic work. Keep the exact same ordering semantics with:
    #   1. one heap ordered by the legacy within-rank priority (-size, key);
    #   2. deques for O(1) removal from a chosen bucket;
    #   3. a short heap scan to find the best diversity rank for the current
    #      previous paper/type/knowledge point.
    buckets = {key: deque(items) for key, items in grouped.items()}
    bucket_heap = [(-len(items), key) for key, items in buckets.items()]
    heapq.heapify(bucket_heap)
    out: List[Dict[str, Any]] = []
    last_paper = ""
    last_type = ""
    last_kp = 0

    while bucket_heap and len(out) < emit_limit:
        held: List[Tuple[int, Tuple[str, str, str, int]]] = []
        first_by_rank: Dict[
            Tuple[bool, bool, bool],
            Tuple[int, Tuple[str, str, str, int]],
        ] = {}
        selected_entry: Optional[Tuple[int, Tuple[str, str, str, int]]] = None

        # Heap order already matches the final legacy tie-break (-size, key).
        # The first entry seen for a diversity rank is therefore that rank's
        # exact winner. Rank (False, False, False) is globally best, so scanning
        # can stop as soon as it appears.
        while bucket_heap:
            entry = heapq.heappop(bucket_heap)
            negative_size, key = entry
            bucket = buckets.get(key)
            if not bucket or -negative_size != len(bucket):
                continue
            held.append(entry)
            rank = (
                key[0] == last_paper,
                key[1] == last_type,
                key[3] == last_kp and key[3] != 0,
            )
            first_by_rank.setdefault(rank, entry)
            if rank == (False, False, False):
                selected_entry = entry
                break

        if selected_entry is None:
            if not first_by_rank:
                break
            selected_entry = first_by_rank[min(first_by_rank)]

        for entry in held:
            if entry != selected_entry:
                heapq.heappush(bucket_heap, entry)

        key = selected_entry[1]
        bucket = buckets[key]
        item = bucket.popleft()
        out.append(item)
        last_paper, last_type, _, last_kp = key
        if bucket:
            heapq.heappush(bucket_heap, (-len(bucket), key))
        else:
            buckets.pop(key, None)

    # Downstream personalization still scans the complete pool for the
    # student's wrong and structurally related questions. Only the prefix used
    # by normal mastery selection needs the expensive diversity ordering; keep
    # the untouched tail deterministic and available for those scans.
    if len(out) < len(candidates):
        for key in sorted(buckets):
            out.extend(buckets[key])

    return out


def _remedial_enrich_module_weights(
    modules: List[Dict[str, Any]],
    threshold: float,
) -> None:
    """
    同时考虑三类因素：
    1. 模块题库题量权重；
    2. 学生问题严重程度：掌握度缺口、失分占比、问题题量占比；
    3. 最终训练权重：学生问题权重 60% + 模块题库权重 40%。
    """
    if not modules:
        return

    threshold = _remedial_rate(threshold) or STAGE_TRAINING_THRESHOLD
    total_lost = sum(max(0.0, _remedial_float(m.get("lost_score"))) for m in modules)
    total_problem_questions = sum(max(0, int(m.get("question_count") or 0)) for m in modules)
    total_bank_questions = sum(max(0, int(m.get("candidate_count") or 0)) for m in modules)
    total_available_questions = sum(max(0, int(m.get("available_count") or 0)) for m in modules)

    raw_problem_total = 0.0
    for module in modules:
        rate = _remedial_rate(module.get("score_rate"))
        lost_score = max(0.0, _remedial_float(module.get("lost_score")))
        question_count = max(0, int(module.get("question_count") or 0))
        candidate_count = max(0, int(module.get("candidate_count") or 0))
        available_count = max(0, int(module.get("available_count") or 0))

        mastery_gap = max(0.0, threshold - rate) / max(threshold, 1e-6)
        lost_share = lost_score / total_lost if total_lost > 0 else 0.0
        problem_question_share = question_count / total_problem_questions if total_problem_questions > 0 else 0.0
        bank_weight = candidate_count / total_bank_questions if total_bank_questions > 0 else 0.0
        if bank_weight <= 0 and total_available_questions > 0:
            bank_weight = available_count / total_available_questions

        raw_problem_score = (
            0.45 * mastery_gap
            + 0.30 * lost_share
            + 0.25 * problem_question_share
        )
        module["mastery_gap"] = round(mastery_gap, 6)
        module["lost_score_share"] = round(lost_share, 6)
        module["problem_question_share"] = round(problem_question_share, 6)
        module["bank_weight"] = round(bank_weight, 6)
        module["raw_problem_score"] = round(raw_problem_score, 6)
        raw_problem_total += raw_problem_score

    if raw_problem_total <= 0:
        equal_problem = 1.0 / max(len(modules), 1)
        for module in modules:
            module["problem_weight"] = round(equal_problem, 6)
    else:
        for module in modules:
            module["problem_weight"] = round(float(module.get("raw_problem_score") or 0) / raw_problem_total, 6)

    raw_training_total = 0.0
    for module in modules:
        problem_weight = float(module.get("problem_weight") or 0)
        bank_weight = float(module.get("bank_weight") or 0)
        raw_training_weight = (
            REMEDIAL_STUDENT_PROBLEM_RATIO * problem_weight
            + REMEDIAL_BANK_WEIGHT_RATIO * bank_weight
        )
        module["raw_training_weight"] = round(raw_training_weight, 6)
        raw_training_total += raw_training_weight

    if raw_training_total <= 0:
        equal = 1.0 / max(len(modules), 1)
        for module in modules:
            module["training_weight"] = round(equal, 6)
    else:
        for module in modules:
            module["training_weight"] = round(float(module.get("raw_training_weight") or 0) / raw_training_total, 6)


def _remedial_module_priority_key(module: Dict[str, Any]) -> Tuple[float, float, float, float, str]:
    """越靠前表示越应该优先获得训练题量。"""
    return (
        -float(module.get("training_weight") or 0),
        -float(module.get("problem_weight") or 0),
        float(module.get("score_rate") or 0),
        -float(module.get("lost_score") or 0),
        str(module.get("section_path") or ""),
    )


def _remedial_filter_modules_by_scope(
    modules: Sequence[Dict[str, Any]],
    selected_node_uids: Sequence[Any],
    selected_book_ids: Sequence[Any],
) -> List[Dict[str, Any]]:
    """Limit teacher previews to the selected textbook tree nodes.

    Student requests do not send ``kp_uids`` and therefore keep the original
    full-report behavior.
    """
    if not selected_node_uids and not selected_book_ids:
        return list(modules)
    book_ids = {_as_int(value) for value in selected_book_ids}
    book_ids.discard(None)
    chapter_ids: Set[int] = set()
    section_ids: Set[int] = set()
    knowledge_ids: Set[int] = set()
    for raw_uid in selected_node_uids or []:
        text = str(raw_uid or "").strip()
        prefix, sep, raw_id = text.partition(":")
        value = _as_int(raw_id if sep else text)
        if not value:
            continue
        if prefix == "book":
            book_ids.add(value)
        elif prefix == "ch":
            chapter_ids.add(value)
        elif prefix == "sec":
            section_ids.add(value)
        elif not sep or prefix == "kp":
            knowledge_ids.add(value)

    def matches(module: Dict[str, Any]) -> bool:
        if _as_int(module.get("book_id")) in book_ids:
            if not selected_node_uids:
                return True
        if _as_int(module.get("chapter_id")) in chapter_ids:
            return True
        module_section_id = _as_int(module.get("section_id")) or _as_int(module.get("direct_child_section_id"))
        if module_section_id and any(_section_scope_contains(value, module_section_id) for value in section_ids):
            return True
        module_kps = {int(value) for value in module.get("knowledge_ids") or [] if _as_int(value)}
        return bool(module_kps & knowledge_ids)

    return [module for module in modules if matches(module)]


def _remedial_attach_module_kps(
    conn: Any,
    subject_id: int,
    modules: Sequence[Dict[str, Any]],
    cache_store: Dict[str, Any],
) -> Set[int]:
    """Attach module KP ids using the existing batch section resolver."""
    kp_cache = cache_store.setdefault("module_kps", {})
    pending_kp_modules: List[Tuple[Dict[str, Any], Tuple[Any, ...]]] = []
    all_kp_ids: Set[int] = set()
    for module in modules:
        kp_key = (
            subject_id,
            int(module.get("section_id") or 0),
            tuple(sorted(int(v) for v in module.get("weak_knowledge_ids") or [] if v)),
        )
        kp_ids = kp_cache.get(kp_key)
        if kp_ids is None:
            pending_kp_modules.append((module, kp_key))
            continue
        module["knowledge_ids"] = kp_ids
        all_kp_ids.update(int(value) for value in kp_ids if value)

    # Resolve every section in two catalog queries rather than running one
    # recursive knowledge-point query per weak module. The scalar helper stays
    # as a compatibility fallback for minimal test databases.
    batch_kps: Dict[int, List[int]] = {}
    batch_kps_loaded = False
    section_ids = sorted({
        int(module.get("section_id") or 0)
        for module, _ in pending_kp_modules
        if int(module.get("section_id") or 0) > 0
    })
    if section_ids:
        try:
            batch_kps = _section_kps_map(conn, subject_id, section_ids)
            batch_kps_loaded = True
        except Exception:
            batch_kps = {}

    for module, kp_key in pending_kp_modules:
        section_id = int(module.get("section_id") or 0)
        if batch_kps_loaded:
            kp_ids = list(batch_kps.get(section_id) or [])
            if not kp_ids:
                kp_ids = [int(value) for value in module.get("weak_knowledge_ids") or [] if value]
        else:
            kp_ids = _remedial_module_kp_ids(conn, subject_id, module)
        kp_ids = sorted({int(value) for value in kp_ids if value})
        kp_cache[kp_key] = kp_ids
        module["knowledge_ids"] = kp_ids
        all_kp_ids.update(kp_ids)
    return all_kp_ids


def _remedial_prepare_modules(
    conn: sqlite3.Connection,
    subject_id: int,
    report_data: Dict[str, Any],
    threshold: float,
    excluded_qids: Set[str],
    batch_cache: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    modules = _remedial_build_weak_modules(report_data, threshold)
    cache_store = batch_cache if batch_cache is not None else {}
    all_kp_ids = _remedial_attach_module_kps(conn, subject_id, modules, cache_store)

    candidate_cache = cache_store.setdefault("candidate_matrix", {})
    subject_matrix = candidate_cache.setdefault(int(subject_id), {})
    missing_kp_ids = sorted(kp_id for kp_id in all_kp_ids if kp_id not in subject_matrix)
    if missing_kp_ids:
        loaded = _remedial_candidate_matrix_for_kps(conn, subject_id, missing_kp_ids)
        # Record empty knowledge points as loaded too, otherwise a batch preview
        # would query the same no-candidate KP once for every student.
        for kp_id in missing_kp_ids:
            subject_matrix[kp_id] = loaded.get(kp_id, {})

    for module in modules:
        kp_ids = module.get("knowledge_ids") or []
        candidates, total_count = _remedial_candidate_rows_from_matrix(
            kp_ids,
            subject_matrix,
            excluded_qids,
        )
        module["candidates"] = candidates
        module["candidate_count"] = int(total_count)
        module["available_count"] = len(candidates)
        module["candidate_qids"] = [str(item.get("qid")) for item in candidates]
    modules = [m for m in modules if int(m.get("available_count") or 0) > 0]
    _remedial_enrich_module_weights(modules, threshold)
    modules.sort(key=_remedial_module_priority_key)
    return modules


def _remedial_postgres_module_arrays(
    modules: Sequence[Dict[str, Any]],
) -> Tuple[List[int], List[int]]:
    module_indexes: List[int] = []
    knowledge_ids: List[int] = []
    for module_index, module in enumerate(modules):
        for knowledge_id in sorted({int(value) for value in module.get("knowledge_ids") or [] if value}):
            module_indexes.append(module_index)
            knowledge_ids.append(knowledge_id)
    return module_indexes, knowledge_ids


def _remedial_prepare_postgres_module_counts(
    conn: PostgresConnection,
    subject_id: int,
    report_data: Dict[str, Any],
    threshold: float,
    excluded_qids: Set[str],
) -> List[Dict[str, Any]]:
    """Prepare weak modules without materializing every candidate row.

    PostgreSQL performs the distinct candidate aggregation. Python receives
    one count row per module, instead of tens of thousands of KP/question
    relationship rows that will never be selected.
    """
    modules = _remedial_build_weak_modules(report_data, threshold)
    _remedial_attach_module_kps(conn, subject_id, modules, {})
    module_indexes, knowledge_ids = _remedial_postgres_module_arrays(modules)
    if not module_indexes:
        return []

    normalized_qid = "COALESCE(substring(CAST(q.qid AS TEXT) FROM '^([0-9]+)'), CAST(q.qid AS TEXT))"
    rows = conn.execute(
        f"""
        WITH module_kps(module_index, knowledge_point_id) AS (
            SELECT * FROM UNNEST(?::integer[], ?::bigint[])
        ),
        excluded(qid) AS (
            SELECT UNNEST(?::text[])
        ),
        module_candidates AS (
            SELECT DISTINCT mk.module_index, {normalized_qid} AS qid
            FROM module_kps mk
            JOIN question_bank_question_knowledge_points qkp
              ON qkp.knowledge_point_id = mk.knowledge_point_id
            JOIN question_bank_questions q
              ON q.id = qkp.question_id
             AND q.status = 'active'
             AND COALESCE(CAST(q.canonical_paper_id AS TEXT), '') <> ''
             AND COALESCE(CAST(q.canonical_source_qid AS TEXT), '') <> ''
            JOIN question_bank_paper_questions cpq
              ON cpq.question_id = q.id
             AND cpq.paper_id = q.canonical_paper_id
            JOIN question_bank_papers p
              ON p.paper_id = q.canonical_paper_id
            WHERE p.subject_id = ?
        )
        SELECT
            mc.module_index,
            COUNT(*) AS candidate_count,
            COUNT(*) FILTER (WHERE excluded.qid IS NULL) AS available_count
        FROM module_candidates mc
        LEFT JOIN excluded ON excluded.qid = mc.qid
        GROUP BY mc.module_index
        """,
        (module_indexes, knowledge_ids, sorted(excluded_qids), subject_id),
    ).fetchall()
    counts = {
        int(row["module_index"]): (
            int(row["candidate_count"] or 0),
            int(row["available_count"] or 0),
        )
        for row in rows
    }
    for module_index, module in enumerate(modules):
        candidate_count, available_count = counts.get(module_index, (0, 0))
        module["candidates"] = []
        module["candidate_qids"] = []
        module["candidate_count"] = candidate_count
        module["available_count"] = available_count

    modules = [module for module in modules if int(module.get("available_count") or 0) > 0]
    _remedial_enrich_module_weights(modules, threshold)
    modules.sort(key=_remedial_module_priority_key)
    return modules


def _remedial_load_postgres_bounded_candidates(
    conn: PostgresConnection,
    subject_id: int,
    modules: Sequence[Dict[str, Any]],
    excluded_qids: Set[str],
    wrong_qids: Set[str],
    total_slots: int,
) -> None:
    """Load only the candidate reserve that can influence final selection."""
    module_indexes, knowledge_ids = _remedial_postgres_module_arrays(modules)
    if not module_indexes:
        return

    limit_indexes = list(range(len(modules)))
    row_limits = [
        max(1, int(module.get("allocated_count") or 0) + max(0, int(total_slots or 0)))
        for module in modules
    ]
    normalized_qid = "COALESCE(substring(CAST(q.qid AS TEXT) FROM '^([0-9]+)'), CAST(q.qid AS TEXT))"
    rows = conn.execute(
        f"""
        WITH module_kps(module_index, knowledge_point_id) AS (
            SELECT * FROM UNNEST(?::integer[], ?::bigint[])
        ),
        module_limits(module_index, row_limit) AS (
            SELECT * FROM UNNEST(?::integer[], ?::integer[])
        ),
        excluded(qid) AS (
            SELECT UNNEST(?::text[])
        ),
        wrong(qid) AS (
            SELECT UNNEST(?::text[])
        ),
        candidate_hits AS (
            SELECT
                mk.module_index,
                mk.knowledge_point_id AS kp_id,
                {normalized_qid} AS qid,
                CAST(q.canonical_paper_id AS TEXT) AS paper_id,
                COALESCE(cpq.question_no, CAST(cpq.question_order AS TEXT), '') AS question_no,
                COALESCE(cpq.question_order, 9999) AS question_order,
                COALESCE(cpq.question_type, '') AS question_type,
                '' AS difficulty,
                COALESCE(cpq.source_json_path, '') AS source_json_path,
                COALESCE(CAST(q.canonical_source_qid AS TEXT), '') AS canonical_source_qid,
                COALESCE(p.json_path, '') AS paper_json_path,
                CASE WHEN wrong.qid IS NULL THEN 0 ELSE 1 END AS is_wrong
            FROM module_kps mk
            JOIN question_bank_question_knowledge_points qkp
              ON qkp.knowledge_point_id = mk.knowledge_point_id
            JOIN question_bank_questions q
              ON q.id = qkp.question_id
             AND q.status = 'active'
             AND COALESCE(CAST(q.canonical_paper_id AS TEXT), '') <> ''
             AND COALESCE(CAST(q.canonical_source_qid AS TEXT), '') <> ''
            JOIN question_bank_paper_questions cpq
              ON cpq.question_id = q.id
             AND cpq.paper_id = q.canonical_paper_id
            JOIN question_bank_papers p
              ON p.paper_id = q.canonical_paper_id
            LEFT JOIN excluded ON excluded.qid = {normalized_qid}
            LEFT JOIN wrong ON wrong.qid = {normalized_qid}
            WHERE p.subject_id = ?
              AND excluded.qid IS NULL
        ),
        candidate_groups AS (
            SELECT
                module_index,
                qid,
                COUNT(DISTINCT kp_id) AS hit_count,
                MIN(kp_id) AS primary_kp,
                MIN(paper_id) AS paper_id,
                MIN(question_no) AS question_no,
                MIN(question_order) AS question_order,
                MAX(question_type) AS question_type,
                MAX(difficulty) AS difficulty,
                MAX(source_json_path) AS source_json_path,
                MAX(canonical_source_qid) AS canonical_source_qid,
                MAX(paper_json_path) AS paper_json_path,
                MAX(is_wrong) AS is_wrong
            FROM candidate_hits
            GROUP BY module_index, qid
        ),
        bucketed AS (
            SELECT
                candidate_groups.*,
                ROW_NUMBER() OVER (
                    PARTITION BY module_index, paper_id, question_type, difficulty, primary_kp
                    ORDER BY hit_count DESC, question_order, qid
                ) AS bucket_rank
            FROM candidate_groups
        ),
        ranked AS (
            SELECT
                bucketed.*,
                ROW_NUMBER() OVER (
                    PARTITION BY module_index
                    ORDER BY is_wrong DESC, bucket_rank, question_order, qid
                ) AS candidate_rank
            FROM bucketed
        ),
        limited AS (
            SELECT ranked.*
            FROM ranked
            JOIN module_limits USING (module_index)
            WHERE ranked.candidate_rank <= module_limits.row_limit
               OR ranked.is_wrong = 1
        ),
        distinct_hits AS (
            SELECT DISTINCT module_index, qid, kp_id
            FROM candidate_hits
        )
        SELECT limited.*, distinct_hits.kp_id
        FROM limited
        JOIN distinct_hits USING (module_index, qid)
        ORDER BY limited.module_index, limited.candidate_rank, distinct_hits.kp_id
        """,
        (
            module_indexes,
            knowledge_ids,
            limit_indexes,
            row_limits,
            sorted(excluded_qids),
            sorted(wrong_qids),
            subject_id,
        ),
    ).fetchall()

    candidates_by_module: Dict[int, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        module_index = int(row["module_index"])
        qid = str(row["qid"] or "").strip()
        if not qid:
            continue
        item = candidates_by_module[module_index].get(qid)
        if item is None:
            raw_question_type = str(row["question_type"] or "")
            item = {
                "qid": qid,
                "paper_id": str(row["paper_id"] or ""),
                "question_no": str(row["question_no"] or ""),
                "question_order": int(row["question_order"] or 9999),
                "question_type": normalize_question_type(raw_question_type),
                "raw_question_type": raw_question_type,
                "difficulty": str(row["difficulty"] or ""),
                "hit_count": int(row["hit_count"] or 0),
                "hit_kp_ids": [],
                "_source_json_path": str(row["source_json_path"] or ""),
                "_canonical_source_qid": str(row["canonical_source_qid"] or ""),
                "_paper_json_path": str(row["paper_json_path"] or ""),
            }
            candidates_by_module[module_index][qid] = item
        kp_id = _as_int(row["kp_id"])
        if kp_id:
            item["hit_kp_ids"].append(kp_id)

    for module_index, module in enumerate(modules):
        candidates = list(candidates_by_module.get(module_index, {}).values())
        for item in candidates:
            item["hit_kp_ids"] = sorted(set(item.get("hit_kp_ids") or []))
            item["hit_count"] = len(item["hit_kp_ids"])
        module["candidates"] = candidates
        module["candidate_qids"] = [str(item.get("qid") or "") for item in candidates]


def _remedial_prioritize_allocated_candidates(
    modules: Sequence[Dict[str, Any]],
    total_slots: int,
) -> None:
    """Diversity-order only the prefix that can affect final paper selection.

    At most ``total_slots`` qids can already be reserved by other modules. A
    prefix of ``allocated_count + total_slots`` therefore guarantees enough
    ordered fallback candidates whenever the complete pool can satisfy the
    allocation, while avoiding full ordering of thousands of unused rows.
    """
    total_slots = max(0, int(total_slots or 0))
    for module in modules:
        allocation = max(0, int(module.get("allocated_count") or 0))
        candidates = list(module.get("candidates") or [])
        if allocation <= 0 or not candidates:
            continue
        ordered_prefix_size = min(len(candidates), allocation + total_slots)
        ordered = _remedial_diverse_candidates(candidates, limit=ordered_prefix_size)
        module["candidates"] = ordered
        module["candidate_qids"] = [str(item.get("qid") or "") for item in ordered]


def _remedial_bound_allocated_candidate_pools(
    modules: Sequence[Dict[str, Any]],
    total_slots: int,
) -> None:
    """Discard candidate tails that cannot affect this generation run.

    Personalization runs first so wrong questions and their strongest related
    questions are already at the front. A module then needs its allocation plus
    at most ``total_slots`` fallbacks for qids consumed by earlier modules.
    """
    reserve = max(0, int(total_slots or 0))
    for module in modules:
        candidates = module.get("candidates") or []
        allocation = max(0, int(module.get("allocated_count") or 0))
        keep = min(len(candidates), allocation + reserve)
        if keep < len(candidates):
            module["candidates"] = candidates[:keep]


def _remedial_allocate_module_slots(
    modules: List[Dict[str, Any]],
    total_slots: int,
    min_questions_per_module: int,
) -> None:
    """
    题量分配规则：
    1. 每个进入本周期的薄弱模块先给保底题量；
    2. 如果总题量不足，按训练权重保留更重要/更薄弱的模块；
    3. 剩余题量按 training_weight 分配，training_weight 已经同时结合
       学生问题严重程度和模块题库题量权重。
    """
    for module in modules:
        module["allocated_count"] = 0
    if not modules or total_slots <= 0:
        return

    min_questions_per_module = max(1, int(min_questions_per_module or REMEDIAL_MIN_QUESTIONS_PER_MODULE))
    available_modules = [m for m in modules if int(m.get("available_count") or 0) > 0]
    if not available_modules:
        return

    # 先保证每个薄弱模块至少有基础训练题量。
    for module in available_modules:
        base = min(min_questions_per_module, int(module.get("available_count") or 0))
        module["allocated_count"] = base

    used = sum(int(m.get("allocated_count") or 0) for m in available_modules)

    # 如果总槽位不足以覆盖最低题量，只保留优先级最高的模块。
    if used > total_slots:
        for module in available_modules:
            module["allocated_count"] = 0
        remaining = total_slots
        for module in sorted(available_modules, key=_remedial_module_priority_key):
            if remaining <= 0:
                break
            take = min(min_questions_per_module, int(module.get("available_count") or 0), remaining)
            module["allocated_count"] = take
            remaining -= take
        return

    left = max(0, total_slots - used)
    while left > 0:
        eligible = [
            m for m in available_modules
            if int(m.get("allocated_count") or 0) < int(m.get("available_count") or 0)
        ]
        if not eligible:
            break

        total_weight = sum(max(0.000001, float(m.get("training_weight") or 0)) for m in eligible)
        assigned = 0
        remainders: List[Tuple[float, Dict[str, Any]]] = []

        for module in eligible:
            cap = int(module.get("available_count") or 0) - int(module.get("allocated_count") or 0)
            if cap <= 0:
                continue
            weight = max(0.000001, float(module.get("training_weight") or 0))
            raw = left * weight / max(total_weight, 0.000001)
            extra = min(cap, int(math.floor(raw)))
            if extra > 0:
                module["allocated_count"] = int(module.get("allocated_count") or 0) + extra
                left -= extra
                assigned += extra
            remainders.append((raw - math.floor(raw), module))

        if left <= 0:
            break

        # 最大余数法补齐。若 floor 全为 0，也能每轮至少分配 1 题，避免死循环。
        remainders.sort(
            key=lambda pair: (
                -pair[0],
                _remedial_module_priority_key(pair[1]),
            )
        )
        for _, module in remainders:
            if left <= 0:
                break
            if int(module.get("allocated_count") or 0) >= int(module.get("available_count") or 0):
                continue
            module["allocated_count"] = int(module.get("allocated_count") or 0) + 1
            left -= 1
            assigned += 1

        if assigned <= 0:
            break


def _remedial_candidate_matches_type(candidate: Dict[str, Any], target_type: Optional[str]) -> bool:
    if not target_type or target_type == "未限定":
        return True
    return normalize_question_type(candidate.get("question_type")) == normalize_question_type(target_type)


def _remedial_module_has_type(module: Dict[str, Any], seen_qids: Set[str], target_type: Optional[str]) -> bool:
    for candidate in module.get("candidates") or []:
        qid = str(candidate.get("qid") or "")
        if not qid or qid in seen_qids:
            continue
        if candidate.get("selection_source") in {"mistake", "similar"}:
            return True
        if _remedial_candidate_matches_type(candidate, target_type):
            return True
    return False


def _remedial_pop_question(
    module: Dict[str, Any],
    seen_qids: Set[str],
    target_type: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    candidates = module.get("candidates") or []
    passes = [
        lambda candidate: candidate.get("selection_source") == "mistake" and _remedial_candidate_matches_type(candidate, target_type),
        lambda candidate: candidate.get("selection_source") == "mistake",
        lambda candidate: candidate.get("selection_source") == "similar" and _remedial_candidate_matches_type(candidate, target_type),
        lambda candidate: candidate.get("selection_source") == "similar",
        lambda candidate: _remedial_candidate_matches_type(candidate, target_type),
    ]
    for accepts in passes:
        for idx, candidate in enumerate(candidates):
            qid = str(candidate.get("qid") or "")
            if not qid or qid in seen_qids or not accepts(candidate):
                continue
            candidates.pop(idx)
            seen_qids.add(qid)
            qtype = normalize_question_type(candidate.get("question_type") or candidate.get("raw_question_type") or "")
            return {
            "qid": qid,
            "question_type": qtype,
            "raw_question_type": candidate.get("raw_question_type") or candidate.get("question_type") or "",
            "paper_id": candidate.get("paper_id") or "",
            "question_no": candidate.get("question_no") or "",
            "module_key": module.get("module_key"),
            "module_name": module.get("section_name"),
            "module_path": module.get("section_path"),
            "book_id": module.get("book_id"),
            "book_name": module.get("book_name"),
            "chapter_id": module.get("chapter_id"),
            "chapter_name": module.get("chapter_name"),
            "section_id": module.get("section_id"),
            "weak_knowledge_ids": module.get("weak_knowledge_ids") or [],
            "weak_knowledge_names": module.get("weak_knowledge_names") or [],
            "selection_source": candidate.get("selection_source") or "mastery",
            "anchor_wrong_qid": candidate.get("anchor_wrong_qid") or "",
            "question_order": candidate.get("question_order") or 9999,
            "_source_json_path": candidate.get("_source_json_path") or "",
            "_canonical_source_qid": candidate.get("_canonical_source_qid") or "",
            "_paper_json_path": candidate.get("_paper_json_path") or "",
            }
    return None


def _remedial_build_papers(
    modules: List[Dict[str, Any]],
    paper_count: int,
    questions_per_paper: int,
    *,
    max_same_chapter_per_paper: int = REMEDIAL_MAX_SAME_CHAPTER_PER_PAPER,
    max_same_module_per_paper: int = REMEDIAL_MAX_SAME_MODULE_PER_PAPER,
    min_modules_per_paper: int = REMEDIAL_MIN_MODULES_PER_PAPER,
    question_type_sequence: Optional[Sequence[str]] = None,
    paper_format: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    按地区卷型生成每日训练卷。

    约束顺序：
    1. 先满足地区题型结构与题目排列顺序；
    2. 再尽量满足同章、同模块混排控制；
    3. 再按模块训练权重分配题量；
    4. 若某题型题库不足，才兜底补其他题型，并在 format_ok 中标记。
    """
    questions_per_paper = max(1, int(questions_per_paper or REMEDIAL_DEFAULT_QUESTIONS_PER_PAPER))
    paper_count = max(1, int(paper_count or REMEDIAL_DEFAULT_PAPER_COUNT))
    total_slots = max(0, paper_count * questions_per_paper)

    max_same_chapter_per_paper = max(1, min(questions_per_paper, int(max_same_chapter_per_paper or REMEDIAL_MAX_SAME_CHAPTER_PER_PAPER)))
    max_same_module_per_paper = max(1, min(questions_per_paper, int(max_same_module_per_paper or REMEDIAL_MAX_SAME_MODULE_PER_PAPER)))
    min_modules_per_paper = max(1, min(questions_per_paper, int(min_modules_per_paper or REMEDIAL_MIN_MODULES_PER_PAPER)))

    if question_type_sequence:
        per_paper_type_sequence = [normalize_question_type(item) for item in question_type_sequence][:questions_per_paper]
    else:
        per_paper_type_sequence = ["未限定"] * questions_per_paper
    if len(per_paper_type_sequence) < questions_per_paper:
        per_paper_type_sequence.extend(["未限定"] * (questions_per_paper - len(per_paper_type_sequence)))

    remaining_by_key = {str(m.get("module_key")): int(m.get("allocated_count") or 0) for m in modules}
    module_by_key = {str(m.get("module_key")): m for m in modules}
    seen_qids: Set[str] = set()
    papers: List[Dict[str, Any]] = []

    def available_modules(target_type: Optional[str] = None, *, require_remaining: bool = True) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for key, module in module_by_key.items():
            if require_remaining and int(remaining_by_key.get(key, 0)) <= 0:
                continue
            if target_type and target_type != "未限定" and not _remedial_module_has_type(module, seen_qids, target_type):
                continue
            elif not target_type and not _remedial_module_has_type(module, seen_qids, None):
                continue
            out.append(module)
        return out

    def choose_module(
        target_type: Optional[str],
        module_counts: Dict[str, int],
        chapter_counts: Dict[int, int],
        last_chapter: Optional[int],
        slots_left_in_paper: int,
        *,
        require_remaining: bool = True,
        relax_mix: bool = False,
    ) -> Optional[Dict[str, Any]]:
        available = available_modules(target_type, require_remaining=require_remaining)
        if not available:
            return None

        used_keys = {key for key, count in module_counts.items() if count > 0}
        unused_available = [m for m in available if str(m.get("module_key")) not in used_keys]
        possible_module_count = len(used_keys | {str(m.get("module_key")) for m in available})
        target_min_modules = min(min_modules_per_paper, possible_module_count)
        need_new_modules = max(0, target_min_modules - len(used_keys))

        pool = available
        if need_new_modules > 0 and unused_available and slots_left_in_paper <= need_new_modules + 1:
            pool = unused_available

        if not relax_mix:
            constrained = [
                m for m in pool
                if module_counts.get(str(m.get("module_key")), 0) < max_same_module_per_paper
                and chapter_counts.get(int(m.get("chapter_id") or 0), 0) < max_same_chapter_per_paper
            ]
            if constrained:
                pool = constrained

        if need_new_modules > 0:
            unused_constrained = [m for m in pool if str(m.get("module_key")) not in used_keys]
            if unused_constrained:
                pool = unused_constrained

        non_same_chapter = [m for m in pool if int(m.get("chapter_id") or 0) != int(last_chapter or -1)]
        if non_same_chapter:
            pool = non_same_chapter

        def sort_key(m: Dict[str, Any]) -> Tuple[int, int, float, int, float, float, str]:
            key = str(m.get("module_key"))
            chapter_id = int(m.get("chapter_id") or 0)
            return (
                module_counts.get(key, 0),
                chapter_counts.get(chapter_id, 0),
                -float(remaining_by_key.get(key, 0)),
                -int(m.get("available_count") or 0),
                -float(m.get("training_weight") or 0),
                float(m.get("score_rate") or 0),
                str(m.get("section_path") or ""),
            )

        pool.sort(key=sort_key)
        return pool[0] if pool else None

    global_picked = 0
    for paper_index in range(1, paper_count + 1):
        selected: List[Dict[str, Any]] = []
        module_counts: Dict[str, int] = defaultdict(int)
        chapter_counts: Dict[int, int] = defaultdict(int)
        last_chapter: Optional[int] = None

        for target_type in per_paper_type_sequence:
            if global_picked >= total_slots:
                break

            picked_item: Optional[Dict[str, Any]] = None
            picked_module: Optional[Dict[str, Any]] = None

            # 1. 严格题型 + 模块剩余配额 + 混排约束。
            for require_remaining, relax_mix, wanted_type in [
                (True, False, target_type),
                (True, True, target_type),
                (False, True, target_type),
                (False, True, None),
            ]:
                module = choose_module(
                    wanted_type,
                    module_counts,
                    chapter_counts,
                    last_chapter,
                    questions_per_paper - len(selected),
                    require_remaining=require_remaining,
                    relax_mix=relax_mix,
                )
                if not module:
                    continue
                item = _remedial_pop_question(module, seen_qids, wanted_type)
                if not item:
                    if require_remaining:
                        remaining_by_key[str(module.get("module_key"))] = 0
                    continue
                picked_item = item
                picked_module = module
                break

            if picked_item is None or picked_module is None:
                break

            key = str(picked_module.get("module_key"))
            if remaining_by_key.get(key, 0) > 0:
                remaining_by_key[key] = max(0, int(remaining_by_key.get(key, 0)) - 1)
            selected.append(picked_item)
            module_counts[key] += 1
            chapter_id = int(picked_module.get("chapter_id") or 0)
            chapter_counts[chapter_id] += 1
            last_chapter = chapter_id
            global_picked += 1

        # 章节练习的数据库题型可能为空；只对最终入选题回源一次，既保证标签
        # 准确，也避免为数千个候选题读取 JSON 拉低预览性能。
        from app.algorithms.paper_generation import _hydrate_candidate_metadata
        # 补差组卷只需题型标签；难度不参与这条链路的选题和展示。
        # 跳过难度回源可避免为题型已齐全的入选题重读 JSON 文件。
        _hydrate_candidate_metadata(selected, include_difficulty=False)
        for item in selected:
            item.pop("_source_json_path", None)
            item.pop("_canonical_source_qid", None)
            item.pop("_paper_json_path", None)
        # 题型只干预最终排列，不干预各来源的抽题数量或知识点配额。
        selected.sort(key=lambda item: question_type_rank(item.get("question_type")))
        type_distribution = question_type_counts([item.get("question_type") for item in selected])
        enforce_type_structure = any(item != "未限定" for item in per_paper_type_sequence)
        expected_distribution = question_type_counts(per_paper_type_sequence) if enforce_type_structure else {}
        format_ok = len(selected) >= questions_per_paper and (
            not enforce_type_structure or type_distribution == expected_distribution
        )
        papers.append(
            {
                "paper_index": paper_index,
                "title": f"AI补差训练第{paper_index}套",
                "question_count": len(selected),
                "selected_questions": selected,
                "module_count": len({str(item.get("module_key")) for item in selected}),
                "chapter_count": len({int(item.get("chapter_id") or 0) for item in selected}),
                "region_rule": (paper_format or {}).get("region_rule"),
                "region_label": (paper_format or {}).get("region_label"),
                "question_type_quota": (
                    list((paper_format or {}).get("type_counts") or [])
                    if enforce_type_structure else []
                ),
                "question_type_order": (
                    list(per_paper_type_sequence)
                    if enforce_type_structure else list(REMEDIAL_QUESTION_TYPE_ORDER)
                ),
                "question_type_distribution": type_distribution,
                "format_ok": format_ok,
                "format_status": (
                    "题量已补足（未干预题型结构）"
                    if format_ok and not enforce_type_structure
                    else ("题型结构匹配" if format_ok else "题量不足")
                ),
                "module_distribution": [
                    {
                        "module_key": key,
                        "module_name": str(module_by_key.get(key, {}).get("section_name") or ""),
                        "count": count,
                    }
                    for key, count in sorted(module_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                ],
                "chapter_distribution": [
                    {
                        "chapter_id": chapter_id,
                        "chapter_name": next((str(m.get("chapter_name") or "") for m in modules if int(m.get("chapter_id") or 0) == chapter_id), ""),
                        "count": count,
                    }
                    for chapter_id, count in sorted(chapter_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                ],
            }
        )
    return papers


def _remedial_summarize_module(module: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "module_key": module.get("module_key"),
        "book_id": module.get("book_id"),
        "book_name": module.get("book_name"),
        "chapter_id": module.get("chapter_id"),
        "chapter_name": module.get("chapter_name"),
        "section_id": module.get("section_id"),
        "section_name": module.get("section_name"),
        "section_path": module.get("section_path"),
        "score_rate": float(module.get("score_rate") or 0),
        "score": float(module.get("score") or 0),
        "total_score": float(module.get("total_score") or 0),
        "lost_score": float(module.get("lost_score") or 0),
        "knowledge_count": int(module.get("knowledge_count") or 0),
        "weak_knowledge_names": list(module.get("weak_knowledge_names") or [])[:8],
        "candidate_count": int(module.get("candidate_count") or 0),
        "available_count": int(module.get("available_count") or 0),
        "allocated_count": int(module.get("allocated_count") or 0),
        # 权重解释字段：前端可直接展示“为什么这个模块被多分配题量”。
        "mastery_gap": float(module.get("mastery_gap") or 0),
        "lost_score_share": float(module.get("lost_score_share") or 0),
        "problem_question_share": float(module.get("problem_question_share") or 0),
        "problem_weight": float(module.get("problem_weight") or 0),
        "bank_weight": float(module.get("bank_weight") or 0),
        "training_weight": float(module.get("training_weight") or 0),
        "weight_explain": "训练题量由学生问题严重程度60%和模块题库题量权重40%共同决定。",
        "personalization": dict(module.get("personalization") or {}),
    }


def _remedial_mastery_fallback(
    data: Dict[str, Any],
    *,
    student_id: int,
    subject_id: int,
    reason: str,
) -> Dict[str, Any]:
    batch_cache = data.get("_batch_cache") if isinstance(data.get("_batch_cache"), dict) else None
    preview_key = (
        subject_id,
        tuple(str(v) for v in data.get("book_ids") or data.get("bookIds") or []),
        tuple(str(v) for v in data.get("kp_uids") or data.get("kpUids") or []),
        int(data.get("questions_per_paper") or data.get("questionsPerPaper") or 19),
    )
    preview_cache = batch_cache.setdefault("mastery_previews", {}) if batch_cache is not None else {}
    preview = preview_cache.get(preview_key)
    if preview is None:
        preview = build_mastery_test_selection({
            **data,
            "student_id": student_id,
            "subject_id": subject_id,
            "exclude_practiced": False,
            "enforce_question_type_structure": False,
            "test_mode": "two-books" if len(data.get("book_ids") or data.get("bookIds") or []) > 1 else "one-book",
        })
        if batch_cache is not None:
            preview_cache[preview_key] = preview
    papers: List[Dict[str, Any]] = []
    seen_qids: Set[str] = set()
    for index, unit in enumerate(preview.get("paper_units") or [], start=1):
        selected: List[Dict[str, Any]] = []
        for raw in unit.get("selected_questions") or []:
            qid = str(raw.get("qid") or "").strip()
            if not qid or qid in seen_qids:
                continue
            seen_qids.add(qid)
            selected.append({**raw, "selection_source": "mastery", "anchor_wrong_qid": ""})
        selected.sort(key=lambda item: question_type_rank(item.get("question_type")))
        papers.append(
            {
                "paper_index": index,
                "title": f"AI补差训练第{index}套（掌握度兜底）",
                "question_count": len(selected),
                "selected_questions": selected,
                "module_count": int(unit.get("unit_count") or 0),
                "chapter_count": 0,
                "region_rule": preview.get("region_rule"),
                "region_label": preview.get("region_label"),
                "question_type_quota": [],
                "question_type_order": list(REMEDIAL_QUESTION_TYPE_ORDER),
                "question_type_distribution": dict(unit.get("question_type_distribution") or {}),
                "format_ok": bool(unit.get("format_ok", bool(selected))),
                "format_status": unit.get("format_status") or "掌握度兜底",
                "module_distribution": [],
                "chapter_distribution": [],
            }
        )
    selected_count = sum(int(paper.get("question_count") or 0) for paper in papers)
    return {
        "created_books": [],
        "plan": {
            "student_id": student_id,
            "subject_id": subject_id,
            "questions_per_paper": int(preview.get("questions_per_paper") or data.get("questions_per_paper") or 19),
            "paper_count": len(papers),
            "selected_count": selected_count,
            "weak_module_count": 0,
            "papers": papers,
            "modules": [],
            "personalization": {
                "strategy": "mastery_only_fallback",
                "reason": reason,
                "mistake_question_slots": 0,
                "similar_question_slots": 0,
                "mastery_question_slots": selected_count,
            },
        },
        "message": "暂无可用错题或练习记录，已全部按掌握度生成。",
    }


def _build_remedial_training_plan(data: Dict[str, Any], create_books: bool = False) -> Dict[str, Any]:
    student_id = _as_int(data.get("student_id"))
    if not student_id:
        raise ValueError("missing_student_id")
    subject_id = _subject_id(data.get("subject_id") or data.get("subject") or 82) or 82
    requested_questions_per_paper = max(1, min(50, _as_int(data.get("questions_per_paper") or data.get("questionsPerPaper"), REMEDIAL_DEFAULT_QUESTIONS_PER_PAPER) or REMEDIAL_DEFAULT_QUESTIONS_PER_PAPER))
    paper_format = build_paper_format(
        subject_id=subject_id,
        region_rule=data.get("region_rule") or data.get("regionRule") or data.get("exam_region") or data.get("examRegion") or "national1",
        fallback_questions=requested_questions_per_paper,
    )
    # 个性化补差暂不让地区卷题型结构干预选题，优先保证知识点配额、
    # 错题/相似题比例与向后去重。地区信息仅保留为展示元数据。
    questions_per_paper = requested_questions_per_paper
    per_paper_type_sequence = ["未限定"] * questions_per_paper
    requested_paper_count = max(1, min(REMEDIAL_MAX_PAPER_COUNT, _as_int(data.get("paper_count") or data.get("paperCount"), REMEDIAL_DEFAULT_PAPER_COUNT) or REMEDIAL_DEFAULT_PAPER_COUNT))
    # Thin clients cannot redefine the canonical weak threshold.
    threshold = STAGE_TRAINING_THRESHOLD
    min_questions_per_module = max(1, min(12, _as_int(data.get("min_questions_per_module") or data.get("minQuestionsPerModule"), REMEDIAL_MIN_QUESTIONS_PER_MODULE) or REMEDIAL_MIN_QUESTIONS_PER_MODULE))
    exclude_practiced = _remedial_truthy(data.get("exclude_practiced", data.get("excludePracticed", True)), True)
    exclude_generated = _remedial_truthy(data.get("exclude_generated", data.get("excludeGenerated", True)), True)
    auto_expand = _remedial_truthy(data.get("auto_expand", data.get("autoExpand", True)), True)
    max_same_chapter_per_paper = max(1, min(questions_per_paper, _as_int(data.get("max_same_chapter_per_paper") or data.get("maxSameChapterPerPaper"), REMEDIAL_MAX_SAME_CHAPTER_PER_PAPER) or REMEDIAL_MAX_SAME_CHAPTER_PER_PAPER))
    max_same_module_per_paper = max(1, min(questions_per_paper, _as_int(data.get("max_same_module_per_paper") or data.get("maxSameModulePerPaper"), REMEDIAL_MAX_SAME_MODULE_PER_PAPER) or REMEDIAL_MAX_SAME_MODULE_PER_PAPER))
    min_modules_per_paper = max(1, min(questions_per_paper, _as_int(data.get("min_modules_per_paper") or data.get("minModulesPerPaper"), REMEDIAL_MIN_MODULES_PER_PAPER) or REMEDIAL_MIN_MODULES_PER_PAPER))

    conn = get_db()
    report_data = _build_stage_learning_report(
        conn=conn,
        student_id=student_id,
        subject_id=subject_id,
        include_diagnosis=False,
    )
    if not report_data.get("has_report"):
        return _remedial_mastery_fallback(
            data,
            student_id=student_id,
            subject_id=subject_id,
            reason="no_practice_report",
        )

    practiced = _practiced_qids(conn, student_id) if exclude_practiced else set()
    generated = _remedial_generated_qids(conn, student_id) if exclude_generated else set()
    wrong_qids = student_wrong_question_ids(conn, student_id)
    # Correctly completed questions stay excluded; wrong questions are allowed
    # back into the pool so the personalized quota can explicitly revisit them.
    excluded_qids = (set(practiced) - set(wrong_qids)) | set(generated)
    batch_cache = data.get("_batch_cache") if isinstance(data.get("_batch_cache"), dict) else None
    modules = _remedial_prepare_modules(conn, subject_id, report_data, threshold, excluded_qids, batch_cache)
    modules = _remedial_filter_modules_by_scope(
        modules,
        data.get("kp_uids") or data.get("kpUids") or [],
        data.get("book_ids") or data.get("bookIds") or [],
    )
    if not modules:
        return _remedial_mastery_fallback(
            data,
            student_id=student_id,
            subject_id=subject_id,
            reason="no_weak_module_candidates",
        )

    min_slots_needed = len(modules) * min_questions_per_module
    paper_count = requested_paper_count
    if auto_expand:
        paper_count = max(paper_count, math.ceil(min_slots_needed / questions_per_paper))
        paper_count = min(REMEDIAL_MAX_PAPER_COUNT, paper_count)
    total_slots = paper_count * questions_per_paper

    _remedial_allocate_module_slots(modules, total_slots, min_questions_per_module)
    _remedial_prioritize_allocated_candidates(modules, total_slots)
    personalization = apply_module_mistake_mastery_mix(modules, wrong_qids)
    _remedial_bound_allocated_candidate_pools(modules, total_slots)
    papers = _remedial_build_papers(
        modules,
        paper_count,
        questions_per_paper,
        max_same_chapter_per_paper=max_same_chapter_per_paper,
        max_same_module_per_paper=max_same_module_per_paper,
        min_modules_per_paper=min_modules_per_paper,
        question_type_sequence=per_paper_type_sequence,
        paper_format=paper_format,
    )
    selected_count = sum(int(paper.get("question_count") or 0) for paper in papers)
    format_all_ok = all(bool(paper.get("format_ok")) for paper in papers if int(paper.get("question_count") or 0) > 0)

    created_books: List[Dict[str, Any]] = []
    if create_books and format_all_ok:
        ensure_practice_book_item_paper_id(conn)
        pb_cols = _table_columns(conn, "learning_practice_books")
        pbi_cols = _table_columns(conn, "learning_practice_book_items")
        has_item_paper_id = "paper_id" in pbi_cols
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        subject_name = _stage_subject_name(conn, subject_id)
        for paper in papers:
            selected = paper.get("selected_questions") or []
            if not selected:
                continue
            fields = ["student_id", "category", "subject", "term", "name", "source", "status", "created_at"]
            values: List[Any] = [
                student_id,
                "AI练习题",
                subject_name,
                "",
                paper.get("title") or "AI补差训练",
                REMEDIAL_SOURCE_NAME,
                "未复习",
                now,
            ]
            if "term_no" in pb_cols:
                fields.append("term_no")
                values.append(None)
            placeholders = ",".join("?" for _ in fields)
            cur = conn.execute(
                f"INSERT INTO learning_practice_books ({','.join(fields)}) VALUES ({placeholders})",
                values,
            )
            book_id = int(cur.lastrowid)
            for index, item in enumerate(selected, start=1):
                if has_item_paper_id:
                    conn.execute(
                        """
                        INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            book_id,
                            index,
                            str(item.get("qid")),
                            normalize_question_type(item.get("question_type")),
                            REMEDIAL_SOURCE_NAME,
                            str(item.get("paper_id") or ""),
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (book_id, index, str(item.get("qid")), normalize_question_type(item.get("question_type")), REMEDIAL_SOURCE_NAME),
                    )
            created_books.append(
                {
                    "book_id": book_id,
                    "title": paper.get("title"),
                    "qids": [str(item.get("qid")) for item in selected],
                    "question_count": len(selected),
                }
            )
        if not data.get("_defer_commit"):
            conn.commit()

    return {
        "created_books": created_books,
        "plan": {
            "student_id": student_id,
            "subject_id": subject_id,
            "threshold_rate": threshold,
            "threshold_percent": round(threshold * 100, 1),
            "region_rule": paper_format.get("region_rule"),
            "region_label": paper_format.get("region_label"),
            "paper_format": {**paper_format, "brief": format_brief(paper_format)},
            "question_type_quota": [],
            "question_type_order": list(REMEDIAL_QUESTION_TYPE_ORDER),
            "questions_per_paper": questions_per_paper,
            "paper_count": paper_count,
            "requested_paper_count": requested_paper_count,
            "auto_expand": auto_expand,
            "min_questions_per_module": min_questions_per_module,
            "exclude_practiced": exclude_practiced,
            "exclude_generated": exclude_generated,
            "excluded_practiced_count": len(practiced),
            "excluded_generated_count": len(generated),
            "total_slots": total_slots,
            "selected_count": selected_count,
            "personalization": personalization,
            "weight_rule": {
                "student_problem_ratio": REMEDIAL_STUDENT_PROBLEM_RATIO,
                "bank_weight_ratio": REMEDIAL_BANK_WEIGHT_RATIO,
                "student_problem_components": {
                    "mastery_gap": 0.45,
                    "lost_score_share": 0.30,
                    "problem_question_share": 0.25,
                },
            },
            "mix_constraints": {
                "max_same_chapter_per_paper": max_same_chapter_per_paper,
                "max_same_module_per_paper": max_same_module_per_paper,
                "min_modules_per_paper": min_modules_per_paper,
            },
            "weak_module_count": len(modules),
            "modules": [_remedial_summarize_module(module) for module in modules],
            "papers": papers,
        },
        "message": (
            "题型结构不足，未写入练习本。请先查看预览中的题型结构，或切换地区/补充对应题型题目。"
            if create_books and not format_all_ok
            else ("补差训练已生成。" if create_books else "补差训练预览已生成。")
        ),
    }





# ============================================================
# 学习报告用：补差训练简易计划
# ============================================================

REMEDIAL_SIMPLE_MODULE_LIMIT = 5


def _remedial_problem_level(rate: float) -> str:
    rate = _remedial_rate(rate)
    if rate < DEFAULT_MASTERY_POLICY.c_max_exclusive:
        return "明显薄弱"
    if rate < 0.75:
        return "薄弱"
    if rate < STAGE_TRAINING_THRESHOLD:
        return "不稳定"
    return "掌握良好"


def _remedial_simple_training_days(rate: float, lost_score: float = 0.0, knowledge_count: int = 0) -> int:
    """学习报告里的简易训练周期估算，不生成真实题目。"""
    rate = _remedial_rate(rate)
    try:
        lost = float(lost_score or 0)
    except Exception:
        lost = 0.0
    try:
        kc = int(knowledge_count or 0)
    except Exception:
        kc = 0

    if rate < DEFAULT_MASTERY_POLICY.c_max_exclusive:
        days = 7
    elif rate < 0.75:
        days = 5
    else:
        days = 3

    if lost >= 10:
        days += 2
    if kc >= 5:
        days += 1
    return max(2, min(days, 10))


def _remedial_simple_daily_text(rate: float) -> str:
    rate = _remedial_rate(rate)
    if rate < DEFAULT_MASTERY_POLICY.c_max_exclusive:
        return "20-30分钟，3-5道针对题"
    if rate < 0.75:
        return "15-25分钟，3-4道变式题"
    return "10-20分钟，2-3道巩固题"


def _remedial_simple_weekly_plan(weeks: int) -> List[Dict[str, str]]:
    weeks = max(1, min(int(weeks or 1), 4))
    base = [
        {
            "stage": "第1周",
            "focus": "明显薄弱模块补差",
            "description": "优先处理掌握度低于60%的模块，先补概念、公式和基础题型。",
        },
        {
            "stage": "第2周",
            "focus": "不稳定模块巩固",
            "description": "处理60%-85%的模块，通过变式题和错题复盘提升稳定性。",
        },
        {
            "stage": "第3周",
            "focus": "综合题回测",
            "description": "围绕主要失分题和解答题进行综合训练，检查是否达到85%目标。",
        },
        {
            "stage": "第4周",
            "focus": "错题回炉与二次诊断",
            "description": "对仍未达标的模块进行二次训练，并用回测确认掌握是否稳定。",
        },
    ]
    if weeks == 1:
        return [
            {
                "stage": "第1周",
                "focus": "集中补差与回测",
                "description": "优先处理最薄弱模块，完成针对训练后立即回测，确认是否达到85%。",
            }
        ]
    return base[:weeks]


def build_remedial_simple_plan(
    data: Optional[Dict[str, Any]] = None,
    *,
    report_data: Optional[Dict[str, Any]] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """
    学习报告 / PDF 使用的补差简易计划。

    注意：这个函数只生成给家长看的训练建议，不写入 practice_books，
    也不生成真实练习题。真正生成练习题仍走 generate_remedial_training()。
    """
    data = data or {}
    # Thin clients cannot redefine the canonical weak threshold.
    threshold = STAGE_TRAINING_THRESHOLD
    limit = max(1, min(12, _as_int(data.get("limit") or data.get("module_limit") or REMEDIAL_SIMPLE_MODULE_LIMIT, REMEDIAL_SIMPLE_MODULE_LIMIT) or REMEDIAL_SIMPLE_MODULE_LIMIT))

    student_id = _as_int(data.get("student_id"))
    sid = _subject_id(data.get("subject_id") or data.get("subject") or 82) or 82

    if report_data is None:
        if not student_id:
            raise ValueError("missing_student_id")
        conn = conn or get_db()
        report_data = _build_stage_learning_report(
            conn=conn,
            student_id=student_id,
            subject_id=sid,
            include_diagnosis=False,
        )

    if not report_data or not report_data.get("has_report"):
        return {
            "plan_type": "remedial_simple",
            "created_books": [],
            "threshold_rate": threshold,
            "threshold_percent": round(threshold * 100, 1),
            "weeks": 0,
            "modules": [],
            "weekly_plan": [],
            "message": "暂无可用于生成补差简易计划的学习报告数据。",
        }

    modules_all = _remedial_build_weak_modules(report_data, threshold)
    modules_all.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )

    weak_count = len(modules_all)
    serious_count = sum(
        1 for item in modules_all
        if float(item.get("score_rate") or 0) < DEFAULT_MASTERY_POLICY.c_max_exclusive
    )
    big_lost_count = sum(1 for item in (report_data.get("lost_questions") or []) if float(item.get("lost_score") or 0) >= 8)

    if weak_count <= 0:
        weeks = 0
    elif weak_count <= 2 and serious_count == 0:
        weeks = 1
    elif weak_count <= 5 and serious_count <= 1:
        weeks = 2
    elif weak_count <= 9:
        weeks = 3
    else:
        weeks = 4
    if big_lost_count >= 2 and weeks and weeks < 3:
        weeks = 3

    modules: List[Dict[str, Any]] = []
    for idx, row in enumerate(modules_all[:limit], start=1):
        rate = float(row.get("score_rate") or 0)
        days = _remedial_simple_training_days(
            rate=rate,
            lost_score=float(row.get("lost_score") or 0),
            knowledge_count=int(row.get("knowledge_count") or 0),
        )
        module_path = row.get("section_path") or row.get("section_name") or "未关联模块"
        modules.append(
            {
                "rank": idx,
                "module_key": row.get("module_key"),
                "module": module_path,
                "module_path": module_path,
                "book_name": row.get("book_name"),
                "chapter_name": row.get("chapter_name"),
                "section_name": row.get("section_name"),
                "score_rate": rate,
                "rate": rate,
                "problem_level": _remedial_problem_level(rate),
                "days": days,
                "daily": _remedial_simple_daily_text(rate),
                "finish": "回测掌握度达到85%以上",
                "target": "掌握度提升至85%以上",
                "knowledge_count": int(row.get("knowledge_count") or 0),
                "question_count": int(row.get("question_count") or 0),
                "lost_score": float(row.get("lost_score") or 0),
                "weak_knowledge_names": list(row.get("weak_knowledge_names") or [])[:6],
            }
        )

    if modules:
        message = "已生成学习报告用补差简易计划。该计划只用于报告展示，不会写入练习本。"
    else:
        message = f"当前没有低于{round(threshold * 100, 1):g}%的薄弱模块，暂不需要补差计划。"

    return {
        "plan_type": "remedial_simple",
        "created_books": [],
        "student_id": int(report_data.get("student_id") or student_id or 0),
        "subject_id": int(report_data.get("subject_id") or sid or 0),
        "threshold_rate": threshold,
        "threshold_percent": round(threshold * 100, 1),
        "weeks": weeks,
        "frequency": "每周5次" if weeks else "保持常规训练",
        "duration": "每次30-45分钟" if weeks else "每次20-30分钟",
        "target": "主要薄弱模块掌握度提升至85%以上" if weeks else "保持现有掌握水平并定期回测",
        "modules": modules,
        "weekly_plan": _remedial_simple_weekly_plan(weeks) if weeks else [],
        "parent_tips": [
            "不要只看总分，重点看低于85%的模块是否逐步减少。",
            "每周检查一次补差模块完成情况，不只看刷题数量。",
            "主要失分题要做错题复盘，确认孩子能说清错因和正确方法。",
        ],
        "message": message,
    }


def build_remedial_training_preview(data: Dict[str, Any]) -> Dict[str, Any]:
    """生成补差训练预览，不写入数据库。"""
    return _build_remedial_training_plan(data or {}, create_books=False)


def build_remedial_training_batch_preview(data: Dict[str, Any]) -> Dict[str, Any]:
    """Select papers for up to ten students against one shared candidate matrix."""
    raw_ids = data.get("student_ids") or data.get("studentIds") or []
    student_ids = []
    for value in raw_ids:
        student_id = _as_int(value)
        if student_id and student_id not in student_ids:
            student_ids.append(student_id)
    if not student_ids:
        raise ValueError("missing_student_ids")
    if len(student_ids) > 10:
        raise ValueError("student_batch_too_large")

    batch_cache: Dict[str, Any] = {}
    students = []
    for student_id in student_ids:
        result = _build_remedial_training_plan(
            {**data, "student_id": student_id, "_batch_cache": batch_cache},
            create_books=False,
        )
        students.append({"student_id": student_id, **result})
    return {
        "batch_size": len(students),
        "max_batch_size": 10,
        "students": students,
    }


def generate_remedial_training(data: Dict[str, Any]) -> Dict[str, Any]:
    """生成补差训练并写入练习本。"""
    return _build_remedial_training_plan(data or {}, create_books=True)
