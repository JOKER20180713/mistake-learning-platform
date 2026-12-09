# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


def row_value(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        return row.get(key) if isinstance(row, dict) else None


def canonical_source_values(parsed: dict[str, Any], row: Any = None) -> tuple[str, str]:
    """Extract the one concrete paper/source record represented by an intake row."""
    parsed = parsed if isinstance(parsed, dict) else {}
    paper_id = str(parsed.get("paper_id") or row_value(row, "paper_id") or "").strip()
    source_qid = str(
        parsed.get("qid")
        or parsed.get("question_id")
        or row_value(row, "source_qid")
        or ""
    ).strip()
    return paper_id, source_qid


def formal_canonical_source(conn, qid: str) -> dict[str, Any] | None:
    """Return only the persisted canonical source for a formal qid.

    This function deliberately has no association fallback. Missing or broken
    pointers must be repaired explicitly instead of silently selecting another
    occurrence of the same source question.
    """
    key = str(qid or "").strip()
    if not key:
        return None
    row = conn.execute(
        """
        SELECT q.id AS formal_id, q.qid AS formal_qid,
               q.canonical_paper_id, q.canonical_source_qid,
               pq.paper_id, pq.question_id, pq.qid, pq.question_order, pq.question_no,
               pq.section, pq.question_type, pq.score, pq.source_json_path,
               p.paper_title, p.subject_name, p.json_path AS paper_json_path,
               p.source_category, p.paper_kind, p.updated_at
          FROM question_bank_questions q
          JOIN question_bank_paper_questions pq
            ON pq.question_id=q.id AND pq.paper_id=q.canonical_paper_id
          JOIN question_bank_papers p ON p.paper_id=pq.paper_id
         WHERE q.qid=? AND q.status='active'
           AND COALESCE(q.canonical_paper_id, '')<>''
           AND COALESCE(q.canonical_source_qid, '')<>''
         LIMIT 1
        """,
        (key,),
    ).fetchone()
    return {name: row[name] for name in row.keys()} if row else None


def _normalized_path(value: Any) -> str:
    return str(value or "").replace("\\", "/").strip().strip("/").casefold()


def _source_record_from_file(
    source_path: Any,
    question_order: Any,
    cache: dict[str, Any],
) -> dict[str, Any] | None:
    raw_path = str(source_path or "").strip()
    if not raw_path:
        return None
    path = Path(raw_path)
    key = str(path.resolve()) if path.exists() else raw_path
    if key not in cache:
        try:
            cache[key] = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, json.JSONDecodeError):
            cache[key] = None
    document = cache[key]
    records = document.get("records") if isinstance(document, dict) else document
    if not isinstance(records, list):
        return None
    try:
        index = int(question_order or 0) - 1
    except (TypeError, ValueError):
        return None
    if index < 0 or index >= len(records) or not isinstance(records[index], dict):
        return None
    return records[index]


def _source_qid_from_file(
    source_path: Any,
    question_order: Any,
    cache: dict[str, Any],
) -> str:
    record = _source_record_from_file(source_path, question_order, cache)
    if not record:
        return ""
    return str(record.get("qid") or record.get("question_id") or "").strip()


def _tmp_number(value: Any) -> int | None:
    match = re.search(r"(\d+)$", str(value or "").strip())
    return int(match.group(1)) if match else None


def _legacy_source_orders(conn, sources: Iterable[dict[str, Any]]) -> dict[tuple[str, str], int]:
    """Recover the exact ordinal inside an old staging upload.

    Old intake rows did not persist ``source_qid`` or ``question_order``.  Their
    tmp ids were allocated consecutively in source-file order, so a consecutive
    run for the same upload and path is an exact record of that original order.
    A gap starts another import run; this avoids merging later reparses.
    """
    uploads = sorted({str(source.get("upload_id") or "").strip() for source in sources} - {""})
    if not uploads:
        return {}
    placeholders = ",".join("?" for _ in uploads)
    rows = conn.execute(
        f"""
        SELECT upload_id, tmp_qid, source_path
          FROM question_bank_question_sources
         WHERE upload_id IN ({placeholders})
         ORDER BY upload_id, source_path, tmp_qid
        """,
        uploads,
    ).fetchall()
    grouped: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    for row in rows:
        upload_id = str(row_value(row, "upload_id") or "").strip()
        tmp_qid = str(row_value(row, "tmp_qid") or "").strip()
        number = _tmp_number(tmp_qid)
        path = _normalized_path(row_value(row, "source_path"))
        if upload_id and path and tmp_qid and number is not None:
            grouped[(upload_id, path)].append((number, tmp_qid))

    result: dict[tuple[str, str], int] = {}
    for (upload_id, _), values in grouped.items():
        previous: int | None = None
        order = 0
        for number, tmp_qid in sorted(values):
            order = order + 1 if previous is not None and number == previous + 1 else 1
            result[(upload_id, tmp_qid)] = order
            previous = number
    return result


def backfill_formal_canonical_sources(
    conn,
    *,
    qids: Iterable[str] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    """Resolve legacy payload pointers once and persist a strict canonical source."""
    requested = {str(value or "").strip() for value in (qids or []) if str(value or "").strip()}
    params: list[Any] = []
    where = "q.status='active' AND (COALESCE(q.canonical_paper_id, '')='' OR COALESCE(q.canonical_source_qid, '')='')"
    if requested:
        placeholders = ",".join("?" for _ in requested)
        where += f" AND q.qid IN ({placeholders})"
        params.extend(sorted(requested))

    source_rows = conn.execute(
        f"""
        SELECT q.id AS formal_id, q.qid, q.payload_uri,
               s.upload_id, s.tmp_qid, s.source_qid, s.source_path
          FROM question_bank_questions q
          LEFT JOIN question_bank_question_sources s
            ON q.payload_uri=('staging://' || s.upload_id || '/' || s.tmp_qid)
         WHERE {where}
         ORDER BY q.id
        """,
        params,
    ).fetchall()
    by_formal_id: dict[int, list[dict[str, Any]]] = defaultdict(list)
    qid_by_id: dict[int, str] = {}
    payload_by_id: dict[int, str] = {}
    for row in source_rows:
        formal_id = int(row_value(row, "formal_id") or 0)
        if not formal_id:
            continue
        qid_by_id[formal_id] = str(row_value(row, "qid") or "")
        payload_by_id[formal_id] = str(row_value(row, "payload_uri") or "")
        if row_value(row, "source_path"):
            by_formal_id[formal_id].append({name: row[name] for name in row.keys()})

    placement_params: list[Any] = []
    placement_where = "q.status='active' AND (COALESCE(q.canonical_paper_id, '')='' OR COALESCE(q.canonical_source_qid, '')='')"
    if requested:
        placeholders = ",".join("?" for _ in requested)
        placement_where += f" AND q.qid IN ({placeholders})"
        placement_params.extend(sorted(requested))
    placement_rows = conn.execute(
        f"""
        SELECT q.id AS formal_id, pq.paper_id, pq.question_order, pq.source_json_path,
               p.json_path AS paper_json_path
          FROM question_bank_questions q
          JOIN question_bank_paper_questions pq ON pq.question_id=q.id
          JOIN question_bank_papers p ON p.paper_id=pq.paper_id
         WHERE {placement_where}
         ORDER BY q.id, pq.paper_id
        """,
        placement_params,
    ).fetchall()
    placements: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in placement_rows:
        placements[int(row_value(row, "formal_id") or 0)].append(
            {name: row[name] for name in row.keys()}
        )

    all_sources = [source for rows in by_formal_id.values() for source in rows]
    legacy_source_orders = _legacy_source_orders(conn, all_sources)
    paper_rows = conn.execute(
        """
        SELECT paper_id, paper_title, json_path, source_category
          FROM question_bank_papers
         WHERE COALESCE(json_path, '')<>''
        """
    ).fetchall()
    registered_papers = [{name: row[name] for name in row.keys()} for row in paper_rows]

    updates: list[tuple[str, str, int]] = []
    placement_inserts: list[tuple[Any, ...]] = []
    unresolved: list[dict[str, Any]] = []
    source_file_cache: dict[str, Any] = {}
    for formal_id, qid in qid_by_id.items():
        sources = by_formal_id.get(formal_id, [])
        formal_papers = placements.get(formal_id, [])
        if len(sources) != 1:
            unresolved.append({
                "qid": qid,
                "reason": "canonical_payload_source_missing" if not sources else "canonical_payload_source_ambiguous",
                "payload_uri": payload_by_id.get(formal_id, ""),
            })
            continue
        source = sources[0]
        source_path = _normalized_path(source.get("source_path"))
        exact = []
        for placement in formal_papers:
            rel_paths = {
                _normalized_path(placement.get("source_json_path")),
                _normalized_path(placement.get("paper_json_path")),
            } - {""}
            if any(source_path == rel or source_path.endswith("/" + rel) for rel in rel_paths):
                exact.append(placement)
        if len(exact) != 1:
            if not exact:
                matching_papers = []
                for registered in registered_papers:
                    registered_path = _normalized_path(registered.get("json_path"))
                    if registered_path and (
                        source_path == registered_path
                        or source_path.endswith("/" + registered_path)
                    ):
                        matching_papers.append(registered)
                order = legacy_source_orders.get((
                    str(source.get("upload_id") or "").strip(),
                    str(source.get("tmp_qid") or "").strip(),
                ))
                if len(matching_papers) == 1 and order:
                    registered = matching_papers[0]
                    template = conn.execute(
                        """
                        SELECT question_no, section, question_type, score, source_json_path,
                               source_category, source_ref_id, source_label
                          FROM question_bank_paper_questions
                         WHERE paper_id=? AND question_order=?
                         ORDER BY question_id
                         LIMIT 1
                        """,
                        (registered["paper_id"], order),
                    ).fetchone()
                    template_data = (
                        {name: template[name] for name in template.keys()}
                        if template else {}
                    )
                    exact = [{
                        "paper_id": registered["paper_id"],
                        "question_order": order,
                        "source_json_path": registered["json_path"],
                        "paper_json_path": registered["json_path"],
                    }]
                    placement_inserts.append((
                        registered["paper_id"], formal_id, order,
                        str(template_data.get("question_no") or order),
                        str(template_data.get("section") or ""),
                        str(template_data.get("question_type") or ""),
                        template_data.get("score"),
                        str(template_data.get("source_json_path") or registered["json_path"] or ""),
                        str(template_data.get("source_category") or registered.get("source_category") or ""),
                        str(template_data.get("source_ref_id") or registered["paper_id"] or ""),
                        str(template_data.get("source_label") or registered.get("paper_title") or ""),
                        qid,
                    ))
                else:
                    unresolved.append({
                        "qid": qid,
                        "reason": (
                            "canonical_paper_missing"
                            if not matching_papers else "canonical_paper_ambiguous"
                        ),
                        "payload_uri": payload_by_id.get(formal_id, ""),
                    })
                    continue
            else:
                unresolved.append({
                    "qid": qid,
                    "reason": "canonical_paper_ambiguous",
                    "payload_uri": payload_by_id.get(formal_id, ""),
                })
                continue
        source_qid = str(source.get("source_qid") or "").strip()
        if not source_qid:
            source_qid = _source_qid_from_file(
                source.get("source_path"),
                exact[0].get("question_order"),
                source_file_cache,
            )
        paper_id = str(exact[0].get("paper_id") or "").strip()
        if not source_qid or not paper_id:
            unresolved.append({
                "qid": qid,
                "reason": "canonical_identity_incomplete",
                "payload_uri": payload_by_id.get(formal_id, ""),
            })
            continue
        updates.append((paper_id, source_qid, formal_id))

    if apply and placement_inserts:
        conn.executemany(
            """
            INSERT INTO question_bank_paper_questions (
                paper_id, question_id, question_order, question_no, section,
                question_type, score, source_json_path, source_category,
                source_ref_id, source_label, qid, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(paper_id, question_id) DO UPDATE SET
                question_order=excluded.question_order,
                question_no=excluded.question_no,
                section=excluded.section,
                question_type=excluded.question_type,
                score=excluded.score,
                source_json_path=excluded.source_json_path,
                source_category=excluded.source_category,
                source_ref_id=excluded.source_ref_id,
                source_label=excluded.source_label,
                qid=excluded.qid
            """,
            placement_inserts,
        )
    if apply and updates:
        conn.executemany(
            """
            UPDATE question_bank_questions
               SET canonical_paper_id=?, canonical_source_qid=?
             WHERE id=?
               AND (COALESCE(canonical_paper_id, '')='' OR COALESCE(canonical_source_qid, '')='')
            """,
            updates,
        )
        conn.commit()

    return {
        "requested": len(qid_by_id),
        "resolved": len(updates),
        "unresolved": len(unresolved),
        "applied": len(updates) if apply else 0,
        "placements_restored": len(placement_inserts) if apply else 0,
        "unresolved_items": unresolved[:100],
    }


__all__ = [
    "backfill_formal_canonical_sources",
    "canonical_source_values",
    "formal_canonical_source",
    "row_value",
]
