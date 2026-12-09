from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path


SOURCE_CODE = "pdf_import:高中语文必背72篇古诗文"


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify recitation JSON payloads and DB indexes")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--expect-articles", type=int, default=72)
    parser.add_argument("--expect-segments", type=int, default=413)
    args = parser.parse_args()

    database = args.database.resolve()
    root = database.parent
    connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT title, payload_uri, content_hash, segment_count, content_json
              FROM recitation_articles WHERE source = ? ORDER BY id
            """,
            (SOURCE_CODE,),
        ).fetchall()
    finally:
        connection.close()

    errors: list[str] = []
    payload_paths: list[Path] = []
    segment_total = 0
    for row in rows:
        path = root / row["payload_uri"]
        payload_paths.append(path)
        if not path.is_file():
            errors.append(f"missing payload: {row['title']}")
            continue
        data = path.read_bytes()
        payload = json.loads(data)
        segments = payload.get("segments") or []
        segment_total += len(segments)
        if hashlib.sha256(data).hexdigest() != row["content_hash"]:
            errors.append(f"hash mismatch: {row['title']}")
        if len(segments) != row["segment_count"]:
            errors.append(f"segment count mismatch: {row['title']}")
        if json.loads(row["content_json"]) != {}:
            errors.append(f"inline content remains: {row['title']}")
        if len(payload.get("reviewSources") or []) < 2:
            errors.append(f"insufficient review sources: {row['title']}")

    manifest_path = root / "data/question_bank/recitation/高中语文必背72篇/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if len(rows) != args.expect_articles:
        errors.append(f"article count: {len(rows)}")
    if len(set(payload_paths)) != len(rows):
        errors.append("duplicate payload paths")
    if segment_total != args.expect_segments:
        errors.append(f"segment count: {segment_total}")
    if manifest.get("articleCount") != len(rows):
        errors.append("manifest article count mismatch")
    if manifest.get("segmentCount") != segment_total:
        errors.append("manifest segment count mismatch")

    result = {
        "database": str(database),
        "articleCount": len(rows),
        "payloadFileCount": len(set(payload_paths)),
        "segmentCount": segment_total,
        "inlineContentRows": sum(json.loads(row["content_json"]) != {} for row in rows),
        "manifest": str(manifest_path),
        "errors": errors,
        "status": "passed" if not errors else "failed",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
