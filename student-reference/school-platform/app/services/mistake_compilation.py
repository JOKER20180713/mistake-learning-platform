from __future__ import annotations

from collections import OrderedDict
from typing import Any, Iterable, Mapping


DEFAULT_MISTAKE_VOLUME_SIZE = 15
SUBJECT_ORDER = ("语文", "数学", "英语", "物理", "化学", "生物")


def _text(value: Any) -> str:
    return str(value or "").strip()


def display_question_qid(item: Mapping[str, Any]) -> str:
    """Return the parent/formal qid that represents one displayed question."""
    parent_qid = _text(item.get("parent_qid") or item.get("parentQid"))
    if parent_qid:
        return parent_qid

    qid = _text(item.get("qid"))
    item_key = _text(item.get("item_key") or item.get("key") or qid)
    for value in (item_key, qid):
        if "#" in value:
            return value.split("#", 1)[0]
    return qid


def _row_order(entry: tuple[int, Mapping[str, Any]]) -> tuple[str, int, int, int]:
    index, row = entry
    first_seen = _text(
        row.get("item_created_at")
        or row.get("created_at")
        or row.get("book_created_at")
    )
    try:
        book_id = int(row.get("mistake_book_id") or row.get("book_id") or 0)
    except (TypeError, ValueError):
        book_id = 0
    try:
        item_id = int(row.get("item_id") or row.get("id") or 0)
    except (TypeError, ValueError):
        item_id = 0
    return first_seen, book_id, item_id, index


def _subject_sort_key(subject: str) -> tuple[int, str]:
    try:
        return SUBJECT_ORDER.index(subject), subject
    except ValueError:
        return len(SUBJECT_ORDER), subject


def _normalized_item(row: Mapping[str, Any], display_qid: str) -> dict[str, Any]:
    qid = _text(row.get("qid")) or display_qid
    item_key = _text(row.get("item_key")) or qid
    return {
        "qid": qid,
        "parent_qid": _text(row.get("parent_qid")),
        "question_id": row.get("question_id"),
        "paper_id": _text(row.get("paper_id")),
        "item_key": item_key,
        "label": _text(row.get("label")),
        "question_no": _text(row.get("question_no")),
        "paper_question_no": _text(row.get("paper_question_no")),
        "item_type": _text(row.get("item_type")),
        "mistake_book_id": row.get("mistake_book_id") or row.get("book_id"),
        "created_at": _text(row.get("item_created_at") or row.get("created_at")),
    }


def compile_mistake_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    volume_size: int = DEFAULT_MISTAKE_VOLUME_SIZE,
    subject_filter: str = "",
) -> list[dict[str, Any]]:
    """Dynamically group mistake rows into stable single-subject volumes.

    One parent/formal qid counts as one wrong question. Repeated records for the
    same qid do not consume another slot; their leaf labels are merged so a
    compound question still renders all recorded wrong sub-questions.
    """
    if volume_size <= 0:
        raise ValueError("volume_size must be positive")

    requested_subject = _text(subject_filter)
    grouped: dict[str, OrderedDict[str, dict[str, Any]]] = {}
    ordered_rows = sorted(enumerate(rows), key=_row_order)

    for _, row in ordered_rows:
        subject = _text(row.get("subject_text") or row.get("subject"))
        if not subject or (requested_subject and subject != requested_subject):
            continue
        display_qid = display_question_qid(row)
        if not display_qid:
            continue

        questions = grouped.setdefault(subject, OrderedDict())
        first_seen_at = _text(
            row.get("item_created_at")
            or row.get("created_at")
            or row.get("book_created_at")
        )
        updated_at = _text(
            row.get("item_updated_at")
            or row.get("book_updated_at")
            or row.get("updated_at")
            or first_seen_at
        )
        question = questions.get(display_qid)
        if question is None:
            question = {
                "qid": display_qid,
                "first_seen_at": first_seen_at,
                "updated_at": updated_at,
                "items": [],
                "_item_keys": set(),
            }
            questions[display_qid] = question
        elif updated_at and updated_at > _text(question.get("updated_at")):
            question["updated_at"] = updated_at

        item = _normalized_item(row, display_qid)
        unique_item_key = (
            _text(item.get("paper_id")),
            _text(item.get("item_key")),
            _text(item.get("label")),
        )
        if unique_item_key not in question["_item_keys"]:
            question["_item_keys"].add(unique_item_key)
            question["items"].append(item)

    volumes: list[dict[str, Any]] = []
    for subject in sorted(grouped, key=_subject_sort_key):
        questions = list(grouped[subject].values())
        for offset in range(0, len(questions), volume_size):
            volume_questions = questions[offset : offset + volume_size]
            volume_no = offset // volume_size + 1
            items: list[dict[str, Any]] = []
            qids: list[str] = []
            for question in volume_questions:
                qids.append(_text(question.get("qid")))
                items.extend(question.get("items") or [])

            first_seen_values = [
                _text(question.get("first_seen_at"))
                for question in volume_questions
                if _text(question.get("first_seen_at"))
            ]
            updated_values = [
                _text(question.get("updated_at"))
                for question in volume_questions
                if _text(question.get("updated_at"))
            ]
            question_count = len(qids)
            volumes.append({
                "id": f"compiled:{subject}:{volume_no}",
                "kind": "compiled",
                "name": f"{subject}错题合订本 第{volume_no}册",
                "subject": subject,
                "subject_text": subject,
                "source": "错题合订",
                "source_mode": "错题合订",
                "status": "已满" if question_count == volume_size else "待补充",
                "volume_no": volume_no,
                "volume_size": volume_size,
                "question_count": question_count,
                "count": question_count,
                "qids": qids,
                "items": items,
                "created_at": min(first_seen_values) if first_seen_values else "",
                "updated_at": max(updated_values) if updated_values else "",
            })

    return volumes
