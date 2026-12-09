# -*- coding: utf-8 -*-
"""Question-type based time estimates for generated student practice.

This is the single policy used by study-plan scheduling and by practice-book
writers when they normalize question types.  Keeping the policy independent
from the planner makes it possible to replace these initial constants with
student-specific estimates later without changing the scheduling workflow.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

from app.services.ailearning.paper_format import normalize_question_type


QUESTION_MINUTES: dict[str, int] = {
    "单选题": 5,
    "多选题": 5,
    "填空题": 5,
    "解答题": 12,
    "实验题": 12,
    # Unknown legacy data must not make a plan unrealistically dense.
    "其他": 12,
}
MIN_QUESTION_MINUTES = min(QUESTION_MINUTES.values())
MAX_GENERATED_QUESTIONS = 96


def question_type_for_item(question: Mapping[str, Any] | Any) -> str:
    """Return a non-empty canonical type label for one generated question."""
    if isinstance(question, Mapping):
        raw = (
            question.get("qtype")
            or question.get("question_type")
            or question.get("type")
            or question.get("section")
        )
    else:
        raw = question
    normalized = normalize_question_type(raw)
    return normalized if normalized in QUESTION_MINUTES else "其他"


def question_minutes(question: Mapping[str, Any] | Any) -> int:
    return QUESTION_MINUTES[question_type_for_item(question)]


def max_questions_for_minutes(available_minutes: int) -> int:
    """Maximum candidate count when every candidate is a five-minute item."""
    budget = max(1, int(available_minutes or 0))
    return max(1, min(MAX_GENERATED_QUESTIONS, budget // MIN_QUESTION_MINUTES))


def fit_questions_to_minutes(
    questions: Iterable[Mapping[str, Any]],
    available_minutes: int,
) -> dict[str, Any]:
    """Normalize types and pack ordered candidates without exceeding budget."""
    budget = max(1, int(available_minutes or 0))
    candidates: list[dict[str, Any]] = []
    for raw in questions or []:
        item = dict(raw)
        item["qtype"] = question_type_for_item(item)
        candidates.append(item)

    selected: list[dict[str, Any]] = []
    used = 0
    for item in candidates:
        cost = question_minutes(item)
        if used + cost <= budget:
            selected.append(item)
            used += cost

    counts = Counter(item["qtype"] for item in selected)
    return {
        "questions": selected,
        "estimated_minutes": used,
        "remaining_minutes": budget - used,
        "type_counts": dict(counts),
        # If every available candidate was used and another shortest question
        # would still fit, the source pool—not the estimator—caused a shortage.
        "source_shortage": (
            len(selected) == len(candidates)
            and budget - used >= MIN_QUESTION_MINUTES
        ),
    }


def estimator_policy() -> dict[str, Any]:
    """Serializable policy snapshot stored with each published class plan."""
    return {
        "version": "question_type_minutes_v1",
        "minutes_by_question_type": dict(QUESTION_MINUTES),
        "unknown_type": "其他",
    }
