from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.routes.school_teacher.question_bank import (  # noqa: E402
    _standard_record_content,
    _standard_record_normalized_text,
)
from app.services.codex_upload_processor import _split_record_visible_sources  # noqa: E402


def _load_records(output_root: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    for page_path in output_root.rglob("page.json"):
        payload = json.loads(page_path.read_text(encoding="utf-8-sig"))
        for record in payload.get("records") or []:
            if not isinstance(record, dict):
                continue
            qid = str(record.get("qid") or "").strip()
            if qid:
                records[qid] = record
    return records


def _sync_staging(db_path: Path, upload_id: str, records: dict[str, dict]) -> int:
    connection = sqlite3.connect(str(db_path), timeout=30)
    connection.row_factory = sqlite3.Row
    updated = 0
    try:
        rows = connection.execute(
            "SELECT id, tmp_qid, payload_json FROM question_bank_upload_staging_items WHERE upload_id=?",
            (upload_id,),
        ).fetchall()
        for row in rows:
            record = records.get(str(row["tmp_qid"] or "").strip())
            if not record:
                continue
            payload = json.loads(str(row["payload_json"] or "{}"))
            payload["content"] = json.loads(_standard_record_content(record))
            payload["raw_record"] = record
            payload["visible_source"] = str(record.get("visible_source") or "")
            payload["source_text"] = str(record.get("source_text") or payload.get("source_text") or "")
            normalized_text = _standard_record_normalized_text(record)
            content_hash = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
            connection.execute(
                """
                UPDATE question_bank_upload_staging_items
                   SET content_hash=?, normalized_text=?, payload_json=?,
                       similarity_query_hash=NULL, similarity_candidates_json=NULL,
                       similarity_checked_at=NULL, similarity_decision=NULL,
                       updated_at=datetime('now')
                 WHERE id=?
                """,
                (content_hash, normalized_text, json.dumps(payload, ensure_ascii=False), int(row["id"])),
            )
            updated += 1
        connection.commit()
        return updated
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Move duplicated leading exam provenance from CLI stems into visible_source."
    )
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--upload-id", default="")
    parser.add_argument(
        "--review-db",
        type=Path,
        default=PROJECT_ROOT / "data" / "question_bank_review.db",
    )
    args = parser.parse_args()
    output_root = args.output_root.resolve()
    if not output_root.is_dir():
        raise SystemExit(f"output root not found: {output_root}")

    stats = _split_record_visible_sources(output_root)
    records = _load_records(output_root)
    staging_updated = 0
    if args.upload_id:
        staging_updated = _sync_staging(args.review_db.resolve(), args.upload_id, records)
    print(json.dumps({**stats, "records_loaded": len(records), "staging_updated": staging_updated}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
