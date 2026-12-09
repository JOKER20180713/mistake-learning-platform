from typing import Mapping,Any,List,Dict,Iterable

def _question_id(question: Mapping[str, Any]) -> str:
    return str(question.get("qid") or question.get("question_id") or "").strip()

def _question_tags(question: Mapping[str, Any]) -> set[str]:
    return {str(tag).strip() for tag in (question.get("knowledge_tags") or []) if str(tag).strip()}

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
