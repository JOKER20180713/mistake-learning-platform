# -*- coding: utf-8 -*-
"""Question-bank resources available to teacher-created study plans."""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Any, Iterable


def _table_exists(conn, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table,),
    ).fetchone() is not None


def _columns(conn, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _natural_title_key(value: Any) -> tuple[tuple[int, Any], ...]:
    """Sort titles such as 专题5、专题8、专题13 by their numeric sequence."""
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", str(value or ""))
        if part
    )


def build_resource_progress_matrix(
    conn,
    *,
    student_ids: Iterable[int],
    subject_id: int,
    paper_ids_by_student: dict[int, list[str]],
) -> dict[str, Any]:
    """Build the student x material-module matrix used by auto planning.

    A module is one real resource file (one paper_id). Its state is deliberately
    binary and comes only from material-level submission history: submitted is
    completed, otherwise not_started. Question attempts never imply partial
    material progress. Historical rows are read only and are never rewritten.
    """
    students = sorted({int(value) for value in student_ids if int(value) > 0})
    allowed_by_student: dict[int, list[str]] = {}
    all_paper_ids: list[str] = []
    seen_papers: set[str] = set()
    for student_id in students:
        seen_for_student: set[str] = set()
        allowed: list[str] = []
        for value in paper_ids_by_student.get(student_id, []):
            paper_id = str(value or "").strip()
            if not paper_id or paper_id in seen_for_student:
                continue
            seen_for_student.add(paper_id)
            allowed.append(paper_id)
            if paper_id not in seen_papers:
                seen_papers.add(paper_id)
                all_paper_ids.append(paper_id)
        allowed_by_student[student_id] = allowed
    if not students or not all_paper_ids:
        return {
            "subject_id": int(subject_id),
            "papers": [],
            "students": [],
            "student_paper_order": {student_id: [] for student_id in students},
        }

    paper_placeholders = ",".join("?" for _ in all_paper_ids)
    question_columns = _columns(conn, "question_bank_questions")
    active_filter = "AND q.status='active'" if "status" in question_columns else ""
    paper_rows = conn.execute(
        f"""
        SELECT cpq.paper_id,
               COALESCE(MAX(p.paper_title), cpq.paper_id) AS title,
               COUNT(DISTINCT cpq.question_id) AS total_questions
        FROM question_bank_paper_questions cpq
        JOIN question_bank_questions q ON q.id=cpq.question_id {active_filter}
        JOIN question_bank_papers p ON p.paper_id=cpq.paper_id
        WHERE p.subject_id=? AND cpq.paper_id IN ({paper_placeholders})
        GROUP BY cpq.paper_id
        """,
        (int(subject_id), *all_paper_ids),
    ).fetchall()
    totals = {
        str(row["paper_id"]): {
            "title": str(row["title"] or row["paper_id"]),
            "total_questions": int(row["total_questions"] or 0),
        }
        for row in paper_rows
    }
    for paper_id in all_paper_ids:
        totals.setdefault(paper_id, {"title": paper_id, "total_questions": 0})

    submitted: dict[tuple[int, str], str] = {}
    submission_columns = _columns(conn, "learning_student_paper_practice_records")
    if {"student_id", "paper_id"}.issubset(submission_columns):
        student_placeholders = ",".join("?" for _ in students)
        submitted_at_expr = (
            "COALESCE(r.last_practiced_at, '')"
            if "last_practiced_at" in submission_columns else "''"
        )
        submitted_filter = (
            "AND COALESCE(r.practice_count, 0)>0"
            if "practice_count" in submission_columns else ""
        )
        submission_rows = conn.execute(
            f"""
            WITH normalized_submissions AS (
                SELECT r.student_id,
                       CASE
                           WHEN r.paper_id IN ({paper_placeholders}) THEN r.paper_id
                           ELSE n.resource_id
                       END AS canonical_paper_id,
                       {submitted_at_expr} AS submitted_at
                FROM learning_student_paper_practice_records r
                LEFT JOIN question_bank_resource_nodes n ON n.node_uid=r.paper_id
                WHERE r.student_id IN ({student_placeholders})
                  AND (
                      r.paper_id IN ({paper_placeholders})
                      OR n.resource_id IN ({paper_placeholders})
                  )
                  {submitted_filter}
            )
            SELECT student_id, canonical_paper_id AS paper_id,
                   MAX(submitted_at) AS submitted_at
            FROM normalized_submissions
            GROUP BY student_id, canonical_paper_id
            """,
            (
                *all_paper_ids,
                *students,
                *all_paper_ids,
                *all_paper_ids,
            ),
        ).fetchall()
        submitted = {
            (int(row["student_id"]), str(row["paper_id"])): str(row["submitted_at"] or "")
            for row in submission_rows
        }

    cells: dict[tuple[int, str], dict[str, Any]] = {}
    paper_stats: dict[str, dict[str, int]] = {
        paper_id: {"eligible": 0, "not_started": 0, "completed": 0}
        for paper_id in all_paper_ids
    }
    for student_id in students:
        allowed = set(allowed_by_student[student_id])
        for paper_id in all_paper_ids:
            if paper_id not in allowed:
                continue
            submitted_at = submitted.get((student_id, paper_id))
            state = "completed" if submitted_at is not None else "not_started"
            cells[(student_id, paper_id)] = {
                "paper_id": paper_id,
                "state": state,
                "submitted": state == "completed",
                "submitted_at": submitted_at or "",
            }
            stats = paper_stats[paper_id]
            stats["eligible"] += 1
            if state in stats:
                stats[state] += 1

    # Matrix-wide ordering aligns the cohort on the modules that benefit the
    # most students. Natural title order is the stable tie-breaker.
    ordered_papers = sorted(
        all_paper_ids,
        key=lambda paper_id: (
            -paper_stats[paper_id]["not_started"],
            paper_stats[paper_id]["completed"],
            _natural_title_key(totals[paper_id]["title"]),
        ),
    )
    paper_payloads = [{
        "paper_id": paper_id,
        "title": totals[paper_id]["title"],
        "total_questions": totals[paper_id]["total_questions"],
        "eligible_student_count": paper_stats[paper_id]["eligible"],
        "not_started_count": paper_stats[paper_id]["not_started"],
        "completed_count": paper_stats[paper_id]["completed"],
    } for paper_id in ordered_papers]
    student_payloads = []
    student_paper_order: dict[int, list[str]] = {}
    matrix_order = {paper_id: index for index, paper_id in enumerate(ordered_papers)}
    for student_id in students:
        ordered = sorted(
            (paper_id for paper_id in ordered_papers if (student_id, paper_id) in cells),
            key=lambda paper_id: (
                cells[(student_id, paper_id)]["state"] == "completed",
                matrix_order[paper_id],
            ),
        )
        student_paper_order[student_id] = ordered
        student_payloads.append({
            "student_id": student_id,
            "cells": [cells[(student_id, paper_id)] for paper_id in ordered],
        })
    return {
        "subject_id": int(subject_id),
        "papers": paper_payloads,
        "students": student_payloads,
        "student_paper_order": student_paper_order,
    }


def backfill_uniform_class_assignments(conn) -> int:
    """Mark historical all-student deliveries as class deliveries.

    This migration is deliberately additive. Existing student copies and every
    practice/history row keep their original IDs and are never updated or
    deleted.
    """
    migration_key = "uniform-class-delivery-v1"
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_assignment_migrations (
            migration_key TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    if conn.execute(
        "SELECT 1 FROM question_bank_resource_assignment_migrations WHERE migration_key=?",
        (migration_key,),
    ).fetchone():
        return 0
    required_tables = {
        "question_bank_resource_copy_events",
        "question_bank_resource_nodes",
        "student_profiles",
    }
    if not all(_table_exists(conn, table) for table in required_tables):
        return 0
    if "class_id" not in _columns(conn, "student_profiles"):
        return 0
    event_columns = _columns(conn, "question_bank_resource_copy_events")
    teacher_expr = (
        "COALESCE(MIN(CASE WHEN e.copied_by_type='teacher' THEN e.copied_by_id END), 0)"
        if "copied_by_id" in event_columns else "0"
    )
    before = int(conn.execute("SELECT COUNT(*) FROM question_bank_resource_assignments").fetchone()[0])
    conn.execute(
        f"""
        INSERT OR IGNORE INTO question_bank_resource_assignments (
            source_node_uid, assigned_by_teacher_id, target_type, target_id
        )
        SELECT e.source_node_uid, {teacher_expr}, 'class', sp.class_id
        FROM question_bank_resource_copy_events e
        JOIN student_profiles sp ON sp.id=e.target_owner_id
        JOIN question_bank_resource_nodes source
          ON source.node_uid=e.source_node_uid AND source.status='active'
        WHERE e.target_owner_type='student'
          AND e.copied_by_type='teacher'
          AND sp.class_id IS NOT NULL
        GROUP BY e.source_node_uid, sp.class_id
        HAVING COUNT(DISTINCT e.target_owner_id)=(
            SELECT COUNT(*) FROM student_profiles member WHERE member.class_id=sp.class_id
        )
           AND COUNT(DISTINCT e.target_owner_id)>0
        """
    )
    after = int(conn.execute("SELECT COUNT(*) FROM question_bank_resource_assignments").fetchone()[0])
    conn.execute(
        "INSERT OR IGNORE INTO question_bank_resource_assignment_migrations (migration_key) VALUES (?)",
        (migration_key,),
    )
    return max(0, after - before)


def ensure_planning_resource_tables(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_node_uid TEXT NOT NULL,
            assigned_by_teacher_id INTEGER NOT NULL,
            target_type TEXT NOT NULL CHECK(target_type IN ('class', 'student')),
            target_id INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(source_node_uid, target_type, target_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_qb_resource_assignment_target "
        "ON question_bank_resource_assignments(target_type, target_id)"
    )
    backfill_uniform_class_assignments(conn)


def assign_resource_to_classes(
    conn,
    *,
    source_node_uid: str,
    teacher_id: int,
    class_ids: Iterable[int],
) -> tuple[list[int], list[int]]:
    ensure_planning_resource_tables(conn)
    assigned: list[int] = []
    skipped: list[int] = []
    for class_id in sorted({int(value) for value in class_ids if int(value) > 0}):
        existing = conn.execute(
            """
            SELECT 1 FROM question_bank_resource_assignments
            WHERE source_node_uid=? AND target_type='class' AND target_id=?
            """,
            (source_node_uid, class_id),
        ).fetchone()
        if existing:
            skipped.append(class_id)
            continue
        conn.execute(
            """
            INSERT INTO question_bank_resource_assignments (
                source_node_uid, assigned_by_teacher_id, target_type, target_id
            ) VALUES (?, ?, 'class', ?)
            """,
            (source_node_uid, teacher_id, class_id),
        )
        assigned.append(class_id)
    return assigned, skipped


def _paper_rows_for_root(conn, root_uid: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        WITH RECURSIVE subtree(node_uid) AS (
            SELECT node_uid FROM question_bank_resource_nodes WHERE node_uid=? AND status='active'
            UNION ALL
            SELECT child.node_uid
            FROM question_bank_resource_nodes child
            JOIN subtree parent ON child.parent_node_uid=parent.node_uid
            WHERE child.status='active'
        )
        SELECT p.paper_id, p.subject_id,
               MIN(n.node_uid) AS node_uid,
               COALESCE(MAX(NULLIF(n.title, '')), p.paper_title, '') AS node_title,
               COALESCE(p.paper_title, MAX(NULLIF(n.title, '')), '') AS paper_title,
               (SELECT COUNT(*) FROM question_bank_paper_questions pq WHERE pq.paper_id=p.paper_id) AS question_count
        FROM subtree tree
        JOIN question_bank_resource_nodes n ON n.node_uid=tree.node_uid
        JOIN question_bank_papers p
          ON n.resource_table='question_bank_papers' AND p.paper_id=n.resource_id
        WHERE n.node_kind='file' AND n.status='active'
        GROUP BY p.paper_id, p.subject_id, p.paper_title
        ORDER BY question_count DESC, p.paper_id
        """,
        (root_uid,),
    ).fetchall()
    return [dict(row) for row in rows]


def _resource_payload(
    conn,
    source_node_uid: str,
    *,
    coverage_count: int,
    target_count: int,
) -> list[dict[str, Any]]:
    source = conn.execute(
        "SELECT node_uid, node_kind, title, source_category FROM question_bank_resource_nodes WHERE node_uid=? AND status='active'",
        (source_node_uid,),
    ).fetchone()
    if not source:
        return []
    by_subject: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for paper in _paper_rows_for_root(conn, source_node_uid):
        subject_id = int(paper.get("subject_id") or 0)
        if subject_id:
            by_subject[subject_id].append(paper)
    payloads: list[dict[str, Any]] = []
    for subject_id, papers in by_subject.items():
        papers.sort(key=lambda paper: _natural_title_key(paper.get("node_title") or paper.get("paper_title")))
        question_count = sum(int(paper.get("question_count") or 0) for paper in papers)
        payloads.append({
            "node_uid": str(source["node_uid"]),
            "node_kind": str(source["node_kind"] or "folder"),
            "title": str(source["title"] or "未命名资料"),
            "source_category": str(source["source_category"] or ""),
            "subject_id": subject_id,
            "paper_ids": [str(paper["paper_id"]) for paper in papers],
            "files": [{
                "node_uid": str(paper["node_uid"]),
                "title": str(paper["node_title"] or paper["paper_title"] or "未命名文件"),
                "paper_id": str(paper["paper_id"]),
            } for paper in papers],
            "question_count": question_count,
            "coverage_count": coverage_count,
            "target_count": target_count,
        })
    return payloads


def list_planning_resources(
    conn,
    *,
    class_id: int,
    student_ids: Iterable[int],
    resource_scope: str,
) -> list[dict[str, Any]]:
    """Return selectable resource names grouped by source root and subject."""
    ensure_planning_resource_tables(conn)
    selected_students = sorted({int(value) for value in student_ids if int(value) > 0})
    roots: dict[str, int] = {}
    if resource_scope == "class":
        rows = conn.execute(
            """
            SELECT source_node_uid
            FROM question_bank_resource_assignments
            WHERE target_type='class' AND target_id=?
            ORDER BY created_at DESC, id DESC
            """,
            (class_id,),
        ).fetchall()
        roots = {str(row["source_node_uid"]): len(selected_students) for row in rows}
    elif resource_scope == "personal" and selected_students:
        placeholders = ",".join("?" for _ in selected_students)
        rows = conn.execute(
            f"""
            SELECT e.source_node_uid, e.target_node_uid, e.target_owner_id
            FROM question_bank_resource_copy_events e
            WHERE e.target_owner_type='student'
              AND e.target_owner_id IN ({placeholders})
            ORDER BY e.copied_at DESC, e.source_node_uid
            """,
            selected_students,
        ).fetchall()
        grouped: dict[tuple[str, int], dict[str, Any]] = {}
        for row in rows:
            source_uid = str(row["source_node_uid"])
            source = conn.execute(
                "SELECT node_kind, title, source_category FROM question_bank_resource_nodes WHERE node_uid=? AND status='active'",
                (source_uid,),
            ).fetchone()
            if not source:
                continue
            source_files = {
                str(source_paper["paper_id"]): source_paper
                for source_paper in _paper_rows_for_root(conn, source_uid)
            }
            for paper in _paper_rows_for_root(conn, str(row["target_node_uid"])):
                subject_id = int(paper.get("subject_id") or 0)
                if not subject_id:
                    continue
                item = grouped.setdefault((source_uid, subject_id), {
                    "node_uid": source_uid,
                    "node_kind": str(source["node_kind"] or "folder"),
                    "title": str(source["title"] or "未命名资料"),
                    "source_category": str(source["source_category"] or ""),
                    "subject_id": subject_id,
                    "papers": {},
                    "files": {},
                    "students": set(),
                })
                item["papers"][str(paper["paper_id"])] = int(paper.get("question_count") or 0)
                source_file = source_files.get(str(paper["paper_id"])) or paper
                item["files"][str(paper["paper_id"])] = {
                    "node_uid": str(source_file["node_uid"]),
                    "title": str(source_file.get("node_title") or source_file.get("paper_title") or "未命名文件"),
                    "paper_id": str(paper["paper_id"]),
                }
                item["students"].add(int(row["target_owner_id"]))
        result = [{
            "node_uid": item["node_uid"],
            "node_kind": item["node_kind"],
            "title": item["title"],
            "source_category": item["source_category"],
            "subject_id": item["subject_id"],
            "paper_ids": sorted(item["papers"]),
            "files": sorted(item["files"].values(), key=lambda file: _natural_title_key(file["title"])),
            "question_count": sum(item["papers"].values()),
            "coverage_count": len(item["students"]),
            "target_count": len(selected_students),
        } for item in grouped.values()]
    else:
        return []

    if resource_scope == "class":
        result = []
        target_count = len(selected_students)
        for source_uid, coverage_count in roots.items():
            result.extend(_resource_payload(
                conn,
                source_uid,
                coverage_count=coverage_count,
                target_count=target_count,
            ))

    by_subject: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in result:
        by_subject[int(item["subject_id"])].append(item)
    for items in by_subject.values():
        items.sort(key=lambda item: (
            -int(item["coverage_count"]),
            -int(item["question_count"]),
            str(item["title"]),
        ))
        for index, item in enumerate(items):
            item["recommended"] = index < 3 and int(item["question_count"]) > 0
    return sorted(result, key=lambda item: (int(item["subject_id"]), not item["recommended"], str(item["title"])))


def resolve_plan_resource_papers(
    conn,
    *,
    class_id: int,
    student_ids: Iterable[int],
    subject_id: int,
    resource_scope: str,
    selection_mode: str,
    selected_node_uids: Iterable[str],
) -> dict[int, list[str]]:
    """Resolve authorized resource roots into per-student canonical paper IDs."""
    students = sorted({int(value) for value in student_ids if int(value) > 0})
    available = list_planning_resources(
        conn,
        class_id=class_id,
        student_ids=students,
        resource_scope=resource_scope,
    )
    subject_resources = [item for item in available if int(item["subject_id"]) == int(subject_id)]
    allowed_uids: set[str] = set()
    uid_to_root: dict[str, str] = {}
    uid_to_papers: dict[str, set[str]] = {}
    all_paper_ids: set[str] = set()
    for item in subject_resources:
        root_uid = str(item["node_uid"])
        root_papers = {str(paper_id) for paper_id in item["paper_ids"]}
        allowed_uids.add(root_uid)
        uid_to_root[root_uid] = root_uid
        uid_to_papers[root_uid] = root_papers
        all_paper_ids.update(root_papers)
        for file in item.get("files") or []:
            file_uid = str(file.get("node_uid") or "")
            paper_id = str(file.get("paper_id") or "")
            if file_uid and paper_id:
                allowed_uids.add(file_uid)
                uid_to_root[file_uid] = root_uid
                uid_to_papers[file_uid] = {paper_id}
    selected = {str(value).strip() for value in selected_node_uids if str(value).strip()}
    if selection_mode == "manual":
        if not selected:
            raise ValueError(f"planning_resources_required:{subject_id}")
        if not selected.issubset(allowed_uids):
            raise ValueError("planning_resource_not_allowed")
        chosen_root_uids = {uid_to_root[uid] for uid in selected}
        chosen_paper_ids = {paper_id for uid in selected for paper_id in uid_to_papers[uid]}
        chosen = [item for item in subject_resources if str(item["node_uid"]) in chosen_root_uids]
    else:
        recommended = [item for item in subject_resources if item.get("recommended")]
        chosen = recommended or subject_resources
        chosen_root_uids = {str(item["node_uid"]) for item in chosen}
        chosen_paper_ids = {str(paper_id) for item in chosen for paper_id in item["paper_ids"]}
    if not chosen:
        raise ValueError(f"planning_resources_unavailable:{subject_id}")

    if resource_scope == "class":
        papers = sorted(chosen_paper_ids)
        return {student_id: papers for student_id in students}

    resolved: dict[int, list[str]] = {}
    for student_id in students:
        def student_events(source_uids: set[str]):
            if not source_uids:
                return []
            placeholders = ",".join("?" for _ in source_uids)
            return conn.execute(
                f"""
                SELECT source_node_uid, target_node_uid
                FROM question_bank_resource_copy_events
                WHERE target_owner_type='student' AND target_owner_id=?
                  AND source_node_uid IN ({placeholders})
                """,
                (student_id, *sorted(source_uids)),
            ).fetchall()

        events = student_events(chosen_root_uids)
        eligible_paper_ids = chosen_paper_ids
        # Auto recommendation is personalized. If the globally strongest roots
        # do not cover one selected student, use that student's next available
        # resource instead of falling outside their personal library.
        if not events and selection_mode != "manual":
            events = student_events({str(item["node_uid"]) for item in subject_resources})
            eligible_paper_ids = all_paper_ids
        paper_ids: set[str] = set()
        for event in events:
            for paper in _paper_rows_for_root(conn, str(event["target_node_uid"])):
                if (
                    int(paper.get("subject_id") or 0) == int(subject_id)
                    and str(paper["paper_id"]) in eligible_paper_ids
                ):
                    paper_ids.add(str(paper["paper_id"]))
        if not paper_ids:
            raise ValueError(f"student_planning_resources_unavailable:{student_id}:{subject_id}")
        resolved[student_id] = sorted(paper_ids)
    return resolved
