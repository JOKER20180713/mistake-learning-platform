"""Shared diagnosis ranking for stage reports and exam analysis."""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from .mastery import DEFAULT_MASTERY_POLICY, MasteryPolicy, normalize_rate


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def weakness_score(
    item: Mapping[str, Any],
    *,
    rate_key: str = "score_rate",
    policy: MasteryPolicy = DEFAULT_MASTERY_POLICY,
) -> float:
    """Rank low mastery while retaining lost-score and evidence strength."""

    rate = normalize_rate(item.get(rate_key))
    gap = max(0.0, policy.weak_max_exclusive - rate) / max(policy.weak_max_exclusive, 0.01)
    lost = max(0.0, _number(item.get("lost_score")))
    total = max(lost, _number(item.get("total_score")))
    lost_share = lost / total if total else 0.0
    evidence = max(
        _number(item.get("question_count")),
        _number(item.get("attempt_count")),
        _number(item.get("student_count")),
    )
    evidence_score = min(evidence / 5.0, 1.0)
    return round(gap * 0.65 + lost_share * 0.25 + evidence_score * 0.10, 6)


def rank_weak_items(
    items: Iterable[Mapping[str, Any]],
    *,
    rate_key: str = "score_rate",
    limit: int | None = None,
    include_non_weak: bool = False,
    policy: MasteryPolicy = DEFAULT_MASTERY_POLICY,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in items:
        row = dict(raw)
        rate = normalize_rate(row.get(rate_key))
        if not include_non_weak and rate >= policy.weak_max_exclusive:
            continue
        row[rate_key] = rate
        row["diagnosis_score"] = weakness_score(row, rate_key=rate_key, policy=policy)
        rows.append(row)
    rows.sort(
        key=lambda row: (
            -float(row["diagnosis_score"]),
            normalize_rate(row.get(rate_key)),
            str(row.get("knowledge_name") or row.get("question_no") or row.get("name") or ""),
        )
    )
    return rows[: max(0, int(limit))] if limit is not None else rows


def rank_strong_items(
    items: Iterable[Mapping[str, Any]],
    *,
    rate_key: str = "score_rate",
    limit: int | None = None,
    policy: MasteryPolicy = DEFAULT_MASTERY_POLICY,
) -> list[dict[str, Any]]:
    rows = [dict(row) for row in items if normalize_rate(row.get(rate_key)) >= policy.strong_min]
    rows.sort(
        key=lambda row: (
            -normalize_rate(row.get(rate_key)),
            -_number(row.get("question_count")),
            str(row.get("knowledge_name") or row.get("name") or ""),
        )
    )
    return rows[: max(0, int(limit))] if limit is not None else rows


def build_exam_diagnosis(
    exam: Mapping[str, Any],
    questions: Sequence[Mapping[str, Any]],
    knowledge_points: Sequence[Mapping[str, Any]],
    students: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    weak_questions = rank_weak_items(questions, limit=5, include_non_weak=True)
    weak_kps = rank_weak_items(knowledge_points, limit=6, include_non_weak=True)
    focus_students = [dict(row) for row in students if "重点关注" in (row.get("tags") or [])][:8]

    count = int(exam.get("student_count") or 0)
    average = _number(exam.get("average_score"))
    if not count:
        summary = "当前考试暂无学生成绩明细，导入后将按统一诊断口径生成分析。"
    elif not questions and not knowledge_points:
        summary = f"本次考试班级均分 {average:g}，题目与知识点得分明细尚未入库。"
    else:
        summary = f"本次考试班级均分 {average:g}，系统已按得分率、失分与样本量统一排序薄弱项。"

    suggestions: list[str] = []
    if weak_questions:
        labels = "、".join(str(row.get("question_no") or row.get("qid") or "") for row in weak_questions[:3])
        suggestions.append(f"优先讲评第 {labels} 题，再用同知识点变式题回测。")
    if weak_kps:
        names = "、".join(str(row.get("knowledge_name") or row.get("name") or "") for row in weak_kps[:3])
        suggestions.append(f"围绕 {names} 安排针对性巩固。")
    if focus_students:
        suggestions.append(f"对 {len(focus_students)} 名重点关注学生下发基础补差任务。")
    if not suggestions:
        suggestions.append("补齐题目得分和知识点映射后，可生成更细的讲评与补救建议。")
    return {
        "engine": "diagnosis-v1",
        "summary": summary,
        "weak_questions": weak_questions,
        "weak_knowledge_points": weak_kps,
        "focus_students": focus_students,
        "suggestions": suggestions,
    }
