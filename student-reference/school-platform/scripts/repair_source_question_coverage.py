from __future__ import annotations

import argparse
import csv
import glob
import json
import secrets
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db import allocate_tmp_qids
from app.routes.school_teacher.question_bank_review import (
    SUBJECT_IDS,
    _content_hash,
    _defer_cross_qid_hash_match,
    _fast_approve_staging_row,
    _intake_identity,
    _intake_paper_kind,
    _intake_records,
    _intake_source_url,
    _intake_subject_name,
    _intake_title,
    _mapped_formal_question,
    _normalized_record_text,
    _read_intake_json,
    _refresh_batch_status,
)


DEFAULT_DB = PROJECT_ROOT / "education.db"
ROOTS = {
    "school_paper": WORKSPACE_ROOT / "学校试卷",
    "premium_album": WORKSPACE_ROOT / "精品专辑",
}
JSON_NAMES = {"school_paper": "paper.json", "premium_album": "page.json"}


def latest_anomaly_csv() -> Path:
    matches = sorted(glob.glob(str(PROJECT_ROOT / "reports" / "source_question_coverage_anomalies_*.csv")))
    if not matches:
        raise FileNotFoundError("coverage anomaly CSV not found")
    return Path(matches[-1])


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def backup_database(source: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"education.before_targeted_coverage_repair_{datetime.now():%Y%m%d_%H%M%S}.db"
    src = connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def load_targets(csv_path: Path) -> dict[tuple[str, str], set[int]]:
    targets: dict[tuple[str, str], set[int]] = defaultdict(set)
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            category = str(row.get("source_category") or "")
            relative_path = str(row.get("source_path") or "")
            index = int(row.get("record_index") or 0)
            if category in ROOTS and relative_path and index > 0:
                targets[(category, relative_path)].add(index)
    return targets


def full_path(relative_path: str) -> Path:
    path = (WORKSPACE_ROOT / Path(relative_path)).resolve()
    path.relative_to(WORKSPACE_ROOT.resolve())
    return path


def select_batch_row(conn: sqlite3.Connection, upload_id: str, item_id: int):
    return conn.execute(
        """
        SELECT i.*, b.owner_type, b.owner_id, b.bank_scope, b.source_filename,
               b.source_mime, b.source_path, b.paper_id, b.paper_title,
               b.subject_id, b.subject_name, b.source_url, b.source_category, b.paper_kind
          FROM question_bank_upload_staging_items i
          JOIN question_bank_upload_batches b ON b.upload_id=i.upload_id
         WHERE i.upload_id=? AND i.id=?
        """,
        (upload_id, item_id),
    ).fetchone()


def target_already_good(conn: sqlite3.Connection, paper_id: str, source_qid: str) -> bool:
    if not source_qid:
        return False
    pending = conn.execute(
        "SELECT 1 FROM question_bank_hash_review_cases WHERE source_qid=? AND status='pending' LIMIT 1",
        (source_qid,),
    ).fetchone()
    if pending:
        return True
    formal = _mapped_formal_question(conn, source_qid)
    if not formal:
        return False
    return conn.execute(
        "SELECT 1 FROM question_bank_paper_questions WHERE paper_id=? AND qid=? LIMIT 1",
        (paper_id, str(formal["qid"])),
    ).fetchone() is not None


def ensure_batch(
    conn: sqlite3.Connection,
    *,
    category: str,
    root: Path,
    json_path: Path,
    paper_data: Any,
    reviewer_id: int,
    expected_item_count: int,
) -> tuple[sqlite3.Row, str, str, int | None, str]:
    paper_id = _intake_identity(category, root, json_path)
    title = _intake_title(category, json_path, paper_data)
    subject_dir, subject_name = _intake_subject_name(root, json_path)
    subject_id = SUBJECT_IDS.get(subject_name)
    source_url = _intake_source_url(paper_data)
    paper_kind = _intake_paper_kind(category)
    paper = conn.execute("SELECT * FROM question_bank_papers WHERE paper_id=?", (paper_id,)).fetchone()
    if paper:
        # Some rollback snapshots retained the paper's stable resource key but
        # not the referenced identity row/node. Preserve the public key by
        # rebuilding its identity record; node_uid is internal and can be
        # safely regenerated when its row is gone.
        identity = conn.execute(
            """
            SELECT resource_uid FROM question_bank_resource_uids
             WHERE resource_type='paper' AND resource_table='question_bank_papers' AND resource_id=?
             LIMIT 1
            """,
            (paper_id,),
        ).fetchone()
        resource_uid = str(identity["resource_uid"] if identity else paper["resource_uid"] or "").strip()
        if identity and str(paper["resource_uid"] or "") != resource_uid:
            conn.execute("UPDATE question_bank_papers SET resource_uid=? WHERE paper_id=?", (resource_uid, paper_id))
        elif resource_uid and not identity:
            conn.execute(
                """
                INSERT INTO question_bank_resource_uids (
                    resource_uid, resource_type, resource_table, resource_id,
                    resource_title, source_category, bank_scope, copy_policy,
                    visibility, version, status, created_at, updated_at
                ) VALUES (?, 'paper', 'question_bank_papers', ?, ?, ?, 'system',
                          'copy_allowed', 'system', 1, 'active', datetime('now'), datetime('now'))
                """,
                (resource_uid, paper_id, title, category),
            )
        node_uid = str(paper["node_uid"] or "").strip()
        if node_uid and not conn.execute(
            "SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=?", (node_uid,)
        ).fetchone():
            conn.execute("UPDATE question_bank_papers SET node_uid=NULL WHERE paper_id=?", (paper_id,))
    row = conn.execute(
        "SELECT * FROM question_bank_upload_batches WHERE paper_id=? ORDER BY created_at DESC LIMIT 1",
        (paper_id,),
    ).fetchone()
    if row:
        conn.execute(
            """
            UPDATE question_bank_upload_batches
               SET source_path=?, source_category=?, paper_kind=?, paper_title=?,
                   subject_id=?, subject_name=?, source_url=?, expected_item_count=?, updated_at=datetime('now')
             WHERE upload_id=?
            """,
            (str(json_path), category, paper_kind, title, subject_id, subject_name, source_url, expected_item_count, row["upload_id"]),
        )
        row = conn.execute("SELECT * FROM question_bank_upload_batches WHERE upload_id=?", (row["upload_id"],)).fetchone()
        return row, paper_id, title, subject_id, subject_name

    upload_id = f"repair_{secrets.token_hex(12)}"
    conn.execute(
        """
        INSERT INTO question_bank_upload_batches (
            upload_id, owner_type, owner_id, bank_scope, source_filename, source_mime,
            source_path, status, content_type, source_category, paper_kind, paper_id,
            paper_title, subject_id, subject_name, source_url, expected_item_count, created_at, updated_at
        ) VALUES (?, 'platform_admin', ?, 'system', ?, 'application/json', ?, 'parsed',
                  'paper', ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        """,
        (
            upload_id, reviewer_id, title, str(json_path), category, paper_kind, paper_id,
            title, subject_id, subject_name, source_url, expected_item_count,
        ),
    )
    row = conn.execute("SELECT * FROM question_bank_upload_batches WHERE upload_id=?", (upload_id,)).fetchone()
    return row, paper_id, title, subject_id, subject_name


def repair_file(
    conn: sqlite3.Connection,
    *,
    category: str,
    relative_path: str,
    indexes: set[int],
    reviewer_id: int,
    reviewer_name: str,
) -> Counter[str]:
    stats: Counter[str] = Counter()
    json_path = full_path(relative_path)
    root = ROOTS[category].resolve()
    if not json_path.is_file() or json_path.name.lower() != JSON_NAMES[category]:
        raise FileNotFoundError(relative_path)
    json_path.relative_to(root)
    paper_data = _read_intake_json(json_path)
    records = _intake_records(paper_data)
    batch, paper_id, title, subject_id, subject_name = ensure_batch(
        conn,
        category=category,
        root=root,
        json_path=json_path,
        paper_data=paper_data,
        reviewer_id=reviewer_id,
        expected_item_count=len(records),
    )
    upload_id = str(batch["upload_id"])
    source_url = _intake_source_url(paper_data)
    paper_kind = _intake_paper_kind(category)

    selected: list[tuple[int, dict[str, Any]]] = []
    for index in sorted(indexes):
        if index < 1 or index > len(records):
            stats["record_index_out_of_range"] += 1
            continue
        raw = records[index - 1]
        record = raw if isinstance(raw, dict) else {"text": str(raw)}
        qid = str(record.get("qid") or "").strip()
        if target_already_good(conn, paper_id, qid):
            stats["already_good"] += 1
            continue
        selected.append((index, record))
    if not selected:
        return stats

    tmp_qids = allocate_tmp_qids(conn, len(selected))
    for tmp_qid, (position, record) in zip(tmp_qids, selected):
        normalized = _normalized_record_text(record)
        digest = _content_hash(normalized)
        qid = str(record.get("qid") or "").strip()
        mapped = _mapped_formal_question(conn, qid)
        parsed = dict(record)
        parsed.update(
            {
                "tmp_qid": tmp_qid,
                "paper_id": paper_id,
                "paper_title": title,
                "subject_id": subject_id,
                "subject_name": subject_name,
                "source_url": source_url,
                "source_category": category,
                "paper_kind": paper_kind,
                "source_json_path": json_path.relative_to(root).as_posix(),
            }
        )
        cursor = conn.execute(
            """
            INSERT INTO question_bank_upload_staging_items (
                upload_id, tmp_qid, item_order, source_qid, content_hash,
                normalized_text, payload_json, status, matched_qid,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'parsed', ?, datetime('now'), datetime('now'))
            """,
            (
                upload_id, tmp_qid, position, qid, digest, normalized,
                json.dumps(parsed, ensure_ascii=False), str(mapped["qid"]) if mapped else None,
            ),
        )
        row = select_batch_row(conn, upload_id, int(cursor.lastrowid))
        if _defer_cross_qid_hash_match(conn, row):
            stats["hash_review_required"] += 1
            continue
        result = _fast_approve_staging_row(conn, row, reviewer_id, reviewer_name)
        stats["formal_created" if result["created"] else "formal_reused"] += 1
    _refresh_batch_status(conn, upload_id, reviewer_id, reviewer_name)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Repair only rows emitted by the source coverage audit")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--anomaly-csv", type=Path, default=None)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not args.apply:
        raise SystemExit("Refusing to mutate without --apply")

    anomaly_csv = args.anomaly_csv or latest_anomaly_csv()
    targets = load_targets(anomaly_csv)
    backup = backup_database(args.db, PROJECT_ROOT / "backups")
    conn = connect(args.db)
    total: Counter[str] = Counter()
    failures: list[dict[str, str]] = []
    try:
        reviewer = conn.execute(
            "SELECT id, COALESCE(name, username, '平台管理员') AS display_name "
            "FROM platform_admin_accounts WHERE status='active' ORDER BY id LIMIT 1"
        ).fetchone()
        if not reviewer:
            raise RuntimeError("active platform administrator not found")
        for number, ((category, relative_path), indexes) in enumerate(sorted(targets.items()), 1):
            try:
                conn.execute("BEGIN IMMEDIATE")
                stats = repair_file(
                    conn,
                    category=category,
                    relative_path=relative_path,
                    indexes=indexes,
                    reviewer_id=int(reviewer["id"]),
                    reviewer_name=str(reviewer["display_name"]),
                )
                conn.commit()
                total.update(stats)
            except Exception as exc:
                conn.rollback()
                failures.append({"source_category": category, "source_path": relative_path, "error": str(exc)[:500]})
            if number % 25 == 0 or number == len(targets):
                print(f"progress {number}/{len(targets)} stats={dict(total)} failures={len(failures)}", flush=True)
        integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        conn.close()

    report = {
        "database": str(args.db.resolve()),
        "backup": str(backup.resolve()),
        "anomaly_csv": str(anomaly_csv.resolve()),
        "target_files": len(targets),
        "result_counts": dict(total),
        "failed_files": len(failures),
        "failures": failures,
        "integrity_check": integrity,
        "completed_at": datetime.now().isoformat(timespec="seconds"),
    }
    output = PROJECT_ROOT / "reports" / f"source_question_coverage_repair_{datetime.now():%Y%m%d_%H%M%S}.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**report, "report": str(output.resolve())}, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
