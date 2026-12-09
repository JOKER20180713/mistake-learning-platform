from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


SOURCE_CODE = "manual_supplement:高中语文必背75篇"
LEGACY_SOURCE_CODE = "manual_supplement:高中语文必背74篇"
COLLECTION_DIR = "高中语文必背75篇补充"

ARTICLES: list[dict[str, Any]] = [
    {
        "articleKey": "gz75-supplement-001",
        "title": "沁园春·长沙",
        "author": "毛泽东",
        "category": "现代诗词·必修",
        "textbook": "统编高中语文必修上册",
        "reviewSources": [
            "https://www.pep.com.cn/xw/zt/hd/zjywjytbskjc/201909/t20190906_1945033.html"
        ],
        "reviewNotes": ["篇目及教材位置依据人民教育出版社目录核对。"],
        "segments": [
            "独立寒秋，湘江北去，橘子洲头。",
            "看万山红遍，层林尽染；漫江碧透，百舸争流。",
            "鹰击长空，鱼翔浅底，万类霜天竞自由。",
            "怅寥廓，问苍茫大地，谁主沉浮？",
            "携来百侣曾游。忆往昔峥嵘岁月稠。",
            "恰同学少年，风华正茂；书生意气，挥斥方遒。",
            "指点江山，激扬文字，粪土当年万户侯。",
            "曾记否，到中流击水，浪遏飞舟？",
        ],
    },
    {
        "articleKey": "gz75-supplement-002",
        "title": "五石之瓠",
        "author": "庄子",
        "category": "文言文·选择性必修",
        "textbook": "统编高中语文选择性必修上册",
        "reviewSources": [
            "https://www.fuzhou.gov.cn/zgfzzt/jy/mbjy/202203/P020220326357442115416.pdf",
            "https://ctext.org/wiki.pl?chapter=7424049&if=gb",
        ],
        "reviewNotes": ["篇目及教材位置依据教材配套资料核对，正文与《庄子》原典交叉核对。"],
        "segments": [
            "惠子谓庄子曰：“魏王贻我大瓠之种，我树之成而实五石。以盛水浆，其坚不能自举也。剖之以为瓢，则瓠落无所容。非不呺然大也，吾为其无用而掊之。”",
            "庄子曰：“夫子固拙于用大矣！宋人有善为不龟手之药者，世世以洴澼絖为事。客闻之，请买其方百金。聚族而谋之曰：‘我世世为洴澼絖，不过数金。今一朝而鬻技百金，请与之。’客得之，以说吴王。越有难，吴王使之将，冬，与越人水战，大败越人，裂地而封之。能不龟手一也，或以封，或不免于洴澼絖，则所用之异也。今子有五石之瓠，何不虑以为大樽而浮乎江湖，而忧其瓠落无所容？则夫子犹有蓬之心也夫！”",
        ],
    },
    {
        "articleKey": "gz75-supplement-003",
        "title": "《老子》四章",
        "author": "老子",
        "category": "文言文·选择性必修",
        "textbook": "统编高中语文选择性必修上册",
        "reviewSources": [
            "https://stkw.pep.com.cn/xzzq/ckda/gyxxrwdy/202309/P020250822429065401952.pdf",
            "https://zh.wikisource.org/wiki/%E8%80%81%E5%AD%90_(%E5%8C%AF%E6%A0%A1%E7%89%88)",
        ],
        "reviewNotes": ["依据人民教育出版社资料确认篇目，正文与《老子》原典交叉核对。"],
        "segments": [
            "三十辐共一毂，当其无，有车之用。埏埴以为器，当其无，有器之用。凿户牖以为室，当其无，有室之用。故有之以为利，无之以为用。",
            "企者不立，跨者不行，自见者不明，自是者不彰，自伐者无功，自矜者不长。其在道也，曰余食赘行，物或恶之，故有道者不处。",
            "知人者智，自知者明。胜人者有力，自胜者强。知足者富，强行者有志。不失其所者久，死而不亡者寿。",
            "其安易持，其未兆易谋；其脆易泮，其微易散。为之于未有，治之于未乱。合抱之木，生于毫末；九层之台，起于累土；千里之行，始于足下。为者败之，执者失之。是以圣人无为，故无败；无执，故无失。民之从事，常于几成而败之。慎终如始，则无败事。是以圣人欲不欲，不贵难得之货；学不学，复众人之所过，以辅万物之自然而不敢为。",
        ],
    },
]


def json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def stable_segment_id(title: str, order: int) -> str:
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    return f"gaozhong75-{digest}-s{order:03d}"


def build_payload(article: dict[str, Any]) -> dict[str, Any]:
    title = str(article["title"])
    return {
        "schemaVersion": 1,
        "articleKey": article["articleKey"],
        "title": title,
        "author": article["author"],
        "sourceDocument": "统编高中语文教材补充篇目",
        "sourcePages": [],
        "category": article["category"],
        "grade": "高中",
        "textbook": article["textbook"],
        "reviewSources": article["reviewSources"],
        "reviewNotes": article["reviewNotes"],
        "segments": [
            {
                "id": stable_segment_id(title, order),
                "order": order,
                "paragraph": order,
                "text": text,
                "isKeyQuote": False,
                "dictationTokens": [],
            }
            for order, text in enumerate(article["segments"], start=1)
        ],
    }


def resolve_catalog_ids(connection: sqlite3.Connection) -> tuple[int, int]:
    subject = connection.execute(
        "SELECT id FROM curriculum_subjects WHERE name = ?", ("语文",)
    ).fetchone()
    grade = connection.execute(
        "SELECT id FROM school_org_grades WHERE name LIKE ? ORDER BY id LIMIT 1", ("高%",)
    ).fetchone()
    if not subject or not grade:
        raise RuntimeError("cannot resolve Chinese subject or high-school grade")
    return int(subject[0]), int(grade[0])


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    database = root / "education.db"
    content_root = root / "data" / "question_bank" / "recitation" / COLLECTION_DIR
    payloads = [(article, build_payload(article)) for article in ARTICLES]

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        subject_id, grade_id = resolve_catalog_ids(connection)
        existing_titles = {
            str(row[0]) for row in connection.execute(
                "SELECT title FROM recitation_articles WHERE status='active'"
            )
        }
        unexpected = existing_titles.intersection({article["title"] for article in ARTICLES})
        active_before = connection.execute(
            "SELECT COUNT(*) FROM recitation_articles WHERE status='active'"
        ).fetchone()[0]

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = root / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"education.db.before-gaozhong75-supplement-{stamp}.bak"
        shutil.copy2(database, backup_path)

        articles_dir = content_root / "articles"
        articles_dir.mkdir(parents=True, exist_ok=True)
        manifest_articles = []
        db_rows = []
        for article, payload in payloads:
            filename = f'{article["articleKey"]}.json'
            path = articles_dir / filename
            data = json_bytes(payload)
            path.write_bytes(data)
            relative_uri = path.relative_to(root).as_posix()
            digest = hashlib.sha256(data).hexdigest()
            manifest_articles.append(
                {
                    "articleKey": article["articleKey"],
                    "title": article["title"],
                    "author": article["author"],
                    "payloadUri": relative_uri,
                    "contentHash": digest,
                    "segmentCount": len(payload["segments"]),
                }
            )
            db_rows.append((article, relative_uri, digest, len(payload["segments"])))

        manifest = {
            "schemaVersion": 1,
            "collectionKey": "gaozhong-yuwen-75-supplement",
            "title": "高中语文必背75篇补充",
            "articleCount": len(manifest_articles),
            "segmentCount": sum(row["segmentCount"] for row in manifest_articles),
            "articles": manifest_articles,
        }
        (content_root / "manifest.json").write_bytes(json_bytes(manifest))

        with connection:
            for article, payload_uri, digest, segment_count in db_rows:
                row = connection.execute(
                    "SELECT id FROM recitation_articles WHERE source IN (?, ?) AND title=?",
                    (SOURCE_CODE, LEGACY_SOURCE_CODE, article["title"]),
                ).fetchone()
                if row:
                    connection.execute(
                        """
                        UPDATE recitation_articles
                           SET subject_id=?, grade_id=?, author=?, source=?, payload_uri=?, content_hash=?,
                               segment_count=?, content_json='{}', content_version=content_version+1,
                               status='active', updated_at=CURRENT_TIMESTAMP
                         WHERE id=?
                        """,
                        (subject_id, grade_id, article["author"], SOURCE_CODE, payload_uri, digest,
                         segment_count, int(row[0])),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO recitation_articles
                            (subject_id, grade_id, title, author, source, payload_uri,
                             content_hash, segment_count, content_json, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 'active')
                        """,
                        (subject_id, grade_id, article["title"], article["author"],
                         SOURCE_CODE, payload_uri, digest, segment_count),
                    )

        total = connection.execute(
            "SELECT COUNT(*) FROM recitation_articles WHERE status='active'"
        ).fetchone()[0]
        supplement = connection.execute(
            "SELECT COUNT(*) FROM recitation_articles WHERE source=? AND status='active'",
            (SOURCE_CODE,),
        ).fetchone()[0]
        duplicate_titles = connection.execute(
            """
            SELECT title, COUNT(*) FROM recitation_articles
             WHERE status='active' GROUP BY title HAVING COUNT(*) > 1
            """
        ).fetchall()
        legacy_supplement = connection.execute(
            "SELECT COUNT(*) FROM recitation_articles WHERE source=?", (LEGACY_SOURCE_CODE,)
        ).fetchone()[0]
        if total != 75 or supplement != 3 or legacy_supplement or duplicate_titles:
            raise RuntimeError(
                f"verification failed: total={total}, supplement={supplement}, "
                f"legacy={legacy_supplement}, duplicates={duplicate_titles}"
            )

        print(json.dumps({
            "database": str(database),
            "backup": str(backup_path),
            "contentRoot": str(content_root),
            "activeBefore": active_before,
            "activeAfter": total,
            "supplementTitles": [article["title"] for article in ARTICLES],
            "preexistingTargetTitles": sorted(unexpected),
            "duplicateTitles": duplicate_titles,
        }, ensure_ascii=False, indent=2))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
