from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


SOURCE_CODE = "pdf_import:高中语文必背72篇古诗文"
SOURCE_DOCUMENT = "高中语文必背72篇古诗文7655643940397308672.pdf"


def load_articles(paths: list[Path]) -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"{path} must contain a JSON array")
        articles.extend(payload)

    seen: set[str] = set()
    for article in articles:
        title = str(article.get("title", "")).strip()
        segments = article.get("segments")
        if not title or not isinstance(segments, list) or not segments:
            raise ValueError(f"invalid article: {title or '<missing title>'}")
        if title in seen:
            raise ValueError(f"duplicate article title: {title}")
        if any(not isinstance(segment, str) or not segment.strip() for segment in segments):
            raise ValueError(f"blank or invalid segment in: {title}")
        seen.add(title)
    return articles


def stable_segment_id(title: str, order: int) -> str:
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    return f"gaozhong72-{digest}-s{order:03d}"


def content_payload(article: dict[str, Any], order: int) -> dict[str, Any]:
    title = str(article["title"]).strip()
    source_pages = sorted({int(page) for page in article.get("sourcePages", [])})
    segments = [
        {
            "id": stable_segment_id(title, order),
            "order": order,
            "paragraph": order,
            "text": str(text).strip(),
            "isKeyQuote": False,
            "dictationTokens": [],
        }
        for order, text in enumerate(article["segments"], start=1)
    ]
    return {
        "schemaVersion": 1,
        "articleKey": f"gz72-{order:03d}",
        "title": title,
        "author": str(article.get("author", "")).strip(),
        "sourceDocument": SOURCE_DOCUMENT,
        "sourcePages": source_pages,
        "category": str(article.get("category", "高中必背古诗文")).strip(),
        "grade": "高中",
        "textbook": "新课标必背72篇",
        "reviewSources": article.get("reviewSources", []),
        "reviewNotes": article.get("reviewNotes", []),
        "segments": segments,
    }


def json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def ensure_index_columns(connection: sqlite3.Connection) -> None:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(recitation_articles)")}
    statements = {
        "payload_uri": "ALTER TABLE recitation_articles ADD COLUMN payload_uri TEXT NOT NULL DEFAULT ''",
        "content_hash": "ALTER TABLE recitation_articles ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
        "segment_count": "ALTER TABLE recitation_articles ADD COLUMN segment_count INTEGER NOT NULL DEFAULT 0 CHECK (segment_count >= 0)",
    }
    for column, statement in statements.items():
        if column not in columns:
            connection.execute(statement)


def build_content_staging(
    database: Path, content_root: Path, articles: list[dict[str, Any]]
) -> tuple[Path, list[dict[str, Any]]]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    staging = content_root.with_name(f"{content_root.name}.staging-{stamp}")
    articles_dir = staging / "articles"
    articles_dir.mkdir(parents=True, exist_ok=False)
    index_rows: list[dict[str, Any]] = []

    for order, article in enumerate(articles, start=1):
        payload = content_payload(article, order)
        data = json_bytes(payload)
        filename = f"gz72-{order:03d}.json"
        path = articles_dir / filename
        path.write_bytes(data)
        relative_uri = path.relative_to(staging).as_posix()
        index_rows.append(
            {
                "title": payload["title"],
                "author": payload["author"] or None,
                "relativeUri": relative_uri,
                "contentHash": hashlib.sha256(data).hexdigest(),
                "segmentCount": len(payload["segments"]),
            }
        )

    manifest = {
        "schemaVersion": 1,
        "collectionKey": "gaozhong-yuwen-72",
        "title": "高中语文必背72篇古诗文",
        "sourceDocument": SOURCE_DOCUMENT,
        "articleCount": len(index_rows),
        "segmentCount": sum(row["segmentCount"] for row in index_rows),
        "articles": [
            {
                "articleKey": f"gz72-{order:03d}",
                **row,
            }
            for order, row in enumerate(index_rows, start=1)
        ],
    }
    (staging / "manifest.json").write_bytes(json_bytes(manifest))

    for row in index_rows:
        row["payloadUri"] = (content_root / row.pop("relativeUri")).relative_to(
            database.parent
        ).as_posix()
    return staging, index_rows


def resolve_catalog_ids(connection: sqlite3.Connection) -> tuple[int, int]:
    subject = connection.execute(
        "SELECT id FROM curriculum_subjects WHERE name = ?", ("语文",)
    ).fetchone()
    grade = connection.execute(
        "SELECT id FROM school_org_grades WHERE name LIKE ? ORDER BY id LIMIT 1",
        ("高%",),
    ).fetchone()
    if not subject or not grade:
        raise RuntimeError("cannot resolve Chinese subject or high-school grade")
    return int(subject[0]), int(grade[0])


def backup_database(database: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = database.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{database.name}.before-gaozhong72-import-{stamp}.bak"
    shutil.copy2(database, target)
    return target


def import_articles(
    database: Path, content_root: Path, articles: list[dict[str, Any]], dry_run: bool
) -> dict[str, Any]:
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        subject_id, grade_id = resolve_catalog_ids(connection)
        before = connection.execute(
            "SELECT COUNT(*) FROM recitation_articles WHERE source = ?", (SOURCE_CODE,)
        ).fetchone()[0]
        if dry_run:
            return {
                "database": str(database),
                "before": before,
                "incoming": len(articles),
                "contentRoot": str(content_root),
                "titles": [article["title"] for article in articles],
                "dryRun": True,
            }

        ensure_index_columns(connection)
        backup = backup_database(database)
        staging, index_rows = build_content_staging(database, content_root, articles)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        content_backup = database.parent / "backups" / f"recitation-content-before-{stamp}"
        previous_content_exists = content_root.exists()
        if previous_content_exists:
            shutil.copytree(content_root, content_backup)
            shutil.rmtree(content_root)
        shutil.copytree(staging, content_root)
        shutil.rmtree(staging)
        try:
            with connection:
                for article, index_row in zip(articles, index_rows, strict=True):
                    title = str(article["title"]).strip()
                    author = str(article.get("author", "")).strip() or None
                    payload_uri = index_row["payloadUri"]
                    content_hash = index_row["contentHash"]
                    segment_count = index_row["segmentCount"]
                    existing = connection.execute(
                        "SELECT id FROM recitation_articles WHERE source = ? AND title = ?",
                        (SOURCE_CODE, title),
                    ).fetchone()
                    if existing:
                        connection.execute(
                            """
                            UPDATE recitation_articles
                               SET subject_id = ?, grade_id = ?, author = ?, payload_uri = ?,
                                   content_hash = ?, segment_count = ?, content_json = '{}',
                                   content_version = content_version + 1, status = 'active',
                                   updated_at = CURRENT_TIMESTAMP
                             WHERE id = ?
                            """,
                            (
                                subject_id, grade_id, author, payload_uri, content_hash,
                                segment_count, existing[0],
                            ),
                        )
                    else:
                        connection.execute(
                            """
                            INSERT INTO recitation_articles
                                (subject_id, grade_id, title, author, source, payload_uri,
                                 content_hash, segment_count, content_json, status)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 'active')
                            """,
                            (
                                subject_id, grade_id, title, author, SOURCE_CODE, payload_uri,
                                content_hash, segment_count,
                            ),
                        )
        except Exception:
            if content_root.exists():
                shutil.rmtree(content_root)
            if previous_content_exists and content_backup.exists():
                shutil.copytree(content_backup, content_root)
            raise

        rows = connection.execute(
            """
            SELECT id, title, author, payload_uri, content_hash, segment_count, content_json
              FROM recitation_articles WHERE source = ? ORDER BY id
            """,
            (SOURCE_CODE,),
        ).fetchall()
        bad_hashes = []
        for row in rows:
            payload_path = database.parent / row[3]
            actual_hash = hashlib.sha256(payload_path.read_bytes()).hexdigest()
            if actual_hash != row[4]:
                bad_hashes.append(row[1])
        return {
            "database": str(database),
            "backup": str(backup),
            "contentRoot": str(content_root),
            "contentBackup": str(content_backup) if previous_content_exists else None,
            "before": before,
            "after": len(rows),
            "segmentCount": sum(int(row[5]) for row in rows),
            "inlineContentRows": sum(json.loads(row[6]) != {} for row in rows),
            "badHashes": bad_hashes,
            "dryRun": False,
        }
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the high-school 72 recitation articles")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--content-root", type=Path)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--expect", type=int, default=72)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    articles = load_articles(args.input)
    if len(articles) != args.expect:
        raise ValueError(f"expected {args.expect} articles, got {len(articles)}")
    database = args.database.resolve()
    content_root = (
        args.content_root.resolve()
        if args.content_root
        else database.parent / "data" / "question_bank" / "recitation" / "高中语文必背72篇"
    )
    result = import_articles(database, content_root, articles, args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
