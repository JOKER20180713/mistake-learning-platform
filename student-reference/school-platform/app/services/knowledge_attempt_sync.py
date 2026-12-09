# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from flask import current_app

from app.db import get_request_db_connection
from app.postgres_db import postgres_enabled


PROJ_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJ_ROOT.parent
OCCURRENCE_TABLE = "analytics_student_knowledge_question_occurrences"


def _canonical_source_type(value: Any) -> str:
    """Collapse UI entry points that refer to the same material namespace."""
    raw = str(value or "").strip().lower()
    if raw in {"real_paper", "student_question_bank", "question_bank", "paper"}:
        return "paper"
    if raw in {"mistake", "mistakes", "mistake_book"}:
        return "mistake_book"
    if raw in {"practice", "practice_book", "ai_practice_book"}:
        return "practice_book"
    return raw or "material"


def _legacy_source_parts(source: Any, question_id: Any) -> tuple[str, str]:
    text = str(source or "").strip()
    if ":" in text:
        raw_type, source_id = text.split(":", 1)
        return _canonical_source_type(raw_type), source_id.strip() or str(question_id)
    return _canonical_source_type(text or "legacy"), text or str(question_id)


def _default_real_paper_root() -> Path:
    candidates = [
        WORKSPACE_ROOT / "学校试卷",
        WORKSPACE_ROOT / "11_数学",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _real_paper_root() -> Path:
    configured = os.getenv("REAL_PAPER_ROOT") or current_app.config.get("REAL_PAPER_ROOT")
    return Path(configured).resolve() if configured else _default_real_paper_root().resolve()


def ensure_student_knowledge_question_results_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_student_knowledge_question_results (
            student_id INTEGER NOT NULL,
            knowledge_point_id INTEGER NOT NULL,
            question_id TEXT NOT NULL,
            sub_weight REAL NOT NULL DEFAULT 1.0,
            score REAL,
            source TEXT,
            assigned_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (student_id, knowledge_point_id, question_id)
        )
        """
    )
    rows = conn.execute("PRAGMA table_info(analytics_student_knowledge_question_results)").fetchall()
    cols = {row["name"] if hasattr(row, "keys") else row[1] for row in rows}
    if "qid" in cols and "question_id" not in cols:
        conn.execute(
            "ALTER TABLE analytics_student_knowledge_question_results RENAME COLUMN qid TO question_id"
        )
        cols.remove("qid")
        cols.add("question_id")
    additions = {
        "sub_weight": "REAL NOT NULL DEFAULT 1.0",
        "score": "REAL",
        "source": "TEXT",
        "assigned_at": "TEXT DEFAULT CURRENT_TIMESTAMP",
        "last_updated": "TEXT DEFAULT CURRENT_TIMESTAMP",
    }
    for col, ddl_type in additions.items():
        if col not in cols:
            conn.execute(
                f"ALTER TABLE analytics_student_knowledge_question_results ADD COLUMN {col} {ddl_type}"
            )

    # The compatibility table above keeps one latest row per formal qid for
    # search/recommendation exclusions. Mastery uses material occurrences:
    # idempotent inside one material, countable again from another source.
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {OCCURRENCE_TABLE} (
            student_id BIGINT NOT NULL,
            knowledge_point_id BIGINT NOT NULL,
            question_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_id TEXT NOT NULL,
            sub_weight REAL NOT NULL DEFAULT 1.0,
            score REAL,
            source TEXT,
            assigned_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_updated TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (
                student_id, knowledge_point_id, question_id,
                source_type, source_id
            )
        )
        """
    )
    conn.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_askqo_student_source
        ON {OCCURRENCE_TABLE}(student_id, source_type, source_id)
        """
    )

    occurrence_count = int(
        conn.execute(f"SELECT COUNT(*) FROM {OCCURRENCE_TABLE}").fetchone()[0]
    )
    if occurrence_count == 0:
        legacy_rows = conn.execute(
            """
            SELECT student_id, knowledge_point_id, question_id, sub_weight,
                   score, source, assigned_at, last_updated
            FROM analytics_student_knowledge_question_results
            """
        ).fetchall()
        backfill_values = []
        for row in legacy_rows:
            source_type, source_id = _legacy_source_parts(row[5], row[2])
            backfill_values.append(
                (
                    row[0], row[1], row[2], source_type, source_id,
                    row[3], row[4], row[5], row[6], row[7],
                )
            )
        if backfill_values:
            conn.executemany(
                f"""
                INSERT INTO {OCCURRENCE_TABLE}
                    (student_id, knowledge_point_id, question_id,
                     source_type, source_id, sub_weight, score, source,
                     assigned_at, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(
                    student_id, knowledge_point_id, question_id,
                    source_type, source_id
                ) DO NOTHING
                """,
                backfill_values,
            )


def _paper_id_parts(paper_id: str) -> tuple[str, str]:
    text = str(paper_id or "").strip()
    if "::" in text:
        subject_dir, source_paper_id = text.split("::", 1)
        return subject_dir.strip(), source_paper_id.strip()
    return "", text


def find_paper_json_path(paper_id: str) -> Path | None:
    if str(paper_id or "").strip().startswith("QB-"):
        try:
            from app.routes.school_teacher.question_bank import _paper_page_json_path

            db_path = Path(current_app.config["SQLITE_PATH"])
            with (get_request_db_connection(row_factory=True) if postgres_enabled() else sqlite3.connect(str(db_path))) as conn:
                if not postgres_enabled():
                    conn.row_factory = sqlite3.Row
                paper = conn.execute(
                    """
                    SELECT p.*
                    FROM question_bank_resource_nodes n
                    JOIN question_bank_papers p ON p.paper_id=n.resource_id
                    WHERE n.node_uid=? AND n.status='active'
                      AND n.node_kind='file' AND n.resource_table='question_bank_papers'
                    LIMIT 1
                    """,
                    (str(paper_id).strip(),),
                ).fetchone()
            return _paper_page_json_path(paper) if paper else None
        except Exception:
            current_app.logger.exception("resolve question-bank paper json failed: %s", paper_id)
            return None

    subject_dir, source_paper_id = _paper_id_parts(paper_id)
    if not source_paper_id:
        return None

    root = _real_paper_root()
    search_roots: list[Path] = []
    if subject_dir:
        direct = root / subject_dir
        if direct.exists():
            search_roots.append(direct)
    search_roots.append(root)

    seen: set[Path] = set()
    for base in search_roots:
        if base in seen or not base.exists():
            continue
        seen.add(base)
        for folder in base.rglob(f"{source_paper_id}*"):
            if not folder.is_dir():
                continue
            preferred = folder / "paper.json"
            if preferred.is_file():
                return preferred
            json_files = sorted(
                p for p in folder.glob("*.json")
                if p.name not in {"report.json", "failed_assets.json"}
            )
            if json_files:
                return json_files[0]
    return None


def _load_records_by_question_id(paper_json: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(paper_json.read_text(encoding="utf-8"))
    except Exception:
        return {}
    records = data.get("records") if isinstance(data, dict) else data
    if not isinstance(records, list):
        return {}

    knowledge_by_qid: dict[str, list[str]] = {}
    if isinstance(data, dict):
        raw_html = (
            data.get("display_content_html")
            or data.get("content_html")
            or data.get("html")
            or data.get("raw_content_html")
            or ""
        )
        if raw_html:
            try:
                from app.routes.school_teacher.question_bank import _preview_knowledge_tags_by_qid

                knowledge_by_qid = _preview_knowledge_tags_by_qid(str(raw_html))
            except Exception:
                current_app.logger.exception("extract question-bank knowledge tags failed: %s", paper_json)

    out: dict[str, dict[str, Any]] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        qid = str(rec.get("qid") or rec.get("question_id") or "").strip()
        if qid:
            if not rec.get("knowledge_tags") and knowledge_by_qid.get(qid):
                rec = {**rec, "knowledge_tags": knowledge_by_qid[qid]}
            out[qid] = rec
    return out


_TAG_SUFFIX_RE = re.compile(r"(解读|解析|知识点|考点)$")


def _normalize_tag(tag: str) -> str:
    text = re.sub(r"\s+", "", str(tag or "").strip())
    while True:
        next_text = _TAG_SUFFIX_RE.sub("", text)
        if next_text == text:
            return text
        text = next_text


def _kp_has_children(conn: sqlite3.Connection, kp_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM curriculum_knowledge_points WHERE parent_id=? LIMIT 1",
        (kp_id,),
    ).fetchone()
    return bool(row)


def _sort_kp_candidates(conn: sqlite3.Connection, rows: list[sqlite3.Row | tuple]) -> list[int]:
    scored: list[tuple[int, int]] = []
    for row in rows:
        kp_id = int(row["id"] if hasattr(row, "keys") else row[0])
        scored.append((1 if _kp_has_children(conn, kp_id) else 0, kp_id))
    return [kp_id for _has_children, kp_id in sorted(scored)]


def match_knowledge_point_ids(
    conn: sqlite3.Connection,
    tags: list[Any],
    subject_id: int | None = None,
) -> list[int]:
    matched: list[int] = []
    seen: set[int] = set()

    for raw_tag in tags:
        tag = str(raw_tag or "").strip()
        normalized = _normalize_tag(tag)
        if not normalized:
            continue

        subject_sql = " AND subject_id=?" if subject_id is not None else ""
        subject_params: tuple[Any, ...] = (int(subject_id),) if subject_id is not None else ()
        candidate_rows = conn.execute(
            f"SELECT id FROM curriculum_knowledge_points WHERE name=?{subject_sql}",
            (tag, *subject_params),
        ).fetchall()
        if not candidate_rows and normalized != tag:
            candidate_rows = conn.execute(
                f"SELECT id FROM curriculum_knowledge_points WHERE name=?{subject_sql}",
                (normalized, *subject_params),
            ).fetchall()
        if not candidate_rows:
            like = f"%{normalized}%"
            candidate_rows = conn.execute(
                f"""
                SELECT id
                FROM curriculum_knowledge_points
                WHERE REPLACE(name, ' ', '') LIKE ?
                {subject_sql}
                LIMIT 20
                """,
                (like, *subject_params),
            ).fetchall()

        for kp_id in _sort_kp_candidates(conn, candidate_rows):
            if _kp_has_children(conn, kp_id):
                continue
            if kp_id not in seen:
                seen.add(kp_id)
                matched.append(kp_id)

    return matched


def _fetch_attempt_rows(
    conn: sqlite3.Connection,
    student_id: int,
    paper_id: str,
    submit_batch_id: str | None = None,
) -> list[sqlite3.Row]:
    params: list[Any] = [student_id, paper_id]
    where = ["student_id=?", "paper_id=?"]
    if submit_batch_id:
        where.append("submit_batch_id=?")
        params.append(submit_batch_id)
    return conn.execute(
        f"""
        SELECT question_id,
               MIN(is_correct) AS score,
               COALESCE(
                   NULLIF(MAX(scene_type), ''),
                   NULLIF(MAX(source), ''),
                   'material'
               ) AS source_type
        FROM learning_student_question_attempts
        WHERE {' AND '.join(where)}
        GROUP BY question_id
        """,
        params,
    ).fetchall()


def _resolve_formal_qid(conn: sqlite3.Connection, source_qid: str) -> str:
    """Validate and return a canonical formal-bank qid."""
    value = str(source_qid or "").strip()
    if not value:
        return ""
    row = conn.execute(
        "SELECT qid FROM question_bank_questions WHERE qid=? LIMIT 1",
        (value,),
    ).fetchone()
    return str(row[0]).strip() if row else ""


def _formal_question_knowledge_point_ids(
    conn: sqlite3.Connection, formal_qid: str
) -> list[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT qkp.knowledge_point_id
        FROM question_bank_questions q
        JOIN question_bank_question_knowledge_points qkp
          ON qkp.question_id=q.id
        WHERE q.qid=?
        ORDER BY qkp.knowledge_point_id
        """,
        (formal_qid,),
    ).fetchall()
    return [int(row[0]) for row in rows]


def sync_paper_attempts_to_student_knowledge_question_results(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    paper_id: str,
    submit_batch_id: str | None = None,
    refresh_mastery: bool = True,
    resolve_paper_json: bool = True,
) -> dict[str, int | str]:
    """Write real-paper attempts into student_knowledge_question_results.

    The source is student_question_attempts. Each big question is written once
    per matched knowledge point using question_id.
    """
    paper_id = str(paper_id or "").strip()
    if not student_id or not paper_id:
        return {"inserted": 0, "questions": 0, "unmapped_questions": 0, "paper_json": ""}

    ensure_student_knowledge_question_results_table(conn)
    paper_json = find_paper_json_path(paper_id) if resolve_paper_json else None
    rows = _fetch_attempt_rows(conn, student_id, paper_id, submit_batch_id)

    inserted = 0
    unmapped_questions = 0
    qids = list(dict.fromkeys(str(row["question_id"] if hasattr(row, "keys") else row[0]).strip() for row in rows))
    formal_map: dict[str, str] = {}
    kp_map: dict[str, list[int]] = {}
    if qids:
        marks = ",".join("?" for _ in qids)
        for row in conn.execute(f"SELECT qid FROM question_bank_questions WHERE qid IN ({marks})", tuple(qids)).fetchall():
            formal_map[str(row[0]).strip()] = str(row[0]).strip()
        formal_qids = list(formal_map.values())
        if formal_qids:
            marks = ",".join("?" for _ in formal_qids)
            for row in conn.execute(
                f"""SELECT q.qid, qkp.knowledge_point_id
                    FROM question_bank_questions q
                    JOIN question_bank_question_knowledge_points qkp ON qkp.question_id=q.id
                    WHERE q.qid IN ({marks})
                    ORDER BY q.qid, qkp.knowledge_point_id""",
                tuple(formal_qids),
            ).fetchall():
                kp_map.setdefault(str(row[0]).strip(), []).append(int(row[1]))

    compatibility_values = []
    occurrence_values = []
    for row in rows:
        question_id = str(row["question_id"] if hasattr(row, "keys") else row[0]).strip()
        formal_qid = formal_map.get(question_id, "")
        score = float(row["score"] if hasattr(row, "keys") else row[1])
        raw_source_type = row["source_type"] if hasattr(row, "keys") else row[2]
        source_type = _canonical_source_type(raw_source_type)
        source_value = f"{source_type}:{paper_id}"
        kp_ids = kp_map.get(formal_qid, [])
        if not formal_qid or not kp_ids:
            unmapped_questions += 1
            continue
        for kp_id in kp_ids:
            compatibility_values.append(
                (student_id, kp_id, formal_qid, score, source_value)
            )
            occurrence_values.append(
                (
                    student_id, kp_id, formal_qid, source_type,
                    paper_id, score, source_value,
                )
            )

    if occurrence_values:
        conn.executemany(
            """INSERT INTO analytics_student_knowledge_question_results
                (student_id, knowledge_point_id, question_id, sub_weight, score, source, assigned_at, last_updated)
                VALUES (?, ?, ?, 1.0, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(student_id, knowledge_point_id, question_id) DO UPDATE SET
                    score=excluded.score, source=excluded.source, last_updated=CURRENT_TIMESTAMP""",
            compatibility_values,
        )
        conn.executemany(
            f"""
            INSERT INTO {OCCURRENCE_TABLE}
                (student_id, knowledge_point_id, question_id,
                 source_type, source_id, sub_weight, score, source,
                 assigned_at, last_updated)
            VALUES (?, ?, ?, ?, ?, 1.0, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ON CONFLICT(
                student_id, knowledge_point_id, question_id,
                source_type, source_id
            ) DO UPDATE SET
                score=excluded.score,
                source=excluded.source,
                last_updated=CURRENT_TIMESTAMP
            """,
            occurrence_values,
        )
        inserted = len(occurrence_values)

    if refresh_mastery and inserted:
        from app.services.mastery_hierarchy_cache import refresh_student_mastery_caches

        affected_kp_ids = sorted({int(value[1]) for value in occurrence_values})
        marks = ",".join("?" for _ in affected_kp_ids)
        affected_subject_ids = {
            int(row[0])
            for row in conn.execute(
                f"SELECT DISTINCT subject_id FROM curriculum_knowledge_points WHERE id IN ({marks})",
                tuple(affected_kp_ids),
            ).fetchall()
        }
        refresh_student_mastery_caches(
            conn,
            student_id,
            subject_ids=affected_subject_ids,
            commit=False,
        )

    return {
        "inserted": inserted,
        "questions": len(rows),
        "unmapped_questions": unmapped_questions,
        "paper_json": str(paper_json),
    }
