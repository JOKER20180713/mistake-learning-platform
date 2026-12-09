# -*- coding: utf-8 -*-
"""
导入 2025 北京高考数学卷逐题分值规则。

作用：
1. 创建 exam_question_score_rules 表；
2. 写入北京数学 2025 年逐题分值；
3. 重复运行会先删除同一批规则，再重新写入，不会重复插入。

运行方式：
    cd <project-root>
    venv/bin/python scripts/import_beijing_math_score_rules.py

如果没有虚拟环境，也可以：
    python scripts/import_beijing_math_score_rules.py
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable


# ============================================================
# 数据库地址写在脚本内部
# ============================================================
DB_PATH = Path(__import__("os").environ["SQLITE_PATH"])


# ============================================================
# 2025 北京高考数学卷逐题分值规则
# ============================================================
PROVINCE_CODE = "110000"
PROVINCE_NAME = "北京"
SUBJECT_NAME = "数学"
EXAM_TYPE = "高考"
PAPER_TYPE = "北京卷"
YEAR = 2025
SOURCE = "锦宏教育：2025北京高考数学卷"

# 一条规则：question_no, question_type, default_score, section_name
BEIJING_MATH_2025_RULES: list[tuple[int, str, float, str]] = []

for question_no in range(1, 11):
    BEIJING_MATH_2025_RULES.append((question_no, "单选题", 4.0, "第一部分"))

for question_no in range(11, 16):
    BEIJING_MATH_2025_RULES.append((question_no, "填空题", 5.0, "第二部分"))

for question_no, score in [
    (16, 13.0),
    (17, 14.0),
    (18, 14.0),
    (19, 14.0),
    (20, 15.0),
    (21, 15.0),
]:
    BEIJING_MATH_2025_RULES.append((question_no, "解答题", score, "第三部分"))


def connect_db() -> sqlite3.Connection:
    db_path = DB_PATH.expanduser().resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"数据库文件不存在：{db_path}")
    print(f"[INFO] DB_PATH = {db_path}")
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS exam_question_score_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            province_code TEXT NOT NULL,
            province_name TEXT NOT NULL,

            subject_id INTEGER NOT NULL,
            subject_name TEXT NOT NULL,

            exam_type TEXT NOT NULL DEFAULT '高考',
            paper_type TEXT NOT NULL,
            year INTEGER NOT NULL,

            question_no INTEGER NOT NULL,
            question_type TEXT NOT NULL,
            default_score REAL NOT NULL,

            section_name TEXT,
            source TEXT,

            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            UNIQUE (
                province_code,
                subject_id,
                exam_type,
                paper_type,
                year,
                question_no
            )
        )
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_exam_question_score_rules_lookup
        ON exam_question_score_rules (
            province_code,
            subject_id,
            exam_type,
            paper_type,
            year,
            question_no
        )
        """
    )

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_exam_question_score_rules_type
        ON exam_question_score_rules (
            province_code,
            subject_id,
            exam_type,
            paper_type,
            year,
            question_type
        )
        """
    )


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
        LIMIT 1
        """,
        (table_name,),
    ).fetchone()
    return row is not None


def get_subject_info(conn: sqlite3.Connection, subject_name: str) -> tuple[int, str]:
    fallback_subject_id = 82

    if not table_exists(conn, "subjects"):
        print(f"[WARN] 未找到 subjects 表，使用兜底 subject_id={fallback_subject_id}")
        return fallback_subject_id, subject_name

    columns = conn.execute("PRAGMA table_info(subjects)").fetchall()
    column_names = {row["name"] for row in columns}

    candidates = [
        ("id", "name"),
        ("subject_id", "subject_name"),
        ("id", "subject_name"),
        ("subject_id", "name"),
    ]

    for id_col, name_col in candidates:
        if id_col in column_names and name_col in column_names:
            sql = f"""
                SELECT {id_col} AS subject_id,
                       {name_col} AS subject_name
                FROM subjects
                WHERE {name_col} = ?
                LIMIT 1
            """
            row = conn.execute(sql, (subject_name,)).fetchone()
            if row:
                return int(row["subject_id"]), str(row["subject_name"])

    print(f"[WARN] subjects 表中未找到科目：{subject_name}，使用兜底 subject_id={fallback_subject_id}")
    return fallback_subject_id, subject_name


def replace_rules(
    conn: sqlite3.Connection,
    subject_id: int,
    subject_name: str,
    rules: Iterable[tuple[int, str, float, str]],
) -> int:
    conn.execute(
        """
        DELETE FROM exam_question_score_rules
        WHERE province_code = ?
          AND subject_id = ?
          AND exam_type = ?
          AND paper_type = ?
          AND year = ?
        """,
        (
            PROVINCE_CODE,
            subject_id,
            EXAM_TYPE,
            PAPER_TYPE,
            YEAR,
        ),
    )

    rows = [
        (
            PROVINCE_CODE,
            PROVINCE_NAME,
            subject_id,
            subject_name,
            EXAM_TYPE,
            PAPER_TYPE,
            YEAR,
            question_no,
            question_type,
            default_score,
            section_name,
            SOURCE,
        )
        for question_no, question_type, default_score, section_name in rules
    ]

    conn.executemany(
        """
        INSERT INTO exam_question_score_rules (
            province_code,
            province_name,
            subject_id,
            subject_name,
            exam_type,
            paper_type,
            year,
            question_no,
            question_type,
            default_score,
            section_name,
            source
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )

    return len(rows)


def verify(conn: sqlite3.Connection, subject_id: int) -> None:
    params = (
        PROVINCE_CODE,
        subject_id,
        EXAM_TYPE,
        PAPER_TYPE,
        YEAR,
    )

    total = conn.execute(
        """
        SELECT COUNT(*) AS question_count,
               SUM(default_score) AS total_score
        FROM exam_question_score_rules
        WHERE province_code = ?
          AND subject_id = ?
          AND exam_type = ?
          AND paper_type = ?
          AND year = ?
        """,
        params,
    ).fetchone()

    question_count = int(total["question_count"] or 0)
    total_score = float(total["total_score"] or 0)

    print("\n===== 北京数学 2025 入库汇总 =====")
    print(f"题目数量：{question_count}")
    print(f"满分合计：{total_score:.1f}")

    print("\n===== 按题型汇总 =====")
    rows = conn.execute(
        """
        SELECT question_type,
               COUNT(*) AS question_count,
               SUM(default_score) AS total_score,
               MIN(question_no) AS min_question_no
        FROM exam_question_score_rules
        WHERE province_code = ?
          AND subject_id = ?
          AND exam_type = ?
          AND paper_type = ?
          AND year = ?
        GROUP BY question_type
        ORDER BY min_question_no
        """,
        params,
    ).fetchall()

    for row in rows:
        print(
            f"{row['question_type']}："
            f"{row['question_count']}题，"
            f"{float(row['total_score']):.1f}分"
        )

    print("\n===== 逐题规则 =====")
    rows = conn.execute(
        """
        SELECT question_no,
               question_type,
               default_score,
               section_name
        FROM exam_question_score_rules
        WHERE province_code = ?
          AND subject_id = ?
          AND exam_type = ?
          AND paper_type = ?
          AND year = ?
        ORDER BY question_no
        """,
        params,
    ).fetchall()

    for row in rows:
        print(
            f"第{row['question_no']}题 | "
            f"{row['question_type']} | "
            f"{float(row['default_score']):.1f}分 | "
            f"{row['section_name']}"
        )

    if question_count != 21:
        raise RuntimeError(f"校验失败：题目数量应为 21，实际为 {question_count}")

    if abs(total_score - 150.0) > 1e-6:
        raise RuntimeError(f"校验失败：满分应为 150，实际为 {total_score}")

    print("\n[OK] 校验通过：北京数学 2025 共 21 题，满分 150 分。")


def main() -> None:
    conn = connect_db()

    try:
        ensure_table(conn)

        subject_id, subject_name = get_subject_info(conn, SUBJECT_NAME)
        print(f"[INFO] subject_id = {subject_id}, subject_name = {subject_name}")

        inserted_count = replace_rules(
            conn=conn,
            subject_id=subject_id,
            subject_name=subject_name,
            rules=BEIJING_MATH_2025_RULES,
        )

        conn.commit()

        print(f"[OK] 已写入/更新 {inserted_count} 条北京数学逐题分值规则")

        verify(conn, subject_id)

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    main()
