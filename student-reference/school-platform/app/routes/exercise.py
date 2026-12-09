# app/routes/exercise.py
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, jsonify, request

from app.db import get_request_db_connection
from app.routes.questions import build_question_payload
from app.services.knowledge_attempt_sync import sync_paper_attempts_to_student_knowledge_question_results
from app.services.material_completion import refresh_student_material_completion
from app.services.paper_practice import record_student_paper_practice
from app.services.mistake_compilation import (
    DEFAULT_MISTAKE_VOLUME_SIZE,
    compile_mistake_rows,
)
from app.services.ailearning.study_planning import record_system_practice_session, summarize_major_question_attempts
from app.services.ailearning.training_writer import (
    PracticeBookWriteError,
    ensure_practice_book_storage,
    normalize_practice_items,
    resolve_practice_item,
    resolve_stored_practice_item_identity,
    write_practice_book,
)
from app.utils.parse_src import parse_source_and_subject

bp = Blueprint("exercise", __name__)


# ============================================================
# 通用工具
# ============================================================

def get_db() -> sqlite3.Connection:
    """获取 SQLite 连接。"""
    conn = get_request_db_connection(row_factory=True)
    current_app.logger.info("DB_PATH = %s", conn.execute("PRAGMA database_list").fetchone()[2])
    return conn


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if not table_exists(conn, table):
        return set()
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    cols: set[str] = set()
    for row in rows:
        try:
            cols.add(str(row["name"]))
        except Exception:
            cols.add(str(row[1]))
    return cols


def add_column_if_missing(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    ddl_type: str,
) -> None:
    cols = table_columns(conn, table)
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")


def safe_int(value: Any, default: int | None = None) -> int | None:
    if value is None:
        return default
    try:
        text = str(value).strip()
        if not text:
            return default
        return int(text)
    except Exception:
        return default


def resolve_formal_question_qid(conn: sqlite3.Connection, value: Any) -> str:
    """Resolve an incoming page/source qid to the canonical formal-bank qid."""
    raw_qid = str(value or "").strip()
    if not raw_qid:
        return ""

    direct = conn.execute(
        "SELECT qid FROM question_bank_questions WHERE qid=? LIMIT 1",
        (raw_qid,),
    ).fetchone()
    if direct:
        return str(direct[0]).strip()

    mapped = conn.execute(
        "SELECT qid FROM question_bank_source_qid_mappings WHERE source_qid=? LIMIT 1",
        (raw_qid,),
    ).fetchone()
    return str(mapped[0]).strip() if mapped else ""


def row_get(row: sqlite3.Row | dict | tuple, key: str, default: Any = None) -> Any:
    try:
        if isinstance(row, sqlite3.Row):
            return row[key]
        if isinstance(row, dict):
            return row.get(key, default)
    except Exception:
        return default
    return default


def row_to_dict(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in row.keys()}


SUBJECT_NAMES = ("语文", "数学", "英语", "物理", "化学", "生物")


def infer_subject(*values: Any) -> str:
    text = " ".join(str(v or "").strip() for v in values)
    for subject in SUBJECT_NAMES:
        if subject in text:
            return subject
    return ""


def normalize_book_row(row: sqlite3.Row) -> dict:
    item = row_to_dict(row)
    subject = str(item.get("subject_text") or item.get("subject") or "").strip()
    if not subject:
        subject = infer_subject(item.get("name"), item.get("source"))

    term_text = str(item.get("term_text") or item.get("term") or "").strip()

    item["subject"] = subject
    item["subject_text"] = subject
    item["term"] = term_text
    item["term_text"] = term_text
    item.setdefault("assigned_at", item.get("assigned_date"))
    return item


MISTAKE_SOURCE_LABELS = {
    "chapter_practice": "章节练习",
    "school_paper": "学校试卷",
    "gaokao_real": "高考真题",
    "user_upload": "用户上传",
    "ai_generated": "AI 生成",
    "premium_album": "精品专辑",
    "video_explanation": "专属讲义",
}


def canonical_mistake_source_category(*values: Any) -> str:
    text = " ".join(str(value or "").strip() for value in values if str(value or "").strip())
    lower = text.lower()
    for category in MISTAKE_SOURCE_LABELS:
        if category in lower:
            return category
    if "精品专辑" in text:
        return "premium_album"
    if "用户上传" in text or "教师上传" in text:
        return "user_upload"
    if "高考真题" in text or "高考卷" in text:
        return "gaokao_real"
    if "学校试卷" in text:
        return "school_paper"
    if "章节练习" in text:
        return "chapter_practice"
    if "AI 生成" in text or "AI生成" in text:
        return "ai_generated"
    return ""


def question_bank_source_category(conn: sqlite3.Connection, paper_id: Any) -> str:
    uid = str(paper_id or "").strip()
    if not uid or not table_exists(conn, "question_bank_resource_nodes"):
        return ""
    row = conn.execute(
        """
        SELECT source_category
        FROM question_bank_resource_nodes
        WHERE node_uid=? OR resource_uid=? OR source_resource_uid=?
        ORDER BY CASE WHEN node_uid=? THEN 0 ELSE 1 END, depth DESC
        LIMIT 1
        """,
        (uid, uid, uid, uid),
    ).fetchone()
    return canonical_mistake_source_category(row["source_category"] if row else "")


def enrich_mistake_book_source(conn: sqlite3.Connection, item: dict) -> dict:
    category = canonical_mistake_source_category(item.get("source_category"))
    if not category and table_exists(conn, "learning_mistake_book_items"):
        paper_row = conn.execute(
            """
            SELECT paper_id
            FROM learning_mistake_book_items
            WHERE mistake_id=? AND COALESCE(paper_id, '')<>''
            ORDER BY id ASC
            LIMIT 1
            """,
            (item.get("id"),),
        ).fetchone()
        if paper_row:
            category = question_bank_source_category(conn, paper_row["paper_id"])
    if not category:
        category = canonical_mistake_source_category(item.get("source"), item.get("name"))
    item["source_category"] = category
    item["source_category_label"] = MISTAKE_SOURCE_LABELS.get(category, "")
    return item


def now_batch(prefix: str) -> str:
    return f"{prefix}:{datetime.now().strftime('%Y%m%d%H%M%S%f')}"


def strip_source_paper_id(paper_id: Any) -> str:
    """generated-xxx / source::xxx 这类值只取真实 paper_id。"""
    text = str(paper_id or "").strip()
    if not text:
        return ""
    if "::" in text:
        text = text.split("::")[-1].strip()
    if text.startswith("generated-"):
        return ""
    return text


def extract_parent_question_id(*values: Any) -> int | None:
    """
    从 qid / parent_qid / item_key 中提取父题真实 question_id。

    兼容：
    - 1409468
    - 1409468-sub28
    - 21755652#61
    - parent_qid=1409468, qid=1409468-sub28
    """
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        m = re.match(r"^(\d+)", text)
        if m:
            return safe_int(m.group(1))
    return None


# ============================================================
# 兜底建表 / 补列
# ============================================================

def ensure_mistake_books_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_mistake_books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            category TEXT,
            subject_text TEXT,
            term_text TEXT,
            name TEXT,
            source TEXT,
            status TEXT,
            assigned_date TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT
        )
        """
    )
    additions = {
        "student_id": "INTEGER",
        "category": "TEXT",
        "subject_text": "TEXT",
        "term_text": "TEXT",
        "name": "TEXT",
        "source": "TEXT",
        "status": "TEXT",
        "assigned_date": "TEXT",
        "created_at": "TEXT",
        "updated_at": "TEXT",
    }
    for col, ddl_type in additions.items():
        add_column_if_missing(conn, "learning_mistake_books", col, ddl_type)

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_mistake_books_student
        ON learning_mistake_books(student_id)
        """
    )


def ensure_mistake_book_qids_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_mistake_book_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mistake_id INTEGER,
            qid TEXT NOT NULL,
            parent_qid TEXT,
            item_key TEXT,
            label TEXT,
            question_no TEXT,
            paper_id TEXT,
            paper_question_no TEXT,
            item_type TEXT,
            question_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(mistake_id, item_key)
        )
        """
    )
    additions = {
        "mistake_id": "INTEGER",
        "qid": "TEXT",
        "parent_qid": "TEXT",
        "item_key": "TEXT",
        "label": "TEXT",
        "question_no": "TEXT",
        "paper_id": "TEXT",
        "paper_question_no": "TEXT",
        "item_type": "TEXT",
        "question_id": "INTEGER",
        "created_at": "TEXT",
    }
    for col, ddl_type in additions.items():
        add_column_if_missing(conn, "learning_mistake_book_items", col, ddl_type)

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_mistake_book_qids_question_id
        ON learning_mistake_book_items(question_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_mistake_book_qids_paper_question
        ON learning_mistake_book_items(paper_id, question_id)
        """
    )


def ensure_mistake_qid_detail_columns(conn: sqlite3.Connection) -> None:
    """兼容旧代码调用名。"""
    ensure_mistake_book_qids_table(conn)


def ensure_student_paper_mistake_items_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_student_paper_mistake_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            paper_id TEXT NOT NULL,
            paper_title TEXT,
            subject TEXT,
            mistake_book_id INTEGER,
            question_qid TEXT NOT NULL,
            question_id INTEGER,
            parent_qid TEXT,
            item_key TEXT NOT NULL,
            item_label TEXT,
            question_no TEXT,
            item_type TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_id, paper_id, item_key)
        )
        """
    )
    additions = {
        "student_id": "INTEGER",
        "paper_id": "TEXT",
        "paper_title": "TEXT",
        "subject": "TEXT",
        "mistake_book_id": "INTEGER",
        "question_qid": "TEXT",
        "question_id": "INTEGER",
        "parent_qid": "TEXT",
        "item_key": "TEXT",
        "item_label": "TEXT",
        "question_no": "TEXT",
        "item_type": "TEXT",
        "created_at": "TEXT",
        "updated_at": "TEXT",
    }
    for col, ddl_type in additions.items():
        add_column_if_missing(conn, "learning_student_paper_mistake_items", col, ddl_type)

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_student_paper_mistake_items_paper
        ON learning_student_paper_mistake_items(student_id, paper_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_student_paper_mistake_items_question
        ON learning_student_paper_mistake_items(paper_id, question_id)
        """
    )


def ensure_student_question_attempts_table(conn: sqlite3.Connection) -> None:
    """保证学生做题记录表存在，并补齐缺失列。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_student_question_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            paper_id TEXT,
            question_id TEXT NOT NULL,
            sub_question TEXT NOT NULL DEFAULT '',
            attempt_no INTEGER NOT NULL,
            judgement_state TEXT NOT NULL,
            is_correct INTEGER NOT NULL,
            answer TEXT,
            source TEXT NOT NULL DEFAULT 'real_paper',
            mistake_book_id INTEGER,
            submit_batch_id TEXT,
            scene_type TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            CHECK (attempt_no >= 1),
            CHECK (judgement_state IN ('correct', 'wrong')),
            CHECK (is_correct IN (0, 1)),
            UNIQUE(student_id, paper_id, question_id, sub_question)
        )
        """
    )
    additions = {
        "student_id": "INTEGER",
        "paper_id": "TEXT",
        "question_id": "TEXT",
        "sub_question": "TEXT NOT NULL DEFAULT ''",
        "attempt_no": "INTEGER",
        "judgement_state": "TEXT",
        "is_correct": "INTEGER",
        "answer": "TEXT",
        "source": "TEXT NOT NULL DEFAULT 'real_paper'",
        "mistake_book_id": "INTEGER",
        "submit_batch_id": "TEXT",
        "scene_type": "TEXT",
        "created_at": "TEXT",
    }
    if getattr(conn, "backend", None) == "postgresql":
        columns = {str(row["name"]): row for row in conn.execute("PRAGMA table_info(learning_student_question_attempts)").fetchall()}
        # Older virtual snapshots omitted SQLite's implicit row identity and
        # stored question IDs as integers. Preserve rows while upgrading them
        # to the same addressable/string-ID contract as the formal database.
        if "id" not in columns:
            conn.execute("ALTER TABLE learning_student_question_attempts ADD COLUMN id BIGSERIAL UNIQUE")
        if "question_id" in columns and str(columns["question_id"]["type"]) in {"smallint", "integer", "bigint"}:
            conn.execute("ALTER TABLE learning_student_question_attempts ALTER COLUMN question_id TYPE TEXT USING question_id::text")
    for col, ddl_type in additions.items():
        add_column_if_missing(conn, "learning_student_question_attempts", col, ddl_type)

    # 旧数据本来只有二元结果。保留所有历史行，原位补齐明确状态。
    conn.execute(
        """
        UPDATE learning_student_question_attempts
        SET judgement_state=CASE WHEN is_correct=1 THEN 'correct' ELSE 'wrong' END
        WHERE judgement_state IS NULL OR judgement_state NOT IN ('correct', 'wrong')
        """
    )

    # A question occurrence is unique inside one source material.  Historical
    # versions incremented attempt_no every time the same paper was submitted,
    # which made button retries look like additional learning evidence.  Keep
    # the latest state for that material and enforce idempotency in the DB so
    # concurrent/double submissions cannot create another row.
    source_item_index = "uq_sqa_student_material_question"
    if getattr(conn, "backend", None) == "postgresql":
        index_row = conn.execute(
            "SELECT idx.relname FROM pg_catalog.pg_index i "
            "JOIN pg_catalog.pg_class idx ON idx.oid=i.indexrelid "
            "WHERE i.indrelid='learning_student_question_attempts'::regclass AND idx.relname=?",
            (source_item_index,),
        ).fetchone()
    else:
        index_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?",
            (source_item_index,),
        ).fetchone()
    if not index_row:
        conn.execute(
            "UPDATE learning_student_question_attempts SET paper_id='' WHERE paper_id IS NULL"
        )
        conn.execute(
            "UPDATE learning_student_question_attempts SET sub_question='' WHERE sub_question IS NULL"
        )
        conn.execute(
            """
            DELETE FROM learning_student_question_attempts
            WHERE id IN (
                SELECT id
                FROM (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY student_id, paper_id, question_id, sub_question
                               ORDER BY id DESC
                           ) AS duplicate_no
                    FROM learning_student_question_attempts
                ) AS ranked
                WHERE duplicate_no > 1
            )
            """
        )
        conn.execute("UPDATE learning_student_question_attempts SET attempt_no=1 WHERE attempt_no<>1")
        conn.execute(
            f"""
            CREATE UNIQUE INDEX IF NOT EXISTS {source_item_index}
            ON learning_student_question_attempts(
                student_id, paper_id, question_id, sub_question
            )
            """
        )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_student
        ON learning_student_question_attempts(student_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_student_question
        ON learning_student_question_attempts(student_id, question_id, sub_question)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_student_correct
        ON learning_student_question_attempts(student_id, is_correct)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_paper
        ON learning_student_question_attempts(paper_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_mistake_book
        ON learning_student_question_attempts(mistake_book_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sqa_submit_batch
        ON learning_student_question_attempts(submit_batch_id)
        """
    )


def ensure_practice_book_tables(conn: sqlite3.Connection) -> None:
    ensure_practice_book_storage(conn)


def lookup_paper_question_for_practice(
    conn: sqlite3.Connection,
    qid: Any,
    paper_id: Any = "",
) -> dict[str, str] | None:
    """
    习题本题源统一入口：只有 paper_questions 里存在的题才允许进入训练。

    qid 可能带 -sub / #label，校验时取父题 question_id；返回真实 paper_id 和题型。
    """
    item, _reason = resolve_practice_item(
        conn,
        {"qid": qid, "paper_id": paper_id},
    )
    if not item:
        return None
    return {
        **item,
        "parent_qid": item["qid"],
    }


def normalize_practice_items_from_paper_questions(
    conn: sqlite3.Connection,
    items: list[Any],
    *,
    dedupe: bool = True,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """
    将前端传入题目规范化为可落库项。
    查不到 paper_questions 的题直接跳过，保证训练题源不再落到旧题库。
    """
    return normalize_practice_items(conn, items, dedupe=dedupe)


# ============================================================
# 错题与做题记录规范化
# ============================================================

def split_question_attempt_key(
    raw_qid: str | int | None = "",
    parent_qid: str | int | None = "",
    item_key: str | int | None = "",
    question_id: str | int | None = None,
) -> tuple[int | None, str]:
    """
    将前端题项拆成：
    - question_id：父题真实题号，用于关联 paper_questions.question_id
    - sub_question：子题 / 空位 / 展示坐标，单独存储
    """
    base = safe_int(question_id)
    raw = str(item_key or raw_qid or "").strip()
    parent = str(parent_qid or "").strip()

    if base is None and parent.isdigit():
        base = int(parent)

    sub_question = ""
    if "#" in raw:
        left, right = raw.split("#", 1)
        if base is None and left.strip().isdigit():
            base = int(left.strip())
        right = right.strip()
        if right:
            sub_question = f"label:{right}"
    elif "-sub" in raw:
        left, right = raw.split("-sub", 1)
        if base is None and left.strip().isdigit():
            base = int(left.strip())
        right = right.strip()
        if right:
            sub_question = f"sub:{right}"
    elif base is None:
        m = re.match(r"^(\d+)", raw)
        if m:
            base = int(m.group(1))

    return base, sub_question


def normalize_mistake_items(data: dict) -> list[dict]:
    """归一化前端勾选的错题项。"""
    items = data.get("items") or data.get("mistake_items")
    normalized: list[dict] = []
    seen: set[str] = set()

    if isinstance(items, list):
        for raw in items:
            if not isinstance(raw, dict):
                continue

            qid = str(raw.get("qid") or raw.get("item_key") or raw.get("key") or "").strip()
            if not qid:
                continue

            item_key = str(raw.get("item_key") or raw.get("key") or qid).strip()
            dedupe_key = item_key or qid
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            question_id = extract_parent_question_id(
                raw.get("question_id") or raw.get("questionId"),
                raw.get("parent_qid") or raw.get("parentQid"),
                item_key,
                qid,
            )

            normalized.append({
                "qid": qid,
                "parent_qid": str(raw.get("parent_qid") or raw.get("parentQid") or "").strip(),
                "question_id": question_id,
                "item_key": item_key,
                "label": str(raw.get("label") or "").strip(),
                "question_no": str(raw.get("question_no") or raw.get("questionNo") or "").strip(),
                "paper_question_no": str(
                    raw.get("paper_question_no")
                    or raw.get("paperQuestionNo")
                    or raw.get("question_no")
                    or raw.get("questionNo")
                    or raw.get("label")
                    or ""
                ).strip(),
                "item_type": str(raw.get("item_type") or raw.get("itemType") or "").strip(),
            })

    if normalized:
        return normalized

    raw_qids = data.get("qids") or []
    if not isinstance(raw_qids, list):
        return []

    for qid in raw_qids:
        s = str(qid or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        normalized.append({
            "qid": s,
            "parent_qid": "",
            "question_id": extract_parent_question_id(s),
            "item_key": s,
            "label": "",
            "question_no": "",
            "paper_question_no": "",
            "item_type": "",
        })

    return normalized


def normalize_attempt_items(data: dict) -> list[dict]:
    """归一化带有显式对错判定的题项；未判定题不进入提交。"""
    raw_items = data.get("attempt_items") or data.get("attempts") or data.get("all_items")
    if not isinstance(raw_items, list) or not raw_items:
        return []

    normalized: list[dict] = []
    seen: set[str] = set()

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue

        judgement_state = str(raw.get("judgement_state") or raw.get("state") or "").strip().lower()
        if judgement_state not in {"correct", "wrong"}:
            raise ValueError("judgement_state_must_be_correct_or_wrong")

        qid = str(
            raw.get("qid")
            or raw.get("question_qid")
            or raw.get("item_key")
            or raw.get("key")
            or ""
        ).strip()
        item_key = str(raw.get("item_key") or raw.get("key") or qid).strip()
        parent_qid = str(raw.get("parent_qid") or raw.get("parentQid") or "").strip()
        explicit_question_id = raw.get("question_id") or raw.get("questionId")

        question_id, sub_question = split_question_attempt_key(
            raw_qid=qid,
            parent_qid=parent_qid,
            item_key=item_key,
            question_id=explicit_question_id,
        )
        if question_id is None:
            continue

        if not sub_question:
            sub_question = str(raw.get("sub_question") or raw.get("subQuestion") or "").strip()

        dedupe_key = f"{question_id}|{sub_question}|{item_key}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        normalized.append({
            "qid": qid or str(question_id),
            "question_id": question_id,
            "sub_question": sub_question,
            "parent_qid": parent_qid,
            "item_key": item_key or str(question_id),
            "label": str(raw.get("label") or "").strip(),
            "question_no": str(raw.get("question_no") or raw.get("questionNo") or "").strip(),
            "paper_question_no": str(
                raw.get("paper_question_no")
                or raw.get("paperQuestionNo")
                or raw.get("question_no")
                or raw.get("questionNo")
                or raw.get("label")
                or ""
            ).strip(),
            "item_type": str(raw.get("item_type") or raw.get("itemType") or "").strip(),
            "judgement_state": judgement_state,
            "answer": str(
                raw.get("answer")
                or raw.get("student_answer")
                or raw.get("studentAnswer")
                or ""
            ).strip(),
        })

    return normalized


def create_mistake_book_header(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    name: str,
    subject: str,
    term: str,
    source: str,
    status: str,
    assigned_date: str,
) -> int:
    """
    创建或复用错题本头记录。

    你的库里 mistake_books 很可能有唯一约束：
    UNIQUE(student_id, name, source, assigned_date)。
    因此同一天重复提交同一张试卷的错题时，不能再次 INSERT，
    应当复用已有错题本，否则会触发 IntegrityError。
    """
    ensure_mistake_books_table(conn)
    cols = table_columns(conn, "learning_mistake_books")

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    values = {
        "student_id": student_id,
        "category": "错题本",
        "subject_text": subject,
        "term_text": term,
        "name": name,
        "source": source,
        "status": status,
        "assigned_date": assigned_date,
        "created_at": now_text,
        "updated_at": now_text,
    }

    cur = conn.cursor()

    # 先查后插：避免重复点击提交时触发唯一约束。
    lookup_cols = [c for c in ("student_id", "name", "source", "assigned_date") if c in cols]
    if {"student_id", "name", "source", "assigned_date"}.issubset(cols):
        row = cur.execute(
            """
            SELECT id
            FROM learning_mistake_books
            WHERE student_id=? AND name=? AND source=? AND assigned_date=?
            ORDER BY id DESC
            LIMIT 1
            """,
            (student_id, name, source, assigned_date),
        ).fetchone()
        if row:
            # 复用已有错题本头，同时刷新可更新字段。
            update_values = []
            update_sets = []
            for col, val in (
                ("category", "错题本"),
                ("subject_text", subject),
                ("term_text", term),
                ("status", status),
                ("updated_at", now_text),
            ):
                if col in cols:
                    update_sets.append(f"{col}=?")
                    update_values.append(val)

            if update_sets:
                update_values.append(int(row["id"]))
                cur.execute(
                    f"UPDATE learning_mistake_books SET {', '.join(update_sets)} WHERE id=?",
                    update_values,
                )
            return int(row["id"])

        # Source used to be stored as the paper title. Reuse that historical
        # header when the same paper is submitted again, then upgrade it to
        # the canonical source category instead of creating a duplicate book.
        row = cur.execute(
            """
            SELECT id
            FROM learning_mistake_books
            WHERE student_id=? AND name=? AND assigned_date=?
            ORDER BY id DESC
            LIMIT 1
            """,
            (student_id, name, assigned_date),
        ).fetchone()
        if row:
            update_sets = []
            update_values = []
            for col, val in (
                ("source", source),
                ("subject_text", subject),
                ("term_text", term),
                ("status", status),
                ("updated_at", now_text),
            ):
                if col in cols:
                    update_sets.append(f"{col}=?")
                    update_values.append(val)
            if update_sets:
                update_values.append(int(row["id"]))
                cur.execute(
                    f"UPDATE learning_mistake_books SET {', '.join(update_sets)} WHERE id=?",
                    update_values,
                )
            return int(row["id"])

    insert_cols = [c for c in values.keys() if c in cols]
    placeholders = ", ".join("?" for _ in insert_cols)
    sql = f"INSERT INTO learning_mistake_books ({', '.join(insert_cols)}) VALUES ({placeholders})"

    try:
        cur.execute(sql, [values[c] for c in insert_cols])
        return int(cur.lastrowid)
    except sqlite3.IntegrityError:
        # 防止并发/重复点击情况下：先查时没有，插入时已存在。
        if {"student_id", "name", "source", "assigned_date"}.issubset(cols):
            row = cur.execute(
                """
                SELECT id
                FROM learning_mistake_books
                WHERE student_id=? AND name=? AND source=? AND assigned_date=?
                ORDER BY id DESC
                LIMIT 1
                """,
                (student_id, name, source, assigned_date),
            ).fetchone()
            if row:
                return int(row["id"])
        raise


def record_mistake_item_details(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    mistake_book_id: int,
    paper_id: str,
    paper_title: str,
    subject: str,
    mistake_items: list[dict],
) -> int:
    """写入错题明细。"""
    ensure_mistake_book_qids_table(conn)
    ensure_student_paper_mistake_items_table(conn)

    inserted = 0
    paper_id_text = str(paper_id or "").strip()
    paper_title_text = str(paper_title or "").strip()
    subject_text = str(subject or "").strip()
    existing_created_at_by_key: dict[str, str] = {}

    # create_mistake_book_header 现在会复用同一天同一张试卷的错题本头。
    # 因此明细表要先清掉本错题本下同一 paper_id 的旧明细，
    # 避免重复提交后 mistake_book_qids 积累重复题项。
    clear_savepoint = "replace_mistake_book_items"
    try:
        conn.execute(f"SAVEPOINT {clear_savepoint}")
        qid_cols = table_columns(conn, "learning_mistake_book_items")
        if "mistake_id" in qid_cols:
            if "created_at" in qid_cols:
                existing_rows = conn.execute(
                    """
                    SELECT item_key, qid, created_at
                    FROM learning_mistake_book_items
                    WHERE mistake_id=? AND (?='' OR paper_id=?)
                    """,
                    (mistake_book_id, paper_id_text, paper_id_text),
                ).fetchall()
                for existing in existing_rows:
                    existing_key = str(existing["item_key"] or existing["qid"] or "").strip()
                    existing_created_at = str(existing["created_at"] or "").strip()
                    if existing_key and existing_created_at:
                        existing_created_at_by_key[existing_key] = existing_created_at
            if paper_id_text and "paper_id" in qid_cols:
                conn.execute(
                    "DELETE FROM learning_mistake_book_items WHERE mistake_id=? AND paper_id=?",
                    (mistake_book_id, paper_id_text),
                )
            else:
                conn.execute(
                    "DELETE FROM learning_mistake_book_items WHERE mistake_id=?",
                    (mistake_book_id,),
                )
        conn.execute(f"RELEASE SAVEPOINT {clear_savepoint}")
    except Exception:
        current_app.logger.exception("clear old mistake_book_qids failed")
        try:
            conn.execute(f"ROLLBACK TO SAVEPOINT {clear_savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {clear_savepoint}")
        except Exception:
            current_app.logger.exception("rollback mistake item replacement savepoint failed")

    for item in mistake_items:
        qid = str(item.get("qid") or item.get("item_key") or "").strip()
        item_key = str(item.get("item_key") or qid).strip()
        if not qid or not item_key:
            continue

        question_id = safe_int(item.get("question_id"))
        if question_id is None:
            question_id = extract_parent_question_id(item.get("parent_qid"), item_key, qid)

        parent_qid = str(item.get("parent_qid") or "").strip()
        label = str(item.get("label") or "").strip()
        question_no = str(item.get("question_no") or "").strip()
        paper_question_no = str(item.get("paper_question_no") or question_no or label or "").strip()
        item_type = str(item.get("item_type") or "").strip()
        created_at_text = existing_created_at_by_key.get(item_key) or datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        # Legacy databases enforce UNIQUE(mistake_id, qid). Store leaf items
        # by item_key so sibling subquestions do not conflict with each other.
        stored_qid = (
            item_key
            if (parent_qid or item_type == "sub_question" or item_key != qid)
            else qid
        )

        conn.execute(
            """
            INSERT OR IGNORE INTO learning_mistake_book_items
                (mistake_id, qid, parent_qid, item_key, label, question_no,
                 paper_id, paper_question_no, item_type, question_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mistake_book_id,
                stored_qid,
                parent_qid,
                item_key,
                label,
                question_no,
                paper_id_text,
                paper_question_no,
                item_type,
                question_id,
                created_at_text,
            ),
        )

        if paper_id_text:
            conn.execute(
                """
                INSERT INTO learning_student_paper_mistake_items
                    (student_id, paper_id, paper_title, subject, mistake_book_id,
                     question_qid, question_id, parent_qid, item_key, item_label,
                     question_no, item_type, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(student_id, paper_id, item_key) DO UPDATE SET
                    paper_title=excluded.paper_title,
                    subject=excluded.subject,
                    mistake_book_id=excluded.mistake_book_id,
                    question_qid=excluded.question_qid,
                    question_id=excluded.question_id,
                    parent_qid=excluded.parent_qid,
                    item_label=excluded.item_label,
                    question_no=excluded.question_no,
                    item_type=excluded.item_type,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    student_id,
                    paper_id_text,
                    paper_title_text,
                    subject_text,
                    mistake_book_id,
                    qid,
                    question_id,
                    parent_qid,
                    item_key,
                    label,
                    question_no,
                    item_type,
                ),
            )

        inserted += 1

    return inserted


def record_student_question_attempts(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    paper_id: str | int | None,
    attempt_items: list[dict],
    source: str = "real_paper",
    mistake_book_id: int | None = None,
    submit_batch_id: str = "",
    scene_type: str = "",
) -> int:
    """记录学生本次整张试卷的做题行为。"""
    ensure_student_question_attempts_table(conn)
    cur = conn.cursor()
    paper_id_text = str(paper_id or "").strip()
    submit_batch_id = str(submit_batch_id or "").strip()
    scene_type = str(scene_type or source or "").strip()

    raw_values = [item.get("qid") or item.get("question_id") for item in attempt_items]
    raw_qids = list(dict.fromkeys(str(v or "").strip() for v in raw_values if str(v or "").strip()))
    resolved: dict[str, str] = {}
    if raw_qids:
        marks = ",".join("?" for _ in raw_qids)
        for row in cur.execute(f"SELECT qid FROM question_bank_questions WHERE qid IN ({marks})", tuple(raw_qids)).fetchall():
            resolved[str(row[0]).strip()] = str(row[0]).strip()
        missing = [qid for qid in raw_qids if qid not in resolved]
        if missing:
            marks = ",".join("?" for _ in missing)
            for row in cur.execute(f"SELECT source_qid, qid FROM question_bank_source_qid_mappings WHERE source_qid IN ({marks})", tuple(missing)).fetchall():
                resolved[str(row[0]).strip()] = str(row[1]).strip()

    prepared = []
    for item, raw_value in zip(attempt_items, raw_values):
        raw_qid = str(raw_value or "").strip()
        question_id = resolved.get(raw_qid, "")
        if not question_id:
            raise ValueError(f"unresolved_formal_qid:{raw_value}")
        sub_question = str(item.get("sub_question") or "").strip()
        judgement_state = str(item.get("judgement_state") or "").strip().lower()
        if judgement_state not in {"correct", "wrong"}:
            raise ValueError("judgement_state_must_be_correct_or_wrong")
        prepared.append((
            question_id,
            sub_question,
            str(item.get("answer") or "").strip(),
            judgement_state,
            1 if judgement_state == "correct" else 0,
        ))

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    values = []
    for question_id, sub_question, answer, judgement_state, is_correct in prepared:
        values.append((student_id, paper_id_text, question_id, sub_question, 1, judgement_state, is_correct, answer, source, mistake_book_id, submit_batch_id, scene_type, now_text))

    if values:
        cur.executemany(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, attempt_no,
                 judgement_state, is_correct, answer, source, mistake_book_id, submit_batch_id,
                 scene_type, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(student_id, paper_id, question_id, sub_question) DO UPDATE SET
                attempt_no=1,
                judgement_state=excluded.judgement_state,
                is_correct=excluded.is_correct,
                answer=excluded.answer,
                source=excluded.source,
                mistake_book_id=excluded.mistake_book_id,
                submit_batch_id=excluded.submit_batch_id,
                scene_type=excluded.scene_type,
                created_at=excluded.created_at
            """,
            values,
        )
    return len(values)


def safe_record_student_paper_practice(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    paper_id: str,
    paper_title: str,
    subject: str,
) -> dict | None:
    if not paper_id:
        return None
    savepoint = "paper_practice_record"
    try:
        # This write is best-effort, but PostgreSQL marks the whole transaction
        # as aborted after any statement error.  Isolate it so a compatibility
        # or schema problem here cannot break the actual mistake-book submit.
        conn.execute(f"SAVEPOINT {savepoint}")
        result = record_student_paper_practice(
            conn,
            student_id=student_id,
            paper_id=paper_id,
            paper_title=paper_title,
            subject=subject,
        )
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        return result
    except Exception as exc:
        current_app.logger.exception("record_student_paper_practice failed")
        try:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            current_app.logger.exception("rollback paper practice savepoint failed")
        return {"ok": False, "skipped": True, "error": str(exc)}


def safe_sync_paper_attempts_to_kp(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    paper_id: str,
    submit_batch_id: str,
) -> dict:
    """
    知识点同步失败不能影响提交按钮。
    这里是这次 500 的主要兜底点。
    """
    if not paper_id:
        return {"ok": False, "skipped": True, "reason": "empty_paper_id"}

    savepoint = "paper_kp_sync"
    try:
        # Knowledge-point enrichment and its targeted mastery-cache refresh are
        # best-effort. Keep all writes in the enclosing submission transaction.
        conn.execute(f"SAVEPOINT {savepoint}")
        result = sync_paper_attempts_to_student_knowledge_question_results(
            conn,
            student_id=student_id,
            paper_id=paper_id,
            submit_batch_id=submit_batch_id,
            refresh_mastery=True,
        )
        conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        if isinstance(result, dict):
            return result
        return {"ok": True, "result": result}
    except Exception as exc:
        current_app.logger.exception("sync paper attempts to knowledge results failed")
        try:
            conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            current_app.logger.exception("rollback paper knowledge sync savepoint failed")
        return {"ok": False, "skipped": True, "error": str(exc)}


# ============================================================
# 检索服务基础地址
# ============================================================

def retriever_base() -> str:
    retriever_url = current_app.config.get("RETRIEVER_URL", "http://127.0.0.1:7001/search")
    return retriever_url.rsplit("/", 1)[0]


# ============================================================
# 自主练习册
# ============================================================

@bp.post("/books")
def create_book():
    data = request.get_json(silent=True) or {}

    sid = data.get("user_id", data.get("student_id"))
    student_id = safe_int(sid)
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"ok": False, "error": "items不能为空"}), 400

    first_src = str(items[0].get("src") or "") if isinstance(items[0], dict) else ""
    source, subject = parse_source_and_subject(first_src)

    source = str(data.get("source") or source or "").strip()
    subject = str(data.get("subject") or subject or "").strip()
    name = str(data.get("name") or (f"自主练习 {source}" if source else "自主练习")).strip()
    term = str(data.get("term") or "").strip()
    status = str(data.get("status") or "未复习").strip()

    with get_db() as conn:
        try:
            result = write_practice_book(
                conn,
                student_id=student_id,
                items=items,
                category="自主练习",
                subject=subject,
                term=term,
                name=name,
                source=source,
                status=status,
            )
        except PracticeBookWriteError as exc:
            return jsonify({
                "ok": False,
                "error": "no_items_in_paper_questions",
                "message": exc.message,
                "skipped": exc.skipped,
            }), 400
        conn.commit()

    book_id = result["book_id"]
    normalized_items = result["items"]
    skipped_items = result["skipped"]

    return jsonify({
        "ok": True,
        "book_id": book_id,
        "count": len(normalized_items),
        "requested": len(items),
        "skipped_count": len(skipped_items),
        "skipped": skipped_items[:20],
        "subject": subject,
        "source": source,
    })


@bp.post("/books/<int:book_id>/append_items")
def append_book_items(book_id: int):
    data = request.get_json(silent=True) or {}
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"ok": False, "error": "items_required"}), 400

    student_id = safe_int(data.get("student_id") or data.get("user_id"))
    dedupe = data.get("dedupe", True) is not False

    with get_db() as conn:
        ensure_practice_book_tables(conn)
        normalized, skipped_items = normalize_practice_items_from_paper_questions(conn, items, dedupe=True)
        if not normalized:
            return jsonify({
                "ok": False,
                "error": "no_items_in_paper_questions",
                "message": "没有题目能在 paper_questions 中命中，未追加题目。",
                "skipped": skipped_items,
            }), 400

        book = conn.execute(
            "SELECT id, student_id FROM learning_practice_books WHERE id=?",
            (book_id,),
        ).fetchone()
        if not book:
            return jsonify({"ok": False, "error": "book_not_found"}), 404
        if student_id is not None and safe_int(book["student_id"]) != student_id:
            return jsonify({"ok": False, "error": "book_forbidden"}), 403

        existing: set[tuple[str, str]] = set()
        if dedupe:
            existing = {
                (str(row["paper_id"] or "").strip(), str(row["qid"] or "").strip())
                for row in conn.execute(
                    "SELECT paper_id, qid FROM learning_practice_book_items WHERE book_id=?",
                    (book_id,),
                ).fetchall()
                if str(row["qid"] or "").strip()
            }

        row = conn.execute(
            "SELECT COALESCE(MAX(ord), 0) AS max_ord FROM learning_practice_book_items WHERE book_id=?",
            (book_id,),
        ).fetchone()
        next_ord = int(row["max_ord"] or 0) + 1
        inserted = 0
        skipped = 0

        for item in normalized:
            key = (item["paper_id"], item["qid"])
            if dedupe and key in existing:
                skipped += 1
                continue
            conn.execute(
                """
                INSERT INTO learning_practice_book_items (book_id, ord, qid, qtype, src, paper_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (book_id, next_ord, item["qid"], item["qtype"], item["src"], item["paper_id"]),
            )
            existing.add(key)
            next_ord += 1
            inserted += 1

        conn.commit()

    return jsonify({
        "ok": True,
        "book_id": book_id,
        "requested": len(normalized) + len(skipped_items),
        "inserted": inserted,
        "skipped": skipped + len(skipped_items),
        "skipped_items": skipped_items[:20],
    })


@bp.get("/books/<int:book_id>")
def get_book(book_id: int):
    with get_db() as conn:
        ensure_practice_book_tables(conn)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, student_id, category, subject, term, name, source, status, created_at
            FROM learning_practice_books
            WHERE id=?
            """,
            (book_id,),
        )
        head = cur.fetchone()
        if not head:
            return jsonify({"ok": False, "error": "book not found"}), 404

        cur.execute(
            """
            SELECT qid, qtype, src, paper_id, ord
            FROM learning_practice_book_items
            WHERE book_id=?
            ORDER BY ord ASC
            """,
            (book_id,),
        )
        rows = cur.fetchall()
        resolved_rows: list[dict[str, Any]] = []
        for row in rows:
            identity = resolve_stored_practice_item_identity(
                conn,
                row["qid"],
                row["paper_id"],
            )
            resolved_rows.append({
                "row": row,
                "qid": str((identity or {}).get("qid") or row["qid"] or ""),
                "paper_id": str((identity or {}).get("paper_id") or row["paper_id"] or ""),
            })

    items: list[dict] = []
    for resolved_row in resolved_rows:
        row = resolved_row["row"]
        qid = resolved_row["qid"]
        paper_id = resolved_row["paper_id"]
        one = {
            "qid": qid,
            "paper_id": paper_id,
            "ord": row["ord"],
            "found": False,
            "stem": "",
            "options": [],
        }
        payload = build_question_payload(qid, paper_id=paper_id)
        if payload:
            one.update({
                "found": True,
                "stem": payload.get("stem", ""),
                "options": payload.get("options", []),
                "images_map": payload.get("images_map"),
                "images_map_full": payload.get("images_map_full"),
                "images_index": payload.get("images_index"),
                "assets_base": payload.get("assets_base"),
                "paper_id": payload.get("paper_id") or paper_id,
                "question_no": payload.get("question_no", ""),
                "question_type": payload.get("question_type", ""),
                "answer": payload.get("answer", ""),
                "analysis": payload.get("analysis", ""),
            })
        one["qtype"] = row["qtype"] or one.get("question_type", "")
        one["src_raw"] = row["src"]
        items.append(one)

    book = row_to_dict(head)
    return jsonify({"ok": True, "book": book, "items": items})


@bp.delete("/books/<int:book_id>")
@bp.delete("/practice_books/<int:book_id>")
def delete_practice_book(book_id: int):
    student_id = safe_int(request.args.get("student_id"))
    body = request.get_json(silent=True) or {}
    if student_id is None:
        student_id = safe_int(body.get("student_id") or body.get("user_id"))

    with get_db() as conn:
        ensure_practice_book_tables(conn)
        book = conn.execute(
            "SELECT id, student_id FROM learning_practice_books WHERE id=?",
            (book_id,),
        ).fetchone()
        if not book:
            return jsonify({"ok": False, "error": "book_not_found"}), 404
        if student_id is not None and safe_int(book["student_id"]) != student_id:
            return jsonify({"ok": False, "error": "book_forbidden"}), 403

        conn.execute("DELETE FROM learning_practice_book_items WHERE book_id=?", (book_id,))
        conn.execute("DELETE FROM learning_practice_books WHERE id=?", (book_id,))
        conn.commit()

    return jsonify({"ok": True, "book_id": book_id})


@bp.get("/practice_books")
def list_practice_books():
    sid = request.args.get("student_id")
    student_id = safe_int(sid)
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400
    subject_filter = str(request.args.get("subject") or "").strip()
    category_filter = str(request.args.get("category") or "").strip()

    with get_db() as conn:
        ensure_practice_book_tables(conn)
        where = ["student_id=?"]
        params: list[Any] = [student_id]
        if category_filter:
            where.append("category=?")
            params.append(category_filter)
        rows = conn.execute(
            f"SELECT * FROM learning_practice_books WHERE {' AND '.join(where)} ORDER BY id DESC",
            params,
        ).fetchall()

    books = [normalize_book_row(r) for r in rows]
    if subject_filter:
        books = [item for item in books if item.get("subject_text") == subject_filter]

    return jsonify({"ok": True, "books": books})


# ============================================================
# 错题本 + 做题行为
# ============================================================

@bp.post("/mistake_books")
def create_mistake_book():
    data = request.get_json(silent=True) or {}

    student_id = safe_int(data.get("student_id") or data.get("user_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    if "qids" in data and not isinstance(data.get("qids"), list):
        return jsonify({"ok": False, "error": "qids_must_be_list"}), 400

    mistake_items = normalize_mistake_items(data)
    if not mistake_items:
        return jsonify({"ok": False, "error": "qids_required"}), 400

    name = str(data.get("name") or "试卷错题集").strip()
    subject = str(data.get("subject") or data.get("subject_text") or "数学").strip()
    term = str(data.get("term") or data.get("term_text") or "").strip()
    source = str(data.get("source") or "试卷练习").strip()
    status = str(data.get("status") or "未复习").strip()
    paper_id = str(data.get("paper_id") or "").strip()
    paper_title = str(data.get("paper_title") or source or name).strip()
    assigned_date = date.today().isoformat()
    submit_batch_id = str(data.get("submit_batch_id") or now_batch("mistake_book"))

    attempt_items = normalize_attempt_items({
        "attempt_items": [
            {**item, "judgement_state": "wrong"}
            for item in mistake_items
        ]
    })

    with get_db() as conn:
        source_category = canonical_mistake_source_category(
            data.get("source_category"), data.get("source_label"), source
        ) or question_bank_source_category(conn, paper_id)
        if not source_category and source in {"real_paper", "试卷练习"}:
            source_category = (
                "gaokao_real"
                if canonical_mistake_source_category(paper_title) == "gaokao_real"
                else "school_paper"
            )
        mistake_id = create_mistake_book_header(
            conn,
            student_id=student_id,
            name=name,
            subject=subject,
            term=term,
            source=source_category or source,
            status=status,
            assigned_date=assigned_date,
        )

        attempt_count = record_student_question_attempts(
            conn,
            student_id=student_id,
            paper_id=paper_id,
            attempt_items=attempt_items,
            source=source or "mistake_book",
            mistake_book_id=int(mistake_id),
            submit_batch_id=submit_batch_id,
            scene_type=str(data.get("scene_type") or data.get("source") or "mistake_book").strip(),
        )

        detail_count = record_mistake_item_details(
            conn,
            student_id=student_id,
            mistake_book_id=int(mistake_id),
            paper_id=paper_id,
            paper_title=paper_title,
            subject=subject,
            mistake_items=mistake_items,
        )

        practice_record = safe_record_student_paper_practice(
            conn,
            student_id=student_id,
            paper_id=paper_id,
            paper_title=paper_title,
            subject=subject,
        )
        completion = refresh_student_material_completion(
            conn,
            student_id=student_id,
            paper_id=paper_id,
        )

        conn.commit()

    return jsonify({
        "ok": True,
        "book_id": mistake_id,
        "count": len(mistake_items),
        "total_selected": len(mistake_items),
        "detail_count": detail_count,
        "attempt_count": attempt_count,
        "practice": practice_record,
        "completion": completion,
    })


@bp.get("/mistake_books")
def list_mistake_books():
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400
    subject_filter = str(request.args.get("subject") or "").strip()

    with get_db() as conn:
        ensure_mistake_books_table(conn)
        rows = conn.execute(
            "SELECT * FROM learning_mistake_books WHERE student_id=? ORDER BY id DESC",
            (student_id,),
        ).fetchall()
        books = [enrich_mistake_book_source(conn, normalize_book_row(r)) for r in rows]
    if subject_filter:
        books = [item for item in books if item.get("subject_text") == subject_filter]

    return jsonify({"ok": True, "books": books})


def compiled_mistake_source_rows(
    conn: sqlite3.Connection,
    *,
    student_id: int,
) -> list[dict[str, Any]]:
    """Load every persisted mistake item for a student in stable append order."""
    ensure_mistake_books_table(conn)
    ensure_mistake_book_qids_table(conn)

    item_cols = table_columns(conn, "learning_mistake_book_items")
    fk_cols = [
        col
        for col in ("mistake_id", "mistake_book_id", "book_id", "mb_id")
        if col in item_cols
    ]
    rows: list[dict[str, Any]] = []
    detail_book_ids: set[int] = set()

    if fk_cols:
        fk_expr = (
            f"i.{fk_cols[0]}"
            if len(fk_cols) == 1
            else "COALESCE(" + ", ".join(f"i.{col}" for col in fk_cols) + ")"
        )
        detail_rows = conn.execute(
            f"""
            SELECT
                b.id AS mistake_book_id,
                b.subject_text AS subject_text,
                b.name AS book_name,
                b.created_at AS book_created_at,
                b.updated_at AS book_updated_at,
                i.id AS item_id,
                i.qid AS qid,
                i.parent_qid AS parent_qid,
                i.item_key AS item_key,
                i.label AS label,
                i.question_no AS question_no,
                i.paper_id AS paper_id,
                i.paper_question_no AS paper_question_no,
                i.item_type AS item_type,
                i.question_id AS question_id,
                i.created_at AS item_created_at
            FROM learning_mistake_books AS b
            JOIN learning_mistake_book_items AS i ON {fk_expr}=b.id
            WHERE b.student_id=?
            ORDER BY COALESCE(i.created_at, b.created_at, ''), b.id, i.id
            """,
            (student_id,),
        ).fetchall()
        for row in detail_rows:
            item = row_to_dict(row)
            item["subject_text"] = str(item.get("subject_text") or "").strip() or infer_subject(
                item.get("book_name")
            )
            rows.append(item)
            book_id = safe_int(item.get("mistake_book_id"))
            if book_id is not None:
                detail_book_ids.add(book_id)

    # Some historical books only have attempt rows. Include those books without
    # mixing duplicate attempt data into books that already have exact items.
    ensure_student_question_attempts_table(conn)
    attempt_cols = table_columns(conn, "learning_student_question_attempts")
    required_attempt_cols = {
        "id", "student_id", "paper_id", "question_id", "sub_question",
        "is_correct", "mistake_book_id", "created_at",
    }
    if required_attempt_cols.issubset(attempt_cols):
        excluded_sql = ""
        params: list[Any] = [student_id]
        if detail_book_ids:
            marks = ",".join("?" for _ in detail_book_ids)
            excluded_sql = f"AND b.id NOT IN ({marks})"
            params.extend(sorted(detail_book_ids))
        attempt_rows = conn.execute(
            f"""
            SELECT
                b.id AS mistake_book_id,
                b.subject_text AS subject_text,
                b.name AS book_name,
                b.created_at AS book_created_at,
                b.updated_at AS book_updated_at,
                a.id AS item_id,
                a.question_id AS qid,
                '' AS parent_qid,
                a.paper_id AS paper_id,
                a.sub_question AS sub_question,
                a.question_id AS question_id,
                a.created_at AS item_created_at
            FROM learning_mistake_books AS b
            JOIN learning_student_question_attempts AS a ON a.mistake_book_id=b.id
            WHERE b.student_id=?
              AND a.is_correct=0
              {excluded_sql}
              AND NOT EXISTS (
                SELECT 1
                FROM learning_student_question_attempts AS newer
                WHERE newer.student_id=a.student_id
                  AND newer.paper_id=a.paper_id
                  AND newer.question_id=a.question_id
                  AND newer.sub_question=a.sub_question
                  AND newer.id>a.id
              )
            ORDER BY COALESCE(a.created_at, b.created_at, ''), b.id, a.id
            """,
            tuple(params),
        ).fetchall()
        for row in attempt_rows:
            item = row_to_dict(row)
            qid = str(item.get("qid") or "").strip()
            sub_question = str(item.pop("sub_question", "") or "").strip()
            label = ""
            item_key = qid
            item_type = "question"
            if sub_question.startswith("label:"):
                label = sub_question.split(":", 1)[1]
                item_key = f"{qid}#{label}"
                item_type = "sub_question"
            elif sub_question.startswith("sub:"):
                label = sub_question.split(":", 1)[1]
                item_key = f"{qid}-sub{label}"
                item_type = "sub_question"
            item.update({
                "item_key": item_key,
                "label": label,
                "question_no": label,
                "paper_question_no": label,
                "item_type": item_type,
                "subject_text": str(item.get("subject_text") or "").strip() or infer_subject(
                    item.get("book_name")
                ),
            })
            rows.append(item)

    return rows


def compiled_mistake_books_for_student(
    conn: sqlite3.Connection,
    *,
    student_id: int,
    subject_filter: str = "",
) -> list[dict[str, Any]]:
    return compile_mistake_rows(
        compiled_mistake_source_rows(conn, student_id=student_id),
        volume_size=DEFAULT_MISTAKE_VOLUME_SIZE,
        subject_filter=subject_filter,
    )


@bp.get("/mistake_books/compiled")
def list_compiled_mistake_books():
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400
    subject_filter = str(request.args.get("subject") or "").strip()

    with get_db() as conn:
        volumes = compiled_mistake_books_for_student(
            conn,
            student_id=student_id,
            subject_filter=subject_filter,
        )

    books = [
        {key: value for key, value in volume.items() if key not in {"items", "qids"}}
        for volume in volumes
    ]
    return jsonify({
        "ok": True,
        "volume_size": DEFAULT_MISTAKE_VOLUME_SIZE,
        "total_questions": sum(int(volume.get("question_count") or 0) for volume in volumes),
        "books": books,
    })


@bp.get("/mistake_books/compiled/<string:subject>/<int:volume_no>/items")
def compiled_mistake_book_items(subject: str, volume_no: int):
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400
    if volume_no <= 0:
        return jsonify({"ok": False, "error": "invalid_volume_no"}), 400

    with get_db() as conn:
        volumes = compiled_mistake_books_for_student(
            conn,
            student_id=student_id,
            subject_filter=subject,
        )
    volume = next(
        (item for item in volumes if int(item.get("volume_no") or 0) == volume_no),
        None,
    )
    if volume is None:
        return jsonify({"ok": False, "error": "compiled_book_not_found"}), 404
    return jsonify({
        "ok": True,
        "book_id": volume["id"],
        "count": volume["question_count"],
        "qids": volume["qids"],
        "items": volume["items"],
        "source": "dynamic_mistake_compilation",
    })


@bp.delete("/mistake_books/<int:book_id>")
def delete_mistake_book(book_id: int):
    return jsonify({
        "ok": False,
        "error": "mistake_book_deletion_disabled",
        "message": "错题本删除功能已关闭",
        "book_id": book_id,
    }), 405


@bp.get("/mistake_books/<int:book_id>/items")
def mistake_book_items(book_id: int):
    with get_db() as conn:
        # 题库预览提交错题时已经写入精确题项明细，其中保留了 paper_id、
        # parent_qid 和 13-1 这类小问序号。必须优先使用它；答题流水中的
        # sub:1 只是判题标记，无法独立还原原题块，也会丢失试卷题号。
        ensure_mistake_book_qids_table(conn)
        detail_items: list[dict] = []
        detail_cols = table_columns(conn, "learning_mistake_book_items")
        detail_fk_col = next(
            (c for c in ("mistake_id", "mistake_book_id", "book_id", "mb_id") if c in detail_cols),
            None,
        )
        if detail_fk_col:
            detail_rows = conn.execute(
                f"""
                SELECT qid, parent_qid, question_id, item_key, label, question_no,
                       paper_id, paper_question_no, item_type
                FROM learning_mistake_book_items
                WHERE {detail_fk_col}=?
                ORDER BY id ASC
                """,
                (book_id,),
            ).fetchall()
            if detail_rows:
                detail_items = [{
                    "qid": str(row["qid"] or ""),
                    "parent_qid": str(row["parent_qid"] or ""),
                    "question_id": row["question_id"],
                    "paper_id": str(row["paper_id"] or ""),
                    "item_key": str(row["item_key"] or row["qid"] or ""),
                    "label": str(row["label"] or ""),
                    "question_no": str(row["question_no"] or ""),
                    "paper_question_no": str(row["paper_question_no"] or ""),
                    "item_type": str(row["item_type"] or ""),
                } for row in detail_rows]

        ensure_student_question_attempts_table(conn)
        attempt_rows = conn.execute(
            """
            SELECT
                attempt.id AS id,
                student_id,
                paper_id,
                question_id,
                sub_question,
                attempt_no,
                judgement_state,
                is_correct,
                answer,
                source,
                mistake_book_id,
                submit_batch_id,
                scene_type,
                created_at
            FROM learning_student_question_attempts AS attempt
            WHERE attempt.mistake_book_id = ?
              AND attempt.is_correct = 0
              AND NOT EXISTS (
                SELECT 1
                FROM learning_student_question_attempts AS newer
                WHERE newer.student_id = attempt.student_id
                  AND newer.paper_id = attempt.paper_id
                  AND newer.question_id = attempt.question_id
                  AND newer.sub_question = attempt.sub_question
                  AND newer.id > attempt.id
              )
            ORDER BY attempt.id ASC
            """,
            (book_id,),
        ).fetchall()

        if attempt_rows:
            qids: list[str] = []
            items: list[dict] = []
            for r in attempt_rows:
                question_id = str(r["question_id"] or "")
                sub = str(r["sub_question"] or "")
                label = ""
                item_key = question_id
                item_type = "question"
                if sub.startswith("label:"):
                    label = sub.split(":", 1)[1]
                    item_key = f"{question_id}#{label}"
                    item_type = "sub_question"
                elif sub.startswith("sub:"):
                    label = sub.split(":", 1)[1]
                    item_key = f"{question_id}-sub{label}"
                    item_type = "sub_question"

                if question_id:
                    qids.append(question_id)

                items.append({
                    "qid": question_id,
                    "parent_qid": "",
                    "question_id": r["question_id"],
                    "paper_id": str(r["paper_id"] or ""),
                    "item_key": item_key,
                    "label": label,
                    "question_no": label,
                    "paper_question_no": label,
                    "item_type": item_type,
                    "attempt_id": r["id"],
                    "mistake_book_id": r["mistake_book_id"],
                    "submit_batch_id": str(r["submit_batch_id"] or ""),
                    "scene_type": str(r["scene_type"] or ""),
                    "created_at": str(r["created_at"] or ""),
                })

            if detail_items:
                # 兼容旧表 UNIQUE(mistake_id, qid) 已经造成的历史数据缺失：
                # 仅为明细中已有的父题，从最新错题流水补回遗漏的叶子题项。
                detail_question_ids = {
                    str(
                        item.get("question_id")
                        or extract_parent_question_id(
                            item.get("parent_qid"), item.get("item_key"), item.get("qid")
                        )
                        or ""
                    )
                    for item in detail_items
                }
                seen_item_keys = {str(item.get("item_key") or "") for item in detail_items}
                for attempt_item in items:
                    item_key = str(attempt_item.get("item_key") or "")
                    question_id = str(attempt_item.get("question_id") or "")
                    if (
                        attempt_item.get("label")
                        and question_id in detail_question_ids
                        and item_key not in seen_item_keys
                    ):
                        detail_items.append(attempt_item)
                        seen_item_keys.add(item_key)

                detail_qids = [str(item.get("qid") or "") for item in detail_items]
                return jsonify({
                    "ok": True,
                    "book_id": book_id,
                    "count": len(detail_items),
                    "qids": detail_qids,
                    "items": detail_items,
                    "source": "mistake_book_items+student_question_attempts",
                })

            return jsonify({
                "ok": True,
                "book_id": book_id,
                "count": len(items),
                "qids": qids,
                "items": items,
                "source": "student_question_attempts",
            })

        if detail_items:
            detail_qids = [str(item.get("qid") or "") for item in detail_items]
            return jsonify({
                "ok": True,
                "book_id": book_id,
                "count": len(detail_items),
                "qids": detail_qids,
                "items": detail_items,
                "source": "mistake_book_items",
            })

        ensure_mistake_book_qids_table(conn)
        cols = table_columns(conn, "learning_mistake_book_items")
        fk_col = next((c for c in ("mistake_id", "mistake_book_id", "book_id", "mb_id") if c in cols), None)
        if not fk_col:
            return jsonify({"ok": True, "book_id": book_id, "count": 0, "qids": [], "items": []})

        qrows = conn.execute(
            f"""
            SELECT qid, parent_qid, question_id, item_key, label, question_no,
                   paper_id, paper_question_no, item_type
            FROM learning_mistake_book_items
            WHERE {fk_col}=?
            ORDER BY id ASC
            """,
            (book_id,),
        ).fetchall()

    qids = [str(r["qid"] or "") for r in qrows]
    items = [{
        "qid": str(r["qid"] or ""),
        "parent_qid": str(r["parent_qid"] or ""),
        "question_id": r["question_id"],
        "paper_id": str(r["paper_id"] or ""),
        "item_key": str(r["item_key"] or r["qid"] or ""),
        "label": str(r["label"] or ""),
        "question_no": str(r["question_no"] or ""),
        "paper_question_no": str(r["paper_question_no"] or ""),
        "item_type": str(r["item_type"] or ""),
    } for r in qrows]

    return jsonify({"ok": True, "book_id": book_id, "count": len(qids), "qids": qids, "items": items})


# ============================================================
# Attempts 接口
# ============================================================

@bp.post("/attempt/submit-paper")
@bp.post("/submit-paper")
def submit_paper_attempt_route():
    """
    整张真题提交接口。

    前端当前请求：POST /api/attempt/submit-paper
    如果你的蓝图前缀是 /api，则使用 /attempt/submit-paper；
    如果你的蓝图前缀是 /api/attempt，则 /submit-paper 这个别名也能接住。
    """
    data = request.get_json(silent=True) or {}

    student_id = safe_int(data.get("student_id") or data.get("user_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    try:
        attempt_items = normalize_attempt_items(data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not attempt_items:
        return jsonify({"ok": False, "error": "attempt_items_required"}), 400

    # 显式题项判定是唯一事实来源；错题本与统计都从它派生。
    mistake_items = [
        item for item in attempt_items
        if item.get("judgement_state") == "wrong"
    ]
    wrong_item_keys = {
        str(item.get("item_key") or item.get("qid") or "").strip()
        for item in mistake_items
        if str(item.get("item_key") or item.get("qid") or "").strip()
    }

    paper_id = str(data.get("paper_id") or "").strip()
    paper_title = str(data.get("paper_title") or data.get("title") or "").strip()
    subject = str(data.get("subject") or data.get("subject_text") or "数学").strip()
    term = str(data.get("term") or data.get("term_text") or "").strip()
    source = str(data.get("source") or "real_paper").strip() or "real_paper"
    requested_source_category = canonical_mistake_source_category(
        data.get("source_category"), data.get("source_label"), source
    )
    scene_type = str(data.get("scene_type") or data.get("source") or "real_paper").strip()
    submit_batch_id = str(data.get("submit_batch_id") or now_batch(f"attempt:{student_id}"))

    try:
        with get_db() as conn:
            mistake_book_id = None
            detail_count = 0
            source_category = requested_source_category or question_bank_source_category(conn, paper_id)
            if not source_category and source == "real_paper":
                source_category = (
                    "gaokao_real"
                    if canonical_mistake_source_category(paper_title) == "gaokao_real"
                    else "school_paper"
                )

            if mistake_items:
                name = str(data.get("mistake_book_name") or data.get("name") or "").strip()
                if not name:
                    name = f"{paper_title}错题集" if paper_title else "试卷错题集"
                mistake_book_id = create_mistake_book_header(
                    conn,
                    student_id=student_id,
                    name=name,
                    subject=subject or "数学",
                    term=term,
                    source=source_category or source,
                    status=str(data.get("status") or "未复习").strip(),
                    assigned_date=date.today().isoformat(),
                )

            attempt_count = record_student_question_attempts(
                conn,
                student_id=student_id,
                paper_id=paper_id,
                attempt_items=attempt_items,
                source=source,
                mistake_book_id=mistake_book_id,
                submit_batch_id=submit_batch_id,
                scene_type=scene_type,
            )

            practice_record = safe_record_student_paper_practice(
                conn,
                student_id=student_id,
                paper_id=paper_id,
                paper_title=paper_title,
                subject=subject,
            )

            if mistake_book_id is not None:
                detail_count = record_mistake_item_details(
                    conn,
                    student_id=student_id,
                    mistake_book_id=int(mistake_book_id),
                    paper_id=paper_id,
                    paper_title=paper_title,
                    subject=subject,
                    mistake_items=mistake_items,
                )

            completion = refresh_student_material_completion(
                conn,
                student_id=student_id,
                paper_id=paper_id,
            )

            kp_sync = safe_sync_paper_attempts_to_kp(
                conn,
                student_id=student_id,
                paper_id=paper_id,
                submit_batch_id=submit_batch_id,
            )

            planning_summary = summarize_major_question_attempts(attempt_items, wrong_item_keys)
            planning_session_id = record_system_practice_session(
                conn,
                student_id=student_id,
                subject=subject or "数学",
                source_type=scene_type or source,
                source_name=paper_title or paper_id or "系统练习",
                paper_id=paper_id,
                submit_batch_id=submit_batch_id,
                total_questions=planning_summary["total_questions"],
                wrong_questions=planning_summary["wrong_questions"],
            )

            conn.commit()

        return jsonify({
            "ok": True,
            "attempt_count": attempt_count,
            "wrong_count": len(wrong_item_keys),
            "mistake_book_id": mistake_book_id,
            "mistake_detail_count": detail_count,
            "practice": practice_record,
            "completion": completion,
            "kp_sync": kp_sync,
            "planning_session_id": planning_session_id,
        })
    except Exception as exc:
        current_app.logger.exception("submit_paper_attempt_route failed")
        return jsonify({"ok": False, "error": str(exc)}), 500


@bp.get("/attempt/paper-knowledge-results")
@bp.get("/paper-knowledge-results")
def paper_knowledge_results():
    """
    试卷提交后，返回同步到知识点结果表的数据。

    前端当前请求：GET /api/attempt/paper-knowledge-results
    这个接口即使知识点结果表还没建好，也会返回空列表，不再 404/500。
    """
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    paper_id = str(request.args.get("paper_id") or "").strip()
    if not paper_id:
        return jsonify({"ok": False, "error": "paper_id_required"}), 400

    with get_db() as conn:
        occurrence_table = "analytics_student_knowledge_question_occurrences"
        result_table = (
            occurrence_table
            if table_exists(conn, occurrence_table)
            else "analytics_student_knowledge_question_results"
        )
        if not table_exists(conn, result_table):
            return jsonify({
                "ok": True,
                "student_id": student_id,
                "paper_id": paper_id,
                "count": 0,
                "knowledge_point_count": 0,
                "items": [],
                "warning": "student_knowledge_question_results table not found",
            })

        result_cols = table_columns(conn, result_table)
        required = {"student_id", "knowledge_point_id", "question_id"}
        if not required.issubset(result_cols):
            return jsonify({
                "ok": True,
                "student_id": student_id,
                "paper_id": paper_id,
                "count": 0,
                "knowledge_point_count": 0,
                "items": [],
                "warning": "student_knowledge_question_results schema not compatible",
            })

        where = ["student_id=?"]
        params: list[Any] = [student_id]
        source_value = f"paper:{paper_id}"

        if result_table == occurrence_table and "source_id" in result_cols:
            where.append("source_id=?")
            params.append(paper_id)
        elif "source" in result_cols:
            where.append("source IN (?, ?, ?)")
            params.extend(
                (
                    source_value,
                    f"real_paper:{paper_id}",
                    f"student_question_bank:{paper_id}",
                )
            )
        elif "paper_id" in result_cols:
            where.append("paper_id=?")
            params.append(paper_id)
        else:
            # 没有 source / paper_id，只能按学生取最近记录，避免报错。
            pass

        select_cols = ["knowledge_point_id", "question_id"]
        for col in (
            "score", "source", "source_type", "source_id",
            "last_updated", "updated_at", "created_at",
        ):
            if col in result_cols:
                select_cols.append(col)

        order_col = next(
            (col for col in ("last_updated", "updated_at", "created_at", "id") if col in result_cols),
            "knowledge_point_id",
        )
        sql = f"""
            SELECT {', '.join(select_cols)}
            FROM {result_table}
            WHERE {' AND '.join(where)}
            ORDER BY {order_col} DESC
        """
        rows = conn.execute(sql, params).fetchall()

        kp_table_exists = table_exists(conn, "curriculum_knowledge_points")
        kp_cols = table_columns(conn, "curriculum_knowledge_points") if kp_table_exists else set()
        kp_name_col = next((c for c in ("name", "knowledge_point_name", "title", "label") if c in kp_cols), None)

        mastery_exists = table_exists(conn, "analytics_student_knowledge_mastery")
        mastery_cols = table_columns(conn, "analytics_student_knowledge_mastery") if mastery_exists else set()

        def get_kp_name(kp_id: int) -> str:
            if not kp_table_exists or not kp_name_col or "id" not in kp_cols:
                return ""
            row = conn.execute(
                f"SELECT {kp_name_col} AS name FROM curriculum_knowledge_points WHERE id=? LIMIT 1",
                (kp_id,),
            ).fetchone()
            return str(row["name"] or "") if row else ""

        def get_mastery(kp_id: int) -> tuple[Any, Any]:
            if not mastery_exists:
                return None, 0
            if not {"student_id", "knowledge_point_id"}.issubset(mastery_cols):
                return None, 0
            score_col = next((c for c in ("mastery_score", "score", "mastery") if c in mastery_cols), None)
            count_col = next((c for c in ("practice_count", "count", "attempt_count") if c in mastery_cols), None)
            selected = []
            selected.append(f"{score_col} AS mastery_score" if score_col else "NULL AS mastery_score")
            selected.append(f"{count_col} AS practice_count" if count_col else "0 AS practice_count")
            row = conn.execute(
                f"""
                SELECT {', '.join(selected)}
                FROM analytics_student_knowledge_mastery
                WHERE student_id=? AND knowledge_point_id=?
                LIMIT 1
                """,
                (student_id, kp_id),
            ).fetchone()
            if not row:
                return None, 0
            return row["mastery_score"], row["practice_count"] or 0

        items: list[dict] = []
        seen_kps: set[int] = set()
        for row in rows:
            kp_id = safe_int(row["knowledge_point_id"])
            if kp_id is None:
                continue
            seen_kps.add(kp_id)
            mastery_score, practice_count = get_mastery(kp_id)
            items.append({
                "knowledge_point_id": kp_id,
                "knowledge_point_name": get_kp_name(kp_id),
                "question_id": str(row["question_id"] or ""),
                "score": row["score"] if "score" in row.keys() else None,
                "source": row["source"] if "source" in row.keys() else source_value,
                "last_updated": (
                    row["last_updated"] if "last_updated" in row.keys()
                    else row["updated_at"] if "updated_at" in row.keys()
                    else row["created_at"] if "created_at" in row.keys()
                    else ""
                ),
                "mastery_score": mastery_score,
                "practice_count": practice_count,
            })

    return jsonify({
        "ok": True,
        "student_id": student_id,
        "paper_id": paper_id,
        "count": len(items),
        "knowledge_point_count": len(seen_kps),
        "items": items,
    })


@bp.get("/attempt/mistakes")
@bp.get("/mistakes")
def list_attempt_mistakes():
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    with get_db() as conn:
        ensure_student_question_attempts_table(conn)
        rows = conn.execute(
            """
            SELECT
                attempt.id AS id,
                student_id,
                paper_id,
                question_id,
                sub_question,
                attempt_no,
                judgement_state,
                is_correct,
                answer,
                source,
                mistake_book_id,
                submit_batch_id,
                scene_type,
                created_at
            FROM learning_student_question_attempts AS attempt
            WHERE attempt.student_id=?
              AND attempt.is_correct=0
              AND NOT EXISTS (
                SELECT 1
                FROM learning_student_question_attempts AS newer
                WHERE newer.student_id = attempt.student_id
                  AND newer.question_id = attempt.question_id
                  AND newer.sub_question = attempt.sub_question
                  AND newer.id > attempt.id
              )
            ORDER BY attempt.created_at DESC, attempt.id DESC
            """,
            (student_id,),
        ).fetchall()

    return jsonify({"ok": True, "items": [row_to_dict(r) for r in rows], "count": len(rows)})


@bp.get("/attempts")
def list_student_attempts():
    student_id = safe_int(request.args.get("student_id"))
    if student_id is None:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    paper_id = str(request.args.get("paper_id") or "").strip()
    question_id = str(request.args.get("question_id") or "").strip()

    where = ["student_id=?"]
    params: list[Any] = [student_id]

    if paper_id:
        where.append("paper_id=?")
        params.append(paper_id)

    if question_id:
        where.append("question_id=?")
        params.append(question_id)

    sql = f"""
        SELECT
            id,
            student_id,
            paper_id,
            question_id,
            sub_question,
            attempt_no,
            judgement_state,
            is_correct,
            answer,
            source,
            mistake_book_id,
            submit_batch_id,
            scene_type,
            created_at
        FROM learning_student_question_attempts
        WHERE {' AND '.join(where)}
        ORDER BY created_at DESC, id DESC
    """

    with get_db() as conn:
        ensure_student_question_attempts_table(conn)
        rows = conn.execute(sql, params).fetchall()

    return jsonify({"ok": True, "items": [row_to_dict(r) for r in rows], "count": len(rows)})
