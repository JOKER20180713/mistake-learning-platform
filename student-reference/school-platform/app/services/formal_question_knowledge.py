from __future__ import annotations

import sqlite3
from typing import Any, Iterable

from app.services.knowledge_attempt_sync import match_knowledge_point_ids


def normalize_knowledge_tags(value: Any) -> list[str]:
    """Return a stable, de-duplicated list of knowledge tag names."""
    if not isinstance(value, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        tag = str(item or "").strip()
        if tag and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


def sync_formal_question_knowledge_points(
    conn: sqlite3.Connection,
    *,
    question_id: int,
    qid: str,
    knowledge_tags: Iterable[Any],
    replace: bool = False,
    matched_knowledge_point_ids: Iterable[int] | None = None,
    subject_id: int | None = None,
) -> dict[str, Any]:
    """Map parsed knowledge tags onto one canonical formal-bank question.

    This is the single write path used by formal review and by the historical
    backfill command.  AI planning and generated exercises read the resulting
    ``question_bank_question_knowledge_points`` rows.
    """
    tags = normalize_knowledge_tags(list(knowledge_tags or []))
    knowledge_point_ids = (
        [int(value) for value in matched_knowledge_point_ids]
        if matched_knowledge_point_ids is not None
        else match_knowledge_point_ids(conn, tags, subject_id=subject_id)
    )
    formal_qid = str(qid or "").strip()

    if replace:
        conn.execute(
            "DELETE FROM question_bank_question_knowledge_points WHERE question_id=?",
            (int(question_id),),
        )

    for detail_order, knowledge_point_id in enumerate(knowledge_point_ids, start=1):
        conn.execute(
            """
            INSERT INTO question_bank_question_knowledge_points (
                question_id, knowledge_point_id, weight, detail_order, qid
            ) VALUES (?, ?, 1.0, ?, ?)
            ON CONFLICT(question_id, knowledge_point_id) DO UPDATE SET
                detail_order=excluded.detail_order,
                qid=excluded.qid
            """,
            (int(question_id), int(knowledge_point_id), detail_order, formal_qid),
        )

    return {
        "question_id": int(question_id),
        "qid": formal_qid,
        "tag_count": len(tags),
        "matched_count": len(knowledge_point_ids),
        "knowledge_point_ids": knowledge_point_ids,
    }
