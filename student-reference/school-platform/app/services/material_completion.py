from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable


def _text(value: Any) -> str:
    return str(value or "").strip()


def _attempt_item_key(question_id: Any, sub_question: Any) -> str:
    qid = _text(question_id)
    sub = _text(sub_question)
    if sub.startswith("label:"):
        return f"{qid}#{sub.split(':', 1)[1]}"
    if sub.startswith("sub:"):
        return f"{qid}-sub{sub.split(':', 1)[1]}"
    return qid


def ensure_student_material_completion_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_student_material_completion (
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            current_item_count INTEGER NOT NULL DEFAULT 0,
            judged_item_count INTEGER NOT NULL DEFAULT 0,
            is_complete INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (student_id, paper_id),
            CHECK (current_item_count >= 0),
            CHECK (judged_item_count >= 0),
            CHECK (is_complete IN (0, 1))
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_student_material_completion_status
        ON learning_student_material_completion(student_id, is_complete)
        """
    )


def current_material_item_keys(conn, paper_id: str) -> set[str]:
    material_id = _text(paper_id)
    if not material_id:
        return set()
    if material_id.startswith("book-"):
        try:
            book_id = int(material_id.split("-", 1)[1])
        except (TypeError, ValueError):
            return set()
        from app.services.real_paper.question_builder import _load_generated_book_detail

        detail = _load_generated_book_detail(book_id) or {}
        raw_items = [
            item
            for question in detail.get("questions") or []
            if isinstance(question, dict)
            for item in question.get("mistake_items") or []
            if isinstance(item, dict)
        ]
    else:
        paper = conn.execute(
            "SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1",
            (material_id,),
        ).fetchone()
        if not paper:
            return set()
        from app.routes.school_teacher.question_bank import _paper_page_payload

        payload = _paper_page_payload(conn, paper, "")
        raw_items = [
            item
            for item in payload.get("mistake_items") or []
            if isinstance(item, dict)
        ]
    return {
        _text(item.get("item_key") or item.get("key"))
        for item in raw_items
        if _text(item.get("item_key") or item.get("key"))
    }


def save_student_material_completion(
    conn,
    *,
    student_id: int,
    paper_id: str,
    current_item_keys: Iterable[str],
) -> dict[str, Any]:
    ensure_student_material_completion_table(conn)
    material_id = _text(paper_id)
    current_keys = {_text(key) for key in current_item_keys if _text(key)}
    rows = conn.execute(
        """
        SELECT question_id, sub_question
        FROM learning_student_question_attempts
        WHERE student_id=? AND paper_id=?
          AND judgement_state IN ('correct', 'wrong')
        """,
        (student_id, material_id),
    ).fetchall()
    judged_keys = {
        _attempt_item_key(row["question_id"], row["sub_question"])
        for row in rows
    }
    judged_count = len(current_keys & judged_keys)
    current_count = len(current_keys)
    is_complete = current_count > 0 and judged_count == current_count
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO learning_student_material_completion
            (student_id, paper_id, current_item_count, judged_item_count,
             is_complete, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id, paper_id) DO UPDATE SET
            current_item_count=excluded.current_item_count,
            judged_item_count=excluded.judged_item_count,
            is_complete=excluded.is_complete,
            updated_at=excluded.updated_at
        """,
        (
            student_id,
            material_id,
            current_count,
            judged_count,
            1 if is_complete else 0,
            updated_at,
        ),
    )
    return {
        "student_id": student_id,
        "paper_id": material_id,
        "current_item_count": current_count,
        "judged_item_count": judged_count,
        "unjudged_item_count": max(current_count - judged_count, 0),
        "is_complete": is_complete,
        "updated_at": updated_at,
    }


def refresh_student_material_completion(
    conn,
    *,
    student_id: int,
    paper_id: str,
) -> dict[str, Any]:
    return save_student_material_completion(
        conn,
        student_id=student_id,
        paper_id=paper_id,
        current_item_keys=current_material_item_keys(conn, paper_id),
    )
