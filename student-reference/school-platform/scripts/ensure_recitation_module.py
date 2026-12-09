from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


TABLE_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS recitation_class_student_profiles (
        class_id INTEGER NOT NULL,
        student_id INTEGER NOT NULL,
        student_no TEXT,
        group_name TEXT,
        voice_status TEXT NOT NULL DEFAULT 'missing'
            CHECK (voice_status IN ('valid', 'missing', 'retake', 'disabled')),
        voice_profile_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(voice_profile_json)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (class_id, student_id),
        FOREIGN KEY (class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE,
        FOREIGN KEY (student_id) REFERENCES student_profiles(id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_articles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        subject_id INTEGER NOT NULL,
        grade_id INTEGER NOT NULL,
        textbook_id INTEGER,
        chapter_id INTEGER,
        section_id INTEGER,
        title TEXT NOT NULL,
        author TEXT,
        source TEXT NOT NULL DEFAULT 'teacher_created',
        payload_uri TEXT NOT NULL DEFAULT '',
        content_hash TEXT NOT NULL DEFAULT '',
        segment_count INTEGER NOT NULL DEFAULT 0 CHECK (segment_count >= 0),
        content_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(content_json)),
        content_version INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('draft', 'active', 'archived')),
        created_by_teacher_id INTEGER,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (subject_id) REFERENCES curriculum_subjects(id),
        FOREIGN KEY (grade_id) REFERENCES school_org_grades(id),
        FOREIGN KEY (textbook_id) REFERENCES curriculum_textbooks(id),
        FOREIGN KEY (chapter_id) REFERENCES curriculum_textbook_chapters(id),
        FOREIGN KEY (section_id) REFERENCES curriculum_textbook_sections(id),
        FOREIGN KEY (created_by_teacher_id) REFERENCES teacher_profiles(id) ON DELETE SET NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        teacher_id INTEGER NOT NULL,
        class_id INTEGER NOT NULL,
        article_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft'
            CHECK (status IN ('draft', 'published', 'running', 'completed', 'cancelled')),
        config_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(config_json)),
        article_snapshot_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(article_snapshot_json)),
        scheduled_at TEXT,
        published_at TEXT,
        completed_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (teacher_id) REFERENCES teacher_profiles(id),
        FOREIGN KEY (class_id) REFERENCES school_org_classes(id),
        FOREIGN KEY (article_id) REFERENCES recitation_articles(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_task_students (
        task_id INTEGER NOT NULL,
        student_id INTEGER NOT NULL,
        order_num INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'running', 'completed', 'excluded', 'absent')),
        excluded_reason TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (task_id, student_id),
        FOREIGN KEY (task_id) REFERENCES recitation_tasks(id) ON DELETE CASCADE,
        FOREIGN KEY (student_id) REFERENCES student_profiles(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL,
        student_id INTEGER NOT NULL,
        attempt_num INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'running'
            CHECK (status IN ('running', 'review', 'completed', 'cancelled')),
        current_stage TEXT,
        current_segment_id TEXT,
        identity_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (identity_status IN ('pending', 'passed', 'failed', 'manual')),
        hint_count INTEGER NOT NULL DEFAULT 0 CHECK (hint_count >= 0),
        score REAL CHECK (score IS NULL OR (score >= 0 AND score <= 100)),
        result_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(result_json)),
        review_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(review_json)),
        audio_manifest_json TEXT NOT NULL DEFAULT '[]'
            CHECK (json_valid(audio_manifest_json)),
        started_at TEXT,
        finished_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (task_id, student_id, attempt_num),
        FOREIGN KEY (task_id) REFERENCES recitation_tasks(id),
        FOREIGN KEY (student_id) REFERENCES student_profiles(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_attempt_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        attempt_id INTEGER NOT NULL,
        segment_id TEXT,
        event_type TEXT NOT NULL,
        actor_type TEXT NOT NULL DEFAULT 'system'
            CHECK (actor_type IN ('system', 'ai', 'teacher', 'student')),
        actor_id INTEGER,
        payload_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(payload_json)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (attempt_id) REFERENCES recitation_attempts(id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS recitation_ai_capabilities (
        capability_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
        provider TEXT NOT NULL,
        model_version TEXT,
        status TEXT NOT NULL DEFAULT 'unavailable'
            CHECK (status IN ('available', 'testing', 'unavailable', 'disabled')),
        config_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(config_json)),
        health_json TEXT NOT NULL DEFAULT '{}'
            CHECK (json_valid(health_json)),
        last_tested_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


COLUMN_STATEMENTS = [
    "ALTER TABLE recitation_articles ADD COLUMN payload_uri TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE recitation_articles ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE recitation_articles ADD COLUMN segment_count INTEGER NOT NULL DEFAULT 0 CHECK (segment_count >= 0)",
]


INDEX_STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS idx_recitation_class_students_student ON recitation_class_student_profiles(student_id)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_articles_catalog ON recitation_articles(subject_id, grade_id, textbook_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_articles_payload ON recitation_articles(payload_uri)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_tasks_class_status ON recitation_tasks(class_id, status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_tasks_teacher ON recitation_tasks(teacher_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_task_students_status ON recitation_task_students(task_id, status, order_num)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_task_students_student ON recitation_task_students(student_id, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_attempts_task_status ON recitation_attempts(task_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_attempts_student ON recitation_attempts(student_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_recitation_attempt_events_attempt ON recitation_attempt_events(attempt_id, created_at, id)",
]


MODULE_RULE = """
INSERT INTO identity_naming_conventions (
    rule_code, rule_category, target_type, naming_pattern, convention,
    examples, anti_examples, rationale, status, sort_order, created_at, updated_at
) VALUES (
    'DBM-009',
    '数据模块命名',
    'recitation_checking',
    'recitation_*',
    '语文背诵篇目、检查任务、学生检查过程、事件日志和能力配置统一归入 recitation 模块；班级、教师、学生和教材继续引用既有模块主数据。',
    'recitation_articles; recitation_tasks; recitation_attempts; recitation_attempt_events',
    'chinese_task; dictation_records; 把背诵结果写入 student_profiles',
    '背诵检查具有独立的内容、任务和过程数据链路，使用单独模块可避免污染学校组织和通用学习记录。',
    'active',
    209,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP
)
ON CONFLICT(rule_code) DO UPDATE SET
    rule_category=excluded.rule_category,
    target_type=excluded.target_type,
    naming_pattern=excluded.naming_pattern,
    convention=excluded.convention,
    examples=excluded.examples,
    anti_examples=excluded.anti_examples,
    rationale=excluded.rationale,
    status='active',
    sort_order=excluded.sort_order,
    updated_at=CURRENT_TIMESTAMP
"""


EXPECTED_TABLES = {
    "recitation_class_student_profiles",
    "recitation_articles",
    "recitation_tasks",
    "recitation_task_students",
    "recitation_attempts",
    "recitation_attempt_events",
    "recitation_ai_capabilities",
}


def make_backup(database_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = database_path.with_name(
        f"{database_path.name}.before-recitation-module-{stamp}.bak"
    )
    source = sqlite3.connect(f"file:{database_path.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(backup_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return backup_path


def migrate_database(database_path: Path) -> dict[str, object]:
    backup_path = make_backup(database_path)
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        baseline_foreign_key_errors = {
            tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()
        }
        connection.execute("BEGIN IMMEDIATE")
        for statement in TABLE_STATEMENTS:
            connection.execute(statement)
        article_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(recitation_articles)")
        }
        for statement in COLUMN_STATEMENTS:
            column_name = statement.split("ADD COLUMN ", 1)[1].split(" ", 1)[0]
            if column_name not in article_columns:
                connection.execute(statement)
        for statement in INDEX_STATEMENTS:
            connection.execute(statement)

        convention_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='identity_naming_conventions'"
        ).fetchone()
        if convention_exists:
            connection.execute(MODULE_RULE)
        connection.commit()

        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        missing = sorted(EXPECTED_TABLES - tables)
        foreign_key_errors = {
            tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()
        }
        added_foreign_key_errors = sorted(
            foreign_key_errors - baseline_foreign_key_errors,
            key=str,
        )
        if missing or added_foreign_key_errors:
            raise RuntimeError(
                "verification failed: "
                f"missing={missing}, added_foreign_key_errors={added_foreign_key_errors[:5]}"
            )
        return {
            "database": str(database_path),
            "backup": str(backup_path),
            "tables": sorted(EXPECTED_TABLES),
            "pre_existing_foreign_key_errors": len(baseline_foreign_key_errors),
            "added_foreign_key_errors": 0,
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the recitation module schema")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument(
        "--formal-only",
        action="store_true",
        help="Only migrate education.db; otherwise also keep education_virtual.db schema-compatible",
    )
    parser.add_argument(
        "--database",
        action="append",
        choices=("education.db", "education_virtual.db"),
        help="Migrate only the named database; may be specified more than once",
    )
    args = parser.parse_args()

    if args.database:
        database_names = args.database
    else:
        database_names = ["education.db"]
        if not args.formal_only:
            database_names.append("education_virtual.db")

    for database_name in database_names:
        database_path = (args.root / database_name).resolve()
        if not database_path.exists():
            print(f"skip missing {database_path}")
            continue
        result = migrate_database(database_path)
        print(result)


if __name__ == "__main__":
    main()
