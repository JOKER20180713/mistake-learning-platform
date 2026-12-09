"""Explicit, extensible personalized recommendation pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import ceil
from typing import Any, Dict, Iterable, List, Mapping, Protocol, Sequence


DEFAULT_STRATEGY = "mistake_mastery_standard_v2"


class RecommendationMode(str, Enum):
    MISTAKE = "mistake"
    KNOWLEDGE_NEIGHBOR = "knowledge_neighbor"
    WEAK_MASTERY = "weak_mastery"
    SEMANTIC_SIMILARITY = "semantic_similarity"
    STANDARD_PAPER_FALLBACK = "standard_paper_fallback"


@dataclass(frozen=True)
class PersonalizationContext:
    conn: Any
    student_id: Any
    candidates: Sequence[Dict[str, Any]]
    standard_questions: Sequence[Dict[str, Any]]
    mastery_scores: Mapping[str, float]
    total_limit: int


@dataclass(frozen=True)
class PersonalizationResult:
    questions: List[Dict[str, Any]]
    metadata: Dict[str, Any]


class PersonalizationStrategy(Protocol):
    name: str

    def generate(self, context: PersonalizationContext) -> PersonalizationResult:
        ...


_STRATEGIES: Dict[str, PersonalizationStrategy] = {}


def register_strategy(strategy: PersonalizationStrategy) -> PersonalizationStrategy:
    name = str(getattr(strategy, "name", "") or "").strip()
    if not name:
        raise ValueError("个性化出题策略必须提供 name")
    _STRATEGIES[name] = strategy
    return strategy


def available_strategies() -> List[str]:
    return sorted(_STRATEGIES)


def generate_personalized_questions(
    context: PersonalizationContext,
    strategy_name: str = DEFAULT_STRATEGY,
) -> PersonalizationResult:
    strategy = _STRATEGIES.get(strategy_name)
    if strategy is None:
        raise ValueError(f"未知个性化出题策略：{strategy_name}")
    return strategy.generate(context)


def _table_schema(conn: Any, table_name: str) -> str | None:
    for schema in ("main", "review"):
        try:
            row = conn.execute(
                f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=? LIMIT 1",
                (table_name,),
            ).fetchone()
            if row is not None:
                return schema
        except Exception:
            continue
    return None


def _table_exists(conn: Any, table_name: str) -> bool:
    return _table_schema(conn, table_name) is not None


def _student_wrong_question_ids(conn: Any, student_id: Any) -> set[str]:
    if not _table_exists(conn, "learning_student_question_attempts"):
        return set()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT CAST(question_id AS TEXT)
            FROM learning_student_question_attempts
            WHERE student_id=? AND COALESCE(is_correct, 0)=0
              AND question_id IS NOT NULL AND CAST(question_id AS TEXT)<>''
            """,
            (student_id,),
        ).fetchall()
        qids = {str(row[0]).strip() for row in rows if row and str(row[0]).strip()}
    except Exception:
        return set()
    if _table_exists(conn, "learning_student_paper_mistake_items"):
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT CAST(question_qid AS TEXT)
                FROM learning_student_paper_mistake_items
                WHERE student_id=? AND COALESCE(question_qid, '')<>''
                """,
                (student_id,),
            ).fetchall()
            qids.update(str(row[0]).strip() for row in rows if row and str(row[0]).strip())
        except Exception:
            pass
    schema = _table_schema(conn, "question_bank_upload_staging_items")
    if schema and qids:
        placeholders = ",".join("?" for _ in qids)
        try:
            rows = conn.execute(
                f"""
                SELECT DISTINCT CAST(formal_qid AS TEXT)
                FROM {schema}.question_bank_upload_staging_items
                WHERE CAST(source_qid AS TEXT) IN ({placeholders})
                  AND status='confirmed' AND COALESCE(formal_qid, '')<>''
                """,
                tuple(qids),
            ).fetchall()
            qids.update(str(row[0]).strip() for row in rows if row and str(row[0]).strip())
        except Exception:
            pass
    return qids


def student_wrong_question_ids(conn: Any, student_id: Any) -> set[str]:
    return _student_wrong_question_ids(conn, student_id)


def _question_id(question: Mapping[str, Any]) -> str:
    return str(question.get("qid") or question.get("question_id") or "").strip()


def _question_tags(question: Mapping[str, Any]) -> set[str]:
    return {str(tag).strip() for tag in (question.get("knowledge_tags") or []) if str(tag).strip()}


def _knowledge_name_scores(conn: Any, mastery_scores: Mapping[str, float]) -> Dict[str, float]:
    cleaned = {
        str(kp_uid): float(score or 0.0)
        for kp_uid, score in (mastery_scores or {}).items()
        if str(kp_uid).strip()
    }
    if not cleaned:
        return {}
    ids = list(cleaned)
    placeholders = ",".join("?" for _ in ids)
    try:
        rows = conn.execute(
            f"SELECT CAST(id AS TEXT), name FROM curriculum_knowledge_points WHERE CAST(id AS TEXT) IN ({placeholders})",
            ids,
        ).fetchall()
    except Exception:
        return {}
    return {
        str(name).strip(): cleaned.get(str(kp_uid), 0.0)
        for kp_uid, name in rows
        if str(name or "").strip()
    }


def _annotate(question: Mapping[str, Any], mode: RecommendationMode, **extra: Any) -> Dict[str, Any]:
    return {**dict(question), "recommendation_mode": mode.value, **extra}


def _take_unique(
    target: List[Dict[str, Any]],
    source: Iterable[Dict[str, Any]],
    seen: set[str],
    count: int,
) -> int:
    added = 0
    for question in source:
        qid = _question_id(question)
        if not qid or qid in seen:
            continue
        target.append(question)
        seen.add(qid)
        added += 1
        if added >= count:
            break
    return added


def _module_candidate_similarity(anchor: Mapping[str, Any], candidate: Mapping[str, Any]) -> tuple:
    """Structural neighborhood score; deliberately not called semantic similarity."""

    anchor_kps = {str(value) for value in anchor.get("hit_kp_ids") or []}
    candidate_kps = {str(value) for value in candidate.get("hit_kp_ids") or []}
    overlap = len(anchor_kps & candidate_kps)
    same_type = int(
        str(anchor.get("question_type") or anchor.get("raw_question_type") or "")
        == str(candidate.get("question_type") or candidate.get("raw_question_type") or "")
    )
    same_difficulty = int(str(anchor.get("difficulty") or "") == str(candidate.get("difficulty") or ""))
    different_paper = int(str(anchor.get("paper_id") or "") != str(candidate.get("paper_id") or ""))
    return (overlap, same_type, same_difficulty, different_paper, int(candidate.get("hit_count") or 0))


def apply_module_mistake_mastery_mix(
    modules: Sequence[Dict[str, Any]],
    wrong_question_ids: Iterable[Any],
) -> Dict[str, Any]:
    """Allocate mistake, related and mastery slots with explicit provenance."""

    wrong_ids = {str(value).strip() for value in wrong_question_ids if str(value).strip()}
    totals = {
        "wrong_question_count": 0,
        "mistake_question_slots": 0,
        "similar_question_slots": 0,
        "mastery_question_slots": 0,
        "semantic_similarity_slots": 0,
        "knowledge_neighbor_slots": 0,
    }
    details: List[Dict[str, Any]] = []
    reserved_qids: set[str] = set()
    for module in modules:
        allocation = max(0, int(module.get("allocated_count") or 0))
        candidates = [
            dict(item) for item in module.get("candidates") or []
            if _question_id(item) and _question_id(item) not in reserved_qids
        ]
        wrong = [item for item in candidates if _question_id(item) in wrong_ids]
        wrong.sort(key=lambda item: (-int(item.get("hit_count") or 0), _question_id(item)))
        quota = min(allocation, len(wrong) * 3)
        prioritized: List[Dict[str, Any]] = []
        used: set[str] = set()
        anchors: List[Dict[str, Any]] = []
        for item in wrong:
            if len(prioritized) >= quota:
                break
            qid = _question_id(item)
            prioritized.append(_annotate(
                {**item, "selection_source": "mistake", "anchor_wrong_qid": qid},
                RecommendationMode.MISTAKE,
            ))
            anchors.append(item)
            used.add(qid)

        related_count = semantic_count = neighbor_count = 0
        for anchor in anchors:
            if len(prioritized) >= quota:
                break
            pool = [item for item in candidates if _question_id(item) not in used and _question_id(item) not in wrong_ids]
            pool.sort(
                key=lambda item: (
                    float(item.get("semantic_similarity_score") or -1),
                    _module_candidate_similarity(anchor, item),
                ),
                reverse=True,
            )
            for item in pool[:2]:
                if len(prioritized) >= quota:
                    break
                qid = _question_id(item)
                if not qid or qid in used:
                    continue
                is_semantic = item.get("semantic_similarity_score") is not None
                mode = RecommendationMode.SEMANTIC_SIMILARITY if is_semantic else RecommendationMode.KNOWLEDGE_NEIGHBOR
                prioritized.append(_annotate(
                    {**item, "selection_source": "similar", "anchor_wrong_qid": _question_id(anchor)},
                    mode,
                    similarity_capability="semantic_embedding" if is_semantic else "knowledge_overlap",
                ))
                used.add(qid)
                related_count += 1
                semantic_count += int(is_semantic)
                neighbor_count += int(not is_semantic)

        mastery_candidates = [
            _annotate({**item, "selection_source": "mastery"}, RecommendationMode.WEAK_MASTERY)
            for item in candidates if _question_id(item) not in used
        ]
        mastery_slots = max(0, allocation - len(prioritized))
        planned_mastery = mastery_candidates[:mastery_slots]
        planned = prioritized + planned_mastery
        reserved_qids.update(_question_id(item) for item in planned if _question_id(item))
        module["candidates"] = planned + mastery_candidates[mastery_slots:]
        module["personalization"] = {
            "allocated_count": allocation,
            "wrong_question_count": len(wrong),
            "personalized_quota": quota,
            "mistake_question_slots": len(anchors),
            "similar_question_slots": related_count,
            "semantic_similarity_slots": semantic_count,
            "knowledge_neighbor_slots": neighbor_count,
            "mastery_question_slots": len(planned_mastery),
        }
        for key in totals:
            totals[key] += int(module["personalization"].get(key) or 0)
        details.append({"module_key": module.get("module_key"), **module["personalization"]})
    return {
        "strategy": "module_explicit_recommendation_mix_v2",
        "priority_order": ["module_allocation", "mistake", "semantic_similarity", "knowledge_neighbor", "weak_mastery", "deduplicate"],
        "recommendation_modes": [mode.value for mode in RecommendationMode],
        **totals,
        "modules": details,
    }


class MistakeMasteryStandardStrategy:
    name = DEFAULT_STRATEGY

    def generate(self, context: PersonalizationContext) -> PersonalizationResult:
        limit = max(int(context.total_limit or 0), 0) or len(context.standard_questions)
        candidates = list(context.candidates)
        wrong_qids = _student_wrong_question_ids(context.conn, context.student_id)
        wrong_items = [q for q in candidates if _question_id(q) in wrong_qids]
        wrong_tags = set().union(*(_question_tags(q) for q in wrong_items)) if wrong_items else set()
        related = [q for q in candidates if q not in wrong_items and _question_tags(q) & wrong_tags]
        wrong_items.sort(key=_question_id)
        related.sort(key=lambda q: (-float(q.get("semantic_similarity_score") or -1), _question_id(q)))

        selected: List[Dict[str, Any]] = []
        seen: set[str] = set()
        mistake_quota = min(limit, len(wrong_items) * 3)
        mistake_stage = [
            _annotate(q, RecommendationMode.MISTAKE) for q in wrong_items
        ] + [
            _annotate(
                q,
                RecommendationMode.SEMANTIC_SIMILARITY
                if q.get("semantic_similarity_score") is not None
                else RecommendationMode.KNOWLEDGE_NEIGHBOR,
            )
            for q in related
        ]
        mistake_count = _take_unique(selected, mistake_stage, seen, mistake_quota)

        name_scores = _knowledge_name_scores(context.conn, context.mastery_scores)
        weak_count = max(1, ceil(len(name_scores) / 3)) if name_scores else 0
        weak_names = {name for name, _ in sorted(name_scores.items(), key=lambda item: item[1])[:weak_count]}
        mastery_pool = [q for q in candidates if _question_tags(q) & weak_names]
        mastery_pool.sort(
            key=lambda q: (
                min((name_scores.get(tag, 1.0) for tag in _question_tags(q) if tag in name_scores), default=1.0),
                _question_id(q),
            )
        )
        mastery_count = _take_unique(
            selected,
            (_annotate(q, RecommendationMode.WEAK_MASTERY) for q in mastery_pool),
            seen,
            max(limit - len(selected), 0),
        )
        fallback = [_annotate(q, RecommendationMode.STANDARD_PAPER_FALLBACK) for q in context.standard_questions]
        standardized_count = _take_unique(selected, fallback, seen, max(limit - len(selected), 0))
        standardized_count += _take_unique(
            selected,
            (_annotate(q, RecommendationMode.STANDARD_PAPER_FALLBACK) for q in candidates),
            seen,
            max(limit - len(selected), 0),
        )
        mode_counts = {mode.value: 0 for mode in RecommendationMode}
        for row in selected:
            mode = str(row.get("recommendation_mode") or "")
            if mode in mode_counts:
                mode_counts[mode] += 1
        return PersonalizationResult(
            questions=selected[:limit],
            metadata={
                "strategy": self.name,
                # Kept for old clients; recommendation_modes is the canonical contract.
                "priority_order": ["mistakes", "mastery", "standardized"],
                "recommendation_modes": [mode.value for mode in RecommendationMode],
                "mode_counts": mode_counts,
                "wrong_question_count": len(wrong_items),
                "mistake_priority_count": mistake_count,
                "mastery_priority_count": mastery_count,
                "standardized_fallback_count": standardized_count,
                "weak_knowledge_count": len(weak_names),
            },
        )


register_strategy(MistakeMasteryStandardStrategy())


__all__ = [
    "DEFAULT_STRATEGY",
    "RecommendationMode",
    "PersonalizationContext",
    "PersonalizationResult",
    "PersonalizationStrategy",
    "register_strategy",
    "available_strategies",
    "generate_personalized_questions",
    "student_wrong_question_ids",
    "apply_module_mistake_mastery_mix",
]
