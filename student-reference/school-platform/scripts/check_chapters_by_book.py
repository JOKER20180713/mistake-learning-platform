# -*- coding: utf-8 -*-
"""按 book_id 统计 textbook_chapters 行数，用于排查「有书无章」。"""
import os
import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[1]
db_path = os.environ.get("SQLITE_PATH") or str(root / "education.db")

def main():
    if not Path(db_path).exists():
        print("数据库不存在:", db_path)
        return
    print("使用数据库:", db_path)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT b.id, b.name, b.subject_id, b.grade_id,
               COUNT(c.id) AS chapter_cnt
        FROM textbooks b
        LEFT JOIN textbook_chapters c ON c.book_id = b.id
        GROUP BY b.id
        ORDER BY b.id
        """
    )
    rows = cur.fetchall()
    print("\n书本 id | 书名 | subject_id | grade_id | 章节数")
    print("-" * 72)
    for r in rows:
        print(f"{r[0]:5} | {r[1]!s:16} | {r[2]:3} | {r[3]:3} | {r[4]}")
    cur.execute("SELECT COUNT(*) FROM textbook_chapters")
    total = cur.fetchone()[0]
    print("-" * 72)
    print("textbook_chapters 表总行数:", total)
    conn.close()

if __name__ == "__main__":
    main()
