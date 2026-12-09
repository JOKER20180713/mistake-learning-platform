# -*- coding: utf-8 -*-
"""Teacher-created daily/weekly plans that land in each student's planner."""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from app.algorithms.mastery import DEFAULT_MASTERY_POLICY, normalize_rate
from app.algorithms.paper_generation import get_paper_engine
from app.db import get_db
from app.services.ailearning.study_planning import ensure_study_planning_tables
from app.services.ailearning.planning_resources import (
    build_resource_progress_matrix,
    resolve_plan_resource_papers,
)
from app.services.ailearning.teacher_tasks import _create_practice_book, _normalize_questions, _student_name
from app.services.ailearning.training_writer import ensure_practice_book_storage
from app.services.ailearning.question_time_estimator import (
    estimator_policy,
    fit_questions_to_minutes,
    max_questions_for_minutes,
)


GOAL_STRATEGIES = {
    "课程同步": ["targeted"],
    "专项提升": ["targeted"],
    "阶段复习": ["retention"],
    # 综合规划会先按学生在具体学科的掌握度分流，不再把补差与培优混排。
    "综合规划": [],
}

COMPREHENSIVE_TRACK_SEQUENCES = {
    # 最后一个学习日由 _strategy_for() 统一安排回望。
    "remedial": ["remedial", "targeted"],
    "advanced": ["advanced", "advanced", "targeted"],
}

LEGACY_GOAL_TRACKS = {
    "补差巩固": "remedial",
    "培优拓展": "advanced",
}

STRATEGY_LABELS = {
    "remedial": "补差巩固",
    "advanced": "培优拓展",
    "targeted": "专项训练",
    "retention": "星火回望",
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def _columns(conn, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def ensure_class_study_planning_tables(conn) -> None:
    ensure_study_planning_tables(conn)
    ensure_practice_book_storage(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_class_study_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id INTEGER NOT NULL,
            class_id INTEGER NOT NULL,
            subject_id INTEGER NOT NULL,
            subject_ids_json TEXT NOT NULL DEFAULT '[]',
            title TEXT NOT NULL,
            period_type TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            goal TEXT NOT NULL DEFAULT '综合规划',
            daily_minutes INTEGER NOT NULL DEFAULT 30,
            status TEXT NOT NULL DEFAULT 'published',
            student_ids_json TEXT NOT NULL DEFAULT '[]',
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_class_study_plans_teacher ON learning_class_study_plans(teacher_id, id DESC)"
    )
    class_plan_columns = _columns(conn, "learning_class_study_plans")
    if "subject_ids_json" not in class_plan_columns:
        conn.execute("ALTER TABLE learning_class_study_plans ADD COLUMN subject_ids_json TEXT NOT NULL DEFAULT '[]'")
    plan_columns = _columns(conn, "learning_study_plans")
    for name, ddl in (
        ("class_plan_id", "INTEGER"),
        ("created_by_teacher_id", "INTEGER"),
        ("period_type", "TEXT NOT NULL DEFAULT 'week'"),
    ):
        if name not in plan_columns:
            conn.execute(f"ALTER TABLE learning_study_plans ADD COLUMN {name} {ddl}")
    task_columns = _columns(conn, "learning_study_plan_tasks")
    for name, ddl in (
        ("teacher_plan_id", "INTEGER"),
        ("subject_id", "INTEGER"),
        ("subject_name", "TEXT"),
        ("source_strategy", "TEXT"),
        ("recommendation_reason", "TEXT"),
    ):
        if name not in task_columns:
            conn.execute(f"ALTER TABLE learning_study_plan_tasks ADD COLUMN {name} {ddl}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_plan_tasks_teacher_plan ON learning_study_plan_tasks(teacher_plan_id, scheduled_date)"
    )


def _plan_dates(start: date, end: date) -> list[date]:
    return [start + timedelta(days=index) for index in range((end - start).days + 1)]


def _strategy_for(goal: str, index: int, total_days: int, track: str = "remedial") -> str:
    if goal == "综合规划" or goal not in GOAL_STRATEGIES:
        if total_days > 1 and index == total_days - 1:
            return "retention"
        sequence = COMPREHENSIVE_TRACK_SEQUENCES.get(track) or COMPREHENSIVE_TRACK_SEQUENCES["remedial"]
        return sequence[index % len(sequence)]
    sequence = GOAL_STRATEGIES[goal]
    return sequence[index % len(sequence)]


def _comprehensive_track(conn, student_id: int, subject_id: int) -> tuple[str, float | None]:
    """Choose one stable weekly track for a student in one subject.

    The shared mastery policy defines A as >=85%.  A-layer subject mastery uses
    the advanced track; B/C and missing evidence use the remedial track.  A
    conservative remedial default keeps comprehensive planning personalized
    without falling back to the standardized coverage strategy.
    """
    if not _columns(conn, "analytics_student_knowledge_mastery"):
        return "remedial", None
    question_columns = _columns(conn, "question_bank_questions")
    if "canonical_paper_id" in question_columns:
        paper_joins = "JOIN question_bank_papers p ON p.paper_id=q.canonical_paper_id"
    elif _columns(conn, "question_bank_paper_questions"):
        paper_joins = (
            "JOIN question_bank_paper_questions cpq ON cpq.question_id=q.id "
            "JOIN question_bank_papers p ON p.paper_id=cpq.paper_id"
        )
    else:
        return "remedial", None
    try:
        row = conn.execute(
            f"""
            SELECT AVG(skm.mastery_score)
            FROM analytics_student_knowledge_mastery skm
            WHERE skm.student_id=?
              AND EXISTS (
                  SELECT 1
                  FROM question_bank_question_knowledge_points qkp
                  JOIN question_bank_questions q
                    ON q.id=qkp.question_id AND q.status='active'
                  {paper_joins}
                  WHERE qkp.knowledge_point_id=skm.knowledge_point_id
                    AND p.subject_id=?
              )
            """,
            (student_id, subject_id),
        ).fetchone()
    except Exception:
        return "remedial", None
    if not row or row[0] is None:
        return "remedial", None
    mastery = normalize_rate(row[0])
    track = "advanced" if mastery >= DEFAULT_MASTERY_POLICY.strong_min else "remedial"
    return track, mastery


def _question_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    plan = payload.get("plan") or {}
    papers = plan.get("papers") or payload.get("paper_units") or []
    rows: list[dict[str, Any]] = []
    for paper in papers:
        for question in paper.get("selected_questions") or []:
            rows.append({
                **question,
                "paper_id": question.get("canonical_paper_id")
                or question.get("paper_id")
                or paper.get("canonical_paper_id")
                or paper.get("paper_id")
                or "",
            })
    return rows


def _select_material_questions(
    conn,
    *,
    subject_id: int,
    strategy: str,
    question_count: int,
    paper_ids: list[str],
    excluded_qids: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Select only from the teacher-authorized material papers.

    The matrix supplies a per-student module order based only on whether each
    material was submitted. Individual question attempts are deliberately not
    mixed into this decision. Questions already assigned earlier in the same
    plan are excluded separately. The selected material remains a hard source
    boundary: the planner never silently expands to the full bank.
    """
    ids: list[str] = []
    seen_ids: set[str] = set()
    for value in paper_ids:
        paper_id = str(value or "").strip()
        if paper_id and paper_id not in seen_ids:
            seen_ids.add(paper_id)
            ids.append(paper_id)
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    planned_qids = sorted({str(value or "").strip() for value in excluded_qids if str(value or "").strip()})
    question_columns = _columns(conn, "question_bank_questions")
    source_qid_expr = (
        "COALESCE(q.canonical_source_qid, '')"
        if "canonical_source_qid" in question_columns else "COALESCE(q.qid, '')"
    )
    planned_filter = ""
    if planned_qids:
        planned_filter = f" AND q.qid NOT IN ({','.join('?' for _ in planned_qids)})"
    module_order = "CASE cpq.paper_id " + " ".join(
        f"WHEN ? THEN {index}" for index in range(len(ids))
    ) + f" ELSE {len(ids)} END"
    score_order = "DESC" if strategy == "advanced" else "ASC"
    rows = conn.execute(
        f"""
        SELECT q.qid,
               cpq.paper_id AS paper_id,
               COALESCE(cpq.question_type, '') AS question_type,
               COALESCE(cpq.score, 0) AS score,
               COALESCE(cpq.question_order, 9999) AS question_order,
               COALESCE(cpq.source_json_path, '') AS source_json_path,
               {source_qid_expr} AS canonical_source_qid,
               COALESCE(p.json_path, '') AS paper_json_path
        FROM question_bank_questions q
        JOIN question_bank_paper_questions cpq
          ON cpq.question_id=q.id
        JOIN question_bank_papers p ON p.paper_id=cpq.paper_id
        WHERE q.status='active' AND p.subject_id=?
          AND cpq.paper_id IN ({placeholders})
          {planned_filter}
        ORDER BY {module_order}, score {score_order}, question_order, q.qid
        LIMIT ?
        """,
        (
            subject_id, *ids, *planned_qids,
            *ids, max(1, question_count),
        ),
    ).fetchall()
    return [dict(row) for row in rows]


def _select_student_day(
    conn,
    *,
    student_id: int,
    subject_id: int,
    strategy: str,
    question_count: int,
    book_ids: list[Any],
    paper_ids: list[str],
    resource_selection_mode: str,
    kp_uids: list[Any],
    older_than_days: int,
    excluded_qids: Iterable[str] = (),
) -> tuple[str, list[dict[str, str]]]:
    if paper_ids:
        rows = _select_material_questions(
            conn,
            subject_id=subject_id,
            strategy=strategy,
            question_count=question_count,
            paper_ids=paper_ids,
            excluded_qids=() if strategy == "retention" else excluded_qids,
        )
        normalized = _normalize_questions(conn, rows, {})
        if normalized:
            return strategy, normalized
        return strategy, []
    engine = get_paper_engine()
    attempted: list[str] = []
    # 学业规划属于个性化任务。候选不足时仍只在个性化策略间降级，
    # 不退回仅供“掌握测试”使用的规范化 coverage 策略。
    for candidate_strategy in (strategy, "remedial", "targeted"):
        if candidate_strategy in attempted:
            continue
        attempted.append(candidate_strategy)
        try:
            paper_count = max(1, min(10, math.ceil(question_count / 19)))
            questions_per_paper = math.ceil(question_count / paper_count)
            result = engine.execute(candidate_strategy, {
                "student_id": student_id,
                "subject_id": subject_id,
                "book_ids": book_ids,
                "kp_uids": kp_uids,
                "questions_per_paper": questions_per_paper,
                "paper_count": paper_count,
                "auto_expand": False,
                "exclude_practiced": True,
                "older_than_days": older_than_days,
                "knowledge_limit": max(3, min(question_count, 8)),
                "region_rule": "national1",
            }, persist=False)
            rows = _question_rows(result.payload or {})[:question_count]
            normalized = _normalize_questions(conn, rows, {})
            if normalized:
                return candidate_strategy, normalized
        except Exception:
            continue
    raise ValueError(f"student_plan_questions_unavailable:{student_id}:{strategy}")


def _validate_students(conn, class_id: int, requested: Iterable[Any]) -> list[int]:
    ids = sorted({_as_int(value) for value in requested if _as_int(value)})[:50]
    if not ids:
        raise ValueError("missing_student_ids")
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id FROM student_profiles WHERE class_id=? AND id IN ({placeholders})",
        (class_id, *ids),
    ).fetchall()
    allowed = {int(row[0]) for row in rows}
    selected = [student_id for student_id in ids if student_id in allowed]
    if len(selected) != len(ids):
        raise ValueError("student_scope_mismatch")
    return selected


def create_class_study_plan(teacher_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    conn = get_db()
    ensure_class_study_planning_tables(conn)
    conn.commit()
    class_id = _as_int(payload.get("class_id"))
    requested_subjects = payload.get("subjects") or []
    subjects: list[dict[str, Any]] = []
    seen_subject_ids: set[int] = set()
    for item in requested_subjects:
        if not isinstance(item, dict):
            continue
        item_id = _as_int(item.get("id") or item.get("subject_id"))
        if not item_id or item_id in seen_subject_ids:
            continue
        seen_subject_ids.add(item_id)
        subjects.append({
            "id": item_id,
            "name": str(item.get("name") or item.get("subject_name") or item_id),
            "book_ids": list(item.get("book_ids") or []),
            "resource_node_uids": list(item.get("resource_node_uids") or []),
            "resource_selection_mode": str(item.get("resource_selection_mode") or "auto"),
        })
    if not subjects:
        fallback_subject_id = _as_int(payload.get("subject_id"), 82) or 82
        subjects = [{
            "id": fallback_subject_id,
            "name": str(payload.get("subject_name") or "数学"),
            "book_ids": list(payload.get("book_ids") or []),
            "resource_node_uids": list(payload.get("resource_node_uids") or []),
            "resource_selection_mode": str(payload.get("resource_selection_mode") or "auto"),
        }]
    subjects = subjects[:9]
    subject_id = int(subjects[0]["id"])
    if not class_id:
        raise ValueError("missing_class_id")
    student_ids = _validate_students(conn, class_id, payload.get("student_ids") or [])
    resource_scope = str(payload.get("resource_scope") or "").strip().lower()
    if resource_scope and resource_scope not in {"class", "personal"}:
        raise ValueError("invalid_planning_resource_scope")
    paper_ids_by_subject_student: dict[tuple[int, int], list[str]] = {}
    if resource_scope:
        for subject in subjects:
            subject_item_id = int(subject["id"])
            resolved = resolve_plan_resource_papers(
                conn,
                class_id=class_id,
                student_ids=student_ids,
                subject_id=subject_item_id,
                resource_scope=resource_scope,
                selection_mode="manual" if subject.get("resource_selection_mode") == "manual" else "auto",
                selected_node_uids=subject.get("resource_node_uids") or [],
            )
            for student_id, paper_ids in resolved.items():
                paper_ids_by_subject_student[(subject_item_id, student_id)] = paper_ids
    resource_progress_matrices: dict[int, dict[str, Any]] = {}
    if paper_ids_by_subject_student:
        for subject in subjects:
            subject_item_id = int(subject["id"])
            by_student = {
                student_id: paper_ids_by_subject_student.get((subject_item_id, student_id), [])
                for student_id in student_ids
            }
            matrix = build_resource_progress_matrix(
                conn,
                student_ids=student_ids,
                subject_id=subject_item_id,
                paper_ids_by_student=by_student,
            )
            resource_progress_matrices[subject_item_id] = matrix
            # Auto recommendation is a cohort-level matrix schedule. All rows
            # share the same ranked module columns; each student only receives
            # the remaining questions in their own cells.
            if subject.get("resource_selection_mode") == "auto":
                for student_id, ordered in matrix["student_paper_order"].items():
                    paper_ids_by_subject_student[(subject_item_id, int(student_id))] = list(ordered)
    try:
        start = date.fromisoformat(str(payload.get("start_date") or date.today().isoformat())[:10])
    except ValueError as exc:
        raise ValueError("invalid_start_date") from exc
    raw_end = str(payload.get("end_date") or "").strip()
    if raw_end:
        try:
            end = date.fromisoformat(raw_end[:10])
        except ValueError as exc:
            raise ValueError("invalid_end_date") from exc
    else:
        # 兼容旧版调用：旧 period_type=week 仍生成连续七天。
        end = start if str(payload.get("period_type")) == "day" else start + timedelta(days=6)
    if end < start:
        raise ValueError("invalid_date_range")
    if (end - start).days >= 31:
        raise ValueError("date_range_too_long")
    dates = _plan_dates(start, end)
    period_type = "day" if start == end else "range"
    raw_goal = str(payload.get("goal") or "综合规划")
    legacy_track = LEGACY_GOAL_TRACKS.get(raw_goal)
    goal = raw_goal
    if goal not in GOAL_STRATEGIES:
        goal = "综合规划"
    requested_track = str(payload.get("comprehensive_track") or legacy_track or "").strip().lower()
    comprehensive_track = requested_track if requested_track in COMPREHENSIVE_TRACK_SEQUENCES else None
    daily_minutes = max(15, min(_as_int(payload.get("daily_minutes"), 30), 480))
    max_question_count = max_questions_for_minutes(daily_minutes)
    kp_uids = list(payload.get("kp_uids") or [])
    older_than_days = max(7, min(_as_int(payload.get("older_than_days"), 30), 3650))

    comprehensive_tracks: dict[tuple[int, int], dict[str, Any]] = {}
    if goal == "综合规划":
        for student_id in student_ids:
            for subject in subjects:
                subject_item_id = int(subject["id"])
                if comprehensive_track:
                    track, mastery, source = comprehensive_track, None, "teacher"
                else:
                    track, mastery = _comprehensive_track(conn, student_id, subject_item_id)
                    source = "mastery"
                comprehensive_tracks[(student_id, subject_item_id)] = {
                    "track": track,
                    "mastery": mastery,
                    "source": source,
                }

    selections: dict[tuple[int, str, int], dict[str, Any]] = {}
    capacity_warnings: list[dict[str, Any]] = []
    student_name_cache: dict[int, str] = {}
    planned_qids: dict[tuple[int, int], set[str]] = {
        (student_id, int(subject["id"])): set()
        for student_id in student_ids for subject in subjects
    }
    # Schedule the whole cohort one matrix column/day at a time. Persistence is
    # still per student, but recommendation is no longer N independent passes.
    for index, scheduled in enumerate(dates):
        for subject in subjects:
            subject_item_id = int(subject["id"])
            selection_mode = str(subject.get("resource_selection_mode") or "auto")
            matrix = resource_progress_matrices.get(subject_item_id) or {}
            matrix_cells = {
                (int(row["student_id"]), str(cell["paper_id"])): str(cell["state"])
                for row in matrix.get("students", [])
                for cell in row.get("cells", [])
            }
            for student_id in student_ids:
                track_info = comprehensive_tracks.get(
                    (student_id, subject_item_id),
                    {"track": "remedial", "mastery": None},
                )
                track = str(track_info["track"])
                requested_strategy = _strategy_for(goal, index, len(dates), track)
                actual_strategy, questions = _select_student_day(
                    conn,
                    student_id=student_id,
                    subject_id=subject_item_id,
                    strategy=requested_strategy,
                    question_count=max_question_count,
                    book_ids=list(subject.get("book_ids") or []),
                    paper_ids=paper_ids_by_subject_student.get((subject_item_id, student_id), []),
                    resource_selection_mode=selection_mode,
                    kp_uids=kp_uids if subject_item_id == subject_id else [],
                    older_than_days=older_than_days,
                    excluded_qids=planned_qids[(student_id, subject_item_id)],
                )
                time_estimate = fit_questions_to_minutes(questions, daily_minutes)
                questions = time_estimate["questions"]
                estimated_minutes = int(time_estimate["estimated_minutes"])
                selected_qids = {
                    str(question.get("qid") or question.get("question_id") or "").strip()
                    for question in questions
                    if str(question.get("qid") or question.get("question_id") or "").strip()
                }
                if actual_strategy != "retention":
                    planned_qids[(student_id, subject_item_id)].update(selected_qids)
                selected_paper_ids = list(dict.fromkeys(
                    str(question.get("paper_id") or "").strip()
                    for question in questions
                    if str(question.get("paper_id") or "").strip()
                ))
                if time_estimate["source_shortage"]:
                    if student_id not in student_name_cache:
                        student_name_cache[student_id] = _student_name(conn, student_id)
                    capacity_warnings.append({
                        "student_id": student_id,
                        "student_name": student_name_cache[student_id],
                        "subject_id": subject_item_id,
                        "subject_name": str(subject["name"]),
                        "scheduled_date": scheduled.isoformat(),
                        "requested_question_count": max_question_count,
                        "assigned_question_count": len(questions),
                        "requested_minutes": daily_minutes,
                        "assigned_minutes": estimated_minutes,
                    })
                fallback = actual_strategy != requested_strategy
                if goal == "综合规划":
                    mastery = track_info.get("mastery")
                    track_label = "培优主线" if track == "advanced" else "补差主线"
                    if track_info.get("source") == "teacher":
                        track_reason = f"综合规划按教师选择安排{track_label}"
                    else:
                        track_reason = (
                            f"综合规划按学科掌握度{round(float(mastery) * 100):d}%安排{track_label}"
                            if mastery is not None else f"综合规划在数据不足时优先安排{track_label}"
                        )
                else:
                    track_reason = "根据学生学情"
                if selection_mode == "auto" and selected_paper_ids:
                    states = {
                        matrix_cells.get((student_id, paper_id), "not_started")
                        for paper_id in selected_paper_ids
                    }
                    if "not_started" in states:
                        material_reason = "班级矩阵优先安排未练专题"
                    else:
                        material_reason = "班级矩阵安排已提交专题的阶段回望"
                elif selection_mode == "manual":
                    material_reason = "按教师自主选择的专题"
                else:
                    material_reason = "按可用学习资料"
                selections[(student_id, scheduled.isoformat(), subject_item_id)] = {
                    "strategy": actual_strategy,
                    "questions": questions,
                    "estimated_minutes": estimated_minutes,
                    "question_type_counts": time_estimate["type_counts"],
                    "paper_ids": selected_paper_ids,
                    "reason": (
                        f"{track_reason}；原定{STRATEGY_LABELS.get(requested_strategy, requested_strategy)}可用题不足，"
                        f"已调整为{STRATEGY_LABELS.get(actual_strategy, actual_strategy)}；{material_reason}"
                        if fallback else (
                            f"{track_reason}，今日安排{STRATEGY_LABELS.get(actual_strategy, actual_strategy)}；"
                            f"{material_reason}，按题型估算{estimated_minutes}分钟配置{len(questions)}题"
                        )
                    ),
                }

    if not any(selected["questions"] for selected in selections.values()):
        raise ValueError("selected_resources_questions_unavailable")

    title = str(payload.get("title") or f"{'当日' if period_type == 'day' else '阶段'}{goal}学业规划").strip()
    now = _now()
    try:
        cur = conn.execute(
            """
            INSERT INTO learning_class_study_plans (
                teacher_id, class_id, subject_id, subject_ids_json, title, period_type,
                start_date, end_date, goal, daily_minutes, status,
                student_ids_json, config_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'published', ?, ?, ?, ?)
            """,
            (
                teacher_id, class_id, subject_id,
                json.dumps([subject["id"] for subject in subjects], ensure_ascii=False),
                title, period_type,
                start.isoformat(), end.isoformat(), goal, daily_minutes,
                json.dumps(student_ids, ensure_ascii=False),
                json.dumps({
                    "subjects": subjects,
                    "resource_scope": resource_scope or "legacy_full_bank",
                    "kp_uids": kp_uids,
                    "max_question_count": max_question_count,
                    "time_estimator": estimator_policy(),
                    "recommendation_algorithm": "student_resource_matrix_v1",
                    "resource_progress_matrices": [
                        {
                            "subject_id": matrix["subject_id"],
                            "papers": matrix["papers"],
                            "students": matrix["students"],
                        }
                        for matrix in resource_progress_matrices.values()
                    ],
                    "comprehensive_track": comprehensive_track or "auto",
                    "comprehensive_tracks": [
                        {
                            "student_id": key[0],
                            "subject_id": key[1],
                            **value,
                        }
                        for key, value in comprehensive_tracks.items()
                    ],
                    "capacity_warnings": capacity_warnings,
                }, ensure_ascii=False),
                now, now,
            ),
        )
        class_plan_id = int(cur.lastrowid)
        created_tasks = 0
        for student_id in student_ids:
            conn.execute(
                "UPDATE learning_study_plans SET status='ended', updated_at=? WHERE student_id=? AND status='active'",
                (now, student_id),
            )
            plan_cur = conn.execute(
                """
                INSERT INTO learning_study_plans (
                    student_id, subject, title, start_date, end_date, source_type,
                    status, class_plan_id, created_by_teacher_id, period_type, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'teacher_plan', 'active', ?, ?, ?, ?, ?)
                """,
                (
                    student_id, "、".join(str(subject["name"]) for subject in subjects), title,
                    start.isoformat(), end.isoformat(), class_plan_id, teacher_id,
                    period_type, now, now,
                ),
            )
            student_plan_id = int(plan_cur.lastrowid)
            student_name = _student_name(conn, student_id)
            for scheduled in dates:
                for subject in subjects:
                    subject_item_id = int(subject["id"])
                    subject_name = str(subject["name"])
                    selected = selections[(student_id, scheduled.isoformat(), subject_item_id)]
                    if not selected["questions"]:
                        continue
                    strategy = selected["strategy"]
                    task_title = f"{subject_name}·{STRATEGY_LABELS.get(strategy, '学习任务')}"
                    book_id = _create_practice_book(
                        conn,
                        student_id=student_id,
                        title=f"{scheduled.strftime('%m月%d日')}{task_title}",
                        subject_id=subject_item_id,
                        source="教师学业规划",
                        questions=selected["questions"],
                    )
                    actual_minutes = int(selected["estimated_minutes"])
                    conn.execute(
                        """
                        INSERT INTO learning_study_plan_tasks (
                            plan_id, student_id, scheduled_date, title, task_type,
                            practice_book_id, target_questions, estimated_minutes, status,
                            teacher_plan_id, subject_id, subject_name, source_strategy,
                            recommendation_reason, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            student_plan_id, student_id, scheduled.isoformat(), task_title, strategy,
                            book_id, len(selected["questions"]), actual_minutes, class_plan_id,
                            subject_item_id, subject_name, strategy, selected["reason"], now, now,
                        ),
                    )
                    created_tasks += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "plan_id": class_plan_id,
        "title": title,
        "period_type": period_type,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "student_count": len(student_ids),
        "subject_count": len(subjects),
        "subjects": subjects,
        "task_count": created_tasks,
        "capacity_warnings": capacity_warnings,
        "status": "published",
    }


def list_class_study_plans(teacher_id: int, class_id: int | None = None) -> list[dict[str, Any]]:
    conn = get_db()
    ensure_class_study_planning_tables(conn)
    params: list[Any] = [teacher_id]
    class_filter = ""
    if class_id:
        class_filter = " AND p.class_id=?"
        params.append(class_id)
    rows = conn.execute(
        f"""
        SELECT p.*,
               COUNT(DISTINCT t.student_id) AS assigned_student_count,
               COUNT(t.id) AS task_count,
               SUM(CASE WHEN t.status='completed' THEN 1 ELSE 0 END) AS completed_tasks,
               COALESCE(SUM(t.estimated_minutes), 0) AS total_minutes
        FROM learning_class_study_plans p
        LEFT JOIN learning_study_plan_tasks t ON t.teacher_plan_id=p.id
        WHERE p.teacher_id=? AND p.status='published' {class_filter}
        GROUP BY p.id ORDER BY p.id DESC LIMIT 50
        """,
        tuple(params),
    ).fetchall()
    plans: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        task_count = int(item.get("task_count") or 0)
        completed = int(item.get("completed_tasks") or 0)
        item["completion_rate"] = round(completed / task_count, 4) if task_count else 0
        item["student_ids"] = json.loads(item.pop("student_ids_json") or "[]")
        item["student_count"] = len(item["student_ids"])
        item["subject_ids"] = json.loads(item.pop("subject_ids_json") or "[]")
        item["config"] = json.loads(item.pop("config_json") or "{}")
        item["subjects"] = item["config"].get("subjects") or []
        daily = conn.execute(
            """
            SELECT scheduled_date, COUNT(*) task_count,
                   SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) completed_tasks,
                   COUNT(DISTINCT student_id) student_count
            FROM learning_study_plan_tasks
            WHERE teacher_plan_id=? GROUP BY scheduled_date ORDER BY scheduled_date
            """,
            (item["id"],),
        ).fetchall()
        daily_by_date = {str(value["scheduled_date"]): dict(value) for value in daily}
        start = date.fromisoformat(str(item["start_date"])[:10])
        end = date.fromisoformat(str(item["end_date"])[:10])
        item["daily_breakdown"] = [
            daily_by_date.get(scheduled.isoformat(), {
                "scheduled_date": scheduled.isoformat(),
                "task_count": 0,
                "completed_tasks": 0,
                "student_count": 0,
            })
            for scheduled in _plan_dates(start, end)
        ]
        plans.append(item)
    conn.commit()
    return plans


def get_class_study_plan_detail(teacher_id: int, plan_id: int) -> dict[str, Any] | None:
    """Return the student-by-date task matrix for one teacher-owned plan.

    Details are intentionally loaded separately from the plan list so a long
    planning history never serializes every generated task at once.
    """
    conn = get_db()
    ensure_class_study_planning_tables(conn)
    plan = conn.execute(
        """
        SELECT id, student_ids_json
        FROM learning_class_study_plans
        WHERE id=? AND teacher_id=? AND status='published'
        """,
        (int(plan_id), int(teacher_id)),
    ).fetchone()
    if not plan:
        return None

    student_ids = [int(value) for value in json.loads(plan["student_ids_json"] or "[]")]
    student_name_cache = {student_id: _student_name(conn, student_id) for student_id in student_ids}
    students = [
        {"student_id": student_id, "student_name": student_name_cache[student_id]}
        for student_id in student_ids
    ]
    task_rows = conn.execute(
        """
        SELECT id, student_id, scheduled_date, title, task_type,
               practice_book_id, target_questions, estimated_minutes,
               status, completed_questions, completed_at, subject_id,
               subject_name, source_strategy, recommendation_reason
        FROM learning_study_plan_tasks
        WHERE teacher_plan_id=?
        ORDER BY student_id, scheduled_date, subject_id, id
        """,
        (int(plan_id),),
    ).fetchall()
    tasks: list[dict[str, Any]] = []
    for task_row in task_rows:
        task = dict(task_row)
        student_id = int(task.get("student_id") or 0)
        if student_id not in student_name_cache:
            student_name_cache[student_id] = _student_name(conn, student_id)
            students.append({"student_id": student_id, "student_name": student_name_cache[student_id]})
        task["student_name"] = student_name_cache[student_id]
        tasks.append(task)
    return {"plan_id": int(plan_id), "students": students, "task_details": tasks}


def delete_class_study_plan(teacher_id: int, plan_id: int) -> dict[str, Any] | None:
    """Soft-delete one teacher plan without destroying practice history.

    The class plan disappears from the teacher list and its generated student
    plans stop being active. Task rows, practice books, attempts, and completed
    sessions remain intact for audit and learning-history purposes.
    """
    conn = get_db()
    ensure_class_study_planning_tables(conn)
    plan = conn.execute(
        "SELECT id FROM learning_class_study_plans WHERE id=? AND teacher_id=? AND status='published'",
        (int(plan_id), int(teacher_id)),
    ).fetchone()
    if not plan:
        return None
    now = _now()
    task_count = int(conn.execute(
        "SELECT COUNT(*) FROM learning_study_plan_tasks WHERE teacher_plan_id=?",
        (int(plan_id),),
    ).fetchone()[0] or 0)
    try:
        conn.execute(
            "UPDATE learning_class_study_plans SET status='deleted', updated_at=? WHERE id=? AND teacher_id=?",
            (now, int(plan_id), int(teacher_id)),
        )
        ended = conn.execute(
            """
            UPDATE learning_study_plans
            SET status='ended', updated_at=?
            WHERE class_plan_id=? AND source_type='teacher_plan' AND status='active'
            """,
            (now, int(plan_id)),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "plan_id": int(plan_id),
        "status": "deleted",
        "ended_student_plans": max(0, int(ended.rowcount or 0)),
        "preserved_tasks": task_count,
    }
