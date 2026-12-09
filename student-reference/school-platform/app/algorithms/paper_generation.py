"""One paper-generation engine with pluggable selection strategies."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json
import math
import random
from importlib import import_module
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Mapping, Protocol, Sequence

from .diagnosis import rank_strong_items
from .mastery import DEFAULT_MASTERY_POLICY, layer_code, normalize_rate
from app.services.ailearning.paper_format import (
    build_paper_format,
    format_brief,
    normalize_question_type,
    question_type_counts,
    question_type_rank,
)


COVERAGE = "coverage"
REMEDIAL = "remedial"
ADVANCED = "advanced"
TARGETED = "targeted"
LAYERED = "layered"
RETENTION = "retention"

_SOURCE_QUESTION_METADATA_CACHE: dict[tuple[str, str, int], dict[str, Any]] = {}


@dataclass(frozen=True)
class StrategyResult:
    payload: Dict[str, Any]
    status: int = 200


class PaperStrategy(Protocol):
    name: str
    description: str

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        ...

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        ...


class PaperGenerationEngine:
    def __init__(self) -> None:
        self._strategies: dict[str, PaperStrategy] = {}

    def register(self, strategy: PaperStrategy) -> PaperStrategy:
        name = str(getattr(strategy, "name", "") or "").strip()
        if not name:
            raise ValueError("paper_strategy_name_required")
        self._strategies[name] = strategy
        return strategy

    def available_strategies(self) -> list[dict[str, str]]:
        return [
            {"name": name, "description": self._strategies[name].description}
            for name in sorted(self._strategies)
        ]

    def execute(self, strategy_name: str, data: Mapping[str, Any], *, persist: bool = False) -> StrategyResult:
        strategy = self._strategies.get(str(strategy_name or "").strip())
        if strategy is None:
            raise ValueError(f"unknown_paper_strategy:{strategy_name}")
        return strategy.generate(data) if persist else strategy.preview(data)


class LegacyServiceStrategy:
    """Temporary adapter while mature selectors move behind the new contract."""

    def __init__(
        self,
        *,
        name: str,
        description: str,
        module: str,
        preview_function: str,
        generate_function: str,
    ) -> None:
        self.name = name
        self.description = description
        self.module = module
        self.preview_function = preview_function
        self.generate_function = generate_function

    def _call(self, function_name: str, data: Mapping[str, Any]) -> StrategyResult:
        function = getattr(import_module(self.module), function_name)
        result = function(dict(data))
        if isinstance(result, tuple) and len(result) == 2:
            payload, status = result
            return StrategyResult(dict(payload or {}), int(status or 200))
        return StrategyResult(dict(result or {}), 200)

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._call(self.preview_function, data)

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._call(self.generate_function, data)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _truthy(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off"}


def _subject_name(conn: Any, subject_id: int) -> str:
    try:
        row = conn.execute("SELECT name FROM curriculum_subjects WHERE id=?", (subject_id,)).fetchone()
        return str(row[0] or "") if row else ""
    except Exception:
        return ""


def _table_exists(conn: Any, table: str) -> bool:
    try:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (table,)
        ).fetchone() is not None
    except Exception:
        return False


def _generated_qids_by_source(conn: Any, student_id: int, source: str) -> set[str]:
    """Return active generated practice qids for one student and producer."""
    if not student_id or not source:
        return set()
    if not _table_exists(conn, "learning_practice_books") or not _table_exists(conn, "learning_practice_book_items"):
        return set()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT item.qid
            FROM learning_practice_book_items item
            JOIN learning_practice_books book ON book.id=item.book_id
            WHERE book.student_id=?
              AND COALESCE(book.source, '')=?
              AND COALESCE(book.status, '') NOT IN ('已删除', '作废', 'archived', 'deleted')
              AND COALESCE(item.qid, '')<>''
            """,
            (student_id, source),
        ).fetchall()
    except Exception:
        return set()
    return {str(row[0] or "").strip() for row in rows if str(row[0] or "").strip()}


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip().replace("T", " ")
    if not text:
        return None
    try:
        return datetime.fromisoformat(text[:19])
    except ValueError:
        return None


def _retention_candidates(
    conn: Any,
    *,
    student_id: int,
    subject_id: int,
    older_than_days: int = 30,
    requested_kp_ids: Iterable[int] = (),
    as_of: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return due leaf knowledge points with deterministic weighted sampling keys."""
    from app.services.ailearning.paper_queue import ensure_paper_queue_tables, selection_state

    ensure_paper_queue_tables(conn)
    now = as_of or datetime.now()
    cutoff = now - timedelta(days=max(1, older_than_days))
    requested = {_as_int(value) for value in requested_kp_ids if _as_int(value) > 0}
    rows = conn.execute(
        """
        SELECT skm.knowledge_point_id,
               COALESCE(kp.name, '') AS knowledge_name,
               skm.mastery_score,
               skm.last_practiced,
               COALESCE(skm.practice_count, 0) AS practice_count
        FROM analytics_student_knowledge_mastery skm
        JOIN curriculum_knowledge_points kp ON kp.id=skm.knowledge_point_id
        WHERE skm.student_id=?
          AND COALESCE(skm.practice_count, 0)>0
          AND NOT EXISTS (
              SELECT 1 FROM curriculum_knowledge_points child
              WHERE child.parent_id=skm.knowledge_point_id
          )
          AND EXISTS (
              SELECT 1
              FROM question_bank_question_knowledge_points qkp
              JOIN question_bank_questions q ON q.id=qkp.question_id AND q.status='active'
              JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
              WHERE qkp.knowledge_point_id=skm.knowledge_point_id AND p.subject_id=?
          )
        """,
        (student_id, subject_id),
    ).fetchall()
    history = selection_state(
        conn, student_id=student_id, subject_id=subject_id, strategy=RETENTION
    )
    candidates: list[dict[str, Any]] = []
    for row in rows:
        kp_id = int(row[0])
        if requested and kp_id not in requested:
            continue
        last_practiced = _parse_datetime(row[3])
        if last_practiced is None or last_practiced > cutoff:
            continue
        review = history.get(kp_id, {"selection_count": 0, "next_eligible_at": ""})
        next_due = _parse_datetime(review["next_eligible_at"])
        if next_due and next_due > now:
            continue
        age_days = max(older_than_days, (now - last_practiced).days)
        mastery = normalize_rate(row[2])
        # Older and less secure knowledge receives more probability, while a
        # tiny floor keeps strong but very old knowledge in the long-term loop.
        age_weight = 1.0 + max(0, age_days - older_than_days) / max(older_than_days, 1)
        mastery_weight = 0.35 + (1.0 - mastery)
        due_weight = 1.0 + min(int(review["selection_count"]), 4) * 0.1
        weight = max(0.05, age_weight * mastery_weight * due_weight)
        seed_text = f"{student_id}:{subject_id}:{kp_id}:{now.date().isoformat()}"
        seed = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16)
        draw = max(random.Random(seed).random(), 1e-12)
        candidates.append({
            "knowledge_point_id": kp_id,
            "knowledge_name": str(row[1] or "未命名知识点"),
            "mastery": mastery,
            "last_practiced": str(row[3] or ""),
            "days_since_practice": age_days,
            "practice_count": int(row[4] or 0),
            "review_count": int(review["selection_count"]),
            "next_due_at": str(review["next_eligible_at"]),
            "weight": round(weight, 6),
            "sampling_key": -math.log(draw) / weight,
        })
    candidates.sort(key=lambda item: (item["sampling_key"], -item["days_since_practice"], item["knowledge_point_id"]))
    total_weight = sum(float(item["weight"]) for item in candidates) or 1.0
    for item in candidates:
        item["selection_probability"] = round(float(item["weight"]) / total_weight, 6)
    return candidates


def _student_mastery_kps(conn: Any, student_id: int, subject_id: int, *, strongest: bool, limit: int = 12) -> list[int]:
    order = "DESC" if strongest else "ASC"
    rows = conn.execute(
        f"""
        SELECT skm.knowledge_point_id, skm.mastery_score, COALESCE(skm.practice_count, 0) AS practice_count
        FROM analytics_student_knowledge_mastery skm
        WHERE skm.student_id=?
          AND EXISTS (
              SELECT 1
              FROM question_bank_question_knowledge_points qkp
              JOIN question_bank_questions q ON q.id=qkp.question_id AND q.status='active'
              JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
              WHERE qkp.knowledge_point_id=skm.knowledge_point_id AND p.subject_id=?
          )
        ORDER BY skm.mastery_score {order}, practice_count DESC, skm.knowledge_point_id
        LIMIT ?
        """,
        (student_id, subject_id, max(1, min(limit, 50))),
    ).fetchall()
    return [int(row[0]) for row in rows]


def _load_candidates(
    conn: Any,
    *,
    knowledge_point_ids: Iterable[int],
    subject_id: int,
    student_id: int | None,
    exclude_done: bool,
    challenge_first: bool,
    limit: int,
    excluded_qids: Iterable[str] = (),
) -> list[dict[str, Any]]:
    kp_ids = sorted({int(value) for value in knowledge_point_ids if _as_int(value) > 0})
    if not kp_ids:
        return []
    placeholders = ",".join("?" for _ in kp_ids)
    params: list[Any] = [*kp_ids, subject_id]
    done_filter = ""
    if exclude_done and student_id and _table_exists(conn, "learning_student_question_attempts"):
        done_filter = """
          AND NOT EXISTS (
              SELECT 1 FROM learning_student_question_attempts done
              WHERE done.student_id=? AND CAST(done.question_id AS TEXT)=CAST(q.qid AS TEXT)
          )
        """
        params.append(student_id)
    params.append(max(1, min(limit * 5, 500)))
    order = (
        "COALESCE(cpq.score, 0) DESC, COALESCE(cpq.question_order, 0) DESC"
        if challenge_first
        else "hit_count DESC, COALESCE(cpq.question_order, 9999), q.qid"
    )
    rows = conn.execute(
        f"""
        SELECT q.qid, q.canonical_paper_id AS paper_id,
               COALESCE(cpq.question_type, '') AS question_type,
               COALESCE(cpq.score, 0) AS score,
               COALESCE(cpq.question_order, 9999) AS question_order,
               COUNT(DISTINCT qkp.knowledge_point_id) AS hit_count,
               GROUP_CONCAT(DISTINCT qkp.knowledge_point_id) AS hit_kp_ids,
               COALESCE(cpq.source_json_path, '') AS source_json_path,
               COALESCE(q.canonical_source_qid, '') AS canonical_source_qid,
               COALESCE(p.json_path, '') AS paper_json_path
        FROM question_bank_question_knowledge_points qkp
        JOIN question_bank_questions q
          ON q.id=qkp.question_id AND q.status='active'
         AND COALESCE(q.canonical_paper_id, '')<>''
         AND COALESCE(q.canonical_source_qid, '')<>''
        JOIN question_bank_paper_questions cpq
          ON cpq.question_id=q.id AND cpq.paper_id=q.canonical_paper_id
        JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
        WHERE qkp.knowledge_point_id IN ({placeholders}) AND p.subject_id=?
        {done_filter}
        GROUP BY q.id, q.qid, q.canonical_paper_id, q.canonical_source_qid,
                 cpq.question_type, cpq.score, cpq.question_order, cpq.source_json_path,
                 p.json_path
        ORDER BY {order}
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()
    excluded = {str(value or "").strip() for value in excluded_qids if str(value or "").strip()}
    out: list[dict[str, Any]] = []
    for row in rows:
        qid = str(row[0] or "")
        if qid in excluded:
            continue
        hit_ids = [int(value) for value in str(row[6] or "").split(",") if str(value).isdigit()]
        out.append({
            "qid": qid,
            "paper_id": str(row[1] or ""),
            "qtype": normalize_question_type(row[2]),
            "question_type": normalize_question_type(row[2]),
            "score": float(row[3] or 0),
            "question_order": int(row[4] or 9999),
            "hit_count": int(row[5] or 0),
            "hit_kp_ids": hit_ids,
            "_source_json_path": str(row[7] or ""),
            "_canonical_source_qid": str(row[8] or ""),
            "_paper_json_path": str(row[9] or ""),
        })
    _hydrate_candidate_metadata(out)
    if challenge_first:
        out.sort(key=lambda item: (
            -float(item.get("challenge_level") or 0),
            -float(item.get("score") or 0),
            int(item.get("question_order") or 9999),
            str(item.get("qid") or ""),
        ))
    selected = _diversify(out, limit)
    for item in selected:
        item.pop("_source_json_path", None)
        item.pop("_canonical_source_qid", None)
        item.pop("_paper_json_path", None)
    return selected


def _hydrate_candidate_metadata(
    candidates: Sequence[dict[str, Any]],
    *,
    include_difficulty: bool = True,
) -> None:
    """Fill missing DB metadata from the canonical source JSON once per file."""
    resolved_paths: dict[str, Path | None] = {}
    file_cache: dict[str, dict[str, Any]] = {}

    def source_file(path_text: str) -> dict[str, Any] | None:
        if path_text not in resolved_paths:
            resolved_paths[path_text] = _resolve_candidate_source_path(path_text)
        path = resolved_paths[path_text]
        if path is None:
            return None
        cache_key = str(path)
        state = file_cache.get(cache_key)
        if state is None:
            try:
                mtime_ns = path.stat().st_mtime_ns
            except OSError:
                mtime_ns = 0
            state = {
                "path": path,
                "cache_key": cache_key,
                "mtime_ns": mtime_ns,
                "raw_loaded": False,
                "raw": None,
                "parsed": False,
                "rows": [],
                "by_id": {},
            }
            file_cache[cache_key] = state
        return state

    def source_bytes(state: dict[str, Any]) -> bytes | None:
        if not state["raw_loaded"]:
            state["raw_loaded"] = True
            try:
                state["raw"] = state["path"].read_bytes()
            except OSError:
                state["raw"] = None
        return state["raw"]

    def source_rows(state: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        if not state["parsed"]:
            state["parsed"] = True
            raw = source_bytes(state)
            try:
                payload = json.loads(raw.decode("utf-8")) if raw is not None else []
                rows = payload if isinstance(payload, list) else payload.get("questions") or []
                rows = [row for row in rows if isinstance(row, dict)]
            except Exception:
                rows = []
            by_id: dict[str, dict[str, Any]] = {}
            for row in rows:
                for key in ("question_id", "qid", "id"):
                    value = str(row.get(key) or "").strip()
                    if value:
                        by_id[value] = row
            state["rows"] = rows
            state["by_id"] = by_id
        return state["rows"], state["by_id"]

    difficulty_levels = {
        "困难": 4.0,
        "很难": 4.0,
        "较难": 3.0,
        "中等": 2.0,
        "适中": 2.0,
        "一般": 2.0,
        "容易": 1.0,
        "简单": 1.0,
    }
    for item in candidates:
        raw_type = str(item.get("question_type") or "").strip()
        needs_type = not raw_type or normalize_question_type(raw_type) in {"未分类", "未限定", "其他"}
        needs_difficulty = include_difficulty and not str(item.get("difficulty") or "").strip()
        if not needs_type and not needs_difficulty:
            continue
        path_text = str(item.get("_source_json_path") or item.get("_paper_json_path") or "").strip()
        source_record: dict[str, Any] | None = None
        if path_text:
            state = source_file(path_text)
            if state is not None:
                cache_key = state["cache_key"]
                source_id = str(item.get("_canonical_source_qid") or "").strip()
                metadata_key = (cache_key, source_id, state["mtime_ns"])
                if source_id and metadata_key in _SOURCE_QUESTION_METADATA_CACHE:
                    source_record = _SOURCE_QUESTION_METADATA_CACHE[metadata_key]
                if source_record is None:
                    rows, by_id = source_rows(state)
                    source_record = by_id.get(source_id)
                    if source_id and source_record is not None:
                        if len(_SOURCE_QUESTION_METADATA_CACHE) >= 20000:
                            _SOURCE_QUESTION_METADATA_CACHE.clear()
                        _SOURCE_QUESTION_METADATA_CACHE[metadata_key] = source_record
                    if source_record is None:
                        position = _as_int(item.get("question_order"), 0) - 1
                        if 0 <= position < len(rows):
                            source_record = rows[position]
        if source_record:
            if needs_type:
                source_type = (
                    source_record.get("question_type")
                    or source_record.get("type_label")
                    or source_record.get("qtype")
                    or source_record.get("type")
                    or ""
                )
                item["question_type"] = normalize_question_type(source_type)
                item["qtype"] = item["question_type"]
            if needs_difficulty:
                difficulty = str(
                    source_record.get("difficulty_label")
                    or source_record.get("difficulty")
                    or ""
                ).strip()
                item["difficulty"] = difficulty
                item["challenge_level"] = next(
                    (level for label, level in difficulty_levels.items() if label in difficulty),
                    0.0,
                )
        if normalize_question_type(item.get("question_type")) in {"未分类", "未限定"}:
            item["question_type"] = "其他"
            item["qtype"] = "其他"


def _resolve_candidate_source_path(value: Any) -> Path | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    path = Path(raw)
    project_root = Path(__file__).resolve().parents[2]
    content_root = project_root.parent
    candidates = [path] if path.is_absolute() else [
        content_root / "学校试卷" / path,
        content_root / "章节练习" / path,
        content_root / "精品专辑" / path,
        content_root / "专辑库" / path,
        content_root / path,
        project_root / path,
    ]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if resolved.is_file():
                return resolved
        except Exception:
            continue
    return None


def _diversify(candidates: Sequence[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Round-robin by source paper and type after the strategy-specific ranking."""

    buckets: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(deque)
    for raw in candidates:
        row = dict(raw)
        buckets[(str(row.get("paper_id") or ""), str(row.get("question_type") or ""))].append(row)
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    while buckets and len(selected) < limit:
        for key in sorted(list(buckets), key=lambda item: (-len(buckets[item]), item)):
            bucket = buckets.get(key)
            if not bucket:
                buckets.pop(key, None)
                continue
            row = bucket.popleft()
            qid = str(row.get("qid") or "")
            if qid and qid not in seen:
                selected.append(row)
                seen.add(qid)
            if not bucket:
                buckets.pop(key, None)
            if len(selected) >= limit:
                break
    return selected


def _paper_payloads(items: Sequence[Mapping[str, Any]], paper_count: int, title: str) -> list[dict[str, Any]]:
    paper_count = max(1, min(paper_count, 10))
    groups: list[list[dict[str, Any]]] = [[] for _ in range(paper_count)]
    for index, item in enumerate(items):
        row = dict(item)
        normalized_type = normalize_question_type(row.get("question_type") or row.get("qtype"))
        row["question_type"] = normalized_type
        row["qtype"] = normalized_type
        groups[index % paper_count].append(row)
    papers: list[dict[str, Any]] = []
    for index, group in enumerate(groups, start=1):
        if not group:
            continue
        ordered = sorted(
            group,
            key=lambda row: (
                question_type_rank(row.get("question_type") or row.get("qtype")),
                int(row.get("question_order") or 9999),
                str(row.get("qid") or ""),
            ),
        )
        papers.append({
            "index": index,
            "title": f"{title}第{index}套" if paper_count > 1 else title,
            "question_count": len(ordered),
            "question_type_distribution": question_type_counts(
                [row.get("question_type") or row.get("qtype") for row in ordered]
            ),
            "question_type_order": [
                "单选题", "多选题", "填空题", "实验题", "解答题", "其他"
            ],
            "selected_questions": ordered,
        })
    return papers


def _write_papers(
    conn: Any,
    *,
    student_id: int,
    subject: str,
    papers: Sequence[Mapping[str, Any]],
    category: str,
    source: str,
    defer_commit: bool = False,
) -> list[dict[str, Any]]:
    from app.services.ailearning.training_writer import write_practice_book

    created: list[dict[str, Any]] = []
    for paper in papers:
        result = write_practice_book(
            conn,
            student_id=student_id,
            items=paper.get("selected_questions") or [],
            category=category,
            subject=subject,
            name=str(paper.get("title") or source),
            source=source,
        )
        created.append({
            "book_id": result["book_id"],
            "title": paper.get("title"),
            "question_count": len(result["items"]),
            "qids": [row["qid"] for row in result["items"]],
        })
    if not defer_commit:
        conn.commit()
    return created


class TargetedStrategy:
    name = TARGETED
    description = "指定知识点或自动选取薄弱点的专项训练"

    def _build(self, data: Mapping[str, Any], persist: bool) -> StrategyResult:
        from app.db import get_db

        student_id = _as_int(data.get("student_id"))
        subject_id = _as_int(data.get("subject_id") or data.get("subject"), 82)
        if not student_id:
            raise ValueError("missing_student_id")
        conn = get_db()
        kp_ids = [_as_int(value) for value in (data.get("kp_uids") or data.get("knowledge_point_ids") or [])]
        kp_ids = [value for value in kp_ids if value > 0]
        if not kp_ids:
            kp_ids = _student_mastery_kps(conn, student_id, subject_id, strongest=False)
        questions_per_paper = max(1, min(_as_int(data.get("questions_per_paper"), 12), 50))
        paper_count = max(1, min(_as_int(data.get("paper_count"), 1), 10))
        total = questions_per_paper * paper_count
        items = _load_candidates(
            conn,
            knowledge_point_ids=kp_ids,
            subject_id=subject_id,
            student_id=student_id,
            exclude_done=_truthy(data.get("exclude_practiced"), True),
            challenge_first=False,
            limit=total,
        )
        papers = _paper_payloads(items, paper_count, str(data.get("title") or "知识点专项训练"))
        subject = _subject_name(conn, subject_id) or str(data.get("subject_name") or "数学")
        created = _write_papers(
            conn, student_id=student_id, subject=subject, papers=papers,
            category="专项训练", source="专项训练",
            defer_commit=_truthy(data.get("_defer_commit"), False),
        ) if persist and papers else []
        return StrategyResult({
            "engine": "paper-generation-v1",
            "strategy": self.name,
            "created_books": created,
            "plan": {
                "student_id": student_id,
                "subject_id": subject_id,
                "knowledge_point_ids": kp_ids,
                "paper_count": len(papers),
                "questions_per_paper": questions_per_paper,
                "selected_count": len(items),
                "papers": papers,
            },
            "message": "专项训练已生成。" if persist else "专项训练预览已生成。",
        })

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, False)

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, True)


class AdvancedStrategy:
    name = ADVANCED
    description = "从高掌握知识点选取高分值、综合型题目做迁移训练"

    def _build(self, data: Mapping[str, Any], persist: bool) -> StrategyResult:
        from app.db import get_db
        from app.services.ailearning.mastery_report import build_stage_learning_report

        student_id = _as_int(data.get("student_id"))
        subject_id = _as_int(data.get("subject_id") or data.get("subject"), 82)
        if not student_id:
            raise ValueError("missing_student_id")
        conn = get_db()
        threshold = DEFAULT_MASTERY_POLICY.strong_min
        report = build_stage_learning_report(
            conn=conn,
            student_id=student_id,
            subject_id=subject_id,
            include_diagnosis=False,
            start_date=str(data.get("start_date") or "") or None,
            end_date=str(data.get("end_date") or "") or None,
        )
        knowledge_limit = max(1, min(_as_int(data.get("knowledge_limit"), 20), 50))
        strong = rank_strong_items(report.get("knowledge_stats") or [], limit=knowledge_limit)
        strong = [row for row in strong if normalize_rate(row.get("score_rate")) >= threshold]
        requested = {_as_int(value) for value in (data.get("kp_uids") or []) if _as_int(value)}
        if requested:
            strong = [row for row in strong if _as_int(row.get("knowledge_id")) in requested]
        kp_ids = [_as_int(row.get("knowledge_id")) for row in strong if _as_int(row.get("knowledge_id"))]
        requested_questions = max(1, min(_as_int(data.get("questions_per_paper"), 12), 50))
        paper_format = build_paper_format(
            subject_id=subject_id,
            region_rule=data.get("region_rule") or data.get("regionRule") or "national1",
            fallback_questions=requested_questions,
        )
        questions_per_paper = int(paper_format.get("total_questions") or requested_questions)
        paper_count = max(1, min(_as_int(data.get("paper_count"), 1), 10))
        exclude_practiced = _truthy(data.get("exclude_practiced"), True)
        exclude_generated = _truthy(data.get("exclude_generated"), True)
        generated_qids = (
            _generated_qids_by_source(conn, student_id, "AI培优训练")
            if exclude_generated else set()
        )
        items = _load_candidates(
            conn,
            knowledge_point_ids=kp_ids,
            subject_id=subject_id,
            student_id=student_id,
            exclude_done=exclude_practiced,
            challenge_first=True,
            limit=questions_per_paper * paper_count,
            excluded_qids=generated_qids,
        )
        papers = _paper_payloads(items, paper_count, str(data.get("title") or "AI培优训练"))
        for paper in papers:
            paper["paper_index"] = paper.get("index")
            paper["region_rule"] = paper_format.get("region_rule")
            paper["region_label"] = paper_format.get("region_label")
            paper["format_ok"] = int(paper.get("question_count") or 0) >= questions_per_paper
            paper["format_status"] = "题量充足，已按题型排序" if paper["format_ok"] else "候选题量不足"
        selected_by_kp: dict[int, int] = defaultdict(int)
        for item in items:
            for kp_id in item.get("hit_kp_ids") or []:
                selected_by_kp[_as_int(kp_id)] += 1
        strong_modules: list[dict[str, Any]] = []
        for index, row in enumerate(strong, start=1):
            enriched = dict(row)
            kp_id = _as_int(row.get("knowledge_id"))
            enriched["rank"] = index
            enriched["mastery_score"] = normalize_rate(row.get("score_rate"))
            enriched["selected_count"] = selected_by_kp.get(kp_id, 0)
            strong_modules.append(enriched)
        can_generate = (
            len(papers) == paper_count
            and all(bool(paper.get("format_ok")) for paper in papers)
        )
        subject = _subject_name(conn, subject_id) or str(data.get("subject_name") or "数学")
        created = _write_papers(
            conn, student_id=student_id, subject=subject, papers=papers,
            category="AI练习题", source="AI培优训练",
            defer_commit=_truthy(data.get("_defer_commit"), False),
        ) if persist and can_generate else []
        return StrategyResult({
            "engine": "paper-generation-v1",
            "strategy": self.name,
            "created_books": created,
            "plan": {
                "student_id": student_id,
                "subject_id": subject_id,
                "threshold_rate": threshold,
                "threshold_percent": round(threshold * 100, 1),
                "knowledge_point_ids": kp_ids,
                "strong_modules": strong_modules,
                "knowledge_limit": knowledge_limit,
                "region_rule": paper_format.get("region_rule"),
                "region_label": paper_format.get("region_label"),
                "paper_format": {**paper_format, "brief": format_brief(paper_format)},
                "paper_count": len(papers),
                "requested_paper_count": paper_count,
                "questions_per_paper": questions_per_paper,
                "selected_count": len(items),
                "can_generate": can_generate,
                "exclude_practiced": exclude_practiced,
                "exclude_generated": exclude_generated,
                "excluded_generated_count": len(generated_qids),
                "question_type_order": [
                    "单选题", "多选题", "填空题", "实验题", "解答题", "其他"
                ],
                "selection_rule": "strong_mastery_then_high_score_and_cross_source",
                "papers": papers,
            },
            "message": (
                "培优训练已生成并写入练习本。" if persist and created
                else "培优训练预览已生成。" if can_generate
                else "培优候选题不足，未生成练习本。" if papers
                else "当前没有达到培优阈值且有可用题目的知识点。"
            ),
        })

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, False)

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, True)


class RetentionStrategy:
    name = RETENTION
    description = "星火回望：按遗忘间隔概率抽取久未练习的知识点，并轮换下次复习范围"

    def _build(self, data: Mapping[str, Any], persist: bool) -> StrategyResult:
        from app.db import get_db

        student_id = _as_int(data.get("student_id"))
        subject_id = _as_int(data.get("subject_id") or data.get("subject"), 82)
        if not student_id:
            raise ValueError("missing_student_id")
        conn = get_db()
        older_than_days = max(7, min(_as_int(data.get("older_than_days"), 30), 3650))
        requested = [_as_int(value) for value in (data.get("kp_uids") or data.get("knowledge_point_ids") or [])]
        candidates = _retention_candidates(
            conn,
            student_id=student_id,
            subject_id=subject_id,
            older_than_days=older_than_days,
            requested_kp_ids=requested,
        )
        questions_per_paper = max(1, min(_as_int(data.get("questions_per_paper"), 12), 50))
        paper_count = max(1, min(_as_int(data.get("paper_count"), 1), 10))
        knowledge_limit = max(1, min(_as_int(data.get("knowledge_limit"), max(4, questions_per_paper // 2)), 30))
        selected_kps = candidates[:knowledge_limit]
        kp_ids = [int(item["knowledge_point_id"]) for item in selected_kps]
        items = _load_candidates(
            conn,
            knowledge_point_ids=kp_ids,
            subject_id=subject_id,
            student_id=student_id,
            exclude_done=_truthy(data.get("exclude_practiced"), True),
            challenge_first=False,
            limit=questions_per_paper * paper_count,
        )
        papers = _paper_payloads(items, paper_count, str(data.get("title") or "星火回望复习"))
        subject = _subject_name(conn, subject_id) or str(data.get("subject_name") or "数学")
        created = _write_papers(
            conn, student_id=student_id, subject=subject, papers=papers,
            category="复习计划", source="星火回望",
            defer_commit=_truthy(data.get("_defer_commit"), False),
        ) if persist and papers else []
        return StrategyResult({
            "engine": "paper-generation-v1",
            "strategy": self.name,
            "display_name": "星火回望",
            "created_books": created,
            "plan": {
                "student_id": student_id,
                "subject_id": subject_id,
                "older_than_days": older_than_days,
                "knowledge_limit": knowledge_limit,
                "eligible_count": len(candidates),
                "knowledge_point_ids": kp_ids,
                "selected_knowledge_points": selected_kps,
                "paper_count": len(papers),
                "questions_per_paper": questions_per_paper,
                "selected_count": len(items),
                "selection_rule": "spaced_review_weighted_by_age_mastery_and_due_state",
                "papers": papers,
            },
            "message": (
                "星火回望已生成，并已安排下一轮复习时间。" if persist and created
                else "星火回望预览已生成。" if papers
                else "当前没有到期且可用的长期复习知识点。"
            ),
        })

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, False)

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._build(data, True)


class LayeredStrategy:
    name = LAYERED
    description = "按统一 A/B/C 分层自动路由到培优、专项或补差策略"

    def _run(self, data: Mapping[str, Any], persist: bool) -> StrategyResult:
        from app.db import get_db

        ids = data.get("student_ids") or ([data.get("student_id")] if data.get("student_id") else [])
        student_ids = [_as_int(value) for value in ids if _as_int(value)]
        if not student_ids:
            raise ValueError("missing_student_ids")
        subject_id = _as_int(data.get("subject_id") or data.get("subject"), 82)
        conn = get_db()
        results: list[dict[str, Any]] = []
        engine = get_paper_engine()
        for student_id in student_ids[:50]:
            row = conn.execute(
                """
                SELECT AVG(skm.mastery_score)
                FROM analytics_student_knowledge_mastery skm
                WHERE skm.student_id=?
                  AND EXISTS (
                      SELECT 1
                      FROM question_bank_question_knowledge_points qkp
                      JOIN question_bank_questions q
                        ON q.id=qkp.question_id AND q.status='active'
                      JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id
                      WHERE qkp.knowledge_point_id=skm.knowledge_point_id
                        AND p.subject_id=?
                  )
                """,
                (student_id, subject_id),
            ).fetchone()
            has_mastery = bool(row and row[0] is not None)
            mastery = normalize_rate(row[0]) if has_mastery else None
            layer = layer_code(mastery) if has_mastery else ""
            strategy = (
                ADVANCED if layer == "A"
                else REMEDIAL if layer == "C"
                else TARGETED if layer == "B"
                else COVERAGE
            )
            child_data = {**dict(data), "student_id": student_id, "subject_id": subject_id}
            result = engine.execute(strategy, child_data, persist=persist)
            results.append({
                "student_id": student_id,
                "mastery": mastery,
                "layer_code": layer,
                "selected_strategy": strategy,
                "status": result.status,
                "result": result.payload,
            })
        return StrategyResult({
            "engine": "paper-generation-v1",
            "strategy": self.name,
            "students": results,
            "student_count": len(results),
        })

    def preview(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._run(data, False)

    def generate(self, data: Mapping[str, Any]) -> StrategyResult:
        return self._run(data, True)


_ENGINE: PaperGenerationEngine | None = None


def get_paper_engine() -> PaperGenerationEngine:
    global _ENGINE
    if _ENGINE is None:
        engine = PaperGenerationEngine()
        engine.register(LegacyServiceStrategy(
            name=COVERAGE,
            description="按教材范围与题型覆盖生成掌握度测试",
            module="app.services.ailearning.mastery_test",
            preview_function="build_mastery_test_preview",
            generate_function="generate_mastery_test_books",
        ))
        engine.register(LegacyServiceStrategy(
            name=REMEDIAL,
            description="按薄弱模块、错题和知识点缺口生成补差训练",
            module="app.services.ailearning.remedial_training",
            preview_function="build_remedial_training_preview",
            generate_function="generate_remedial_training",
        ))
        engine.register(AdvancedStrategy())
        engine.register(TargetedStrategy())
        engine.register(RetentionStrategy())
        engine.register(LayeredStrategy())
        _ENGINE = engine
    return _ENGINE


def build_advanced_simple_plan(data: Mapping[str, Any]) -> Dict[str, Any]:
    result = get_paper_engine().execute(ADVANCED, {**dict(data), "paper_count": 1, "questions_per_paper": 8})
    plan = result.payload.get("plan") or {}
    modules = [
        {
            "rank": index,
            "module": row.get("knowledge_name") or "未标注知识点",
            "score_rate": normalize_rate(row.get("score_rate")),
            "problem_level": "掌握良好",
            "days": 3,
            "daily": "15-25分钟，2-3道综合/变式题",
            "target": "从熟练掌握提升到综合迁移",
        }
        for index, row in enumerate(plan.get("strong_modules") or [], start=1)
    ]
    return {
        "plan_type": "advanced_simple",
        "created_books": [],
        "student_id": plan.get("student_id"),
        "subject_id": plan.get("subject_id"),
        "threshold_rate": plan.get("threshold_rate", DEFAULT_MASTERY_POLICY.strong_min),
        "weeks": 1 if modules else 0,
        "modules": modules,
        "weekly_plan": [{
            "stage": "第1周",
            "focus": "优势模块变式与迁移",
            "description": "使用培优引擎选出的正式题进行限时训练和回测。",
        }] if modules else [],
        "message": result.payload.get("message"),
    }


__all__ = [
    "COVERAGE", "REMEDIAL", "ADVANCED", "TARGETED", "LAYERED", "RETENTION",
    "StrategyResult", "PaperGenerationEngine", "get_paper_engine",
    "build_advanced_simple_plan",
]
