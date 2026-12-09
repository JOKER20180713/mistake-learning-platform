# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "education.db"
DEFAULT_PAPER_ROOT = WORKSPACE_ROOT / "学校试卷"

SUBJECT_IDS = {
    "语文": 81,
    "数学": 82,
    "英语": 83,
    "物理": 84,
    "化学": 85,
    "生物": 86,
}


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return data


def paper_id_from_folder(folder: Path) -> str:
    match = re.match(r"(paper_\d+)", folder.name)
    if not match:
        raise ValueError(f"Invalid paper folder name: {folder}")
    return match.group(1)


def title_from_folder(folder: Path) -> str:
    parts = folder.name.split("__", 1)
    return parts[1].strip() if len(parts) == 2 else folder.name


def subject_from_dir(subject_dir: Path) -> str:
    parts = subject_dir.name.split("_", 1)
    return parts[1].strip() if len(parts) == 2 else subject_dir.name


def optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def collect_rows(paper_root: Path) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    papers: list[tuple[Any, ...]] = []
    questions: list[tuple[Any, ...]] = []
    seen_paper_ids: set[str] = set()

    for subject_dir in sorted(path for path in paper_root.iterdir() if path.is_dir()):
        subject_name = subject_from_dir(subject_dir)
        subject_id = SUBJECT_IDS.get(subject_name)
        if subject_id is None:
            continue

        for folder in sorted(path for path in subject_dir.iterdir() if path.is_dir()):
            paper_json = folder / "paper.json"
            if not paper_json.is_file():
                continue

            paper_id = paper_id_from_folder(folder)
            if paper_id in seen_paper_ids:
                raise ValueError(f"Duplicate paper_id: {paper_id}")
            seen_paper_ids.add(paper_id)

            payload = load_json(paper_json)
            records = payload.get("records")
            if not isinstance(records, list):
                raise ValueError(f"records must be a list: {paper_json}")

            report_path = folder / "report.json"
            report = load_json(report_path) if report_path.is_file() else {}
            report_id = str(report.get("paper_id") or "").strip()
            if report_id and report_id != paper_id:
                raise ValueError(
                    f"Folder/report paper_id mismatch: {folder.name} != {report_id}"
                )

            relative_json_path = paper_json.relative_to(paper_root).as_posix()
            title = title_from_folder(folder)
            source_url = str(
                payload.get("url") or report.get("url") or report.get("source_url") or ""
            ).strip()
            captured_at = str(
                payload.get("captured_at") or report.get("captured_at") or ""
            ).strip()
            papers.append(
                (
                    paper_id,
                    title,
                    subject_id,
                    subject_name,
                    source_url,
                    relative_json_path,
                    captured_at,
                )
            )

            seen_question_ids: set[int] = set()
            for position, record in enumerate(records, 1):
                if not isinstance(record, dict):
                    raise ValueError(f"Invalid record #{position}: {paper_json}")
                raw_qid = str(
                    record.get("qid") or record.get("question_id") or ""
                ).strip()
                if not raw_qid.isdigit():
                    raise ValueError(
                        f"Invalid question id {raw_qid!r} in {paper_json}"
                    )
                question_id = int(raw_qid)
                if question_id in seen_question_ids:
                    raise ValueError(
                        f"Duplicate question id {question_id} in {paper_json}"
                    )
                seen_question_ids.add(question_id)

                question_order = record.get("index")
                try:
                    question_order = int(question_order)
                except (TypeError, ValueError):
                    question_order = position

                questions.append(
                    (
                        paper_id,
                        question_id,
                        question_order,
                        str(
                            record.get("question_no")
                            or record.get("qno")
                            or question_order
                        ),
                        str(record.get("section") or ""),
                        str(record.get("qtype") or record.get("question_type") or ""),
                        optional_float(record.get("score")),
                        relative_json_path,
                    )
                )

    return papers, questions


def sync_database(
    db_path: Path,
    paper_rows: list[tuple[Any, ...]],
    question_rows: list[tuple[Any, ...]],
) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        # Baidu Netdisk-backed paths can reject SQLite's sidecar journal files.
        # MEMORY keeps rollback data in-process while preserving transaction atomicity.
        conn.execute("PRAGMA journal_mode = MEMORY")
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM paper_questions")
        conn.execute("DELETE FROM papers")
        conn.executemany(
            """
            INSERT INTO papers (
                paper_id, paper_title, subject_id, subject_name, source_url,
                json_path, captured_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now, now) for row in paper_rows],
        )
        conn.executemany(
            """
            INSERT INTO paper_questions (
                paper_id, question_id, question_order, question_no, section,
                question_type, score, source_json_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now) for row in question_rows],
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Synchronize papers and paper_questions from the real-paper library."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--paper-root", type=Path, default=DEFAULT_PAPER_ROOT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    db_path = args.db.resolve()
    paper_root = args.paper_root.resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    if not paper_root.is_dir():
        raise FileNotFoundError(f"Paper root not found: {paper_root}")

    paper_rows, question_rows = collect_rows(paper_root)
    print(f"papers={len(paper_rows)}")
    print(f"paper_questions={len(question_rows)}")
    print(f"paper_root={paper_root}")
    print(f"database={db_path}")
    if args.dry_run:
        return

    sync_database(db_path, paper_rows, question_rows)
    print("sync=completed")


if __name__ == "__main__":
    main()
