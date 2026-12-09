from __future__ import annotations

import os
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple


VIRTUAL_EXAM_STUDENT_ID = 10001
SHOWCASE_EXAM_STUDENT_ID = 10003  # 演示源学生：保留既有学习记录，补充展示用测评数据
VIRTUAL_EXAM_STUDENT_IDS = {VIRTUAL_EXAM_STUDENT_ID, SHOWCASE_EXAM_STUDENT_ID}
DEMO_STUDENT_ID = int(os.getenv("DEMO_STUDENT_ID") or "900000000")
VIRTUAL_TERM_NO = 4
VIRTUAL_TERM_LABEL = "高二下学期"

CORE_SUBJECTS = ("语文", "数学", "英语")
ELECTIVE_ONE = ("物理", "历史")
ELECTIVE_TWO = ("化学", "生物", "政治", "地理")
TARGET_ELECTIVE_SUBJECTS = ("物理", "化学", "生物")

SUBJECT_TOTALS: Dict[str, int] = {
    "语文": 150,
    "数学": 150,
    "英语": 150,
    "物理": 100,
    "化学": 100,
    "生物": 100,
    "政治": 100,
    "历史": 100,
    "地理": 100,
}

EXAM_DATES = ["2026-03-18", "2026-04-16", "2026-05-20", "2026-06-18"]
EXAM_NAMES = [
    "AI新苗虚拟测评（一）",
    "AI新苗虚拟测评（二）",
    "AI新苗虚拟测评（三）",
    "AI新苗虚拟测评（四）",
]


def is_virtual_exam_student(student_id: Optional[int]) -> bool:
    return bool(student_id in VIRTUAL_EXAM_STUDENT_IDS or student_id == DEMO_STUDENT_ID)


def term_payload() -> List[Dict[str, Any]]:
    return [{"label": VIRTUAL_TERM_LABEL, "value": VIRTUAL_TERM_NO, "code": "2026-2"}]


def empty_payload(stu: Any, class_size: int) -> Dict[str, Any]:
    return {
        "student": _student_payload(stu),
        "classSize": class_size,
        "exams": [],
    }


def build_virtual_overview(
    db: Any,
    stu: Any,
    class_size: Optional[int],
    limit: int = 12,
    term_no: Optional[int] = None,
) -> Dict[str, Any]:
    if term_no is not None and int(term_no) != VIRTUAL_TERM_NO:
        return empty_payload(stu, int(class_size or 10))

    roster = _class_roster(db, stu)
    subjects = _subject_papers(db)
    target_id = int(stu["student_id"])
    target_score_id = VIRTUAL_EXAM_STUDENT_ID if target_id == DEMO_STUDENT_ID else target_id
    # The dedicated virtual schema may contain only the template and current
    # demo student, so the synthetic scoring ID is not a physical roster row.
    roster = [(target_score_id if sid == target_id else sid, name) for sid, name in roster]
    if target_score_id not in {sid for sid, _ in roster}:
        roster = [*roster[:9], (target_score_id, str(stu["student_name"]))]
    target_subjects = set(_student_subject_names(target_score_id))
    exams: List[Dict[str, Any]] = []

    for exam_index, (exam_name, date_str) in enumerate(zip(EXAM_NAMES, EXAM_DATES)):
        subject_rows: List[Dict[str, Any]] = []
        total_scores: Dict[int, float] = {sid: 0.0 for sid, _name in roster}
        total_full = 0.0

        for subject_index, (subject_id, subject_name, papers) in enumerate(subjects):
            selected_ids = [
                sid for sid, _name in roster
                if subject_name in _student_subject_names(sid)
            ]
            if not selected_ids:
                continue

            full = SUBJECT_TOTALS.get(subject_name, 100)
            paper_title = papers[exam_index % len(papers)] if papers else subject_name
            scores = {
                sid: _score_for(sid, subject_index, exam_index, full, target_score_id)
                for sid in selected_ids
            }
            ranks = _rank_map(scores)
            for sid, score in scores.items():
                total_scores[sid] += score

            if subject_name not in target_subjects:
                continue

            target_score = scores.get(target_score_id)
            if target_score is None:
                continue

            class_avg = mean(scores.values())
            subject_rows.append(
                {
                    "name": subject_name,
                    "paperTitle": paper_title,
                    "score": round(target_score, 1),
                    "full": full,
                    "rate": _safe_div(target_score, full),
                    "classRate": _safe_div(class_avg, full),
                    "pClass": _percentile(ranks.get(target_score_id, 1), len(selected_ids)),
                    "level": _level(target_score, full),
                }
            )
            total_full += full

        total_ranks = _rank_map(total_scores)
        target_total = total_scores.get(target_score_id, sum(row["score"] for row in subject_rows))
        exams.append(
            {
                "examId": int(date_str.replace("-", "")) * 100 + exam_index + 1,
                "examName": exam_name,
                "date": date_str,
                "term": VIRTUAL_TERM_LABEL,
                "term_no": VIRTUAL_TERM_NO,
                "termLabel": VIRTUAL_TERM_LABEL,
                "total": {
                    "score": round(target_total, 1),
                    "full": total_full,
                    "pClass": _percentile(total_ranks.get(target_score_id, 1), len(roster)),
                    "level": _level(target_total, total_full),
                    "diffScore": None,
                    "diffP": None,
                },
                "subjects": subject_rows,
            }
        )

    exams = list(reversed(exams))
    for idx, exam in enumerate(exams):
        if idx + 1 >= len(exams):
            continue
        prev = exams[idx + 1]
        exam["total"]["diffScore"] = round(float(exam["total"]["score"]) - float(prev["total"]["score"]), 1)
        exam["total"]["diffP"] = round(float(exam["total"]["pClass"]) - float(prev["total"]["pClass"]), 4)

    return {
        "student": _student_payload(stu),
        "classSize": len(roster) or int(class_size or 10),
        "exams": exams[: max(1, int(limit or 12))],
    }


def _student_payload(stu: Any) -> Dict[str, Any]:
    return {
        "name": "虚拟学生" if int(stu["student_id"]) == DEMO_STUDENT_ID else stu["student_name"],
        "school": stu["school_name"],
        "grade": stu["grade_name"],
        "class": _clean_class_name(stu["class_name"]),
    }


def _clean_class_name(value: Any) -> str:
    text = str(value or "")
    for token in ("班级", "班"):
        text = text.replace(token, "")
    return text


def _class_roster(db: Any, stu: Any) -> List[Tuple[int, str]]:
    rows = db.execute(
        """
        SELECT id, name
        FROM student_profiles
        WHERE class_id = ?
        ORDER BY id
        LIMIT 10
        """,
        (stu["class_id"],),
    ).fetchall()
    roster = [(int(row["id"]), row["name"]) for row in rows]
    if not roster:
        roster = [(VIRTUAL_EXAM_STUDENT_ID + i, f"虚拟同学{i + 1}") for i in range(10)]
    return roster[:10]


def _subject_papers(db: Any) -> List[Tuple[int, str, List[str]]]:
    rows = db.execute("SELECT id, name FROM curriculum_subjects ORDER BY id").fetchall()
    result: List[Tuple[int, str, List[str]]] = []
    for subject in rows:
        name = str(subject["name"])
        if name not in SUBJECT_TOTALS:
            continue
        papers = db.execute(
            """
            SELECT paper_title
            FROM question_bank_papers
            WHERE subject_id = ?
            ORDER BY paper_id
            LIMIT 4
            """,
            (subject["id"],),
        ).fetchall()
        titles = [str(row["paper_title"]) for row in papers]
        if len(titles) < 4:
            titles.extend([f"{name}虚拟试卷{idx}" for idx in range(len(titles) + 1, 5)])
        result.append((int(subject["id"]), name, titles[:4]))
    if result:
        return result
    return [(idx + 1, name, [f"{name}虚拟试卷{i}" for i in range(1, 5)]) for idx, name in enumerate(SUBJECT_TOTALS)]


def _student_subject_names(student_id: int) -> Tuple[str, ...]:
    if student_id in VIRTUAL_EXAM_STUDENT_IDS or student_id == DEMO_STUDENT_ID:
        return (*CORE_SUBJECTS, *TARGET_ELECTIVE_SUBJECTS)

    first = ELECTIVE_ONE[student_id % 2]
    pairs = (
        ("化学", "生物"),
        ("化学", "政治"),
        ("化学", "地理"),
        ("生物", "政治"),
        ("生物", "地理"),
        ("政治", "地理"),
    )
    second = pairs[student_id % len(pairs)]
    return (*CORE_SUBJECTS, first, *second)


def _score_for(student_id: int, subject_index: int, exam_index: int, full: int, target_score_id: int) -> float:
    if student_id == target_score_id:
        base = 0.72 + exam_index * 0.035 + ((subject_index % 3) - 1) * 0.018
    else:
        class_pos = (student_id % 10) - 4.5
        base = 0.70 + exam_index * 0.025 + class_pos * 0.018 + ((subject_index % 4) - 1.5) * 0.012
    return round(full * _clamp(base, 0.42, 0.97), 1)


def _rank_map(scores: Dict[int, float]) -> Dict[int, int]:
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return {student_id: index + 1 for index, (student_id, _score) in enumerate(ordered)}


def _percentile(rank: int, size: int) -> float:
    if size <= 1:
        return 1.0
    return round(1.0 - (float(rank) - 1.0) / float(size), 4)


def _level(score: float, full: float) -> str:
    rate = _safe_div(score, full) or 0
    if rate >= 0.94:
        return "A1"
    if rate >= 0.90:
        return "A2"
    if rate >= 0.86:
        return "A3"
    if rate >= 0.82:
        return "A4"
    if rate >= 0.78:
        return "A5"
    if rate >= 0.74:
        return "B1"
    if rate >= 0.70:
        return "B2"
    if rate >= 0.66:
        return "B3"
    if rate >= 0.62:
        return "B4"
    if rate >= 0.58:
        return "B5"
    if rate >= 0.54:
        return "C1"
    if rate >= 0.50:
        return "C2"
    if rate >= 0.46:
        return "C3"
    if rate >= 0.42:
        return "C4"
    return "E"


def _safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or not b:
        return None
    return round(float(a) / float(b), 4)


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))
