from __future__ import annotations

import sqlite3
import secrets
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DB_PATHS = [
    ROOT / "education.db",
    ROOT / "education_virtual.db",
]


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if not table_exists(conn, table):
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def add_column(conn: sqlite3.Connection, table: str, definition: str) -> None:
    name = definition.split()[0]
    if name not in columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")


UID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
UID_PREFIX_BY_TYPE = {
    "paper": "QB-P",
    "album": "QB-A",
    "album_topic": "QB-T",
    "chapter_practice": "QB-C",
    "user_upload": "QB-U",
    "user_upload_item": "QB-I",
    "ai_generated": "QB-G",
}
NODE_UID_PREFIX_BY_KIND = {
    "folder": "QB-FD",
    "file": "QB-FL",
    "question": "QB-Q",
}


def make_uid(resource_type: str) -> str:
    prefix = UID_PREFIX_BY_TYPE.get(resource_type, "QB-R")
    parts = [
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
    ]
    return f"{prefix}-{'-'.join(parts)}"


def unique_uid(conn: sqlite3.Connection, resource_type: str) -> str:
    for _ in range(100):
        uid = make_uid(resource_type)
        row = conn.execute(
            "SELECT 1 FROM question_bank_resource_uids WHERE resource_uid=?",
            (uid,),
        ).fetchone()
        if row is None:
            return uid
    raise RuntimeError(f"failed to generate unique uid for {resource_type}")


def make_node_uid(node_kind: str) -> str:
    prefix = NODE_UID_PREFIX_BY_KIND.get(node_kind, "QB-N")
    parts = [
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
        "".join(secrets.choice(UID_ALPHABET) for _ in range(4)),
    ]
    return f"{prefix}-{'-'.join(parts)}"


def unique_node_uid(conn: sqlite3.Connection, node_kind: str) -> str:
    for _ in range(100):
        uid = make_node_uid(node_kind)
        row = conn.execute(
            "SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=?",
            (uid,),
        ).fetchone()
        if row is None:
            return uid
    raise RuntimeError(f"failed to generate unique node uid for {node_kind}")


def register_resource_uid(
    conn: sqlite3.Connection,
    *,
    resource_type: str,
    resource_table: str,
    resource_id: str,
    title: str = "",
    source_category: str = "",
    bank_scope: str = "system",
    owner_type: str = "",
    owner_id: int | None = None,
    parent_uid: str = "",
) -> str:
    existing = conn.execute(
        """
        SELECT resource_uid
        FROM question_bank_resource_uids
        WHERE resource_type=? AND resource_table=? AND resource_id=?
        LIMIT 1
        """,
        (resource_type, resource_table, str(resource_id)),
    ).fetchone()
    if existing:
        return str(existing[0])
    uid = unique_uid(conn, resource_type)
    conn.execute(
        """
        INSERT INTO question_bank_resource_uids (
            resource_uid, resource_type, resource_table, resource_id,
            resource_title, source_category, bank_scope,
            owner_type, owner_id, parent_resource_uid,
            copy_policy, visibility, status,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copy_allowed', 'private', 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """,
        (
            uid,
            resource_type,
            resource_table,
            str(resource_id),
            title,
            source_category,
            bank_scope or "system",
            owner_type,
            owner_id,
            parent_uid,
        ),
    )
    return uid


def register_resource_node(
    conn: sqlite3.Connection,
    *,
    node_kind: str,
    title: str,
    resource_table: str = "",
    resource_id: str = "",
    resource_uid: str = "",
    parent_node_uid: str = "",
    source_node_uid: str = "",
    source_resource_uid: str = "",
    source_category: str = "",
    source_ref_id: str = "",
    source_label: str = "",
    content_type: str = "",
    paper_kind: str = "",
    bank_scope: str = "system",
    owner_type: str = "",
    owner_id: int | None = None,
    sort_order: int = 0,
    depth: int = 0,
) -> str:
    if resource_table and resource_id:
        existing = conn.execute(
            """
            SELECT node_uid
            FROM question_bank_resource_nodes
            WHERE node_kind=? AND resource_table=? AND resource_id=?
            LIMIT 1
            """,
            (node_kind, resource_table, str(resource_id)),
        ).fetchone()
        if existing:
            return str(existing[0])
    node_uid = unique_node_uid(conn, node_kind)
    conn.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, resource_uid,
            source_node_uid, source_resource_uid, source_category, source_ref_id, source_label,
            content_type, paper_kind, bank_scope, owner_type, owner_id,
            sort_order, depth, copy_policy, visibility, status,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copy_allowed', 'private', 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """,
        (
            node_uid,
            node_kind,
            parent_node_uid,
            title,
            resource_table,
            str(resource_id) if resource_id else "",
            resource_uid,
            source_node_uid,
            source_resource_uid,
            source_category,
            source_ref_id,
            source_label,
            content_type,
            paper_kind,
            bank_scope or "system",
            owner_type,
            owner_id,
            sort_order,
            depth,
        ),
    )
    return node_uid


def ensure_copyable_resource_nodes_schema(conn: sqlite3.Connection) -> None:
    """Remove the legacy uniqueness rule that prevented reference copies."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='question_bank_resource_nodes'"
    ).fetchone()
    sql = str(row[0] or "") if row else ""
    normalized = "".join(sql.upper().split())
    if "UNIQUE(NODE_KIND,RESOURCE_TABLE,RESOURCE_ID)" not in normalized:
        return
    conn.execute("ALTER TABLE question_bank_resource_nodes RENAME TO question_bank_resource_nodes_legacy")
    conn.execute(
        """
        CREATE TABLE question_bank_resource_nodes (
            node_uid TEXT PRIMARY KEY,
            node_kind TEXT NOT NULL CHECK(node_kind IN ('folder', 'file', 'question')),
            parent_node_uid TEXT,
            title TEXT NOT NULL,
            resource_table TEXT,
            resource_id TEXT,
            resource_uid TEXT,
            source_node_uid TEXT,
            source_resource_uid TEXT,
            source_category TEXT,
            source_ref_id TEXT,
            source_label TEXT,
            content_type TEXT CHECK(content_type IN ('folder', 'album', 'paper', 'practice_question') OR content_type IS NULL OR content_type=''),
            paper_kind TEXT CHECK(paper_kind IN ('practice_paper', 'school_exam_paper', 'exam_paper') OR paper_kind IS NULL OR paper_kind=''),
            bank_scope TEXT NOT NULL DEFAULT 'system' CHECK(bank_scope IN ('system', 'school', 'teacher', 'student')),
            owner_type TEXT CHECK(owner_type IN ('system', 'school', 'teacher', 'student') OR owner_type IS NULL OR owner_type=''),
            owner_id INTEGER,
            sort_order INTEGER NOT NULL DEFAULT 0,
            depth INTEGER NOT NULL DEFAULT 0,
            copy_policy TEXT NOT NULL DEFAULT 'copy_allowed' CHECK(copy_policy IN ('copy_allowed', 'copy_forbidden', 'owner_only')),
            visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('system', 'school', 'teacher', 'student', 'private')),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'archived', 'deleted')),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(parent_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(source_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(source_resource_uid) REFERENCES question_bank_resource_uids(resource_uid)
        )
        """
    )
    columns = [
        "node_uid", "node_kind", "parent_node_uid", "title", "resource_table", "resource_id",
        "resource_uid", "source_node_uid", "source_resource_uid", "source_category", "source_ref_id",
        "source_label", "content_type", "paper_kind", "bank_scope", "owner_type", "owner_id",
        "sort_order", "depth", "copy_policy", "visibility", "status", "created_at", "updated_at",
    ]
    joined = ", ".join(columns)
    conn.execute(
        f"INSERT INTO question_bank_resource_nodes ({joined}) SELECT {joined} FROM question_bank_resource_nodes_legacy"
    )
    conn.execute("DROP TABLE question_bank_resource_nodes_legacy")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_uids (
            resource_uid TEXT PRIMARY KEY,
            resource_type TEXT NOT NULL CHECK(resource_type IN (
                'paper', 'album', 'album_topic', 'chapter_practice',
                'user_upload', 'user_upload_item', 'ai_generated'
            )),
            resource_table TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            resource_title TEXT,
            source_category TEXT,
            bank_scope TEXT NOT NULL DEFAULT 'system' CHECK(bank_scope IN ('system', 'school', 'teacher', 'student')),
            owner_type TEXT CHECK(owner_type IN ('system', 'school', 'teacher', 'student') OR owner_type IS NULL OR owner_type=''),
            owner_id INTEGER,
            parent_resource_uid TEXT,
            copy_policy TEXT NOT NULL DEFAULT 'copy_allowed' CHECK(copy_policy IN ('copy_allowed', 'copy_forbidden', 'owner_only')),
            visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('system', 'school', 'teacher', 'student', 'private')),
            version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'archived', 'deleted')),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(resource_type, resource_table, resource_id),
            FOREIGN KEY(parent_resource_uid) REFERENCES question_bank_resource_uids(resource_uid)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_nodes (
            node_uid TEXT PRIMARY KEY,
            node_kind TEXT NOT NULL CHECK(node_kind IN ('folder', 'file', 'question')),
            parent_node_uid TEXT,
            title TEXT NOT NULL,
            resource_table TEXT,
            resource_id TEXT,
            resource_uid TEXT,
            source_node_uid TEXT,
            source_resource_uid TEXT,
            source_category TEXT,
            source_ref_id TEXT,
            source_label TEXT,
            content_type TEXT CHECK(content_type IN ('folder', 'album', 'paper', 'practice_question') OR content_type IS NULL OR content_type=''),
            paper_kind TEXT CHECK(paper_kind IN ('practice_paper', 'school_exam_paper', 'exam_paper') OR paper_kind IS NULL OR paper_kind=''),
            bank_scope TEXT NOT NULL DEFAULT 'system' CHECK(bank_scope IN ('system', 'school', 'teacher', 'student')),
            owner_type TEXT CHECK(owner_type IN ('system', 'school', 'teacher', 'student') OR owner_type IS NULL OR owner_type=''),
            owner_id INTEGER,
            sort_order INTEGER NOT NULL DEFAULT 0,
            depth INTEGER NOT NULL DEFAULT 0,
            copy_policy TEXT NOT NULL DEFAULT 'copy_allowed' CHECK(copy_policy IN ('copy_allowed', 'copy_forbidden', 'owner_only')),
            visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('system', 'school', 'teacher', 'student', 'private')),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'archived', 'deleted')),
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(parent_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(source_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(source_resource_uid) REFERENCES question_bank_resource_uids(resource_uid)
        )
        """
    )
    ensure_copyable_resource_nodes_schema(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_copy_events (
            copy_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_node_uid TEXT NOT NULL,
            target_node_uid TEXT NOT NULL,
            copied_by_type TEXT NOT NULL CHECK(copied_by_type IN ('school', 'teacher', 'student', 'system')),
            copied_by_id INTEGER,
            target_owner_type TEXT NOT NULL CHECK(target_owner_type IN ('school', 'teacher', 'student', 'system')),
            target_owner_id INTEGER,
            copy_mode TEXT NOT NULL DEFAULT 'deep' CHECK(copy_mode IN ('deep', 'reference')),
            copied_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(source_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(target_node_uid) REFERENCES question_bank_resource_nodes(node_uid)
        )
        """
    )
    add_column(conn, "question_bank_resource_copy_events", "identifier_key TEXT")
    add_column(conn, "question_bank_resource_copy_events", "identifier_value TEXT")

    if table_exists(conn, "question_bank_questions"):
        add_column(conn, "question_bank_questions", "bank_scope TEXT NOT NULL DEFAULT 'system'")
        add_column(conn, "question_bank_questions", "source_category TEXT")
        add_column(conn, "question_bank_questions", "source_ref_id TEXT")
        add_column(conn, "question_bank_questions", "source_label TEXT")
        add_column(conn, "question_bank_questions", "owner_school_id INTEGER")
        add_column(conn, "question_bank_questions", "owner_teacher_id INTEGER")
        add_column(conn, "question_bank_questions", "owner_student_id INTEGER")

    if table_exists(conn, "question_bank_papers"):
        add_column(conn, "question_bank_papers", "bank_scope TEXT NOT NULL DEFAULT 'system'")
        add_column(conn, "question_bank_papers", "source_category TEXT")
        add_column(conn, "question_bank_papers", "paper_kind TEXT")
        add_column(conn, "question_bank_papers", "source_label TEXT")
        add_column(conn, "question_bank_papers", "owner_school_id INTEGER")
        add_column(conn, "question_bank_papers", "owner_teacher_id INTEGER")
        add_column(conn, "question_bank_papers", "owner_student_id INTEGER")
        add_column(conn, "question_bank_papers", "upload_id TEXT")
        add_column(conn, "question_bank_papers", "exam_id INTEGER")
        add_column(conn, "question_bank_papers", "resource_uid TEXT")
        add_column(conn, "question_bank_papers", "node_uid TEXT")

        conn.execute(
            """
            UPDATE question_bank_papers
               SET source_category = COALESCE(source_category, 'school_paper'),
                   paper_kind = COALESCE(paper_kind, 'school_exam_paper'),
                   source_label = COALESCE(source_label, paper_title)
             WHERE source_category IS NULL
                OR paper_kind IS NULL
                OR source_label IS NULL
            """
        )
        paper_rows = conn.execute(
            """
            SELECT paper_id, paper_title, source_category, bank_scope,
                   owner_school_id, owner_teacher_id, owner_student_id, resource_uid
            FROM question_bank_papers
            WHERE resource_uid IS NULL OR resource_uid=''
            """
        ).fetchall()
        for row in paper_rows:
            owner_type = ""
            owner_id = None
            if row[4] is not None:
                owner_type, owner_id = "school", int(row[4])
            elif row[5] is not None:
                owner_type, owner_id = "teacher", int(row[5])
            elif row[6] is not None:
                owner_type, owner_id = "student", int(row[6])
            uid = register_resource_uid(
                conn,
                resource_type="paper",
                resource_table="question_bank_papers",
                resource_id=str(row[0]),
                title=str(row[1] or ""),
                source_category=str(row[2] or "school_paper"),
                bank_scope=str(row[3] or "system"),
                owner_type=owner_type,
                owner_id=owner_id,
            )
            conn.execute(
                "UPDATE question_bank_papers SET resource_uid=? WHERE paper_id=?",
                (uid, row[0]),
            )
        conn.execute(
            """
            UPDATE question_bank_papers
               SET source_category = 'gaokao_real',
                   paper_kind = 'exam_paper'
             WHERE paper_title LIKE '%高考%'
               AND (source_category IS NULL OR source_category='school_paper')
            """
        )
        paper_node_rows = conn.execute(
            """
            SELECT paper_id, paper_title, source_category, paper_kind, source_label,
                   bank_scope, owner_school_id, owner_teacher_id, owner_student_id,
                   resource_uid, node_uid
            FROM question_bank_papers
            WHERE node_uid IS NULL OR node_uid=''
            """
        ).fetchall()
        for row in paper_node_rows:
            owner_type = ""
            owner_id = None
            if row[6] is not None:
                owner_type, owner_id = "school", int(row[6])
            elif row[7] is not None:
                owner_type, owner_id = "teacher", int(row[7])
            elif row[8] is not None:
                owner_type, owner_id = "student", int(row[8])
            node_uid = register_resource_node(
                conn,
                node_kind="file",
                title=str(row[1] or row[0]),
                resource_table="question_bank_papers",
                resource_id=str(row[0]),
                resource_uid=str(row[9] or ""),
                source_resource_uid=str(row[9] or ""),
                source_category=str(row[2] or "school_paper"),
                source_ref_id=str(row[0]),
                source_label=str(row[4] or row[1] or ""),
                content_type="paper",
                paper_kind=str(row[3] or "school_exam_paper"),
                bank_scope=str(row[5] or "system"),
                owner_type=owner_type,
                owner_id=owner_id,
            )
            conn.execute(
                "UPDATE question_bank_papers SET node_uid=? WHERE paper_id=?",
                (node_uid, row[0]),
            )

    if table_exists(conn, "question_bank_paper_questions"):
        add_column(conn, "question_bank_paper_questions", "source_category TEXT")
        add_column(conn, "question_bank_paper_questions", "source_ref_id TEXT")
        add_column(conn, "question_bank_paper_questions", "source_label TEXT")
        add_column(conn, "question_bank_paper_questions", "node_uid TEXT")

        if table_exists(conn, "question_bank_papers"):
            conn.execute(
                """
                UPDATE question_bank_paper_questions
                   SET source_category = COALESCE(
                           source_category,
                           (SELECT p.source_category
                              FROM question_bank_papers p
                             WHERE p.paper_id = question_bank_paper_questions.paper_id),
                           'school_paper'
                       ),
                       source_ref_id = COALESCE(source_ref_id, paper_id),
                       source_label = COALESCE(
                           source_label,
                           (SELECT p.source_label
                              FROM question_bank_papers p
                             WHERE p.paper_id = question_bank_paper_questions.paper_id)
                       )
                 WHERE source_category IS NULL
                   OR source_ref_id IS NULL
                   OR source_label IS NULL
                """
            )
            # Questions are members of a paper/topic, not independently copyable resources.
            # Remove legacy question nodes and keep the paper-question relation as the source of truth.
            conn.execute("DELETE FROM question_bank_resource_nodes WHERE node_kind='question'")
            conn.execute("UPDATE question_bank_paper_questions SET node_uid=NULL WHERE node_uid IS NOT NULL")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_source_chapter_practice (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            resource_uid TEXT,
            subject_id INTEGER,
            grade_id INTEGER,
            textbook_id INTEGER,
            chapter_id INTEGER,
            section_id INTEGER,
            knowledge_point_id INTEGER,
            source_label TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    add_column(conn, "question_bank_source_chapter_practice", "resource_uid TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_source_user_uploads (
            upload_id TEXT PRIMARY KEY,
            resource_uid TEXT,
            uploader_type TEXT NOT NULL CHECK(uploader_type IN ('school', 'teacher', 'student')),
            uploader_id INTEGER NOT NULL,
            bank_scope TEXT NOT NULL CHECK(bank_scope IN ('school', 'teacher', 'student')),
            content_type TEXT NOT NULL CHECK(content_type IN ('album', 'paper', 'practice_question')),
            paper_kind TEXT CHECK(paper_kind IN ('practice_paper', 'school_exam_paper') OR paper_kind IS NULL),
            title TEXT NOT NULL,
            file_name TEXT,
            file_path TEXT,
            parse_status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    add_column(conn, "question_bank_source_user_uploads", "resource_uid TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_user_upload_items (
            item_id TEXT PRIMARY KEY,
            resource_uid TEXT,
            upload_id TEXT NOT NULL,
            item_order INTEGER NOT NULL DEFAULT 0,
            content_type TEXT NOT NULL CHECK(content_type IN ('album', 'paper', 'practice_question')),
            paper_kind TEXT CHECK(paper_kind IN ('practice_paper', 'school_exam_paper') OR paper_kind IS NULL),
            raw_content TEXT,
            parsed_content TEXT,
            question_id INTEGER,
            paper_id TEXT,
            album_id TEXT,
            review_status TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN ('pending', 'parsed', 'approved', 'rejected', 'published')),
            review_note TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(upload_id) REFERENCES question_bank_source_user_uploads(upload_id)
        )
        """
    )
    add_column(conn, "question_bank_user_upload_items", "resource_uid TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_source_ai_generated (
            generation_id TEXT PRIMARY KEY,
            resource_uid TEXT,
            creator_type TEXT NOT NULL CHECK(creator_type IN ('school', 'teacher', 'student', 'system')),
            creator_id INTEGER,
            bank_scope TEXT NOT NULL DEFAULT 'teacher',
            content_type TEXT NOT NULL CHECK(content_type IN ('album', 'paper', 'practice_question')),
            paper_kind TEXT CHECK(paper_kind IN ('practice_paper', 'school_exam_paper') OR paper_kind IS NULL),
            prompt TEXT,
            model TEXT,
            source_label TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    add_column(conn, "question_bank_source_ai_generated", "resource_uid TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_source_premium_albums (
            album_id TEXT PRIMARY KEY,
            resource_uid TEXT,
            album_name TEXT NOT NULL,
            provider TEXT,
            subject_id INTEGER,
            grade_id INTEGER,
            visibility TEXT NOT NULL DEFAULT 'system',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    add_column(conn, "question_bank_source_premium_albums", "resource_uid TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_album_topics (
            topic_id TEXT PRIMARY KEY,
            album_id TEXT NOT NULL,
            resource_uid TEXT,
            topic_title TEXT NOT NULL,
            topic_order INTEGER NOT NULL DEFAULT 0,
            description TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(album_id) REFERENCES question_bank_source_premium_albums(album_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_papers_source_category ON question_bank_papers(source_category)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_paper_questions_source_category ON question_bank_paper_questions(source_category)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_questions_source ON question_bank_questions(source_category, source_ref_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_user_upload_items_upload ON question_bank_user_upload_items(upload_id, item_order)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_user_upload_items_review ON question_bank_user_upload_items(review_status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_resource_uids_lookup ON question_bank_resource_uids(resource_type, resource_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_resource_uids_parent ON question_bank_resource_uids(parent_resource_uid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_papers_resource_uid ON question_bank_papers(resource_uid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_papers_node_uid ON question_bank_papers(node_uid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_paper_questions_node_uid ON question_bank_paper_questions(node_uid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_resource_nodes_parent ON question_bank_resource_nodes(parent_node_uid, sort_order)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_resource_nodes_source ON question_bank_resource_nodes(source_node_uid, source_resource_uid)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_bank_resource_nodes_owner ON question_bank_resource_nodes(owner_type, owner_id, node_kind)"
    )


def main() -> None:
    for db_path in DB_PATHS:
        if not db_path.exists():
            print(f"skip missing {db_path}")
            continue
        conn = sqlite3.connect(db_path)
        try:
            ensure_schema(conn)
            conn.commit()
            print(f"updated {db_path}")
        finally:
            conn.close()


if __name__ == "__main__":
    main()
