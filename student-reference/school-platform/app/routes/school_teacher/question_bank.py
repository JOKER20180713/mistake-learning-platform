# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import secrets
import hashlib
import os
import html
import re
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, unquote, urlparse

from flask import Blueprint, abort, current_app, jsonify, request, send_from_directory

from app.db import allocate_tmp_qids, ensure_question_upload_staging_tables, get_db
from app.routes.authteachers import decode_jwt
from app.routes.video_explanations import VIDEO_ROOT, VIDEO_SUFFIXES, _natural_key
from app.services.paper_practice import ensure_student_paper_practice_table
from app.services.material_completion import ensure_student_material_completion_table
from app.services.ailearning.planning_resources import (
    assign_resource_to_classes,
    build_resource_progress_matrix,
    ensure_planning_resource_tables,
    list_planning_resources,
    resolve_plan_resource_papers,
)
from app.services.user_upload_cache import (
    cache_local_source,
    cache_uploaded_files,
    create_cache_package,
    remove_uncommitted_package,
)

bp = Blueprint("school_teacher_question_bank", __name__)

NODE_PREFIX = {
    "folder": "QB-FD",
    "file": "QB-FL",
    "question": "QB-Q",
}

RESOURCE_PREFIX = {
    "paper": "QB-P",
    "album": "QB-A",
    "album_topic": "QB-T",
    "chapter_practice": "QB-C",
    "user_upload": "QB-U",
    "user_upload_item": "QB-I",
    "ai_generated": "QB-G",
    "video_collection": "QB-V",
    "video": "QB-V",
}

SOURCE_LABELS = {
    "chapter_practice": "章节练习",
    "school_paper": "学校试卷",
    "gaokao_real": "高考真题",
    "user_upload": "用户上传",
    "ai_generated": "AI生成",
    "premium_album": "精品专辑",
    "video_explanation": "专属讲义",
}

SOURCE_CATEGORY_ORDER = (
    "ai_generated",
    "chapter_practice",
    "gaokao_real",
    "premium_album",
    "school_paper",
    "user_upload",
    "video_explanation",
)
SOURCE_CATEGORY_FOLDER_REF_PREFIX = "source-category-root:"

COPY_IDENTIFIER_RE = re.compile(
    r"QB-(?:P|A|T|C|U|I|G|V|FD|FL|Q)(?:-[A-Z0-9]+)+",
    re.IGNORECASE,
)
COPY_IDENTIFIER_DASHES = str.maketrans({
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "﹘": "-", "﹣": "-", "－": "-",
})

_VIDEO_CATALOG_SYNC_LOCK = threading.Lock()
_VIDEO_CATALOG_SYNCED = False
_SOURCE_CATEGORY_FOLDERS_SYNC_LOCK = threading.Lock()
_SOURCE_CATEGORY_FOLDERS_SYNCED = False
_QUESTION_BANK_TABLES_SYNC_LOCK = threading.Lock()
_QUESTION_BANK_TABLES_READY: set[str] = set()
_PRACTICE_BOOK_CATALOG_SYNC_LOCK = threading.Lock()

BANK_SCOPE_LABELS = {
    "system": "系统题库",
    "school": "学校题库",
    "teacher": "教师题库",
    "student": "学习资料",
}

def _current_teacher() -> dict[str, Any] | None:
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    token = ""
    if len(parts) == 2 and parts[0].lower() == "bearer":
        token = parts[1]
    if not token:
        token = str(request.args.get("teacher_token") or request.args.get("access_token") or "").strip()
    if not token:
        return None
    data = decode_jwt(token)
    if not data or "school" not in data.get("roles", []):
        return None
    return data


def _current_request_token() -> str:
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return str(request.args.get("teacher_token") or request.args.get("access_token") or "").strip()


def _has_legacy_node_resource_unique(db) -> bool:
    for index in db.execute("PRAGMA index_list(question_bank_resource_nodes)").fetchall():
        try:
            if not int(index[2]):
                continue
            index_name = str(index[1])
            columns = [
                str(row[2])
                for row in db.execute(f"PRAGMA index_info({index_name})").fetchall()
            ]
            if columns == ["node_kind", "resource_table", "resource_id"]:
                return True
        except Exception:
            continue
    return False


def _rebuild_nodes_without_legacy_unique(db) -> None:
    if not _has_legacy_node_resource_unique(db):
        return
    columns = [
        "node_uid", "node_kind", "parent_node_uid", "title",
        "resource_table", "resource_id", "resource_uid",
        "source_node_uid", "source_resource_uid", "source_category", "source_ref_id", "source_label",
        "content_type", "paper_kind", "bank_scope", "owner_type", "owner_id",
        "sort_order", "depth", "copy_policy", "visibility", "status", "created_at", "updated_at",
    ]
    joined = ", ".join(columns)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("ALTER TABLE question_bank_resource_nodes RENAME TO question_bank_resource_nodes_legacy_unique")
    db.execute(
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
            content_type TEXT,
            paper_kind TEXT,
            bank_scope TEXT NOT NULL DEFAULT 'system',
            owner_type TEXT,
            owner_id INTEGER,
            sort_order INTEGER NOT NULL DEFAULT 0,
            depth INTEGER NOT NULL DEFAULT 0,
            copy_policy TEXT NOT NULL DEFAULT 'reference',
            visibility TEXT NOT NULL DEFAULT 'private',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(parent_node_uid) REFERENCES question_bank_resource_nodes(node_uid) ON DELETE SET NULL
        )
        """
    )
    db.execute(
        f"INSERT INTO question_bank_resource_nodes ({joined}) "
        f"SELECT {joined} FROM question_bank_resource_nodes_legacy_unique"
    )
    db.execute("DROP TABLE question_bank_resource_nodes_legacy_unique")
    db.execute("PRAGMA foreign_keys=ON")
    db.commit()


def _copy_events_need_rebuild(db) -> bool:
    table = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='question_bank_resource_copy_events'"
    ).fetchone()
    if not table:
        return False
    for fk in db.execute("PRAGMA foreign_key_list(question_bank_resource_copy_events)").fetchall():
        if str(fk[2]) != "question_bank_resource_nodes":
            return True
    return False


def _rebuild_copy_events_table(db) -> None:
    if not _copy_events_need_rebuild(db):
        return
    columns = [
        "copy_id", "source_node_uid", "target_node_uid", "copied_by_type", "copied_by_id",
        "target_owner_type", "target_owner_id", "copy_mode", "copied_at",
        "identifier_key", "identifier_value",
    ]
    existing_columns = {
        str(row[1])
        for row in db.execute("PRAGMA table_info(question_bank_resource_copy_events)").fetchall()
    }
    preserved_columns = [column for column in columns if column in existing_columns]
    joined = ", ".join(preserved_columns)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("ALTER TABLE question_bank_resource_copy_events RENAME TO question_bank_resource_copy_events_legacy_fk")
    db.execute(
        """
        CREATE TABLE question_bank_resource_copy_events (
            copy_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_node_uid TEXT NOT NULL,
            target_node_uid TEXT NOT NULL,
            copied_by_type TEXT NOT NULL CHECK(copied_by_type IN ('school', 'teacher', 'student', 'system')),
            copied_by_id INTEGER,
            target_owner_type TEXT NOT NULL CHECK(target_owner_type IN ('school', 'teacher', 'student', 'system')),
            target_owner_id INTEGER,
            copy_mode TEXT NOT NULL DEFAULT 'reference' CHECK(copy_mode IN ('deep', 'reference')),
            copied_at TEXT DEFAULT CURRENT_TIMESTAMP,
            identifier_key TEXT,
            identifier_value TEXT,
            FOREIGN KEY(source_node_uid) REFERENCES question_bank_resource_nodes(node_uid),
            FOREIGN KEY(target_node_uid) REFERENCES question_bank_resource_nodes(node_uid)
        )
        """
    )
    if preserved_columns:
        db.execute(
            f"INSERT INTO question_bank_resource_copy_events ({joined}) "
            f"SELECT {joined} FROM question_bank_resource_copy_events_legacy_fk"
        )
    db.execute("DROP TABLE question_bank_resource_copy_events_legacy_fk")
    db.execute("PRAGMA foreign_keys=ON")
    db.commit()


def _initialize_tables(db) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_uids (
            resource_uid TEXT PRIMARY KEY,
            resource_type TEXT NOT NULL,
            resource_table TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            resource_title TEXT,
            source_category TEXT,
            bank_scope TEXT NOT NULL DEFAULT 'system',
            owner_type TEXT,
            owner_id INTEGER,
            parent_resource_uid TEXT,
            copy_policy TEXT NOT NULL DEFAULT 'copy_allowed',
            visibility TEXT NOT NULL DEFAULT 'private',
            version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(resource_type, resource_table, resource_id)
        )
        """
    )
    _rebuild_nodes_without_legacy_unique(db)
    db.execute(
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
            content_type TEXT,
            paper_kind TEXT,
            bank_scope TEXT NOT NULL DEFAULT 'system',
            owner_type TEXT,
            owner_id INTEGER,
            sort_order INTEGER NOT NULL DEFAULT 0,
            depth INTEGER NOT NULL DEFAULT 0,
            copy_policy TEXT NOT NULL DEFAULT 'reference',
            visibility TEXT NOT NULL DEFAULT 'private',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(parent_node_uid) REFERENCES question_bank_resource_nodes(node_uid) ON DELETE SET NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS question_bank_resource_copy_events (
            copy_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_node_uid TEXT NOT NULL,
            target_node_uid TEXT NOT NULL,
            copied_by_type TEXT NOT NULL,
            copied_by_id INTEGER NOT NULL,
            target_owner_type TEXT NOT NULL,
            target_owner_id INTEGER NOT NULL,
            copy_mode TEXT NOT NULL DEFAULT 'reference',
            copied_at TEXT DEFAULT (datetime('now'))
        )
        """
    )
    _rebuild_copy_events_table(db)
    db.execute("CREATE INDEX IF NOT EXISTS idx_qb_nodes_parent ON question_bank_resource_nodes(parent_node_uid)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_qb_nodes_scope ON question_bank_resource_nodes(bank_scope, owner_type, owner_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_qb_nodes_source ON question_bank_resource_nodes(source_category)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_qb_resource_uid_lookup ON question_bank_resource_uids(resource_type, resource_table, resource_id)")
    copy_event_columns = {str(row[1]) for row in db.execute("PRAGMA table_info(question_bank_resource_copy_events)").fetchall()}
    if "identifier_key" not in copy_event_columns:
        db.execute("ALTER TABLE question_bank_resource_copy_events ADD COLUMN identifier_key TEXT")
    if "identifier_value" not in copy_event_columns:
        db.execute("ALTER TABLE question_bank_resource_copy_events ADD COLUMN identifier_value TEXT")
    ensure_planning_resource_tables(db)
    _ensure_video_explanation_catalog(db)
    _ensure_source_category_folders(db)


def _question_bank_database_key(db) -> str:
    row = next((row for row in db.execute("PRAGMA database_list").fetchall() if str(row[1]) == "main"), None)
    filename = str(row[2] or "") if row else ""
    # In-memory connections are frequently created and destroyed in tests;
    # their Python object ids may be reused, so only persistent files are safe
    # process-wide cache keys.
    return filename


def _ensure_tables(db) -> None:
    """Initialize the resource catalog once per database and connection process.

    Read endpoints call this helper heavily and concurrently.  Serializing the
    one-time schema/catalog check prevents each request from opening its own
    SQLite write transaction during application warm-up.
    """
    key = _question_bank_database_key(db)
    if key and key in _QUESTION_BANK_TABLES_READY:
        return
    with _QUESTION_BANK_TABLES_SYNC_LOCK:
        if key and key in _QUESTION_BANK_TABLES_READY:
            return
        try:
            _initialize_tables(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
        if key:
            _QUESTION_BANK_TABLES_READY.add(key)


def _make_node_uid(node_kind: str) -> str:
    prefix = NODE_PREFIX.get(node_kind, "QB-N")
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return f"{prefix}-" + "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def _unique_node_uid(db, node_kind: str) -> str:
    for _ in range(80):
        uid = _make_node_uid(node_kind)
        row = db.execute("SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=? LIMIT 1", (uid,)).fetchone()
        if not row:
            return uid
    raise RuntimeError("failed_to_generate_node_uid")


def _source_category_folder_ref(source_category: str) -> str:
    return f"{SOURCE_CATEGORY_FOLDER_REF_PREFIX}{source_category}"


def _ensure_source_category_folder(db, source_category: str):
    """Return the shared top-level folder for one material source category.

    These folders are system-owned navigation containers only. Their children
    retain their original system/school/teacher/student ownership, so the
    existing visibility rules still decide which materials each user can see.
    """
    category = str(source_category or "").strip()
    if category not in SOURCE_LABELS:
        raise ValueError("invalid_source_category")
    source_ref_id = _source_category_folder_ref(category)
    row = db.execute(
        """
        SELECT * FROM question_bank_resource_nodes
        WHERE status='active' AND node_kind='folder'
          AND content_type='source_category_folder' AND source_ref_id=?
        ORDER BY created_at, node_uid LIMIT 1
        """,
        (source_ref_id,),
    ).fetchone()
    sort_order = SOURCE_CATEGORY_ORDER.index(category)
    if row:
        db.execute(
            """
            UPDATE question_bank_resource_nodes
            SET parent_node_uid=NULL, title=?, source_category=?, source_label=?,
                bank_scope='system', owner_type='system', owner_id=0,
                sort_order=?, depth=0, copy_policy='copy_forbidden',
                visibility='system', updated_at=datetime('now')
            WHERE node_uid=?
            """,
            (SOURCE_LABELS[category], category, SOURCE_LABELS[category], sort_order, row["node_uid"]),
        )
        return _fetch_node(db, str(row["node_uid"]))
    node_uid = _unique_node_uid(db, "folder")
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            source_category, source_ref_id, source_label, content_type,
            bank_scope, owner_type, owner_id, sort_order, depth,
            copy_policy, visibility, status, created_at, updated_at
        ) VALUES (?, 'folder', NULL, ?, ?, ?, ?, 'source_category_folder',
                  'system', 'system', 0, ?, 0, 'copy_forbidden', 'system',
                  'active', datetime('now'), datetime('now'))
        """,
        (node_uid, SOURCE_LABELS[category], category, source_ref_id, SOURCE_LABELS[category], sort_order),
    )
    return _fetch_node(db, node_uid)


def _move_root_node_under_source_category(db, node_uid: str, category_folder_uid: str) -> None:
    db.execute(
        """
        WITH RECURSIVE subtree(node_uid) AS (
            SELECT node_uid FROM question_bank_resource_nodes WHERE node_uid=?
            UNION ALL
            SELECT child.node_uid
            FROM question_bank_resource_nodes child
            JOIN subtree parent ON child.parent_node_uid=parent.node_uid
            WHERE child.status='active'
        )
        UPDATE question_bank_resource_nodes
        SET depth=depth+1, updated_at=datetime('now')
        WHERE node_uid IN (SELECT node_uid FROM subtree)
        """,
        (node_uid,),
    )
    db.execute(
        "UPDATE question_bank_resource_nodes SET parent_node_uid=? WHERE node_uid=?",
        (category_folder_uid, node_uid),
    )


def _source_category_folders_are_current(db) -> bool:
    rows = db.execute(
        """
        SELECT source_category, title, source_label
        FROM question_bank_resource_nodes
        WHERE status='active' AND node_kind='folder'
          AND content_type='source_category_folder'
          AND COALESCE(parent_node_uid, '')=''
        """
    ).fetchall()
    if len(rows) != len(SOURCE_CATEGORY_ORDER):
        return False
    categories = [str(row["source_category"] or "") for row in rows]
    if set(categories) != set(SOURCE_CATEGORY_ORDER) or len(categories) != len(set(categories)):
        return False
    return all(
        str(row["source_category"] or "") in SOURCE_LABELS
        and str(row["title"] or "") == SOURCE_LABELS[str(row["source_category"])]
        and str(row["source_label"] or "") == SOURCE_LABELS[str(row["source_category"])]
        for row in rows
    )


def _ensure_source_category_folders(db, *, force: bool = False) -> dict[str, str]:
    """Create the seven source folders and file every existing root beneath one."""
    global _SOURCE_CATEGORY_FOLDERS_SYNCED
    if not force:
        existing_folders = db.execute(
            """
            SELECT source_category, node_uid
            FROM question_bank_resource_nodes
            WHERE status='active' AND node_kind='folder'
              AND content_type='source_category_folder'
              AND COALESCE(parent_node_uid, '')=''
            """
        ).fetchall()
        folder_map = {
            str(row["source_category"]): str(row["node_uid"])
            for row in existing_folders
            if str(row["source_category"] or "") in SOURCE_CATEGORY_ORDER
        }
        orphan = db.execute(
            """
            SELECT 1
            FROM question_bank_resource_nodes
            WHERE status='active' AND source_category IN ({})
              AND COALESCE(parent_node_uid, '')=''
              AND content_type<>'source_category_folder'
            LIMIT 1
            """.format(",".join("?" for _ in SOURCE_CATEGORY_ORDER)),
            SOURCE_CATEGORY_ORDER,
        ).fetchone()
        if _source_category_folders_are_current(db) and not orphan:
            _SOURCE_CATEGORY_FOLDERS_SYNCED = True
            return folder_map
    if _SOURCE_CATEGORY_FOLDERS_SYNCED and not force:
        if _source_category_folders_are_current(db):
            return {}
    with _SOURCE_CATEGORY_FOLDERS_SYNC_LOCK:
        if _SOURCE_CATEGORY_FOLDERS_SYNCED and not force:
            if _source_category_folders_are_current(db):
                return {}
        folders: dict[str, str] = {}
        for category in SOURCE_CATEGORY_ORDER:
            folder = _ensure_source_category_folder(db, category)
            folder_uid = str(folder["node_uid"])
            folders[category] = folder_uid
            roots = db.execute(
                """
                SELECT node_uid
                FROM question_bank_resource_nodes
                WHERE status='active' AND source_category=?
                  AND COALESCE(parent_node_uid, '')=''
                  AND content_type<>'source_category_folder'
                ORDER BY created_at, node_uid
                """,
                (category,),
            ).fetchall()
            for root in roots:
                _move_root_node_under_source_category(db, str(root["node_uid"]), folder_uid)
        db.commit()
        _SOURCE_CATEGORY_FOLDERS_SYNCED = True
        return folders


def _make_resource_uid(resource_type: str) -> str:
    prefix = RESOURCE_PREFIX.get(resource_type, "QB-R")
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return f"{prefix}-" + "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def _unique_resource_uid(db, resource_type: str) -> str:
    for _ in range(80):
        uid = _make_resource_uid(resource_type)
        if not db.execute("SELECT 1 FROM question_bank_resource_uids WHERE resource_uid=? LIMIT 1", (uid,)).fetchone():
            return uid
    raise RuntimeError("failed_to_generate_resource_uid")


def _video_resource_uid(
    db,
    *,
    resource_type: str,
    resource_id: str,
    title: str,
    parent_resource_uid: str = "",
) -> str:
    row = db.execute(
        """
        SELECT resource_uid
        FROM question_bank_resource_uids
        WHERE resource_type=? AND resource_table='video_explanations'
          AND resource_id=? AND status='active'
        LIMIT 1
        """,
        (resource_type, resource_id),
    ).fetchone()
    if row:
        db.execute(
            """
            UPDATE question_bank_resource_uids
            SET resource_title=?, updated_at=datetime('now')
            WHERE resource_uid=?
            """,
            (title, row["resource_uid"]),
        )
        return str(row["resource_uid"])
    resource_uid = _unique_resource_uid(db, resource_type)
    db.execute(
        """
        INSERT INTO question_bank_resource_uids (
            resource_uid, resource_type, resource_table, resource_id, resource_title,
            source_category, bank_scope, parent_resource_uid, copy_policy,
            visibility, status, created_at, updated_at
        ) VALUES (?, ?, 'video_explanations', ?, ?, 'video_explanation', 'system', ?,
                  'copy_allowed', 'system', 'active', datetime('now'), datetime('now'))
        """,
        (resource_uid, resource_type, resource_id, title, parent_resource_uid or None),
    )
    return resource_uid


def _upsert_video_catalog_node(
    db,
    *,
    node_kind: str,
    parent_node_uid: str | None,
    title: str,
    resource_id: str,
    resource_uid: str,
    source_ref_id: str,
    content_type: str,
    depth: int,
    sort_order: int,
) -> str:
    row = db.execute(
        """
        SELECT node_uid
        FROM question_bank_resource_nodes
        WHERE source_category='video_explanation' AND bank_scope='system'
          AND source_ref_id=? AND status='active'
          AND (source_node_uid IS NULL OR source_node_uid='')
        LIMIT 1
        """,
        (source_ref_id,),
    ).fetchone()
    if row:
        node_uid = str(row["node_uid"])
        db.execute(
            """
            UPDATE question_bank_resource_nodes
            SET parent_node_uid=?, title=?, resource_table='video_explanations',
                resource_id=?, resource_uid=?, source_resource_uid=?,
                source_label='专属讲义', content_type=?, sort_order=?, depth=?,
                copy_policy='copy_allowed', visibility='system', updated_at=datetime('now')
            WHERE node_uid=?
            """,
            (
                parent_node_uid, title, resource_id, resource_uid, resource_uid,
                content_type, sort_order, depth, node_uid,
            ),
        )
        return node_uid
    node_uid = _unique_node_uid(db, node_kind)
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, resource_uid,
            source_node_uid, source_resource_uid, source_category, source_ref_id, source_label,
            content_type, bank_scope, sort_order, depth,
            copy_policy, visibility, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'video_explanations', ?, ?, NULL, ?,
                  'video_explanation', ?, '专属讲义', ?, 'system', ?, ?,
                  'copy_allowed', 'system', 'active', datetime('now'), datetime('now'))
        """,
        (
            node_uid, node_kind, parent_node_uid, title, resource_id, resource_uid,
            resource_uid, source_ref_id, content_type, sort_order, depth,
        ),
    )
    return node_uid


def _ensure_video_explanation_catalog(db) -> None:
    """将高中视频目录登记为可由教师分发的系统资料。"""
    global _VIDEO_CATALOG_SYNCED
    if _VIDEO_CATALOG_SYNCED:
        return
    with _VIDEO_CATALOG_SYNC_LOCK:
        if _VIDEO_CATALOG_SYNCED:
            return
        if not VIDEO_ROOT.exists():
            _VIDEO_CATALOG_SYNCED = True
            return

        paths = sorted(
            (
                path
                for path in VIDEO_ROOT.rglob("*")
                if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES
            ),
            key=lambda path: _natural_key(path.relative_to(VIDEO_ROOT).as_posix()),
        )
        expected_file_refs = {
            f"video_explanation:file:{path.relative_to(VIDEO_ROOT).as_posix()}"
            for path in paths
        }
        current_file_refs = {
            str(row["source_ref_id"])
            for row in db.execute(
                """
                SELECT source_ref_id
                FROM question_bank_resource_nodes
                WHERE source_category='video_explanation' AND bank_scope='system'
                  AND status='active' AND content_type='video/mp4'
                  AND (source_node_uid IS NULL OR source_node_uid='')
                """
            ).fetchall()
        }
        if current_file_refs == expected_file_refs:
            # 资源集合未变时也要同步可见名称，否则历史目录会永久保留
            # 旧的“视频讲解”标题。
            db.execute(
                """
                UPDATE question_bank_resource_nodes
                SET title=CASE WHEN source_ref_id='video_explanation:root' THEN '专属讲义' ELSE title END,
                    source_label='专属讲义', updated_at=datetime('now')
                WHERE source_category='video_explanation' AND bank_scope='system'
                  AND status='active'
                """
            )
            db.execute(
                """
                UPDATE question_bank_resource_uids
                SET resource_title='专属讲义', updated_at=datetime('now')
                WHERE resource_table='video_explanations'
                  AND resource_id='catalog:high-school-video-explanations'
                  AND status='active'
                """
            )
            db.commit()
            _VIDEO_CATALOG_SYNCED = True
            return

        active_refs: set[str] = set()
        root_ref = "video_explanation:root"
        root_resource_uid = _video_resource_uid(
            db,
            resource_type="album",
            resource_id="catalog:high-school-video-explanations",
            title="专属讲义",
        )
        root_node_uid = _upsert_video_catalog_node(
            db,
            node_kind="folder",
            parent_node_uid=None,
            title="专属讲义",
            resource_id="catalog:high-school-video-explanations",
            resource_uid=root_resource_uid,
            source_ref_id=root_ref,
            content_type="video_collection",
            depth=0,
            sort_order=0,
        )
        active_refs.add(root_ref)

        folder_cache: dict[tuple[str, str], tuple[str, str]] = {}
        for index, path in enumerate(paths, start=1):
            relative = path.relative_to(VIDEO_ROOT)
            stem_parts = path.stem.split("__")
            collection = relative.parts[0] if len(relative.parts) > 1 else (stem_parts[0] if stem_parts else "视频资料")
            chapter = stem_parts[1] if len(stem_parts) > 1 else "未分类章节"
            lesson_type = stem_parts[2] if len(stem_parts) > 2 else "视频"
            item_no = stem_parts[3] if len(stem_parts) > 3 else ""

            collection_key = (collection, "")
            if collection_key not in folder_cache:
                collection_ref = f"video_explanation:collection:{collection}"
                collection_resource_uid = _video_resource_uid(
                    db,
                    resource_type="album",
                    resource_id=f"collection:{collection}",
                    title=collection,
                    parent_resource_uid=root_resource_uid,
                )
                collection_node_uid = _upsert_video_catalog_node(
                    db,
                    node_kind="folder",
                    parent_node_uid=root_node_uid,
                    title=collection,
                    resource_id=f"collection:{collection}",
                    resource_uid=collection_resource_uid,
                    source_ref_id=collection_ref,
                    content_type="video_collection",
                    depth=1,
                    sort_order=len(folder_cache),
                )
                folder_cache[collection_key] = (collection_node_uid, collection_resource_uid)
                active_refs.add(collection_ref)
            collection_node_uid, collection_resource_uid = folder_cache[collection_key]

            chapter_key = (collection, chapter)
            if chapter_key not in folder_cache:
                chapter_ref = f"video_explanation:chapter:{collection}/{chapter}"
                chapter_resource_uid = _video_resource_uid(
                    db,
                    resource_type="album",
                    resource_id=f"chapter:{collection}/{chapter}",
                    title=chapter,
                    parent_resource_uid=collection_resource_uid,
                )
                chapter_node_uid = _upsert_video_catalog_node(
                    db,
                    node_kind="folder",
                    parent_node_uid=collection_node_uid,
                    title=chapter,
                    resource_id=f"chapter:{collection}/{chapter}",
                    resource_uid=chapter_resource_uid,
                    source_ref_id=chapter_ref,
                    content_type="video_collection",
                    depth=2,
                    sort_order=len(folder_cache),
                )
                folder_cache[chapter_key] = (chapter_node_uid, chapter_resource_uid)
                active_refs.add(chapter_ref)
            chapter_node_uid, chapter_resource_uid = folder_cache[chapter_key]

            relative_id = relative.as_posix()
            video_ref = f"video_explanation:file:{relative_id}"
            title = f"{chapter} · {lesson_type}{item_no}" if item_no else f"{chapter} · {lesson_type}"
            video_resource_uid = _video_resource_uid(
                db,
                resource_type="album_topic",
                resource_id=relative_id,
                title=title,
                parent_resource_uid=chapter_resource_uid,
            )
            _upsert_video_catalog_node(
                db,
                node_kind="file",
                parent_node_uid=chapter_node_uid,
                title=title,
                resource_id=relative_id,
                resource_uid=video_resource_uid,
                source_ref_id=video_ref,
                content_type="video/mp4",
                depth=3,
                sort_order=index,
            )
            active_refs.add(video_ref)

        stale_rows = db.execute(
            """
            SELECT node_uid, source_ref_id
            FROM question_bank_resource_nodes
            WHERE source_category='video_explanation' AND bank_scope='system'
              AND status='active' AND (source_node_uid IS NULL OR source_node_uid='')
            """
        ).fetchall()
        for row in stale_rows:
            if str(row["source_ref_id"] or "") not in active_refs:
                db.execute(
                    "UPDATE question_bank_resource_nodes SET status='inactive', updated_at=datetime('now') WHERE node_uid=?",
                    (row["node_uid"],),
                )
        db.commit()
        _VIDEO_CATALOG_SYNCED = True


def _register_resource_uid(
    db,
    *,
    resource_type: str,
    resource_table: str,
    resource_id: str,
    title: str,
    source_category: str,
    bank_scope: str,
    owner_type: str = "",
    owner_id: int | None = None,
    parent_resource_uid: str = "",
) -> str:
    _ensure_tables(db)
    existing = db.execute(
        """
        SELECT resource_uid FROM question_bank_resource_uids
        WHERE resource_type=? AND resource_table=? AND resource_id=? AND status='active'
        LIMIT 1
        """,
        (resource_type, resource_table, str(resource_id)),
    ).fetchone()
    if existing:
        return str(existing["resource_uid"])
    uid = _unique_resource_uid(db, resource_type)
    db.execute(
        """
        INSERT INTO question_bank_resource_uids (
            resource_uid, resource_type, resource_table, resource_id, resource_title,
            source_category, bank_scope, owner_type, owner_id, parent_resource_uid,
            copy_policy, visibility, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copy_allowed', ?, 'active', datetime('now'), datetime('now'))
        """,
        (
            uid, resource_type, resource_table, str(resource_id), title,
            source_category, bank_scope or "system", owner_type or None, owner_id,
            parent_resource_uid or None, "system" if bank_scope == "system" else "private",
        ),
    )
    return uid


def _premium_hierarchy_parts(json_path: str) -> list[str]:
    parts = [part for part in str(json_path or "").replace("\\", "/").split("/") if part and part != "."]
    for root_name in ("精品专辑", "专辑库"):
        if root_name in parts:
            parts = parts[parts.index(root_name) + 1:]
            break
    if parts and parts[-1].lower() == "page.json":
        parts.pop()
    if not parts or ":" in parts[0]:
        return []
    return parts


def _formal_source_hierarchy_parts(paper_data: dict[str, Any]) -> list[str]:
    """Return every project-directory level above a formal material.

    The paper/file node itself represents the final material directory, so a
    same-title leaf directory (or ``paper_*`` wrapper) is not duplicated as an
    extra visual level.  Premium albums retain their existing folder contract.
    """
    category = str(paper_data.get("source_category") or "")
    json_path = str(paper_data.get("json_path") or "")
    if category == "premium_album":
        return _premium_hierarchy_parts(json_path)
    if category == "user_upload":
        return []
    parts = [part for part in json_path.replace("\\", "/").split("/") if part and part != "."]
    root_names = {
        "chapter_practice": ("章节练习",),
        "school_paper": ("学校试卷",),
        "gaokao_real": ("高考真题",),
        "ai_generated": ("AI生成",),
    }.get(category, ())
    for root_name in root_names:
        if root_name in parts:
            parts = parts[parts.index(root_name) + 1:]
            break
    if parts and parts[-1].lower().endswith(".json"):
        parts.pop()
    if not parts or ":" in parts[0]:
        return []
    paper_title = str(paper_data.get("paper_title") or "").strip()
    leaf_title = str(parts[-1]).strip()
    if leaf_title == paper_title or (
        category in {"school_paper", "gaokao_real"} and re.match(r"^paper_\d+", leaf_title, re.IGNORECASE)
    ):
        parts.pop()
    return parts


def _ensure_formal_source_hierarchy_parent(db, paper_data: dict[str, Any]) -> tuple[str | None, int]:
    category = str(paper_data.get("source_category") or "")
    if category not in SOURCE_LABELS:
        return None, 0
    category_folder = _ensure_source_category_folder(db, category)
    parts = _formal_source_hierarchy_parts(paper_data)
    parent_uid: str | None = str(category_folder["node_uid"])
    prefix: list[str] = []
    for depth, title in enumerate(parts, start=1):
        prefix.append(title)
        source_ref_id = category + ":" + "/".join(prefix)
        existing = db.execute(
            """
            SELECT node_uid FROM question_bank_resource_nodes
             WHERE status='active' AND node_kind='folder' AND source_category=?
               AND bank_scope='system' AND source_ref_id=?
             ORDER BY created_at, node_uid LIMIT 1
            """,
            (category, source_ref_id),
        ).fetchone()
        if existing:
            node_uid = str(existing["node_uid"])
            db.execute(
                "UPDATE question_bank_resource_nodes SET parent_node_uid=?, depth=?, updated_at=datetime('now') WHERE node_uid=?",
                (parent_uid, depth, node_uid),
            )
        else:
            node_uid = _unique_node_uid(db, "folder")
            db.execute(
                """
                INSERT INTO question_bank_resource_nodes (
                    node_uid, node_kind, parent_node_uid, title, source_category,
                    source_ref_id, source_label, content_type, bank_scope,
                    sort_order, depth, copy_policy, visibility, status,
                    created_at, updated_at
                ) VALUES (?, 'folder', ?, ?, ?, ?, ?, 'folder', 'system',
                          ?, ?, 'copy_allowed', 'system', 'active', datetime('now'), datetime('now'))
                """,
                (
                    node_uid, parent_uid, title, category, source_ref_id,
                    SOURCE_LABELS.get(category, str(paper_data.get("source_label") or category)), depth, depth,
                ),
            )
        parent_uid = node_uid
    return parent_uid, len(parts) + 1


def ensure_paper_resource_identity(db, paper_id: str, *, ensure_schema: bool = True) -> dict[str, str]:
    """Ensure a stable resource_uid and canonical node tree for a formal paper."""
    if ensure_schema:
        _ensure_tables(db)
    paper = db.execute("SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1", (str(paper_id),)).fetchone()
    if not paper:
        raise RuntimeError("paper_not_found")
    paper_data = dict(paper)
    owner_type = ""
    owner_id = None
    for candidate_type, column in (("school", "owner_school_id"), ("teacher", "owner_teacher_id"), ("student", "owner_student_id")):
        value = paper_data.get(column)
        if value is not None:
            owner_type, owner_id = candidate_type, int(value)
            break
    parent_node_uid, node_depth = _ensure_formal_source_hierarchy_parent(db, paper_data)
    resource_uid = str(paper_data.get("resource_uid") or "").strip()
    if not resource_uid:
        resource_uid = _register_resource_uid(
            db,
            resource_type="paper",
            resource_table="question_bank_papers",
            resource_id=str(paper_id),
            title=str(paper_data.get("paper_title") or paper_id),
            source_category=str(paper_data.get("source_category") or "school_paper"),
            bank_scope=str(paper_data.get("bank_scope") or "system"),
            owner_type=owner_type,
            owner_id=owner_id,
        )
        db.execute("UPDATE question_bank_papers SET resource_uid=? WHERE paper_id=?", (resource_uid, str(paper_id)))
    node_uid = str(paper_data.get("node_uid") or "").strip()
    if not node_uid or not _fetch_node(db, node_uid):
        existing_node = db.execute(
            """
            SELECT node_uid FROM question_bank_resource_nodes
            WHERE resource_uid=? AND resource_table='question_bank_papers' AND resource_id=?
              AND status='active' AND (source_node_uid IS NULL OR source_node_uid='')
            ORDER BY created_at, node_uid LIMIT 1
            """,
            (resource_uid, str(paper_id)),
        ).fetchone()
        node_uid = str(existing_node["node_uid"]) if existing_node else _unique_node_uid(db, "file")
        if not existing_node:
            db.execute(
                """
                INSERT INTO question_bank_resource_nodes (
                    node_uid, node_kind, parent_node_uid, title, resource_table, resource_id,
                    resource_uid, source_node_uid, source_resource_uid, source_category,
                    source_ref_id, source_label, content_type, paper_kind, bank_scope,
                    owner_type, owner_id, sort_order, depth, copy_policy, visibility, status,
                    created_at, updated_at
                ) VALUES (?, 'file', ?, ?, 'question_bank_papers', ?, ?, NULL, ?, ?, ?, ?,
                          'paper', ?, ?, ?, ?, 0, ?, 'copy_allowed', ?, 'active', datetime('now'), datetime('now'))
                """,
                (
                    node_uid, parent_node_uid, str(paper_data.get("paper_title") or paper_id), str(paper_id), resource_uid,
                    resource_uid, str(paper_data.get("source_category") or "school_paper"), str(paper_id),
                    str(paper_data.get("source_label") or paper_data.get("paper_title") or ""),
                    str(paper_data.get("paper_kind") or "school_exam_paper"),
                    str(paper_data.get("bank_scope") or "system"), owner_type or None, owner_id, node_depth,
                    "system" if str(paper_data.get("bank_scope") or "system") == "system" else "private",
                ),
            )
        db.execute("UPDATE question_bank_papers SET node_uid=? WHERE paper_id=?", (node_uid, str(paper_id)))
    if node_uid:
        # Existing paper nodes must also be moved under the canonical project
        # directory tree during backfills; this cannot live only in the node
        # creation branch.
        db.execute(
            "UPDATE question_bank_resource_nodes SET parent_node_uid=?, depth=?, updated_at=datetime('now') WHERE node_uid=?",
            (parent_node_uid, node_depth, node_uid),
        )
    return {"resource_uid": resource_uid, "node_uid": node_uid}


def _teacher_school_id(db, teacher: dict[str, Any]) -> int | None:
    teacher_id = int(teacher["uid"])
    row = db.execute("SELECT school_id FROM teacher_profiles WHERE id=? LIMIT 1", (teacher_id,)).fetchone()
    value = (row["school_id"] if row else None) or teacher.get("school_id")
    try:
        return int(value) if value else None
    except Exception:
        return None


def _teacher_can_manage_school_bank(db, teacher: dict[str, Any]) -> bool:
    """Every teacher bound to a school writes to that school's shared bank."""
    return _teacher_school_id(db, teacher) is not None


def _teacher_student_ids(db, teacher_id: int) -> list[int]:
    return [
        int(row["student_id"])
        for row in db.execute(
            """
            SELECT DISTINCT scb.student_id
            FROM teacher_class_roles tcr
            JOIN student_class_bindings scb
              ON scb.class_id=tcr.class_id AND scb.status='active'
            WHERE tcr.teacher_id=?
            ORDER BY scb.student_id
            """,
            (teacher_id,),
        ).fetchall()
    ]


def _teacher_class_ids(db, teacher_id: int) -> list[int]:
    return [
        int(row["class_id"])
        for row in db.execute(
            "SELECT DISTINCT class_id FROM teacher_class_roles WHERE teacher_id=? ORDER BY class_id",
            (teacher_id,),
        ).fetchall()
    ]


def _requested_school_matches_bound_school(school_id: int | None) -> bool:
    requested = str(request.args.get("school_id") or "").strip()
    if not requested:
        return True
    try:
        return int(requested) == int(school_id or 0)
    except Exception:
        return False


def _node_visible_sql(teacher_id: int, school_id: int | None) -> tuple[str, list[Any]]:
    del teacher_id
    sql = """
        status='active'
        AND (
            (bank_scope='school' AND owner_type='school' AND owner_id=?)
            OR (bank_scope='system' AND content_type='source_category_folder')
        )
    """
    return sql, [school_id or -1]


def _node_payload(row) -> dict[str, Any]:
    data = dict(row)
    data["source_category_label"] = SOURCE_LABELS.get(data.get("source_category") or "", data.get("source_label") or "未标注")
    data["bank_scope_label"] = BANK_SCOPE_LABELS.get(data.get("bank_scope") or "", data.get("bank_scope") or "")
    data["inherited_from_school"] = data.get("bank_scope") == "school"
    if data.get("bank_scope") == "student":
        if data.get("source_category") == "ai_generated":
            data["student_content_origin"] = "ai_generated"
        else:
            data["student_content_origin"] = "teacher_distributed" if data.get("distributed_by_teacher") else "student_upload"
    data["child_count"] = int(data.get("child_count") or 0)
    return data


def _student_node_practice_map(
    db,
    student_id: int,
    node_uids: list[str],
) -> dict[str, dict[str, Any]]:
    """Aggregate completion from every node through its descendant materials."""
    roots = [str(uid or "").strip() for uid in node_uids if str(uid or "").strip()]
    if not roots:
        return {}
    ensure_student_paper_practice_table(db)
    ensure_student_material_completion_table(db)
    placeholders = ",".join("?" for _ in roots)
    rows = db.execute(
        f"""
        WITH RECURSIVE descendants(root_uid, node_uid) AS (
            SELECT node_uid, node_uid
            FROM question_bank_resource_nodes
            WHERE node_uid IN ({placeholders}) AND status='active'
            UNION ALL
            SELECT d.root_uid, child.node_uid
            FROM descendants d
            JOIN question_bank_resource_nodes child
              ON child.parent_node_uid=d.node_uid AND child.status='active'
        ), materials AS (
            SELECT d.root_uid,
                   n.node_kind,
                   CASE
                     WHEN n.resource_table='question_bank_papers'
                       THEN CAST(n.resource_id AS TEXT)
                     WHEN n.resource_table='learning_practice_books'
                       THEN 'book-' || CAST(n.resource_id AS TEXT)
                     ELSE ''
                   END AS paper_id
            FROM descendants d
            JOIN question_bank_resource_nodes n
              ON n.node_uid=d.node_uid AND n.status='active'
        )
        SELECT m.root_uid,
               COALESCE(SUM(p.practice_count), 0) AS practice_count,
               MAX(p.last_practiced_at) AS last_practiced_at,
               COALESCE(SUM(CASE WHEN m.node_kind='file' THEN 1 ELSE 0 END), 0) AS file_count,
               COALESCE(SUM(CASE WHEN m.node_kind='file' AND COALESCE(c.is_complete, 0)=1 THEN 1 ELSE 0 END), 0) AS completed_file_count,
               COALESCE(SUM(CASE WHEN m.node_kind='file' THEN COALESCE(c.current_item_count, 0) ELSE 0 END), 0) AS current_item_count,
               COALESCE(SUM(CASE WHEN m.node_kind='file' THEN COALESCE(c.judged_item_count, 0) ELSE 0 END), 0) AS judged_item_count
        FROM materials m
        LEFT JOIN learning_student_paper_practice_records p
          ON p.student_id=? AND p.paper_id=m.paper_id
        LEFT JOIN learning_student_material_completion c
          ON c.student_id=? AND c.paper_id=m.paper_id
        GROUP BY m.root_uid
        """,
        (*roots, student_id, student_id),
    ).fetchall()
    return {
        str(row["root_uid"]): {
            "has_practiced": int(row["file_count"] or 0) > 0
            and int(row["file_count"] or 0) == int(row["completed_file_count"] or 0),
            "practice_count": int(row["practice_count"] or 0),
            "practice_file_count": int(row["completed_file_count"] or 0),
            "total_file_count": int(row["file_count"] or 0),
            "current_item_count": int(row["current_item_count"] or 0),
            "judged_item_count": int(row["judged_item_count"] or 0),
            "unjudged_item_count": max(
                int(row["current_item_count"] or 0)
                - int(row["judged_item_count"] or 0),
                0,
            ),
            "last_practiced_at": str(row["last_practiced_at"] or ""),
        }
        for row in rows
    }


def _fetch_node(db, node_uid: str):
    return db.execute(
        """
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
               EXISTS(
                   SELECT 1 FROM question_bank_resource_copy_events e
                   WHERE e.target_node_uid=n.node_uid AND e.copied_by_type='teacher'
               ) AS distributed_by_teacher
        FROM question_bank_resource_nodes n
        WHERE n.node_uid=? AND n.status='active'
        LIMIT 1
        """,
        (node_uid,),
    ).fetchone()


def _paper_assets_base(paper) -> str:
    json_path = str((paper["json_path"] if paper and "json_path" in paper.keys() else "") or "").replace("\\", "/").strip()
    if not json_path:
        return ""
    folder = json_path.rsplit("/", 1)[0] if "/" in json_path else ""
    return f"/static/qb/{folder}/" if folder else "/static/qb/"


def _paper_page_json_path(paper) -> Path | None:
    json_path = str((paper["json_path"] if paper and "json_path" in paper.keys() else "") or "").replace("\\", "/").strip()
    if not json_path:
        return None
    try:
        from app.routes.questions import QB_ROOT
    except Exception:
        QB_ROOT = Path(__file__).resolve().parents[3] / "data" / "question_bank"

    library_root = Path(__file__).resolve().parents[4]
    roots: list[Path] = [
        Path(QB_ROOT),
        # 题库节点已经经过教师/学生权限校验，具体资产又被限制在当前
        # paper.json/page.json 所在目录内，因此工作区内所有资料均默认
        # 使用本地文件，不再按“精品专辑/学校试卷/上传资料”分别判断。
        library_root,
        library_root / "精品专辑",
        library_root / "专辑库",
        # 学校试卷与精品专辑使用同一套标准题块结构（paper.json/page.json）。
        # 将其纳入本地可信资源根，答案图、解析图和题干图统一走节点资产路由，
        # 避免被错误改写为未上传的对象存储地址。
        library_root / "学校试卷",
        library_root / "高考真题",
        library_root / "章节练习",
    ]

    def _under_allowed_roots(path: Path) -> bool:
        try:
            resolved = path.resolve()
        except Exception:
            return False
        for root in roots:
            try:
                allowed = root.resolve()
            except Exception:
                continue
            if resolved == allowed or allowed in resolved.parents:
                return True
        return False

    candidates: list[Path] = []
    raw_path = Path(json_path)
    if raw_path.is_absolute() and _under_allowed_roots(raw_path):
        candidates.append(raw_path)
    for root in roots:
        candidates.append(root / json_path)
    hierarchy_parts = _premium_hierarchy_parts(json_path)
    if hierarchy_parts:
        candidates.append(library_root / "精品专辑" / Path(*hierarchy_parts))
        candidates.append(library_root / "专辑库" / Path(*hierarchy_parts))

    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            continue
        if not _under_allowed_roots(resolved):
            continue
        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)
        if resolved.exists() and resolved.is_file():
            return resolved
    return None


def _staging_payload_from_uri(db, payload_uri: str, assets_base: str) -> dict[str, Any]:
    uri = str(payload_uri or "")
    if not uri.startswith("staging://"):
        return {}
    parts = uri[len("staging://"):].split("/", 1)
    if len(parts) != 2:
        return {}
    row = db.execute(
        """
        SELECT tmp_qid, source_qid, formal_qid, normalized_text, payload_json
        FROM question_bank_upload_staging_items
        WHERE upload_id=? AND tmp_qid=?
        LIMIT 1
        """,
        (parts[0], parts[1]),
    ).fetchone()
    if not row:
        return {}
    try:
        payload = json.loads(row["payload_json"] or "{}")
    except Exception:
        payload = {}
    content = payload.get("content") if isinstance(payload.get("content"), dict) else {}
    answer = payload.get("answer") if isinstance(payload.get("answer"), dict) else {}
    raw = payload.get("raw_record") if isinstance(payload.get("raw_record"), dict) else {}
    source_path = str(payload.get("source_path") or payload.get("page_json") or "")
    base = assets_base
    if not base and source_path:
        source_path = source_path.replace("\\", "/")
        marker = "/data/question_bank/"
        if marker in source_path:
            rel = source_path.split(marker, 1)[1]
            folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
            base = f"/static/qb/{folder}/" if folder else "/static/qb/"
    return {
        "qid": row["formal_qid"] or row["source_qid"] or row["tmp_qid"],
        "stem": content.get("stem_text") or raw.get("stem_text") or row["normalized_text"] or "",
        "stem_html": content.get("stem_html") or raw.get("stem_html") or content.get("stem_text") or row["normalized_text"] or "",
        "options": content.get("options") or raw.get("options") or [],
        "answer": answer.get("answer") or answer.get("answer_text") or raw.get("answer") or "",
        "answer_html": answer.get("answer_html") or raw.get("answer_html") or answer.get("answer") or answer.get("answer_text") or "",
        "analysis": answer.get("analysis") or raw.get("analysis") or "",
        "analysis_html": answer.get("analysis_html") or raw.get("analysis_html") or answer.get("analysis") or "",
        "images_map": content.get("images_map") or raw.get("images_map") or {},
        "images_index": content.get("images_index") or raw.get("images_index") or [],
        "question_images": content.get("question_images") or raw.get("question_images") or [],
        "answer_images": answer.get("answer_images") or raw.get("answer_images") or [],
        "answer_inline_images": answer.get("answer_inline_images") or raw.get("answer_inline_images") or [],
        "assets_base": base,
    }


def _question_preview_payload(db, row, paper_id: str, assets_base: str) -> dict[str, Any]:
    qid = str(row["formal_qid"] or row["qid"] or "").strip()
    payload: dict[str, Any] = {}
    try:
        from app.routes.questions import build_question_payload
        payload = build_question_payload(qid, paper_id=paper_id) or {}
    except Exception:
        payload = {}
    staging = _staging_payload_from_uri(db, row["formal_payload_uri"] or "", assets_base)
    merged = dict(staging)
    merged.update({key: value for key, value in payload.items() if value not in (None, "", [])})
    merged.update(
        {
            "qid": qid or staging.get("qid") or "",
            "question_no": row["question_no"] or row["question_order"] or "",
            "question_type": row["question_type"] or "",
            "section": row["section"] or "",
            "score": row["score"],
            "assets_base": merged.get("assets_base") or assets_base,
        }
    )
    return _normalize_preview_answer_assets(merged, assets_base)


def _asset_rel_path(value: Any) -> str:
    raw = html.unescape(str(value or "")).replace("\\", "/").strip()
    if not raw:
        return ""
    path = raw.split("?", 1)[0].split("#", 1)[0]
    if not re.search(r"\.(?:png|jpe?g|gif|webp|svg)$", path, flags=re.IGNORECASE):
        return ""
    if re.match(r"^(?:https?:|data:|file:|//)", raw, flags=re.IGNORECASE):
        return ""
    if raw.startswith("/api/") or raw.startswith("/static/"):
        return ""
    return raw


def _collect_preview_asset_replacements(value: Any, replacements: dict[str, str]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_preview_asset_replacements(item, replacements)
        return
    if not isinstance(value, dict):
        return

    path = (
        _asset_rel_path(value.get("path"))
        or _asset_rel_path(value.get("local_path"))
        or _asset_rel_path(value.get("relative_path"))
    )
    if path:
        for key in (
            "src",
            "url",
            "original_src",
            "origin_src",
            "source_src",
            "remote_src",
            "source_url",
            "original_url",
            "remote_url",
            "data_src",
            "data_original",
            "data_lazy_src",
            "data_actualsrc",
        ):
            src = str(value.get(key) or "").strip()
            if not src:
                continue
            decoded = html.unescape(src)
            for candidate in {src, decoded, html.escape(src, quote=True), html.escape(decoded, quote=True), src.replace("&", "&amp;"), decoded.replace("&", "&amp;")}:
                if candidate:
                    replacements[candidate] = path

    for child in value.values():
        _collect_preview_asset_replacements(child, replacements)


def _apply_preview_asset_replacements(raw_html: str, records: list[dict[str, Any]]) -> str:
    replacements: dict[str, str] = {}
    _collect_preview_asset_replacements(records, replacements)
    if not replacements or "<img" not in raw_html.lower():
        return raw_html

    def rewrite_img_tag(match: re.Match) -> str:
        tag = match.group(0)

        def read_attr(name: str) -> str:
            attr_match = re.search(rf"\s{name}\s*=\s*([\"'])(.*?)\1", tag, flags=re.IGNORECASE)
            return html.unescape(attr_match.group(2)).strip() if attr_match else ""

        mapped_path = ""
        for attr_name in (
            "data-original-src",
            "data-origin-src",
            "data-source-src",
            "data-src",
            "data-original",
            "data-lazy-src",
            "data-actualsrc",
            "src",
        ):
            source = read_attr(attr_name)
            if not source:
                continue
            mapped_path = replacements.get(source) or replacements.get(html.escape(source, quote=True)) or ""
            if mapped_path:
                break
        if not mapped_path:
            return tag

        escaped_path = html.escape(mapped_path, quote=True)
        if re.search(r"\ssrc\s*=", tag, flags=re.IGNORECASE):
            return re.sub(
                r"(\s)src\s*=\s*([\"'])(.*?)\2",
                lambda src_match: f"{src_match.group(1)}src={src_match.group(2)}{escaped_path}{src_match.group(2)}",
                tag,
                count=1,
                flags=re.IGNORECASE,
            )
        return re.sub(r"<img\b", f'<img src="{escaped_path}"', tag, count=1, flags=re.IGNORECASE)

    return re.sub(r"<img\b[^>]*>", rewrite_img_tag, raw_html, flags=re.IGNORECASE)


def _collect_preview_recorded_dimensions(value: Any, dimensions: dict[str, tuple[int, int]]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_preview_recorded_dimensions(item, dimensions)
        return
    if not isinstance(value, dict):
        return

    path = (
        _asset_rel_path(value.get("path"))
        or _asset_rel_path(value.get("local_path"))
        or _asset_rel_path(value.get("relative_path"))
    )
    image_type = str(value.get("type") or value.get("image_type") or "").lower()
    pixel = value.get("pixel") if isinstance(value.get("pixel"), dict) else {}
    css_size = pixel.get("css") if isinstance(pixel.get("css"), dict) else {}

    def positive_int(raw: Any) -> int:
        try:
            number = int(round(float(raw)))
            return number if number > 0 else 0
        except (TypeError, ValueError):
            return 0

    width = positive_int(css_size.get("w") or css_size.get("width"))
    height = positive_int(css_size.get("h") or css_size.get("height"))
    is_question_asset = bool(
        path and re.search(r"(?:^|/)(?:question_images|options_images)/", path.replace("\\", "/"), flags=re.IGNORECASE)
    )
    if path and is_question_asset and image_type != "formula" and width and height:
        dimensions[path.replace("\\", "/")] = (width, height)

    for child in value.values():
        _collect_preview_recorded_dimensions(child, dimensions)


def _apply_preview_recorded_dimensions(raw_html: str, sources: Any) -> str:
    dimensions: dict[str, tuple[int, int]] = {}
    _collect_preview_recorded_dimensions(sources, dimensions)
    if not raw_html or not dimensions or "<img" not in raw_html.lower():
        return raw_html

    def rewrite_img_tag(match: re.Match) -> str:
        tag = match.group(0)
        src_match = re.search(r"\ssrc\s*=\s*([\"'])(.*?)\1", tag, flags=re.IGNORECASE)
        if not src_match:
            return tag
        raw_src = html.unescape(src_match.group(2)).replace("\\", "/").split("?", 1)[0]
        path_match = re.search(
            r"((?:page_images|question_images|options_images)/[^\"'<>\s?#]+)",
            raw_src,
            flags=re.IGNORECASE,
        )
        path = path_match.group(1) if path_match else raw_src
        size = dimensions.get(path)
        if not size:
            return tag
        width, height = size
        next_tag = re.sub(r"\s(?:width|height)\s*=\s*([\"']).*?\1", "", tag, flags=re.IGNORECASE)
        next_tag = re.sub(r"\s(?:width|height)\s*=\s*[^\s>]+", "", next_tag, flags=re.IGNORECASE)
        recorded_style = (
            f"width:{width}px !important;height:{height}px !important;"
            "max-width:none !important;max-height:none !important;"
        )
        if re.search(r"\sstyle\s*=", next_tag, flags=re.IGNORECASE):
            next_tag = re.sub(
                r"(\sstyle\s*=\s*)([\"'])(.*?)\2",
                lambda style_match: (
                    f"{style_match.group(1)}{style_match.group(2)}"
                    f"{style_match.group(3).rstrip(';')};{recorded_style}"
                    f"{style_match.group(2)}"
                ),
                next_tag,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            next_tag = re.sub(
                r"<img\b",
                f'<img style="{recorded_style}"',
                next_tag,
                count=1,
                flags=re.IGNORECASE,
            )
        return re.sub(
            r"<img\b",
            f'<img width="{width}" height="{height}" data-recorded-width="{width}" data-recorded-height="{height}"',
            next_tag,
            count=1,
            flags=re.IGNORECASE,
        )

    return re.sub(r"<img\b[^>]*>", rewrite_img_tag, raw_html, flags=re.IGNORECASE)


def _preview_asset_image_type(*values: str) -> str:
    joined = " ".join(str(value or "").replace("\\", "/") for value in values)
    if re.search(
        r"(?:^|/)(?:question_images|options_images|page_images)/formula(?:/|$)|(?:^|/)formula(?:/|$)|_formula_",
        joined,
        flags=re.IGNORECASE,
    ):
        return "formula"
    if re.search(r"(?:^|/)answer_images(?:/|$)|(?:^|/)answer_line_image(?:/|$)|(?:^|/)answer_inline_images(?:/|$)|_ans_", joined, flags=re.IGNORECASE):
        return "answer"
    if re.search(r"(?:^|/)(?:question_images|options_images)(?:/|$)|(?:^|/)page_images/image(?:/|$)", joined, flags=re.IGNORECASE):
        return "question"
    return ""


def _preview_asset_url(asset_path: str, assets_base: str, token: str = "") -> str:
    raw = html.unescape(str(asset_path or "")).replace("\\", "/").strip()
    if not raw:
        return raw
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    if re.match(r"^data:", raw, flags=re.IGNORECASE):
        return raw
    asset_match = re.search(
        r"(?:^|/)((?:question_images|options_images|answer_images|answer_line_image|answer_inline_images|explanation_images)/[^\"'<>\s?#]+|page_images/(?:image|formula)/[^\"'<>\s?#]+)",
        raw,
        flags=re.IGNORECASE,
    )
    if re.match(r"^(?:https?:|file:)", raw, flags=re.IGNORECASE) or raw.startswith("//"):
        if asset_match:
            raw = asset_match.group(1)
        else:
            return raw
    if raw.startswith("//"):
        return raw
    if raw.startswith("/api/"):
        url = request.host_url.rstrip("/") + raw
    elif raw.startswith("/"):
        url = request.host_url.rstrip("/") + raw
    else:
        base = str(assets_base or "").replace("\\", "/").strip()
        if not base:
            return raw
        if base.startswith("/"):
            base = request.host_url.rstrip("/") + base
        if not base.endswith("/"):
            base += "/"
        while raw.startswith("../"):
            base = re.sub(r"/[^/]+/$", "/", base)
            raw = raw[3:]
        if raw.startswith("./"):
            raw = raw[2:]
        url = base + quote(raw, safe="/._-~")
    if raw.lower().endswith(".svg") and "/api/school/question-bank/" in url and "asset_v=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}asset_v=formula-svg-v2"
    if token and "/api/school/question-bank/" in url and "teacher_token=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urlencode({'teacher_token': token})}"
    return url


def _collect_preview_placeholder_replacements(value: Any, replacements: dict[str, str]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_preview_placeholder_replacements(item, replacements)
        return
    if not isinstance(value, dict):
        return

    image_maps = (
        value.get("images_map"),
        value.get("imagesMap"),
        value.get("question_images"),
    )
    for images_map in image_maps:
        if not isinstance(images_map, dict):
            continue
        for key, path_value in images_map.items():
            raw_key = str(key or "").strip()
            path = _asset_rel_path(path_value) or html.unescape(str(path_value or "")).replace("\\", "/").strip()
            if not raw_key or not path:
                continue
            replacements[raw_key] = path
            if raw_key.startswith("[[") and raw_key.endswith("]]"):
                inner_key = raw_key[2:-2].strip()
                if inner_key:
                    replacements[inner_key] = path
            else:
                replacements[f"[[{raw_key}]]"] = path

    for child in value.values():
        _collect_preview_placeholder_replacements(child, replacements)


def _replace_preview_placeholders(raw_html: str, source: Any, assets_base: str) -> str:
    if not raw_html or "[[" not in raw_html:
        return raw_html

    replacements: dict[str, str] = {}
    _collect_preview_placeholder_replacements(source, replacements)
    if not replacements:
        return raw_html

    token = _current_request_token()

    def image_tag(path: str) -> str:
        src = _preview_asset_url(path, assets_base, token)
        image_type = _preview_asset_image_type(path, src)
        type_attr = f' data-image-type="{image_type}"' if image_type else ""
        return f'<img{type_attr} src="{html.escape(src, quote=True)}" alt="">'

    def replace_placeholder_img(match: re.Match) -> str:
        tag = match.group(0)
        src_match = re.search(r"\ssrc\s*=\s*([\"'])(.*?)\1", tag, flags=re.IGNORECASE)
        if not src_match:
            return tag
        raw_src = html.unescape(src_match.group(2)).strip()
        path = replacements.get(raw_src) or replacements.get(f"[[{raw_src}]]")
        return image_tag(path) if path else tag

    raw_html = re.sub(r"<img\b[^>]*>", replace_placeholder_img, raw_html, flags=re.IGNORECASE)
    for placeholder, path in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        if not placeholder or not path:
            continue
        tag = image_tag(path)
        variants = {
            placeholder,
            html.escape(placeholder),
            placeholder.replace("[", "&#91;").replace("]", "&#93;"),
        }
        for variant in variants:
            if variant:
                raw_html = raw_html.replace(variant, tag)
    return raw_html


def _preview_question_id(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    for key in ("qid", "question_id", "questionId", "id"):
        candidate = str(value.get(key) or "").strip()
        if candidate:
            return candidate
    return ""


_PREVIEW_DIV_TAG_RE = re.compile(r"</?div\b[^>]*>", flags=re.IGNORECASE)
_PREVIEW_QUESTION_CLASS_RE = re.compile(
    r"\sclass\s*=\s*([\"'])(?:(?!\1).)*\btk-quest-item\b(?:(?!\1).)*\1",
    flags=re.IGNORECASE,
)
_PREVIEW_QID_ATTR_RE = re.compile(
    r"\s(?:questionid|data-question-id|data-qid)\s*=\s*([\"'])(.*?)\1",
    flags=re.IGNORECASE,
)


def _preview_question_blocks(raw_html: str) -> list[tuple[str, int, int]]:
    """Use the preview's balanced-div scanner to locate exact question blocks."""
    blocks: list[tuple[str, int, int]] = []
    block_start = -1
    block_depth = 0
    block_qid = ""
    for match in _PREVIEW_DIV_TAG_RE.finditer(str(raw_html or "")):
        tag = match.group(0)
        is_closing = tag.startswith("</")
        is_self_closing = tag.rstrip().endswith("/>")
        if block_start < 0:
            if is_closing or not _PREVIEW_QUESTION_CLASS_RE.search(tag):
                continue
            qid_match = _PREVIEW_QID_ATTR_RE.search(tag)
            block_qid = html.unescape(qid_match.group(2)).strip() if qid_match else ""
            if not block_qid:
                continue
            block_start = match.start()
            block_depth = 0 if is_self_closing else 1
            if is_self_closing:
                blocks.append((block_qid, block_start, match.end()))
                block_start = -1
                block_qid = ""
            continue
        if is_closing:
            block_depth -= 1
        elif not is_self_closing:
            block_depth += 1
        if block_depth == 0:
            blocks.append((block_qid, block_start, match.end()))
            block_start = -1
            block_qid = ""
    return blocks


def _preview_knowledge_tags_by_qid(raw_html: str) -> dict[str, list[str]]:
    """Extract each question's knowledge names from its already-parsed preview block."""
    result: dict[str, list[str]] = {}
    anchor_re = re.compile(
        r"<a\b(?P<attrs>[^>]*\bclass\s*=\s*([\"'])[^\"']*\bknowledge-name\b[^\"']*\2[^>]*)>"
        r"(?P<body>[\s\S]*?)</a>",
        flags=re.IGNORECASE,
    )
    cname_re = re.compile(r"\scname\s*=\s*([\"'])(.*?)\1", flags=re.IGNORECASE)
    for qid, start, end in _preview_question_blocks(raw_html):
        tags: list[str] = []
        for match in anchor_re.finditer(raw_html[start:end]):
            cname_match = cname_re.search(match.group("attrs") or "")
            raw_name = cname_match.group(2) if cname_match else re.sub(r"<[^>]+>", "", match.group("body") or "")
            name = re.sub(r"\s+", " ", html.unescape(raw_name)).strip()
            if name and name not in tags:
                tags.append(name)
        if tags:
            result[qid] = tags
    return result


def _apply_preview_placeholder_replacements(
    raw_html: str,
    page_data: dict[str, Any],
    records: list[dict[str, Any]],
    assets_base: str,
) -> str:
    """Resolve repeated placeholders inside the question record that owns them."""
    if not raw_html:
        return raw_html

    record_by_qid = {
        qid: record
        for record in records
        if isinstance(record, dict) and (qid := _preview_question_id(record))
    }
    output: list[str] = []
    cursor = 0
    for qid, block_start, block_end in _preview_question_blocks(raw_html):
        block_record = record_by_qid.get(qid)
        if not block_record:
            continue
        output.append(raw_html[cursor:block_start])
        output.append(
            _apply_preview_recorded_dimensions(
                _replace_preview_placeholders(
                    _apply_preview_asset_replacements(
                        raw_html[block_start:block_end],
                        [block_record],
                    ),
                    block_record,
                    assets_base,
                ),
                [block_record],
            )
        )
        cursor = block_end

    if output:
        output.append(raw_html[cursor:])
        raw_html = "".join(output)

    page_image_maps = {
        key: page_data.get(key)
        for key in ("images_map", "imagesMap", "question_images")
        if isinstance(page_data.get(key), dict)
    }
    return _replace_preview_placeholders(raw_html, page_image_maps, assets_base)


def _normalize_preview_page_html_assets(raw_html: str, assets_base: str) -> str:
    if not raw_html or not assets_base or "<img" not in raw_html.lower():
        return raw_html
    token = _current_request_token()

    def rewrite_img_tag(match: re.Match) -> str:
        tag = match.group(0)
        image_type = ""
        resolved_src = ""

        def read_attr(name: str) -> str:
            attr_match = re.search(rf"\s{name}\s*=\s*([\"'])(.*?)\1", tag, flags=re.IGNORECASE)
            return html.unescape(attr_match.group(2)).strip() if attr_match else ""

        def rewrite_src(src_match: re.Match) -> str:
            nonlocal image_type, resolved_src
            prefix, quote_char, src = src_match.group(1), src_match.group(2), src_match.group(3)
            next_src = _preview_asset_url(src, assets_base, token)
            resolved_src = next_src
            image_type = _preview_asset_image_type(src, next_src)
            return f"{prefix}src={quote_char}{html.escape(next_src, quote=True)}{quote_char}"

        next_tag = re.sub(r"(\s)src\s*=\s*([\"'])(.*?)\2", rewrite_src, tag, count=1, flags=re.IGNORECASE)
        if not resolved_src:
            lazy_src = (
                read_attr("data-src")
                or read_attr("data-original")
                or read_attr("data-lazy-src")
                or read_attr("data-actualsrc")
                or read_attr("data-original-src")
                or read_attr("data-origin-src")
            )
            if lazy_src:
                resolved_src = _preview_asset_url(lazy_src, assets_base, token)
                image_type = _preview_asset_image_type(lazy_src, resolved_src)
                if re.search(r"\ssrc\s*=", next_tag, flags=re.IGNORECASE):
                    next_tag = re.sub(
                        r"(\s)src\s*=\s*([\"'])(.*?)\2",
                        lambda m: f"{m.group(1)}src={m.group(2)}{html.escape(resolved_src, quote=True)}{m.group(2)}",
                        next_tag,
                        count=1,
                        flags=re.IGNORECASE,
                    )
                else:
                    next_tag = re.sub(r"<img\b", f'<img src="{html.escape(resolved_src, quote=True)}"', next_tag, count=1, flags=re.IGNORECASE)
        next_tag = re.sub(r"\ssrcset\s*=\s*([\"']).*?\1", "", next_tag, flags=re.IGNORECASE)
        if image_type and not re.search(r"\sdata-image-type\s*=", next_tag, flags=re.IGNORECASE):
            next_tag = re.sub(r"<img\b", f'<img data-image-type="{image_type}"', next_tag, count=1, flags=re.IGNORECASE)
        return next_tag

    return re.sub(r"<img\b[^>]*>", rewrite_img_tag, raw_html, flags=re.IGNORECASE)


def _normalize_preview_answer_assets(
    record: dict[str, Any],
    assets_base: str,
    inherited_sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Force every answer/analysis image in question-bank previews onto local asset routes."""
    next_record = dict(record)
    sources = [next_record, *(inherited_sources or [])]
    for field in ("answer", "answer_html", "analysis", "analysis_html"):
        raw_html = str(next_record.get(field) or "")
        if not raw_html or "<img" not in raw_html.lower():
            continue
        replaced = _apply_preview_asset_replacements(raw_html, sources)
        next_record[field] = _normalize_preview_page_html_assets(replaced, assets_base)

    sub_questions = next_record.get("sub_questions")
    if isinstance(sub_questions, list):
        next_record["sub_questions"] = [
            _normalize_preview_answer_assets(sub, assets_base, sources)
            if isinstance(sub, dict)
            else sub
            for sub in sub_questions
        ]
    return next_record


def _paper_formal_qids_by_question_no(db, paper_id: str) -> dict[str, str]:
    if not paper_id:
        return {}
    rows = db.execute(
        """
        SELECT pq.question_no, pq.question_order, q.qid AS formal_qid
        FROM question_bank_paper_questions pq
        LEFT JOIN question_bank_questions q ON q.id=pq.question_id
        WHERE pq.paper_id=?
        ORDER BY COALESCE(pq.question_order, 999999), pq.question_no, pq.question_id
        """,
        (paper_id,),
    ).fetchall()
    out: dict[str, str] = {}
    for index, row in enumerate(rows, start=1):
        formal_qid = str(row["formal_qid"] or "").strip()
        if not formal_qid:
            continue
        question_no = str(row["question_no"] or "").strip()
        if question_no:
            out[question_no] = formal_qid
        out.setdefault(str(index), formal_qid)
        if row["question_order"] is not None:
            out.setdefault(str(row["question_order"]), formal_qid)
    return out


def _retarget_mistake_item_to_formal_qid(item: dict[str, Any], formal_qid: str) -> dict[str, Any]:
    next_item = dict(item)
    label = str(
        next_item.get("label")
        or next_item.get("question_no")
        or ""
    ).strip()
    item_type = str(next_item.get("item_type") or "").strip()
    old_key = str(next_item.get("item_key") or next_item.get("key") or "").strip()
    if not label and "#" in old_key:
        label = old_key.split("#", 1)[1].strip()

    key = f"{formal_qid}#{label}" if (label and (item_type == "sub_question" or "#" in old_key)) else formal_qid
    next_item.update({
        "qid": formal_qid,
        "parent_qid": formal_qid,
        "key": key,
        "item_key": key,
    })
    if next_item.get("parent_key"):
        next_item["parent_key"] = formal_qid
    return next_item


def _retarget_structured_questions_to_formal_qids(
    db,
    paper_id: str,
    questions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_no = _paper_formal_qids_by_question_no(db, paper_id)
    if not by_no:
        return questions
    normalized: list[dict[str, Any]] = []
    for index, question in enumerate(questions, start=1):
        question_no = str(
            question.get("question_no")
            or question.get("qno")
            or question.get("index")
            or index
        ).strip()
        formal_qid = by_no.get(question_no) or by_no.get(str(index))
        if not formal_qid:
            normalized.append(question)
            continue
        next_question = dict(question)
        old_qid = str(next_question.get("qid") or "").strip()
        if old_qid and old_qid != formal_qid:
            next_question["source_qid"] = old_qid
        next_question["qid"] = formal_qid
        next_question["mistake_items"] = [
            _retarget_mistake_item_to_formal_qid(item, formal_qid)
            for item in (next_question.get("mistake_items") or [])
            if isinstance(item, dict)
        ]
        normalized.append(next_question)
    return normalized


def _paper_page_payload(db, paper, assets_base: str = "") -> dict[str, Any]:
    page_path = _paper_page_json_path(paper)
    if not page_path:
        return {}
    try:
        with page_path.open("r", encoding="utf-8") as f:
            page_data = json.load(f)
    except Exception:
        return {}
    if not isinstance(page_data, dict):
        return {}
    records = page_data.get("records") if isinstance(page_data.get("records"), list) else []
    raw_html = (
        page_data.get("display_content_html")
        or page_data.get("content_html")
        or page_data.get("html")
        or page_data.get("raw_content_html")
        or ""
    )
    structured_questions: list[dict[str, Any]] = []
    if records:
        try:
            from app.services.real_paper.question_builder import _adapt_record

            paper_id = str(paper["paper_id"] or "")
            subject = str(paper["subject_name"] or "")
            knowledge_by_qid = _preview_knowledge_tags_by_qid(raw_html) if isinstance(raw_html, str) else {}
            structured_questions = [
                _adapt_record(
                    {
                        **record,
                        "knowledge_tags": record.get("knowledge_tags")
                        or knowledge_by_qid.get(_preview_question_id(record), []),
                    },
                    paper_id,
                    assets_base,
                    subject,
                )
                for record in records
                if isinstance(record, dict)
            ]
            structured_questions = _retarget_structured_questions_to_formal_qids(
                db,
                str(paper["paper_id"] or ""),
                structured_questions,
            )
        except Exception:
            current_app.logger.exception("adapt question-bank page records failed")
    page_asset_source = {
        key: value
        for key, value in page_data.items()
        if key not in {"records", "legacy_records"}
    }
    if isinstance(raw_html, str):
        raw_html = _apply_preview_asset_replacements(raw_html, [page_asset_source])
        raw_html = _apply_preview_recorded_dimensions(raw_html, [page_asset_source])
        raw_html = _apply_preview_placeholder_replacements(raw_html, page_data, records, assets_base)
    if isinstance(raw_html, str):
        raw_html = _normalize_preview_page_html_assets(raw_html, assets_base)
    payload = {
        "page_title": page_data.get("title") or page_data.get("paper_title") or "",
        "page_html": raw_html if isinstance(raw_html, str) else "",
        "page_record_count": len(records),
    }
    payload["original_files"] = [
        {"name": str(item.get("name") or "原文件"),
         "url": assets_base + quote(str(item.get("path") or ""), safe="/")}
        for item in page_data.get("original_files", [])
        if isinstance(item, dict) and item.get("path")
    ]
    if structured_questions:
        payload["questions"] = structured_questions
        payload["mistake_items"] = [
            item
            for question in structured_questions
            for item in (question.get("mistake_items") or [])
            if isinstance(item, dict)
        ]
    return payload


def _preview_assets_base(node_uid: str, paper) -> str:
    if _paper_page_json_path(paper):
        return f"/api/school/question-bank/nodes/{node_uid}/assets/"
    return _paper_assets_base(paper)


def _can_target_scope(db, teacher: dict[str, Any], scope: str) -> bool:
    return scope == "school" and _teacher_can_manage_school_bank(db, teacher)


def _requested_bank_scopes(db, teacher: dict[str, Any]) -> list[str]:
    del db, teacher
    return ["school"]


def _physical_bank_scopes(scopes: list[str]) -> list[str]:
    del scopes
    return ["school"]


def _append_scope_filter(filters: list[str], params: list[Any], scopes: list[str], alias: str = "n") -> None:
    placeholders = ",".join("?" for _ in scopes)
    filters.append(
        f"({alias}.bank_scope IN ({placeholders}) "
        f"OR {alias}.content_type='source_category_folder')"
    )
    params.extend(scopes)


def _requested_subject_id() -> int | None:
    raw = str(request.args.get("subject_id") or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _prepare_subject_node_filter(db, subject_id: int | None) -> None:
    """Build one request-local set containing matching papers and ancestors."""
    if not subject_id:
        return
    db.execute(
        "CREATE TEMP TABLE IF NOT EXISTS temp_qb_subject_nodes (node_uid TEXT PRIMARY KEY) WITHOUT ROWID"
    )
    db.execute("DELETE FROM temp_qb_subject_nodes")
    db.execute(
        """
        WITH RECURSIVE subject_nodes(node_uid, parent_node_uid) AS (
            SELECT n.node_uid, n.parent_node_uid
            FROM question_bank_resource_nodes n
            JOIN question_bank_papers p
              ON n.resource_table='question_bank_papers' AND p.paper_id=n.resource_id
            WHERE n.status='active' AND p.subject_id=?
            UNION
            SELECT parent.node_uid, parent.parent_node_uid
            FROM question_bank_resource_nodes parent
            JOIN subject_nodes child ON child.parent_node_uid=parent.node_uid
            WHERE parent.status='active'
        )
        INSERT OR IGNORE INTO temp_qb_subject_nodes (node_uid)
        SELECT node_uid FROM subject_nodes
        """,
        (int(subject_id),),
    )


def _append_subject_filter(
    filters: list[str],
    params: list[Any],
    subject_id: int | None,
    *,
    alias: str = "n",
) -> None:
    """Keep papers for one subject and folders that contain such papers."""
    if not subject_id:
        return
    filters.append(
        f"({alias}.content_type='source_category_folder' "
        f"OR {alias}.node_uid IN (SELECT node_uid FROM temp_qb_subject_nodes))"
    )


def _visible_direct_child_counts(
    db,
    parent_node_uids: list[str],
    teacher_id: int,
    school_id: int | None,
    bank_scopes: list[str],
    subject_id: int | None,
) -> dict[str, int]:
    parent_uids = [str(uid) for uid in parent_node_uids if str(uid)]
    if not parent_uids:
        return {}
    visible_sql, visible_args = _node_visible_sql(teacher_id, school_id)
    placeholders = ",".join("?" for _ in parent_uids)
    filters = [f"n.parent_node_uid IN ({placeholders})", visible_sql]
    params: list[Any] = [*parent_uids, *visible_args]
    _append_scope_filter(filters, params, bank_scopes)
    _append_subject_filter(filters, params, subject_id)
    filters.append(
        """
        NOT (
            n.bank_scope='student' AND EXISTS (
                SELECT 1 FROM question_bank_resource_copy_events e
                WHERE e.target_node_uid=n.node_uid AND e.copied_by_type='teacher'
            )
        )
        """
    )
    rows = db.execute(
        f"""
        SELECT n.parent_node_uid, COUNT(*) AS child_count
        FROM question_bank_resource_nodes n
        WHERE {' AND '.join(filters)}
        GROUP BY n.parent_node_uid
        """,
        params,
    ).fetchall()
    return {str(row["parent_node_uid"]): int(row["child_count"] or 0) for row in rows}


def _target_owner(db, teacher: dict[str, Any], bank_scope: str) -> tuple[str, int] | tuple[None, None]:
    if bank_scope == "school":
        school_id = _teacher_school_id(db, teacher)
        return ("school", int(school_id)) if school_id else (None, None)
    return None, None


def _read_standard_page(page_json_path: Path) -> dict[str, Any]:
    try:
        with page_json_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _standard_page_question_count(page_data: dict[str, Any]) -> int:
    records = page_data.get("records")
    if isinstance(records, list):
        return len(records)
    groups = page_data.get("groups")
    if isinstance(groups, list):
        return sum(int(group.get("count") or 0) for group in groups if isinstance(group, dict))
    return 0


def _record_text(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _difficulty_value(record: dict[str, Any]) -> int:
    text = _record_text(record.get("difficulty"), record.get("difficulty_label"))
    if "困难" in text:
        return 5
    if "较难" in text:
        return 4
    if "容易" in text or "简单" in text:
        return 2
    return 3


def _standard_record_content(record: dict[str, Any]) -> str:
    payload = {
        "stem_html": record.get("stem_html") or "",
        "stem_text": record.get("stem_text") or record.get("text") or "",
        "visible_source": record.get("visible_source") or "",
        "source": record.get("source") or "",
        "source_link": record.get("source_link") or "",
        "options": record.get("options") or [],
        "sub_questions": record.get("sub_questions") or [],
        "images_map": record.get("images_map") or {},
        "images_index": record.get("images_index") or [],
        "question_images": record.get("question_images") or [],
    }
    return json.dumps(payload, ensure_ascii=False)


def _standard_record_answer(record: dict[str, Any]) -> str:
    payload = {
        "answer": record.get("answer") or "",
        "answer_text": record.get("answer_text") or "",
        "answer_html": record.get("answer_html") or "",
        "analysis": record.get("analysis") or "",
        "analysis_html": record.get("analysis_html") or "",
        "answer_images": record.get("answer_images") or [],
        "answer_inline_images": record.get("answer_inline_images") or [],
    }
    return json.dumps(payload, ensure_ascii=False)


def _standard_record_normalized_text(record: dict[str, Any]) -> str:
    parts = [
        _record_text(record.get("stem_text"), record.get("text"), record.get("stem_html")),
        _record_text(record.get("answer"), record.get("answer_text"), record.get("answer_html")),
        _record_text(record.get("analysis"), record.get("analysis_html")),
    ]
    options = record.get("options")
    if isinstance(options, list):
        parts.extend(_record_text(option) for option in options)
    return "\n".join(part for part in parts if part).strip()


def _standard_staging_payload(
    *,
    record: dict[str, Any],
    page_path: Path,
    page_data: dict[str, Any],
    root_dir: Path,
    source_ref_id: str,
    original_qid: str,
    bank_scope: str,
    owner_type: str,
    owner_id: int,
    subject_id: int,
    grade_id: int,
    title: str,
    paper_id: str,
) -> dict[str, Any]:
    return {
        "source_type": "standard_album",
        "source_category": "user_upload",
        "source_label": SOURCE_LABELS["user_upload"],
        "source_path": str(root_dir.resolve()),
        "page_json": str(page_path.resolve()),
        "source_json_path": str(page_path.resolve()),
        "paper_id": paper_id,
        "paper_title": str(page_data.get("title") or title or root_dir.name),
        "page_title": str(page_data.get("title") or page_path.parent.name or ""),
        "source_ref_id": source_ref_id,
        "source_text": str(record.get("source_text") or record.get("original_text") or ""),
        "source_page": record.get("source_page") or record.get("page_no") or record.get("page"),
        "original_qid": original_qid,
        "title": title,
        "bank_scope": bank_scope,
        "owner_type": owner_type,
        "owner_id": int(owner_id),
        "subject_id": int(subject_id),
        "grade_id": int(grade_id),
        "difficulty": _difficulty_value(record),
        "question_type": _record_text(record.get("question_type"), record.get("qtype"), record.get("type_label")),
        "content": json.loads(_standard_record_content(record)),
        "answer": json.loads(_standard_record_answer(record)),
        "raw_record": record,
    }


def _find_standard_page_jsons(root: Path) -> list[Path]:
    if root.is_file() and root.name.lower() == "page.json":
        return [root]
    if not root.is_dir():
        return []
    results = [path for path in root.rglob("page.json") if path.is_file()]
    return sorted(results, key=lambda path: str(path.parent).lower())


def _new_upload_id() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "UP-" + "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def _request_upload_payload() -> dict[str, Any]:
    if request.files:
        return {key: request.form.get(key) for key in request.form.keys()}
    return request.get_json(silent=True) or {}


def _cache_request_source(
    db,
    *,
    payload: dict[str, Any],
    upload_id: str,
    owner_type: str,
    owner_id: int,
) -> tuple[Path, Path, list[Path]]:
    source_path = str(payload.get("source_path") or "").strip().strip('"')
    source_name = str(payload.get("title") or "").strip()
    if request.files:
        files = request.files.getlist("files")
        if not files:
            single = request.files.get("file")
            files = [single] if single else []
        relative_paths = request.form.getlist("relative_paths")
        uploaded_root_name = ""
        if relative_paths:
            normalized_relative = str(relative_paths[0] or "").replace("\\", "/").strip("/")
            if "/" in normalized_relative:
                uploaded_root_name = normalized_relative.split("/", 1)[0]
        source_name = source_name or uploaded_root_name or (str(files[0].filename) if files else "上传资料")
        payload["_upload_source_name"] = source_name
        package, material = create_cache_package(
            db, upload_id=upload_id, owner_type=owner_type,
            owner_id=owner_id, source_name=source_name,
        )
        saved = cache_uploaded_files(files, relative_paths, material)
        return package, material, saved
    if not source_path:
        raise ValueError("upload_files_required")
    source = Path(source_path).expanduser()
    if not source.exists():
        raise ValueError("source_path_not_found")
    source_name = source_name or source.name
    payload["_upload_source_name"] = source_name
    package, material = create_cache_package(
        db, upload_id=upload_id, owner_type=owner_type,
        owner_id=owner_id, source_name=source_name,
    )
    cached_root = cache_local_source(source, material)
    return package, cached_root, [cached_root]


def _stage_standard_folder_import(
    db,
    *,
    root: Path,
    page_jsons: list[Path],
    bank_scope: str,
    owner_type: str,
    owner_id: int,
    subject_id: int,
    grade_id: int,
    title: str = "",
    upload_id: str = "",
    cache_path: Path | None = None,
    existing_batch: bool = False,
    replace_pending_items: bool = False,
    append_pending_items: bool = False,
    commit: bool = True,
) -> dict[str, Any]:
    root_dir = root.parent if root.is_file() else root
    root_title = str(title or "").strip() or root_dir.name
    upload_id = upload_id or "UP-" + "-".join("".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4)) for _ in range(3))
    paper_id = f"USER-{upload_id}"
    staged_records: list[dict[str, Any]] = []
    for page_path in page_jsons:
        page_data = _read_standard_page(page_path)
        records = page_data.get("records") if isinstance(page_data.get("records"), list) else []
        for record_index, record in enumerate(records, start=1):
            normalized_record = record if isinstance(record, dict) else {"text": str(record)}
            qno = str(normalized_record.get("question_no") or normalized_record.get("qno") or normalized_record.get("index") or record_index)
            original_qid = str(normalized_record.get("qid") or normalized_record.get("question_id") or "")
            source_ref_id = f"{page_path.resolve()}#{record_index}"
            normalized_text = _standard_record_normalized_text(normalized_record)
            staged_records.append(
                {
                    "item_order": len(staged_records) + 1,
                    "original_qid": original_qid,
                    "content_hash": hashlib.sha256(normalized_text.encode("utf-8")).hexdigest(),
                    "normalized_text": normalized_text,
                    "payload_json": json.dumps(
                        _standard_staging_payload(
                            record=normalized_record,
                            page_path=page_path,
                            page_data=page_data,
                            root_dir=root_dir,
                            source_ref_id=source_ref_id,
                            original_qid=original_qid,
                            bank_scope=bank_scope,
                            owner_type=owner_type,
                            owner_id=int(owner_id),
                            subject_id=subject_id,
                            grade_id=grade_id,
                            title=f"第{qno}题",
                            paper_id=paper_id,
                        ),
                        ensure_ascii=False,
                    ),
                }
            )
    if not staged_records:
        raise ValueError("standard_records_not_found")
    item_order_offset = 0
    if existing_batch:
        found = db.execute(
            "SELECT upload_id FROM question_bank_upload_batches WHERE upload_id=? LIMIT 1", (upload_id,)
        ).fetchone()
        if not found:
            raise ValueError("upload_batch_not_found")
        existing_rows = db.execute(
            "SELECT status FROM question_bank_upload_staging_items WHERE upload_id=?", (upload_id,)
        ).fetchall()
        if existing_rows:
            if append_pending_items:
                item_order_offset = int(db.execute(
                    "SELECT COALESCE(MAX(item_order), 0) FROM question_bank_upload_staging_items WHERE upload_id=?",
                    (upload_id,),
                ).fetchone()[0] or 0)
            else:
                safe_to_replace = replace_pending_items and all(str(row["status"] or "") == "parsed" for row in existing_rows)
                if not safe_to_replace:
                    raise ValueError("processed_result_already_staged")
                db.execute("DELETE FROM question_bank_upload_staging_items WHERE upload_id=?", (upload_id,))
        db.execute(
            """
            UPDATE question_bank_upload_batches
               SET source_mime='standard_album_folder', status='pending_review',
                   content_type='paper', source_category='user_upload',
                   paper_kind='user_upload_paper', paper_id=?, paper_title=?,
                   subject_id=?, expected_item_count=?, processing_status='accepted',
                   updated_at=datetime('now')
             WHERE upload_id=?
            """,
            (paper_id, root_title, subject_id, item_order_offset + len(staged_records), upload_id),
        )
    else:
        db.execute(
            """
            INSERT INTO question_bank_upload_batches (
                upload_id, owner_type, owner_id, bank_scope,
                source_filename, source_mime, source_path, status,
                content_type, source_category, paper_kind, paper_id, paper_title,
                subject_id, cache_path, expected_item_count, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, 'standard_album_folder', ?, 'pending_review',
                    'paper', 'user_upload', 'user_upload_paper', ?, ?, ?, ?, ?,
                    datetime('now'), datetime('now'))
            """,
            (
                upload_id, owner_type, str(owner_id), bank_scope, root_title,
                str(root_dir.resolve()), paper_id, root_title, subject_id,
                str(cache_path.resolve()) if cache_path else None, len(staged_records),
            ),
        )
    preferred_qids = [str(item.get("original_qid") or "").strip() for item in staged_records]
    preferred_are_temporary = (
        len(set(preferred_qids)) == len(preferred_qids)
        and all(re.fullmatch(r"TMP-[A-Za-z0-9]+-\d{4,}", qid) for qid in preferred_qids)
    )
    if preferred_are_temporary:
        placeholders = ",".join("?" for _ in preferred_qids)
        conflict = db.execute(
            f"SELECT 1 FROM question_bank_upload_staging_items WHERE tmp_qid IN ({placeholders}) LIMIT 1",
            preferred_qids,
        ).fetchone()
        tmp_qids = preferred_qids if not conflict else allocate_tmp_qids(db, len(staged_records))
    else:
        tmp_qids = allocate_tmp_qids(db, len(staged_records))
    db.executemany(
        """
        INSERT INTO question_bank_upload_staging_items (
            upload_id, tmp_qid, item_order, content_hash,
            normalized_text, payload_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'parsed', datetime('now'), datetime('now'))
        """,
        [
            (upload_id, tmp_qids[index], item_order_offset + item["item_order"], item["content_hash"], item["normalized_text"], item["payload_json"])
            for index, item in enumerate(staged_records)
        ],
    )
    if commit:
        db.commit()
    return {
        "upload_id": upload_id,
        "source_path": str(root_dir.resolve()),
        "page_count": len(page_jsons),
        "question_count": len(staged_records),
        "tmp_qid_first": tmp_qids[0] if tmp_qids else "",
        "tmp_qid_last": tmp_qids[-1] if tmp_qids else "",
        "bank_scope": bank_scope,
        "owner_type": owner_type,
        "owner_id": int(owner_id),
        "cache_path": str(cache_path.resolve()) if cache_path else "",
    }


def _stage_raw_material_upload(
    db,
    *,
    upload_id: str,
    root: Path,
    cache_path: Path,
    bank_scope: str,
    owner_type: str,
    owner_id: int,
    subject_id: int,
    title: str,
) -> dict[str, Any]:
    allowed = {".pdf", ".doc", ".docx"}
    source_files = [root] if root.is_file() else [path for path in root.rglob("*") if path.is_file()]
    documents = [path for path in source_files if path.suffix.lower() in allowed]
    if not documents:
        raise ValueError("standard_page_json_not_found")
    display_title = str(title or "").strip() or documents[0].stem
    db.execute(
        """
        INSERT INTO question_bank_upload_batches (
            upload_id, owner_type, owner_id, bank_scope,
            source_filename, source_mime, source_path, status,
            content_type, source_category, paper_kind, paper_id, paper_title,
            subject_id, cache_path, expected_item_count, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'document_collection', ?, 'uploaded',
                  'document', 'user_upload', 'user_upload_document', ?, ?, ?, ?, NULL,
                  datetime('now'), datetime('now'))
        """,
        (
            upload_id, owner_type, str(owner_id), bank_scope, display_title,
            str(root.resolve()), f"USER-{upload_id}", display_title, subject_id,
            str(cache_path.resolve()),
        ),
    )
    db.commit()
    return {
        "upload_id": upload_id,
        "source_path": str(root.resolve()),
        "document_count": len(documents),
        "question_count": 0,
        "status": "uploaded",
        "next_step": "waiting_for_document_parse",
        "bank_scope": bank_scope,
        "owner_type": owner_type,
        "owner_id": int(owner_id),
        "cache_path": str(cache_path.resolve()),
    }


def _existing_resource_node(db, *, resource_table: str, resource_id: str, bank_scope: str, owner_type: str, owner_id: int):
    return db.execute(
        """
        SELECT *
        FROM question_bank_resource_nodes
        WHERE resource_table=? AND resource_id=? AND bank_scope=? AND owner_type=? AND owner_id=? AND status='active'
        LIMIT 1
        """,
        (resource_table, resource_id, bank_scope, owner_type, owner_id),
    ).fetchone()


def _create_resource_node(
    db,
    *,
    node_kind: str,
    title: str,
    parent_node_uid: str | None,
    resource_table: str,
    resource_id: str,
    resource_uid: str,
    source_category: str,
    source_ref_id: str,
    source_label: str,
    content_type: str,
    bank_scope: str,
    owner_type: str,
    owner_id: int,
    depth: int,
    sort_order: int,
):
    existing = _existing_resource_node(
        db,
        resource_table=resource_table,
        resource_id=resource_id,
        bank_scope=bank_scope,
        owner_type=owner_type,
        owner_id=owner_id,
    )
    if existing:
        return existing, False
    if not parent_node_uid and source_category in SOURCE_LABELS:
        category_folder = _ensure_source_category_folder(db, source_category)
        parent_node_uid = str(category_folder["node_uid"])
        depth = 1
    node_uid = _unique_node_uid(db, node_kind)
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, resource_uid,
            source_node_uid, source_resource_uid, source_category, source_ref_id, source_label,
            content_type, bank_scope, owner_type, owner_id,
            sort_order, depth, copy_policy, visibility, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copy_allowed', 'private', 'active', datetime('now'), datetime('now'))
        """,
        (
            node_uid,
            node_kind,
            parent_node_uid or None,
            title,
            resource_table,
            resource_id,
            resource_uid,
            resource_uid,
            source_category,
            source_ref_id,
            source_label,
            content_type,
            bank_scope,
            owner_type,
            owner_id,
            sort_order,
            depth,
        ),
    )
    return _fetch_node(db, node_uid), True


@bp.get("/school/question-bank/source-types")
def question_bank_source_types():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    can_manage_school = _teacher_can_manage_school_bank(db, teacher)
    return jsonify(
        {
            "ok": True,
            "data": {
                "bank_scopes": {
                    **({"school": BANK_SCOPE_LABELS["school"]} if can_manage_school else {}),
                },
                "source_categories": SOURCE_LABELS,
                "node_kinds": {"folder": "文件夹", "file": "文件"},
                "capabilities": {
                    "can_manage_school_bank": can_manage_school,
                    "teacher_bank_inherits_school": False,
                    "teacher_upload_target_scope": "school",
                    "can_distribute_to_students": True,
                },
            },
        }
    )


@bp.get("/school/question-bank/summary")
def question_bank_summary():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    if not _requested_school_matches_bound_school(school_id):
        return jsonify({"ok": False, "error": "school_scope_not_allowed"}), 403
    visible_sql, args = _node_visible_sql(teacher_id, school_id)
    filters = [visible_sql]
    params = list(args)
    requested_scopes = _requested_bank_scopes(db, teacher)
    subject_id = _requested_subject_id()
    _prepare_subject_node_filter(db, subject_id)
    _append_scope_filter(filters, params, _physical_bank_scopes(requested_scopes), alias="question_bank_resource_nodes")
    _append_subject_filter(
        filters,
        params,
        subject_id,
        alias="question_bank_resource_nodes",
    )
    where_sql = " AND ".join(filters)
    by_kind = {
        row["node_kind"]: int(row["count"])
        for row in db.execute(
            f"SELECT node_kind, COUNT(*) AS count FROM question_bank_resource_nodes WHERE {where_sql} GROUP BY node_kind",
            params,
        ).fetchall()
    }
    by_source = [
        {
            "source_category": row["source_category"] or "unlabeled",
            "label": SOURCE_LABELS.get(row["source_category"] or "", row["source_category"] or "未标注"),
            "count": int(row["count"]),
        }
        for row in db.execute(
            f"""
            SELECT COALESCE(source_category, '') AS source_category, COUNT(*) AS count
            FROM question_bank_resource_nodes
            WHERE {where_sql}
            GROUP BY COALESCE(source_category, '')
            ORDER BY count DESC
            """,
            params,
        ).fetchall()
    ]
    total = sum(by_kind.values())
    return jsonify({"ok": True, "data": {"total": total, "by_kind": by_kind, "by_source": by_source}})


@bp.get("/school/question-bank/nodes")
def question_bank_nodes():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    if not _requested_school_matches_bound_school(school_id):
        return jsonify({"ok": False, "error": "school_scope_not_allowed"}), 403
    visible_sql, args = _node_visible_sql(teacher_id, school_id)
    parent = str(request.args.get("parent_node_uid") or "").strip()
    node_kind = str(request.args.get("node_kind") or "").strip()
    bank_scopes = _physical_bank_scopes(_requested_bank_scopes(db, teacher))
    subject_id = _requested_subject_id()
    _prepare_subject_node_filter(db, subject_id)
    source_category = str(request.args.get("source_category") or "").strip()
    keyword = str(request.args.get("q") or "").strip()
    limit = min(max(int(request.args.get("limit") or 100), 1), 300)

    filters = [visible_sql]
    params = list(args)
    if parent:
        filters.append("n.parent_node_uid=?")
        params.append(parent)
    elif request.args.get("parent_node_uid") is not None:
        filters.append("(n.parent_node_uid IS NULL OR n.parent_node_uid='')")
    if node_kind and node_kind != "all":
        filters.append("n.node_kind=?")
        params.append(node_kind)
    _append_scope_filter(filters, params, bank_scopes)
    _append_subject_filter(filters, params, subject_id)
    if source_category and source_category != "all":
        filters.append("n.source_category=?")
        params.append(source_category)
    if keyword:
        filters.append("n.title LIKE ?")
        params.append(f"%{keyword}%")
    params.append(limit)

    rows = db.execute(
        f"""
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
               EXISTS(
                   SELECT 1 FROM question_bank_resource_copy_events e
                   WHERE e.target_node_uid=n.node_uid AND e.copied_by_type='teacher'
               ) AS distributed_by_teacher
        FROM question_bank_resource_nodes n
        WHERE {' AND '.join(filters)}
        ORDER BY
            CASE n.node_kind WHEN 'folder' THEN 0 WHEN 'file' THEN 1 ELSE 2 END,
            n.sort_order,
            n.created_at DESC,
            n.node_uid
        LIMIT ?
        """,
        params,
    ).fetchall()
    folder_child_counts = _visible_direct_child_counts(
        db,
        [str(row["node_uid"]) for row in rows if str(row["node_kind"] or "") == "folder"],
        teacher_id,
        school_id,
        bank_scopes,
        subject_id,
    )
    items = []
    for row in rows:
        item = _node_payload(row)
        if str(row["node_kind"] or "") == "folder":
            item["child_count"] = folder_child_counts.get(str(row["node_uid"]), 0)
        items.append(item)
    return jsonify({"ok": True, "data": {"items": items}})


@bp.get("/school/question-bank/nodes/<node_uid>/children")
def question_bank_children(node_uid: str):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    if not _requested_school_matches_bound_school(school_id):
        return jsonify({"ok": False, "error": "school_scope_not_allowed"}), 403
    visible_sql, args = _node_visible_sql(teacher_id, school_id)
    parent = _fetch_node(db, node_uid)
    if not parent:
        return jsonify({"ok": False, "error": "node_not_found"}), 404
    parent_visible = db.execute(
        f"SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=? AND {visible_sql} LIMIT 1",
        [node_uid, *args],
    ).fetchone()
    if not parent_visible:
        return jsonify({"ok": False, "error": "node_not_allowed"}), 403
    child_filters = ["n.parent_node_uid=?", visible_sql]
    child_params: list[Any] = [node_uid, *args]
    bank_scopes = _physical_bank_scopes(_requested_bank_scopes(db, teacher))
    subject_id = _requested_subject_id()
    _prepare_subject_node_filter(db, subject_id)
    _append_scope_filter(
        child_filters,
        child_params,
        bank_scopes,
    )
    _append_subject_filter(child_filters, child_params, subject_id)
    rows = db.execute(
        f"""
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
               EXISTS(
                   SELECT 1 FROM question_bank_resource_copy_events e
                   WHERE e.target_node_uid=n.node_uid AND e.copied_by_type='teacher'
               ) AS distributed_by_teacher
        FROM question_bank_resource_nodes n
        WHERE {' AND '.join(child_filters)}
        ORDER BY CASE n.node_kind WHEN 'folder' THEN 0 WHEN 'file' THEN 1 ELSE 2 END, n.sort_order, n.node_uid
        LIMIT 500
        """,
        child_params,
    ).fetchall()
    folder_child_counts = _visible_direct_child_counts(
        db,
        [str(row["node_uid"]) for row in rows if str(row["node_kind"] or "") == "folder"],
        teacher_id,
        school_id,
        bank_scopes,
        subject_id,
    )
    items = []
    for row in rows:
        item = _node_payload(row)
        if str(row["node_kind"] or "") == "folder":
            item["child_count"] = folder_child_counts.get(str(row["node_uid"]), 0)
        items.append(item)
    return jsonify({"ok": True, "data": {"parent": _node_payload(parent), "items": items}})


@bp.get("/school/question-bank/nodes/<node_uid>/preview")
def question_bank_node_preview(node_uid: str):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    if not _requested_school_matches_bound_school(school_id):
        return jsonify({"ok": False, "error": "school_scope_not_allowed"}), 403
    visible_sql, args = _node_visible_sql(teacher_id, school_id)
    node = _fetch_node(db, node_uid)
    if not node:
        return jsonify({"ok": False, "error": "node_not_found"}), 404
    node_visible = db.execute(
        f"SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=? AND {visible_sql} LIMIT 1",
        [node_uid, *args],
    ).fetchone()
    if not node_visible:
        return jsonify({"ok": False, "error": "node_not_allowed"}), 403
    if str(node["node_kind"] or "") != "file" or str(node["resource_table"] or "") != "question_bank_papers":
        return jsonify({"ok": False, "error": "node_is_not_previewable"}), 400

    paper_id = str(node["resource_id"] or "")
    paper = db.execute("SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1", (paper_id,)).fetchone()
    if not paper:
        return jsonify({"ok": False, "error": "paper_not_found"}), 404
    assets_base = _preview_assets_base(node_uid, paper)
    rows = db.execute(
        """
        SELECT pq.*,
               q.qid AS formal_qid,
               q.payload_uri AS formal_payload_uri
        FROM question_bank_paper_questions pq
        LEFT JOIN question_bank_questions q ON q.id=pq.question_id
        WHERE pq.paper_id=?
        ORDER BY COALESCE(pq.question_order, 999999), pq.question_no, pq.qid, pq.question_id
        LIMIT 500
        """,
        (paper_id,),
    ).fetchall()
    questions = [_question_preview_payload(db, row, paper_id, assets_base) for row in rows]
    paper_payload = dict(paper)
    page_payload = _paper_page_payload(db, paper, assets_base)
    return jsonify(
        {
            "ok": True,
            "data": {
                "node": _node_payload(node),
                "paper": paper_payload,
                "questions": questions,
                "assets_base": assets_base,
                **page_payload,
            },
        }
    )


@bp.get("/school/question-bank/nodes/<node_uid>/assets/<path:asset_path>")
def question_bank_node_asset(node_uid: str, asset_path: str):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    if not _requested_school_matches_bound_school(school_id):
        return jsonify({"ok": False, "error": "school_scope_not_allowed"}), 403
    visible_sql, args = _node_visible_sql(teacher_id, school_id)
    node = _fetch_node(db, node_uid)
    if not node:
        abort(404)
    node_visible = db.execute(
        f"SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=? AND {visible_sql} LIMIT 1",
        [node_uid, *args],
    ).fetchone()
    if not node_visible:
        abort(403)
    if str(node["node_kind"] or "") != "file" or str(node["resource_table"] or "") != "question_bank_papers":
        abort(404)
    paper = db.execute("SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1", (str(node["resource_id"] or ""),)).fetchone()
    page_path = _paper_page_json_path(paper)
    if not page_path:
        abort(404)
    root = page_path.parent.resolve()
    safe = (root / str(asset_path or "").replace("\\", "/")).resolve()
    if safe == root or root not in safe.parents or not safe.exists() or safe.is_dir():
        abort(404)
    # Windows may register ``.svg`` as the non-standard ``image/svg`` MIME
    # type. Edge/Chromium then refuses to render those responses as images,
    # while PNG/JPEG assets from the same directory continue to work.  The
    # question-bank preview deliberately serves the local file behind the
    # authenticated node asset URL, so make its SVG content type explicit.
    is_svg = safe.suffix.lower() == ".svg"
    mimetype = "image/svg+xml" if is_svg else None
    return send_from_directory(
        safe.parent,
        safe.name,
        max_age=0 if is_svg else 60 * 60 * 24 * 30,
        conditional=True,
        mimetype=mimetype,
    )


@bp.post("/school/question-bank/folders")
def create_question_bank_folder():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title") or "").strip()
    if not title:
        return jsonify({"ok": False, "error": "folder_title_required"}), 400
    bank_scope = "school"
    db = get_db()
    _ensure_tables(db)
    if not _can_target_scope(db, teacher, bank_scope):
        return jsonify({"ok": False, "error": "school_required"}), 400
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    owner_type = "school"
    owner_id = school_id
    if not owner_id:
        return jsonify({"ok": False, "error": "school_required"}), 400
    parent_uid = str(payload.get("parent_node_uid") or "").strip()
    depth = 0
    if parent_uid:
        parent = _fetch_node(db, parent_uid)
        if not parent:
            return jsonify({"ok": False, "error": "parent_not_found"}), 404
        if (
            str(parent["bank_scope"] or "") != bank_scope
            or str(parent["owner_type"] or "") != owner_type
            or int(parent["owner_id"] or 0) != int(owner_id)
        ):
            return jsonify({"ok": False, "error": "parent_not_owned"}), 403
        depth = int(parent["depth"] or 0) + 1
    else:
        category_folder = _ensure_source_category_folder(db, "user_upload")
        parent_uid = str(category_folder["node_uid"])
        depth = 1
    node_uid = _unique_node_uid(db, "folder")
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            source_category, source_label, content_type,
            bank_scope, owner_type, owner_id, depth, visibility, status,
            created_at, updated_at
        )
        VALUES (?, 'folder', ?, ?, 'user_upload', ?, 'folder', ?, ?, ?, ?, 'private', 'active', datetime('now'), datetime('now'))
        """,
        (node_uid, parent_uid or None, title, SOURCE_LABELS["user_upload"], bank_scope, owner_type, owner_id, depth),
    )
    db.commit()
    row = _fetch_node(db, node_uid)
    return jsonify({"ok": True, "data": _node_payload(row)})


@bp.post("/school/question-bank/import-standard-folder")
def import_standard_question_bank_folder():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = _request_upload_payload()

    bank_scope = "school"
    db = get_db()
    _ensure_tables(db)
    if not _can_target_scope(db, teacher, bank_scope):
        return jsonify({"ok": False, "error": "school_required"}), 400
    ensure_question_upload_staging_tables(db)
    owner_type, owner_id = _target_owner(db, teacher, bank_scope)
    if not owner_type or not owner_id:
        return jsonify({"ok": False, "error": "school_required"}), 400
    try:
        subject_id = int(payload.get("subject_id") or teacher.get("subject_id") or 82)
    except Exception:
        subject_id = 82
    try:
        grade_id = int(payload.get("grade_id") or payload.get("gradeId") or 1)
    except Exception:
        grade_id = 1

    package: Path | None = None
    try:
        upload_id = _new_upload_id()
        package, root, _ = _cache_request_source(
            db, payload=payload, upload_id=upload_id,
            owner_type=owner_type, owner_id=int(owner_id),
        )
        page_jsons = _find_standard_page_jsons(root)
        from app.services.teacher_direct_import import import_teacher_material
        data = import_teacher_material(
            db, teacher=teacher, root=root, package=package, page_jsons=page_jsons,
            upload_id=upload_id, owner_type=owner_type, owner_id=int(owner_id),
            subject_id=subject_id, grade_id=grade_id,
            title=str(payload.get("title") or payload.get("_upload_source_name") or ""),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        remove_uncommitted_package(package)
        status = 404 if str(exc) == "source_path_not_found" else 400
        return jsonify({"ok": False, "error": str(exc)}), status
    except Exception:
        db.rollback()
        remove_uncommitted_package(package)
        raise
    return jsonify({"ok": True, "data": data})


def _bound_student_identity(db, payload: dict[str, Any] | None = None) -> int | None:
    payload = payload or {}
    raw_student_id = request.args.get("student_id") or payload.get("student_id")
    account_key = str(
        request.headers.get("X-Student-Account-Key")
        or request.args.get("account_key")
        or payload.get("account_key")
        or ""
    ).strip()
    try:
        student_id = int(raw_student_id)
    except (TypeError, ValueError):
        return None
    if not account_key:
        return None
    row = db.execute(
        """
        SELECT 1
        FROM identity_accounts
        WHERE account_type='student' AND status='active'
          AND account_key=? AND student_id=?
        LIMIT 1
        """,
        (account_key, student_id),
    ).fetchone()
    return student_id if row else None


def _student_distributed_node_sql(alias: str = "n") -> str:
    return f"""
        EXISTS(
            WITH RECURSIVE ancestors(node_uid, parent_node_uid) AS (
                SELECT {alias}.node_uid, {alias}.parent_node_uid
                UNION ALL
                SELECT p.node_uid, p.parent_node_uid
                FROM question_bank_resource_nodes p
                JOIN ancestors a ON p.node_uid=a.parent_node_uid
            )
            SELECT 1
            FROM ancestors a
            JOIN question_bank_resource_copy_events e ON e.target_node_uid=a.node_uid
            WHERE e.copied_by_type='teacher'
        )
    """


def _generated_practice_book_type(row) -> tuple[str, str]:
    """Return a stable generated-material type and its student-facing label."""
    values = dict(row)
    text = " ".join(
        str(values.get(key) or "").strip()
        for key in ("category", "source", "name")
    )
    lower = text.lower()
    rules = (
        (("专项训练", "special_training"), ("special_training", "专项训练")),
        (("掌握测试", "ai掌握测试", "mastery"), ("mastery_test", "掌握测试")),
        (("补差训练", "ai补差", "remedial"), ("remedial_training", "补差训练")),
        (("培优训练", "ai培优", "advanced", "enhance"), ("advanced_training", "培优训练")),
        (("试卷生成", "试卷练习", "generated_real_paper", "real_paper"), ("paper_practice", "试卷练习")),
        (("教师ai个性化练习", "教师ai规范化练习", "教师ai练习"), ("teacher_ai_practice", "教师AI练习")),
        (("ai搜题", "ai_search"), ("ai_search", "AI搜题")),
        (("自主练习", "custom", "self_practice"), ("self_practice", "自主练习")),
    )
    for needles, result in rules:
        if any(needle.lower() in lower for needle in needles):
            return result
    return "ai_practice", "AI练习题"


GENERATED_PRACTICE_TYPE_ORDER = {
    "mastery_test": 10,
    "remedial_training": 20,
    "advanced_training": 30,
    "special_training": 40,
    "paper_practice": 50,
    "teacher_ai_practice": 60,
    "ai_search": 70,
    "self_practice": 80,
    "ai_practice": 90,
}

GENERATED_PRACTICE_BATCHABLE_TYPES = {
    "mastery_test",
    "remedial_training",
    "advanced_training",
    "special_training",
}

# Only practice books created from student-facing generation flows may be
# removed by the student. Teacher AI tasks are deliberately excluded even
# though their books live in the same shared storage table.
STUDENT_DELETABLE_GENERATED_TYPES = {
    "mastery_test",
    "remedial_training",
    "advanced_training",
    "special_training",
    "paper_practice",
    "ai_search",
    "self_practice",
    "ai_practice",
}
STUDENT_DELETABLE_GENERATED_PAPER_KINDS = {
    f"ai_generated_{type_key}"
    for type_key in STUDENT_DELETABLE_GENERATED_TYPES
}
STUDENT_DELETABLE_GENERATED_BATCH_KINDS = {
    f"ai_generated_batch_{type_key}"
    for type_key in STUDENT_DELETABLE_GENERATED_TYPES
}


def _table_exists(db, table_name: str) -> bool:
    return bool(db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (str(table_name),),
    ).fetchone())


def _teacher_task_practice_book_ids(db, book_ids: list[int]) -> set[int]:
    ids = sorted({int(book_id) for book_id in book_ids if int(book_id) > 0})
    if not ids or not _table_exists(db, "ai_teacher_task_books"):
        return set()
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT DISTINCT practice_book_id FROM ai_teacher_task_books WHERE practice_book_id IN ({placeholders})",
        ids,
    ).fetchall()
    return {int(row["practice_book_id"]) for row in rows}


def _student_generated_node_can_delete(row, teacher_book_ids: set[int] | None = None) -> bool:
    values = dict(row)
    if (
        str(values.get("source_category") or "") != "ai_generated"
        or str(values.get("bank_scope") or "") != "student"
        or str(values.get("owner_type") or "") != "student"
        or bool(values.get("distributed_by_teacher"))
    ):
        return False
    paper_kind = str(values.get("paper_kind") or "")
    if (
        str(values.get("node_kind") or "") == "file"
        and str(values.get("resource_table") or "") == "learning_practice_books"
        and paper_kind in STUDENT_DELETABLE_GENERATED_PAPER_KINDS
    ):
        try:
            book_id = int(values.get("resource_id") or 0)
        except (TypeError, ValueError):
            return False
        return book_id > 0 and book_id not in (teacher_book_ids or set())
    return (
        str(values.get("node_kind") or "") == "folder"
        and str(values.get("resource_table") or "") == "learning_practice_book_batches"
        and str(values.get("content_type") or "") == "generated_practice_batch"
        and paper_kind in STUDENT_DELETABLE_GENERATED_BATCH_KINDS
    )


def _created_practice_book_ids(payload: Any) -> list[str]:
    """Collect practice-book ids only from explicit created_books result blocks."""
    found: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            created = value.get("created_books")
            if isinstance(created, list):
                for item in created:
                    if not isinstance(item, dict):
                        continue
                    book_id = str(item.get("book_id") or item.get("bookId") or "").strip()
                    if book_id and book_id not in found:
                        found.append(book_id)
            for child in value.values():
                if isinstance(child, (dict, list)):
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(payload)
    return found


def _generated_practice_batch_assignments(db, student_id: int, rows) -> dict[str, dict[str, Any]]:
    """Map practice books to a generation batch, including historical fallbacks."""
    row_by_id = {str(row["id"]): row for row in rows}
    assignments: dict[str, dict[str, Any]] = {}
    jobs_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_paper_generation_jobs' LIMIT 1"
    ).fetchone()
    if jobs_table:
        jobs = db.execute(
            """
            SELECT id, strategy, result_json, created_at
            FROM learning_paper_generation_jobs
            WHERE student_id=? AND status='completed'
            ORDER BY id DESC
            """,
            (int(student_id),),
        ).fetchall()
        for job in jobs:
            try:
                result = json.loads(str(job["result_json"] or "{}"))
            except (TypeError, ValueError, KeyError):
                continue
            created_ids = _created_practice_book_ids(result)
            if len(created_ids) <= 1:
                continue
            present_ids = [book_id for book_id in created_ids if book_id in row_by_id]
            if not present_ids:
                continue
            info = {
                "batch_key": f"job:{int(job['id'])}",
                "created_at": str(job["created_at"] or ""),
                "book_count": len(present_ids),
                "sort_order": -int(job["id"]),
            }
            for book_id in present_ids:
                assignments.setdefault(book_id, info)

    legacy_groups: dict[tuple[str, str], list[str]] = {}
    for book_id, row in row_by_id.items():
        if book_id in assignments:
            continue
        type_key, _ = _generated_practice_book_type(row)
        created_at = str(row["created_at"] or "").strip()
        if type_key not in GENERATED_PRACTICE_BATCHABLE_TYPES or not created_at:
            continue
        legacy_groups.setdefault((type_key, created_at), []).append(book_id)
    for (type_key, created_at), book_ids in legacy_groups.items():
        if len(book_ids) <= 1:
            continue
        digest = hashlib.sha1(f"{student_id}:{type_key}:{created_at}".encode("utf-8")).hexdigest()[:16]
        info = {
            "batch_key": f"legacy:{digest}",
            "created_at": created_at,
            "book_count": len(book_ids),
            "sort_order": 0,
        }
        for book_id in book_ids:
            assignments[book_id] = info
    return assignments


def _generated_practice_batch_title(batch: dict[str, Any]) -> str:
    created_at = str(batch.get("created_at") or "").strip().replace("T", " ")
    time_label = created_at[:16] if created_at else "历史批次"
    return f"{time_label} 生成（{int(batch.get('book_count') or 0)}套）"


def _ensure_student_generated_practice_group(
    db,
    *,
    student_id: int,
    parent_node_uid: str,
    type_key: str,
    type_label: str,
) -> str:
    resource_id = f"{int(student_id)}:{type_key}"
    row = db.execute(
        """
        SELECT node_uid
        FROM question_bank_resource_nodes
        WHERE resource_table='learning_practice_book_groups' AND resource_id=?
          AND bank_scope='student' AND owner_type='student' AND owner_id=?
        ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, created_at
        LIMIT 1
        """,
        (resource_id, int(student_id)),
    ).fetchone()
    sort_order = GENERATED_PRACTICE_TYPE_ORDER.get(type_key, 999)
    paper_kind = f"ai_generated_group_{type_key}"
    if row:
        node_uid = str(row["node_uid"])
        db.execute(
            """
            UPDATE question_bank_resource_nodes
            SET node_kind='folder', parent_node_uid=?, title=?, source_category='ai_generated',
                source_ref_id=?, source_label=?, content_type='generated_practice_group',
                paper_kind=?, bank_scope='student', owner_type='student', owner_id=?,
                sort_order=?, depth=1, copy_policy='copy_allowed', visibility='private',
                status='active', updated_at=datetime('now')
            WHERE node_uid=?
            """,
            (
                parent_node_uid, type_label, f"practice-book-group:{resource_id}",
                type_label, paper_kind, int(student_id), sort_order, node_uid,
            ),
        )
        return node_uid

    node_uid = _unique_node_uid(db, "folder")
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, source_category, source_ref_id, source_label,
            content_type, paper_kind, bank_scope, owner_type, owner_id,
            sort_order, depth, copy_policy, visibility, status, created_at, updated_at
        ) VALUES (?, 'folder', ?, ?, 'learning_practice_book_groups', ?,
                  'ai_generated', ?, ?, 'generated_practice_group', ?,
                  'student', 'student', ?, ?, 1, 'copy_allowed', 'private', 'active',
                  datetime('now'), datetime('now'))
        """,
        (
            node_uid, parent_node_uid, type_label, resource_id,
            f"practice-book-group:{resource_id}", type_label, paper_kind,
            int(student_id), sort_order,
        ),
    )
    return node_uid


def _ensure_student_generated_practice_batch(
    db,
    *,
    student_id: int,
    parent_node_uid: str,
    type_key: str,
    type_label: str,
    batch: dict[str, Any],
) -> tuple[str, str]:
    batch_key = str(batch.get("batch_key") or "").strip()
    resource_id = f"{int(student_id)}:{type_key}:{batch_key}"
    title = _generated_practice_batch_title(batch)
    row = db.execute(
        """
        SELECT node_uid
        FROM question_bank_resource_nodes
        WHERE resource_table='learning_practice_book_batches' AND resource_id=?
          AND bank_scope='student' AND owner_type='student' AND owner_id=?
        ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, created_at
        LIMIT 1
        """,
        (resource_id, int(student_id)),
    ).fetchone()
    source_ref_id = f"practice-book-batch:{resource_id}"
    paper_kind = f"ai_generated_batch_{type_key}"
    sort_order = int(batch.get("sort_order") or 0)
    created_at = str(batch.get("created_at") or "").strip() or None
    if row:
        node_uid = str(row["node_uid"])
        db.execute(
            """
            UPDATE question_bank_resource_nodes
            SET node_kind='folder', parent_node_uid=?, title=?, source_category='ai_generated',
                source_ref_id=?, source_label=?, content_type='generated_practice_batch',
                paper_kind=?, bank_scope='student', owner_type='student', owner_id=?,
                sort_order=?, depth=2, copy_policy='copy_allowed', visibility='private',
                status='active', updated_at=datetime('now')
            WHERE node_uid=?
            """,
            (
                parent_node_uid, title, source_ref_id, type_label, paper_kind,
                int(student_id), sort_order, node_uid,
            ),
        )
        return node_uid, resource_id

    node_uid = _unique_node_uid(db, "folder")
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, source_category, source_ref_id, source_label,
            content_type, paper_kind, bank_scope, owner_type, owner_id,
            sort_order, depth, copy_policy, visibility, status, created_at, updated_at
        ) VALUES (?, 'folder', ?, ?, 'learning_practice_book_batches', ?,
                  'ai_generated', ?, ?, 'generated_practice_batch', ?,
                  'student', 'student', ?, ?, 2, 'copy_allowed', 'private', 'active',
                  COALESCE(?, datetime('now')), datetime('now'))
        """,
        (
            node_uid, parent_node_uid, title, resource_id, source_ref_id, type_label,
            paper_kind, int(student_id), sort_order, created_at,
        ),
    )
    return node_uid, resource_id


def _sync_student_generated_practice_books(db, student_id: int) -> None:
    """Index every generated practice book under 学习资料/AI生成.

    The practice-book table is the single source of truth shared by every
    generator. Syncing at the catalog boundary also migrates historical rows
    and keeps future generators out of feature-specific indexing code.
    """
    with _PRACTICE_BOOK_CATALOG_SYNC_LOCK:
        table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_practice_books' LIMIT 1"
        ).fetchone()
        if not table:
            return

        category_folder = _ensure_source_category_folder(db, "ai_generated")
        category_folder_uid = str(category_folder["node_uid"])
        rows = db.execute(
            """
            SELECT id, student_id, category, subject, term, name, source, status, created_at
            FROM learning_practice_books
            WHERE student_id=?
            ORDER BY id
            """,
            (int(student_id),),
        ).fetchall()
        active_ids: set[str] = set()
        group_node_uids: dict[str, str] = {}
        active_group_ids: set[str] = set()
        active_batch_ids: set[str] = set()
        batch_node_uids: dict[str, str] = {}
        batch_assignments = _generated_practice_batch_assignments(db, int(student_id), rows)

        for row in rows:
            resource_id = str(row["id"])
            active_ids.add(resource_id)
            title = str(row["name"] or "生成练习").strip() or "生成练习"
            type_key, type_label = _generated_practice_book_type(row)
            group_resource_id = f"{int(student_id)}:{type_key}"
            active_group_ids.add(group_resource_id)
            if type_key not in group_node_uids:
                group_node_uids[type_key] = _ensure_student_generated_practice_group(
                    db,
                    student_id=int(student_id),
                    parent_node_uid=category_folder_uid,
                    type_key=type_key,
                    type_label=type_label,
                )
            group_node_uid = group_node_uids[type_key]
            parent_node_uid = group_node_uid
            node_depth = 2
            batch = batch_assignments.get(resource_id)
            if batch:
                batch_resource_key = f"{int(student_id)}:{type_key}:{batch['batch_key']}"
                if batch_resource_key not in batch_node_uids:
                    batch_node_uid, batch_resource_id = _ensure_student_generated_practice_batch(
                        db,
                        student_id=int(student_id),
                        parent_node_uid=group_node_uid,
                        type_key=type_key,
                        type_label=type_label,
                        batch=batch,
                    )
                    batch_node_uids[batch_resource_key] = batch_node_uid
                    active_batch_ids.add(batch_resource_id)
                parent_node_uid = batch_node_uids[batch_resource_key]
                node_depth = 3
            source_ref_id = f"practice-book:{resource_id}"

            resource = db.execute(
                """
                SELECT resource_uid
                FROM question_bank_resource_uids
                WHERE resource_table='learning_practice_books' AND resource_id=?
                ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, created_at
                LIMIT 1
                """,
                (resource_id,),
            ).fetchone()
            if resource:
                resource_uid = str(resource["resource_uid"])
                db.execute(
                    """
                    UPDATE question_bank_resource_uids
                    SET resource_type='ai_generated', resource_title=?, source_category='ai_generated',
                        bank_scope='student', owner_type='student', owner_id=?,
                        copy_policy='copy_allowed', visibility='private', status='active',
                        updated_at=datetime('now')
                    WHERE resource_uid=?
                    """,
                    (title, int(student_id), resource_uid),
                )
            else:
                resource_uid = _unique_resource_uid(db, "ai_generated")
                db.execute(
                    """
                    INSERT INTO question_bank_resource_uids (
                        resource_uid, resource_type, resource_table, resource_id, resource_title,
                        source_category, bank_scope, owner_type, owner_id,
                        copy_policy, visibility, status, created_at, updated_at
                    ) VALUES (?, 'ai_generated', 'learning_practice_books', ?, ?,
                              'ai_generated', 'student', 'student', ?,
                              'copy_allowed', 'private', 'active', COALESCE(?, datetime('now')), datetime('now'))
                    """,
                    (resource_uid, resource_id, title, int(student_id), row["created_at"]),
                )

            node = db.execute(
                """
                SELECT node_uid
                FROM question_bank_resource_nodes
                WHERE resource_table='learning_practice_books' AND resource_id=?
                  AND bank_scope='student' AND owner_type='student' AND owner_id=?
                ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, created_at
                LIMIT 1
                """,
                (resource_id, int(student_id)),
            ).fetchone()
            if node:
                node_uid = str(node["node_uid"])
                db.execute(
                    """
                    UPDATE question_bank_resource_nodes
                    SET node_kind='file', parent_node_uid=?, title=?, resource_uid=?,
                        source_resource_uid=?, source_category='ai_generated', source_ref_id=?, source_label=?,
                        content_type='practice_book', paper_kind=?, bank_scope='student',
                        owner_type='student', owner_id=?, sort_order=?, depth=?, copy_policy='copy_allowed',
                        visibility='private', status='active', updated_at=datetime('now')
                    WHERE node_uid=?
                    """,
                    (
                        parent_node_uid, title, resource_uid, resource_uid,
                        source_ref_id, type_label, f"ai_generated_{type_key}",
                        int(student_id), int(row["id"]), node_depth, node_uid,
                    ),
                )
            else:
                node_uid = _unique_node_uid(db, "file")
                db.execute(
                    """
                    INSERT INTO question_bank_resource_nodes (
                        node_uid, node_kind, parent_node_uid, title,
                        resource_table, resource_id, resource_uid,
                        source_resource_uid, source_category, source_ref_id, source_label,
                        content_type, paper_kind, bank_scope, owner_type, owner_id,
                        sort_order, depth, copy_policy, visibility, status, created_at, updated_at
                    ) VALUES (?, 'file', ?, ?, 'learning_practice_books', ?, ?,
                              ?, 'ai_generated', ?, ?, 'practice_book', ?,
                              'student', 'student', ?, ?, ?, 'copy_allowed', 'private', 'active',
                              COALESCE(?, datetime('now')), datetime('now'))
                    """,
                    (
                        node_uid, parent_node_uid, title, resource_id, resource_uid,
                        resource_uid, source_ref_id, type_label, f"ai_generated_{type_key}",
                        int(student_id), int(row["id"]), node_depth, row["created_at"],
                    ),
                )

        stale_rows = db.execute(
            """
            SELECT node_uid, resource_id, resource_uid
            FROM question_bank_resource_nodes
            WHERE resource_table='learning_practice_books' AND bank_scope='student'
              AND owner_type='student' AND owner_id=? AND status='active'
            """,
            (int(student_id),),
        ).fetchall()
        for stale in stale_rows:
            if str(stale["resource_id"] or "") in active_ids:
                continue
            db.execute(
                "UPDATE question_bank_resource_nodes SET status='inactive', updated_at=datetime('now') WHERE node_uid=?",
                (stale["node_uid"],),
            )
            if stale["resource_uid"]:
                db.execute(
                    "UPDATE question_bank_resource_uids SET status='inactive', updated_at=datetime('now') WHERE resource_uid=?",
                    (stale["resource_uid"],),
                )
        stale_groups = db.execute(
            """
            SELECT node_uid, resource_id
            FROM question_bank_resource_nodes
            WHERE resource_table='learning_practice_book_groups' AND bank_scope='student'
              AND owner_type='student' AND owner_id=? AND status='active'
            """,
            (int(student_id),),
        ).fetchall()
        for group in stale_groups:
            if str(group["resource_id"] or "") not in active_group_ids:
                db.execute(
                    "UPDATE question_bank_resource_nodes SET status='inactive', updated_at=datetime('now') WHERE node_uid=?",
                    (group["node_uid"],),
                )
        stale_batches = db.execute(
            """
            SELECT node_uid, resource_id
            FROM question_bank_resource_nodes
            WHERE resource_table='learning_practice_book_batches' AND bank_scope='student'
              AND owner_type='student' AND owner_id=? AND status='active'
            """,
            (int(student_id),),
        ).fetchall()
        for batch in stale_batches:
            if str(batch["resource_id"] or "") not in active_batch_ids:
                db.execute(
                    "UPDATE question_bank_resource_nodes SET status='inactive', updated_at=datetime('now') WHERE node_uid=?",
                    (batch["node_uid"],),
                )
        db.commit()


def _sync_student_upload_nodes(db, student_id: int) -> None:
    """Expose the student's own staging uploads without approving questions."""
    ensure_question_upload_staging_tables(db)
    batches = db.execute(
        """SELECT b.upload_id, b.source_filename, b.paper_title, b.status,
                  EXISTS(SELECT 1 FROM question_bank_resource_nodes n
                         WHERE n.resource_table='question_bank_papers' AND n.resource_id=b.paper_id
                           AND n.bank_scope='student' AND n.owner_type='student'
                           AND n.owner_id=? AND n.status='active') AS has_formal_node
           FROM question_bank_upload_batches b
           WHERE b.owner_type='student' AND b.owner_id=? AND b.bank_scope='student'""",
        (student_id, str(student_id)),
    ).fetchall()
    active_ids = []
    for batch in batches:
        if batch["status"] == "discarded" or batch["has_formal_node"]:
            continue
        active_ids.append(str(batch["upload_id"]))
        parent = _ensure_source_category_folder(db, "user_upload")
        db.execute(
            """INSERT INTO question_bank_resource_nodes (
                node_uid,node_kind,parent_node_uid,title,resource_table,resource_id,
                source_category,source_ref_id,source_label,content_type,bank_scope,
                owner_type,owner_id,sort_order,depth,copy_policy,visibility,status,created_at,updated_at
            ) VALUES (?, 'file', ?, ?, 'question_bank_upload_batches', ?,
                      'user_upload', ?, '用户上传', 'pending_upload', 'student',
                      'student', ?, 0, 1, 'private', 'private', 'active', datetime('now'), datetime('now'))
            ON CONFLICT(node_uid) DO UPDATE SET title=excluded.title, status='active'
            """,
            (f"QB-FL-{batch['upload_id']}", parent["node_uid"],
             batch["paper_title"] or batch["source_filename"] or "用户上传资料",
             batch["upload_id"], batch["upload_id"], student_id),
        )
    stale_filter = ""
    params: list[Any] = [student_id]
    if active_ids:
        stale_filter = " AND resource_id NOT IN (" + ",".join("?" for _ in active_ids) + ")"
        params.extend(active_ids)
    db.execute(
        """UPDATE question_bank_resource_nodes SET status='inactive'
           WHERE resource_table='question_bank_upload_batches' AND bank_scope='student'
             AND owner_type='student' AND owner_id=? AND status='active'""" + stale_filter,
        params,
    )
    db.commit()


def _student_upload_batch(db, node, student_id: int):
    return db.execute(
        """SELECT * FROM question_bank_upload_batches WHERE upload_id=?
           AND owner_type='student' AND owner_id=? AND bank_scope='student' AND status<>'discarded'""",
        (str(node["resource_id"]), str(student_id)),
    ).fetchone()


def _student_upload_asset_root(batch) -> Path | None:
    if not batch or not batch["cache_path"] or not batch["source_path"]:
        return None
    from app.services.user_upload_cache import USER_UPLOAD_ROOT
    package = Path(batch["cache_path"]).resolve()
    source = Path(batch["source_path"]).resolve()
    root = source.parent if source.is_file() else source
    if USER_UPLOAD_ROOT not in package.parents or package not in root.parents or not root.is_dir():
        return None
    return root


def _student_upload_grading(record: dict) -> dict:
    """Display original-paper results; corrections still count as wrong."""
    grading = record.get("grading") if isinstance(record.get("grading"), dict) else {}
    status = str(grading.get("status") or "")
    # Some packages use corrected_correct for visible edits made at an unknown
    # time. Only confirmed corrections or a recorded historical error count.
    corrected = status == "wrong_corrected" or grading.get("corrected_after_grading") is True
    corrected = corrected or (record.get("is_wrong") is True and grading.get("current_answer_is_correct") is True and not grading.get("needs_confirmation"))
    if record.get("is_wrong") is True or corrected or status in {"wrong", "wrong_marked_current_correct"} or grading.get("current_answer_is_correct") is False:
        state = "wrong"
    elif grading.get("needs_confirmation") is True:
        state = "needs_review"
    elif grading.get("current_answer_is_correct") is True or status == "correct":
        state = "correct"
    else:
        state = "unknown"
    return {"state": state, "corrected": corrected,
            "needs_confirmation": grading.get("needs_confirmation") is True,
            "note": str(grading.get("note") or grading.get("basis") or "")}


def _student_upload_preview(db, node, student_id: int):
    batch = _student_upload_batch(db, node, student_id)
    if not batch:
        return jsonify({"ok": False, "error": "upload_not_found"}), 404
    from app.services.real_paper.question_builder import _adapt_record
    assets_base = f"/api/student/question-bank/nodes/{node['node_uid']}/assets/"
    rows = db.execute(
        """SELECT tmp_qid,item_order,payload_json FROM question_bank_upload_staging_items
           WHERE upload_id=? AND status<>'discarded'
             AND COALESCE(review_action,'')<>'source_record_superseded' ORDER BY item_order,id""",
        (batch["upload_id"],),
    ).fetchall()
    questions = []
    for row in rows:
        parsed = json.loads(row["payload_json"] or "{}")
        record = dict(parsed.get("raw_record") or {})
        record.update(qid=row["tmp_qid"], index=row["item_order"])
        paper_id = str(batch["paper_id"] or "")
        question = _adapt_record(record, paper_id, assets_base, str(batch["subject_name"] or ""))
        question["source_grading"] = _student_upload_grading(record)
        # Legacy answer metadata uses the formal paper image proxy. Pending
        # uploads need the same images through their owner-checked node route.
        formal_asset_prefix = f"/api/real-papers/{quote(paper_id, safe='')}/assets/"
        for part in [question, *(question.get("sub_questions") or [])]:
            for field in ("answer", "analysis"):
                part[field] = str(part.get(field) or "").replace(formal_asset_prefix, assets_base)
        questions.append(question)
    return jsonify({"ok": True, "data": {
        "node": _node_payload(node), "review_status": batch["status"], "can_practice": False,
        "paper": {"paper_id": batch["paper_id"], "paper_title": batch["paper_title"], "subject_name": batch["subject_name"]},
        "page_title": batch["paper_title"] or batch["source_filename"],
        "page_record_count": len(questions), "questions": questions, "assets_base": assets_base,
        "mistake_qids": [], "attempt_states": [],
    }})


def _student_direct_child_counts(
    db,
    parent_node_uids: list[str],
    student_id: int,
    content_origin: str,
) -> dict[str, int]:
    parent_uids = [str(uid) for uid in parent_node_uids if str(uid)]
    if not parent_uids:
        return {}
    placeholders = ",".join("?" for _ in parent_uids)
    filters = [
        f"c.parent_node_uid IN ({placeholders})",
        "c.status='active'",
        "c.bank_scope='student'",
        "c.owner_type='student'",
        "c.owner_id=?",
    ]
    params: list[Any] = [*parent_uids, int(student_id)]
    distributed_sql = _student_distributed_node_sql("c")
    if content_origin == "teacher_distributed":
        filters.append(distributed_sql)
    elif content_origin == "ai_generated":
        filters.append("c.source_category='ai_generated'")
    elif content_origin == "student_upload":
        filters.append(f"NOT ({distributed_sql}) AND c.source_category<>'ai_generated'")
    rows = db.execute(
        f"""
        SELECT c.parent_node_uid, COUNT(*) AS child_count
        FROM question_bank_resource_nodes c
        WHERE {' AND '.join(filters)}
        GROUP BY c.parent_node_uid
        """,
        params,
    ).fetchall()
    return {str(row["parent_node_uid"]): int(row["child_count"] or 0) for row in rows}


@bp.get("/student/question-bank/nodes")
def student_question_bank_nodes():
    db = get_db()
    _ensure_tables(db)
    student_id = _bound_student_identity(db)
    if not student_id:
        return jsonify({"ok": False, "error": "bound_student_required"}), 401
    _sync_student_generated_practice_books(db, student_id)
    _sync_student_upload_nodes(db, student_id)
    parent = str(request.args.get("parent_node_uid") or "").strip()
    node_kind = str(request.args.get("node_kind") or "").strip()
    source_category = str(request.args.get("source_category") or "").strip()
    content_origin = str(request.args.get("content_origin") or "").strip()
    keyword = str(request.args.get("q") or "").strip()
    limit = min(max(int(request.args.get("limit") or 100), 1), 300)
    distributed_sql = _student_distributed_node_sql("n")
    category_sql = "n.content_type='source_category_folder'"
    owned_sql = "(n.bank_scope='student' AND n.owner_type='student' AND n.owner_id=?)"
    filters = ["n.status='active'", f"({category_sql} OR {owned_sql})"]
    params: list[Any] = [student_id]
    if parent:
        filters.append("n.parent_node_uid=?")
        params.append(parent)
    else:
        filters.append("(n.parent_node_uid IS NULL OR n.parent_node_uid='')")
    if node_kind and node_kind != "all":
        filters.append("n.node_kind=?")
        params.append(node_kind)
    if source_category and source_category != "all":
        filters.append("n.source_category=?")
        params.append(source_category)
    if content_origin == "teacher_distributed":
        filters.append(f"(({category_sql} AND n.source_category<>'ai_generated') OR {distributed_sql})")
    elif content_origin == "ai_generated":
        filters.append("((n.content_type='source_category_folder' AND n.source_category='ai_generated') OR (n.bank_scope='student' AND n.owner_type='student' AND n.owner_id=? AND n.source_category='ai_generated'))")
        params.append(student_id)
    elif content_origin == "student_upload":
        filters.append(f"(({category_sql} AND n.source_category<>'ai_generated') OR (NOT ({distributed_sql}) AND n.source_category<>'ai_generated'))")
    if keyword:
        filters.append("n.title LIKE ?")
        params.append(f"%{keyword}%")
    params.append(limit)
    rows = db.execute(
        f"""
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
               CASE
                 WHEN n.resource_table='learning_practice_books' THEN (
                   SELECT COUNT(*)
                   FROM learning_practice_book_items pbi
                   WHERE pbi.book_id=CAST(n.resource_id AS INTEGER)
                 )
                 WHEN n.resource_table='question_bank_upload_batches' THEN (
                   SELECT COUNT(*) FROM question_bank_upload_staging_items si
                   WHERE si.upload_id=n.resource_id AND si.status<>'discarded'
                     AND COALESCE(si.review_action,'')<>'source_record_superseded'
                 )
                 WHEN n.resource_table='question_bank_papers' THEN (
                   SELECT COUNT(*) FROM question_bank_paper_questions pq WHERE pq.paper_id=n.resource_id
                 )
                 ELSE 0
               END AS question_count,
               {distributed_sql} AS distributed_by_teacher
        FROM question_bank_resource_nodes n
        WHERE {' AND '.join(filters)}
        ORDER BY CASE n.node_kind WHEN 'folder' THEN 0 WHEN 'file' THEN 1 ELSE 2 END,
                 n.sort_order, n.created_at DESC, n.node_uid
        LIMIT ?
        """,
        params,
    ).fetchall()
    folder_child_counts = _student_direct_child_counts(
        db,
        [str(row["node_uid"] or "") for row in rows if str(row["node_kind"] or "") == "folder"],
        student_id,
        content_origin,
    )
    practice_map = _student_node_practice_map(
        db,
        student_id,
        [str(row["node_uid"] or "") for row in rows],
    )
    listed_book_ids = []
    for row in rows:
        if str(row["resource_table"] or "") != "learning_practice_books":
            continue
        try:
            listed_book_ids.append(int(row["resource_id"] or 0))
        except (TypeError, ValueError):
            continue
    teacher_book_ids = _teacher_task_practice_book_ids(db, listed_book_ids)
    parent_payload = None
    if parent:
        parent_row = db.execute(
            """
            SELECT n.*,
                   (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
                   EXISTS(SELECT 1 FROM question_bank_resource_copy_events e WHERE e.target_node_uid=n.node_uid AND e.copied_by_type='teacher') AS distributed_by_teacher
            FROM question_bank_resource_nodes n
            WHERE n.node_uid=? AND n.status='active'
              AND (
                  n.content_type='source_category_folder'
                  OR (n.bank_scope='student' AND n.owner_type='student' AND n.owner_id=?)
              )
            LIMIT 1
            """,
            (parent, student_id),
        ).fetchone()
        if not parent_row:
            return jsonify({"ok": False, "error": "parent_not_allowed"}), 403
        parent_payload = _node_payload(parent_row)
    items = []
    for row in rows:
        item = _node_payload(row)
        item["can_delete"] = _student_generated_node_can_delete(row, teacher_book_ids)
        if str(row["node_kind"] or "") == "folder":
            item["child_count"] = folder_child_counts.get(str(row["node_uid"] or ""), 0)
        item.update(practice_map.get(str(row["node_uid"] or ""), {
            "has_practiced": False,
            "practice_count": 0,
            "last_practiced_at": "",
        }))
        items.append(item)
    return jsonify({"ok": True, "data": {"parent": parent_payload, "items": items}})


@bp.delete("/student/question-bank/nodes/<node_uid>")
def delete_student_generated_question_bank_node(node_uid: str):
    db = get_db()
    _ensure_tables(db)
    payload = request.get_json(silent=True) or {}
    student_id = _bound_student_identity(db, payload)
    if not student_id:
        return jsonify({"ok": False, "error": "bound_student_required"}), 401

    # Refresh the derived catalog before resolving the target. This prevents a
    # stale/inactive node from being used as a deletion handle.
    _sync_student_generated_practice_books(db, student_id)
    node = _student_owned_question_bank_node(db, student_id, node_uid)
    if not node:
        return jsonify({"ok": False, "error": "node_not_found"}), 404

    candidate_ids: list[int] = []
    if (
        str(node["node_kind"] or "") == "file"
        and str(node["resource_table"] or "") == "learning_practice_books"
    ):
        try:
            candidate_ids = [int(node["resource_id"] or 0)]
        except (TypeError, ValueError):
            candidate_ids = []
    elif (
        str(node["node_kind"] or "") == "folder"
        and str(node["resource_table"] or "") == "learning_practice_book_batches"
        and str(node["content_type"] or "") == "generated_practice_batch"
    ):
        candidate_ids = [
            int(row["resource_id"])
            for row in db.execute(
                """
                SELECT resource_id
                FROM question_bank_resource_nodes
                WHERE parent_node_uid=? AND status='active'
                  AND bank_scope='student' AND owner_type='student' AND owner_id=?
                  AND node_kind='file' AND resource_table='learning_practice_books'
                ORDER BY sort_order, node_uid
                """,
                (node_uid, int(student_id)),
            ).fetchall()
            if str(row["resource_id"] or "").isdigit()
        ]
    else:
        return jsonify({"ok": False, "error": "student_generated_delete_forbidden"}), 403

    candidate_ids = sorted({book_id for book_id in candidate_ids if book_id > 0})
    if not candidate_ids:
        return jsonify({"ok": False, "error": "generated_content_not_found"}), 404

    placeholders = ",".join("?" for _ in candidate_ids)
    books = db.execute(
        f"""
        SELECT id, student_id, category, subject, term, name, source, status, created_at
        FROM learning_practice_books
        WHERE id IN ({placeholders}) AND student_id=?
        ORDER BY id
        """,
        (*candidate_ids, int(student_id)),
    ).fetchall()
    if len(books) != len(candidate_ids):
        return jsonify({"ok": False, "error": "student_generated_delete_forbidden"}), 403

    teacher_book_ids = _teacher_task_practice_book_ids(db, candidate_ids)
    book_types = {_generated_practice_book_type(book)[0] for book in books}
    if (
        teacher_book_ids
        or not book_types
        or not book_types.issubset(STUDENT_DELETABLE_GENERATED_TYPES)
        or not _student_generated_node_can_delete(node, teacher_book_ids)
    ):
        return jsonify({"ok": False, "error": "student_generated_delete_forbidden"}), 403

    db.executemany(
        "DELETE FROM learning_practice_book_items WHERE book_id=?",
        [(book_id,) for book_id in candidate_ids],
    )
    db.executemany(
        "DELETE FROM learning_practice_books WHERE id=? AND student_id=?",
        [(book_id, int(student_id)) for book_id in candidate_ids],
    )
    db.commit()
    _sync_student_generated_practice_books(db, student_id)
    return jsonify({"ok": True, "data": {
        "node_uid": node_uid,
        "deleted_count": len(candidate_ids),
        "book_ids": candidate_ids,
    }})


@bp.get("/student/question-bank/summary")
def student_question_bank_summary():
    db = get_db()
    _ensure_tables(db)
    student_id = _bound_student_identity(db)
    if not student_id:
        return jsonify({"ok": False, "error": "bound_student_required"}), 401
    _sync_student_generated_practice_books(db, student_id)
    _sync_student_upload_nodes(db, student_id)
    base_where = "status='active' AND bank_scope='student' AND owner_type='student' AND owner_id=?"
    by_kind = {
        str(row["node_kind"]): int(row["count"])
        for row in db.execute(
            f"SELECT node_kind, COUNT(*) AS count FROM question_bank_resource_nodes WHERE {base_where} GROUP BY node_kind",
            (student_id,),
        ).fetchall()
    }
    by_source = [
        {
            "source_category": str(row["source_category"] or "unlabeled"),
            "label": SOURCE_LABELS.get(str(row["source_category"] or ""), str(row["source_category"] or "未标注")),
            "count": int(row["count"]),
        }
        for row in db.execute(
            f"""
            SELECT COALESCE(source_category, '') AS source_category, COUNT(*) AS count
            FROM question_bank_resource_nodes
            WHERE {base_where}
            GROUP BY COALESCE(source_category, '')
            ORDER BY count DESC
            """,
            (student_id,),
        ).fetchall()
    ]
    distributed = int(
        db.execute(
            """
            SELECT COUNT(*)
            FROM question_bank_resource_nodes n
            WHERE n.status='active' AND n.bank_scope='student' AND n.owner_type='student' AND n.owner_id=?
              AND EXISTS(
                  WITH RECURSIVE ancestors(node_uid, parent_node_uid) AS (
                      SELECT n.node_uid, n.parent_node_uid
                      UNION ALL
                      SELECT p.node_uid, p.parent_node_uid
                      FROM question_bank_resource_nodes p
                      JOIN ancestors a ON p.node_uid=a.parent_node_uid
                  )
                  SELECT 1 FROM ancestors a
                  JOIN question_bank_resource_copy_events e ON e.target_node_uid=a.node_uid
                  WHERE e.copied_by_type='teacher'
              )
            """,
            (student_id,),
        ).fetchone()[0]
    )
    generated_node_count = int(
        db.execute(
            f"SELECT COUNT(*) FROM question_bank_resource_nodes WHERE {base_where} AND source_category='ai_generated'",
            (student_id,),
        ).fetchone()[0]
    )
    generated = int(
        db.execute(
            f"""
            SELECT COUNT(*) FROM question_bank_resource_nodes
            WHERE {base_where} AND source_category='ai_generated'
              AND resource_table='learning_practice_books' AND node_kind='file'
            """,
            (student_id,),
        ).fetchone()[0]
    )
    total = sum(by_kind.values())
    return jsonify({"ok": True, "data": {
        "total": total,
        "by_kind": by_kind,
        "by_source": by_source,
        "by_origin": {
            "teacher_distributed": distributed,
            "ai_generated": generated,
            "student_upload": max(0, total - distributed - generated_node_count),
        },
    }})


def _student_owned_question_bank_node(db, student_id: int, node_uid: str):
    return db.execute(
        f"""
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count,
               {_student_distributed_node_sql("n")} AS distributed_by_teacher
        FROM question_bank_resource_nodes n
        WHERE n.node_uid=? AND n.status='active' AND n.bank_scope='student'
          AND n.owner_type='student' AND n.owner_id=?
        LIMIT 1
        """,
        (node_uid, student_id),
    ).fetchone()


@bp.get("/student/question-bank/nodes/<node_uid>/preview")
def student_question_bank_node_preview(node_uid: str):
    db = get_db()
    _ensure_tables(db)
    student_id = _bound_student_identity(db)
    if not student_id:
        return jsonify({"ok": False, "error": "bound_student_required"}), 401
    node = _student_owned_question_bank_node(db, student_id, node_uid)
    if not node:
        return jsonify({"ok": False, "error": "node_not_allowed"}), 403
    if str(node["resource_table"] or "") == "question_bank_upload_batches":
        return _student_upload_preview(db, node, student_id)
    if str(node["node_kind"] or "") != "file" or str(node["resource_table"] or "") != "question_bank_papers":
        return jsonify({"ok": False, "error": "node_is_not_previewable"}), 400
    paper_id = str(node["resource_id"] or "")
    paper = db.execute("SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1", (paper_id,)).fetchone()
    if not paper:
        return jsonify({"ok": False, "error": "paper_not_found"}), 404
    assets_base = (
        f"/api/student/question-bank/nodes/{node_uid}/assets/"
        if _paper_page_json_path(paper)
        else _paper_assets_base(paper)
    )
    rows = db.execute(
        """
        SELECT pq.*, q.qid AS formal_qid, q.payload_uri AS formal_payload_uri
        FROM question_bank_paper_questions pq
        LEFT JOIN question_bank_questions q ON q.id=pq.question_id
        WHERE pq.paper_id=?
        ORDER BY COALESCE(pq.question_order, 999999), pq.question_no, pq.qid, pq.question_id
        LIMIT 500
        """,
        (paper_id,),
    ).fetchall()
    questions = [_question_preview_payload(db, row, paper_id, assets_base) for row in rows]
    mistake_qids: list[str] = []
    attempt_states: list[dict] = []
    try:
        from app.services.real_paper.catalog import _load_paper_attempt_states, _load_paper_mistake_qids

        mistake_qids = _load_paper_mistake_qids(
            db,
            student_id,
            str(paper["paper_title"] or ""),
            paper_id,
        )
        attempt_states = _load_paper_attempt_states(db, student_id, paper_id)
    except Exception:
        current_app.logger.exception("load student question-bank mistake items failed")
    return jsonify({"ok": True, "data": {
        "node": _node_payload(node),
        "paper": dict(paper),
        "questions": questions,
        "mistake_qids": mistake_qids,
        "attempt_states": attempt_states,
        "assets_base": assets_base,
        **_paper_page_payload(db, paper, assets_base),
    }})


@bp.get("/student/question-bank/nodes/<node_uid>/assets/<path:asset_path>")
def student_question_bank_node_asset(node_uid: str, asset_path: str):
    db = get_db()
    _ensure_tables(db)
    student_id = _bound_student_identity(db)
    if not student_id:
        abort(401)
    node = _student_owned_question_bank_node(db, student_id, node_uid)
    if node and str(node["resource_table"] or "") == "question_bank_upload_batches":
        root = _student_upload_asset_root(_student_upload_batch(db, node, student_id))
        if not root:
            abort(404)
        safe = (root / str(asset_path).replace("\\", "/")).resolve()
        if root not in safe.parents or not safe.is_file() or safe.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
            abort(404)
        return send_from_directory(safe.parent, safe.name, max_age=0, conditional=True)
    if not node or str(node["node_kind"] or "") != "file" or str(node["resource_table"] or "") != "question_bank_papers":
        abort(404)
    paper = db.execute("SELECT * FROM question_bank_papers WHERE paper_id=? LIMIT 1", (str(node["resource_id"] or ""),)).fetchone()
    page_path = _paper_page_json_path(paper)
    if not page_path:
        abort(404)
    root = page_path.parent.resolve()
    safe = (root / str(asset_path or "").replace("\\", "/")).resolve()
    if safe == root or root not in safe.parents or not safe.exists() or safe.is_dir():
        abort(404)
    is_svg = safe.suffix.lower() == ".svg"
    return send_from_directory(
        safe.parent,
        safe.name,
        max_age=0 if is_svg else 60 * 60 * 24 * 30,
        conditional=True,
        mimetype="image/svg+xml" if is_svg else None,
    )


@bp.post("/student/question-bank/import-standard-folder")
def student_import_standard_question_bank_folder():
    payload = _request_upload_payload()
    db = get_db()
    _ensure_tables(db)
    ensure_question_upload_staging_tables(db)
    student_id = _bound_student_identity(db, payload)
    if not student_id:
        return jsonify({"ok": False, "error": "bound_student_required"}), 401
    try:
        subject_id = int(payload.get("subject_id") or 82)
    except (TypeError, ValueError):
        subject_id = 82
    try:
        grade_id = int(payload.get("grade_id") or 1)
    except (TypeError, ValueError):
        grade_id = 1
    package: Path | None = None
    try:
        upload_id = _new_upload_id()
        package, root, _ = _cache_request_source(
            db, payload=payload, upload_id=upload_id,
            owner_type="student", owner_id=student_id,
        )
        page_jsons = _find_standard_page_jsons(root)
        if page_jsons:
            data = _stage_standard_folder_import(
                db, root=root, page_jsons=page_jsons, bank_scope="student",
                owner_type="student", owner_id=student_id, subject_id=subject_id,
                grade_id=grade_id, title=str(payload.get("title") or payload.get("_upload_source_name") or ""),
                upload_id=upload_id, cache_path=package,
            )
        else:
            data = _stage_raw_material_upload(
                db, upload_id=upload_id, root=root, cache_path=package,
                bank_scope="student", owner_type="student", owner_id=student_id,
                subject_id=subject_id, title=str(payload.get("title") or payload.get("_upload_source_name") or ""),
            )
    except ValueError as exc:
        remove_uncommitted_package(package)
        status = 404 if str(exc) == "source_path_not_found" else 400
        return jsonify({"ok": False, "error": str(exc)}), status
    except Exception:
        remove_uncommitted_package(package)
        raise
    return jsonify({"ok": True, "data": data})


def _copy_node_tree(db, source_row, target_parent_uid: str, target_scope: str, owner_type: str, owner_id: int) -> tuple[str, int]:
    node_kind = str(source_row["node_kind"])
    if node_kind == "question":
        raise RuntimeError("question_node_copy_not_supported")
    new_uid = _unique_node_uid(db, node_kind)
    parent_depth = 0
    if target_parent_uid:
        parent = _fetch_node(db, target_parent_uid)
        parent_depth = int(parent["depth"] or 0) + 1 if parent else 0
    source_node_uid = str(source_row["source_node_uid"] or source_row["node_uid"])
    source_resource_value = source_row["source_resource_uid"] or source_row["resource_uid"]
    source_resource_uid = str(source_resource_value) if source_resource_value else None
    db.execute(
        """
        INSERT INTO question_bank_resource_nodes (
            node_uid, node_kind, parent_node_uid, title,
            resource_table, resource_id, resource_uid,
            source_node_uid, source_resource_uid, source_category, source_ref_id, source_label,
            content_type, paper_kind, bank_scope, owner_type, owner_id,
            sort_order, depth, copy_policy, visibility, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copy_allowed', 'private', 'active', datetime('now'), datetime('now'))
        """,
        (
            new_uid,
            node_kind,
            target_parent_uid or None,
            str(source_row["title"] or ""),
            source_row["resource_table"],
            source_row["resource_id"],
            source_row["resource_uid"],
            source_node_uid,
            source_resource_uid,
            source_row["source_category"],
            source_row["source_ref_id"],
            source_row["source_label"],
            source_row["content_type"],
            source_row["paper_kind"],
            target_scope,
            owner_type,
            owner_id,
            int(source_row["sort_order"] or 0),
            parent_depth,
        ),
    )
    children = db.execute(
        """
        SELECT *
        FROM question_bank_resource_nodes
        WHERE parent_node_uid=? AND status='active' AND node_kind<>'question'
        ORDER BY sort_order, node_uid
        """,
        (source_row["node_uid"],),
    ).fetchall()
    copied_count = 1
    for child in children:
        _, child_count = _copy_node_tree(db, child, new_uid, target_scope, owner_type, owner_id)
        copied_count += child_count
    return new_uid, copied_count


def _find_existing_copy(db, source_row, target_parent_uid: str, target_scope: str, owner_type: str, owner_id: int):
    """Return an existing copy of the same source in the same destination."""
    source_node_uid = str(source_row["source_node_uid"] or source_row["node_uid"] or "")
    source_resource_uid = str(source_row["source_resource_uid"] or source_row["resource_uid"] or "")
    return db.execute(
        """
        SELECT *
        FROM question_bank_resource_nodes
        WHERE status='active'
          AND bank_scope=? AND owner_type=? AND owner_id=?
          AND COALESCE(parent_node_uid, '')=?
          AND (
              source_node_uid=?
              OR (?<>'' AND (resource_uid=? OR source_resource_uid=?))
          )
        ORDER BY created_at, node_uid
        LIMIT 1
        """,
        (
            target_scope,
            owner_type,
            owner_id,
            target_parent_uid or "",
            source_node_uid,
            source_resource_uid,
            source_resource_uid,
            source_resource_uid,
        ),
    ).fetchone()


def _resolve_copy_source(db, identifier_key: str, identifier_value: str):
    if identifier_key == "node_uid":
        return _fetch_node(db, identifier_value), None
    if identifier_key != "resource_uid":
        return None, "invalid_identifier_key"
    resource = db.execute(
        "SELECT * FROM question_bank_resource_uids WHERE resource_uid=? AND status='active' LIMIT 1",
        (identifier_value,),
    ).fetchone()
    if not resource:
        # Resource IDs are often transferred between the admin and school
        # clients through a narrow input.  Accept a sufficiently specific,
        # unique prefix, but never guess when more than one resource matches.
        candidates = db.execute(
            """
            SELECT *
              FROM question_bank_resource_uids
             WHERE resource_uid LIKE ? AND status='active'
             ORDER BY resource_uid
             LIMIT 2
            """,
            (f"{identifier_value}%",),
        ).fetchall() if identifier_value.startswith("QB-") and len(identifier_value) >= 12 else []
        if len(candidates) > 1:
            return None, "source_resource_ambiguous"
        resource = candidates[0] if len(candidates) == 1 else None
    if not resource:
        return None, "source_resource_not_found"
    if str(resource["copy_policy"] or "copy_allowed") == "copy_forbidden":
        return None, "source_copy_forbidden"
    source = db.execute(
        """
        SELECT n.*,
               (SELECT COUNT(*) FROM question_bank_resource_nodes c WHERE c.parent_node_uid=n.node_uid AND c.status='active') AS child_count
        FROM question_bank_resource_nodes n
        WHERE n.resource_uid=? AND n.status='active'
          AND (n.source_node_uid IS NULL OR n.source_node_uid='')
        ORDER BY CASE n.bank_scope WHEN 'system' THEN 0 ELSE 1 END, n.created_at, n.node_uid
        LIMIT 1
        """,
        (identifier_value,),
    ).fetchone()
    if source:
        return source, None
    resource_table = str(resource["resource_table"] or "")
    resource_id = str(resource["resource_id"] or "")
    if resource_table == "question_bank_papers" and resource_id:
        try:
            identity = ensure_paper_resource_identity(db, resource_id)
        except RuntimeError:
            return None, "source_resource_node_not_found"
        return _fetch_node(db, identity["node_uid"]), None
    return None, "source_resource_node_not_found"


def _normalize_copy_identifier_value(identifier_value: str) -> str:
    value = html.unescape(str(identifier_value or "")).translate(COPY_IDENTIFIER_DASHES).strip()
    match = COPY_IDENTIFIER_RE.search(value)
    return (match.group(0) if match else value).upper()


@bp.post("/school/question-bank/copy")
def copy_question_bank_node():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    identifier_key = str(payload.get("identifier_key") or payload.get("key") or "").strip().lower()
    identifier_value = _normalize_copy_identifier_value(
        str(payload.get("identifier_value") or payload.get("value") or "")
    )
    if not identifier_key and not identifier_value:
        legacy_uid = str(payload.get("node_uid") or payload.get("source_node_uid") or payload.get("uid") or "").strip()
        if legacy_uid:
            identifier_key, identifier_value = "node_uid", legacy_uid
    if identifier_key not in {"node_uid", "resource_uid"}:
        return jsonify({"ok": False, "error": "invalid_identifier_key"}), 400
    if not identifier_value:
        return jsonify({"ok": False, "error": "identifier_value_required"}), 400
    target_scope = "school"
    db = get_db()
    _ensure_tables(db)
    if not _can_target_scope(db, teacher, target_scope):
        return jsonify({"ok": False, "error": "school_required"}), 400
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    owner_type = "school"
    owner_id = school_id
    if not owner_id:
        return jsonify({"ok": False, "error": "school_required"}), 400
    source, resolve_error = _resolve_copy_source(db, identifier_key, identifier_value)
    if not source:
        status = 403 if resolve_error == "source_copy_forbidden" else 404
        return jsonify({"ok": False, "error": resolve_error or "source_not_found"}), status
    source_scope = str(source["bank_scope"] or "")
    if source_scope not in {"school", "system"}:
        return jsonify({"ok": False, "error": "source_not_allowed"}), 403
    if source_scope == "school" and (
        str(source["owner_type"] or "") != "school"
        or int(source["owner_id"] or 0) != int(school_id or 0)
    ):
        return jsonify({"ok": False, "error": "source_not_allowed"}), 403
    source_uid = str(source["node_uid"])
    if identifier_key == "resource_uid":
        identifier_value = str(source["resource_uid"] or source["source_resource_uid"] or identifier_value)
    if str(source["node_kind"] or "") == "question":
        return jsonify({"ok": False, "error": "question_node_copy_not_supported"}), 400
    if str(source["content_type"] or "") == "source_category_folder":
        return jsonify({"ok": False, "error": "source_category_folder_copy_forbidden"}), 400
    target_parent_uid = str(payload.get("target_parent_node_uid") or "").strip()
    if target_parent_uid:
        target_parent = _fetch_node(db, target_parent_uid)
        if not target_parent:
            return jsonify({"ok": False, "error": "target_parent_not_found"}), 404
        if str(target_parent["bank_scope"] or "") != target_scope or str(target_parent["owner_type"] or "") != owner_type or int(target_parent["owner_id"] or 0) != int(owner_id):
            return jsonify({"ok": False, "error": "target_parent_not_owned"}), 403
    else:
        source_category = str(source["source_category"] or "user_upload")
        target_parent_uid = str(_ensure_source_category_folder(db, source_category)["node_uid"])
    existing = _find_existing_copy(
        db,
        source,
        target_parent_uid,
        target_scope,
        owner_type,
        int(owner_id),
    )
    if existing:
        return jsonify({"ok": True, "data": {
            "identifier_key": identifier_key,
            "identifier_value": identifier_value,
            "source_node_uid": source_uid,
            "source_resource_uid": str(source["resource_uid"] or source["source_resource_uid"] or ""),
            "target_node_uid": str(existing["node_uid"]),
            "copied_node_count": 0,
            "already_exists": True,
        }})
    target_uid, copied_count = _copy_node_tree(db, source, target_parent_uid, target_scope, owner_type, int(owner_id))
    db.execute(
        """
        INSERT INTO question_bank_resource_copy_events (
            source_node_uid, target_node_uid, copied_by_type, copied_by_id,
            target_owner_type, target_owner_id, copy_mode, copied_at,
            identifier_key, identifier_value
        )
        VALUES (?, ?, 'teacher', ?, ?, ?, 'reference', datetime('now'), ?, ?)
        """,
        (source_uid, target_uid, teacher_id, owner_type, int(owner_id), identifier_key, identifier_value),
    )
    db.commit()
    return jsonify({"ok": True, "data": {
        "identifier_key": identifier_key,
        "identifier_value": identifier_value,
        "source_node_uid": source_uid,
        "source_resource_uid": str(source["resource_uid"] or source["source_resource_uid"] or ""),
        "target_node_uid": target_uid,
        "copied_node_count": copied_count,
        "already_exists": False,
    }})


@bp.get("/school/question-bank/planning-resources")
def question_bank_planning_resources():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        class_id = int(request.args.get("class_id") or 0)
    except (TypeError, ValueError):
        class_id = 0
    resource_scope = str(request.args.get("resource_scope") or "class").strip().lower()
    if not class_id or resource_scope not in {"class", "personal"}:
        return jsonify({"ok": False, "error": "invalid_planning_resource_scope"}), 400

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if class_id not in set(_teacher_class_ids(db, teacher_id)):
        return jsonify({"ok": False, "error": "class_not_managed"}), 403
    raw_student_ids = [part for part in str(request.args.get("student_ids") or "").split(",") if part.strip()]
    try:
        requested_student_ids = sorted({int(value) for value in raw_student_ids})
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_student_ids"}), 400
    if not requested_student_ids:
        requested_student_ids = [
            int(row["id"])
            for row in db.execute(
                "SELECT id FROM student_profiles WHERE class_id=? ORDER BY id",
                (class_id,),
            ).fetchall()
        ]
    if requested_student_ids:
        placeholders = ",".join("?" for _ in requested_student_ids)
        allowed = {
            int(row["id"])
            for row in db.execute(
                f"SELECT id FROM student_profiles WHERE class_id=? AND id IN ({placeholders})",
                (class_id, *requested_student_ids),
            ).fetchall()
        }
        if allowed != set(requested_student_ids):
            return jsonify({"ok": False, "error": "student_scope_mismatch"}), 403
    items = list_planning_resources(
        db,
        class_id=class_id,
        student_ids=requested_student_ids,
        resource_scope=resource_scope,
    )
    progress_matrices = []
    for subject_id in sorted({int(item["subject_id"]) for item in items}):
        subject_items = [item for item in items if int(item["subject_id"]) == subject_id]
        all_file_uids = [
            str(file.get("node_uid") or "")
            for item in subject_items
            for file in item.get("files") or []
            if str(file.get("node_uid") or "")
        ]
        if not all_file_uids:
            all_file_uids = [str(item["node_uid"]) for item in subject_items]
        try:
            papers_by_student = resolve_plan_resource_papers(
                db,
                class_id=class_id,
                student_ids=requested_student_ids,
                subject_id=subject_id,
                resource_scope=resource_scope,
                selection_mode="manual",
                selected_node_uids=all_file_uids,
            )
        except ValueError:
            # Keep the resource list usable even if one personal library does
            # not cover this subject; plan publication will report that exact
            # student scope error.
            continue
        matrix = build_resource_progress_matrix(
            db,
            student_ids=requested_student_ids,
            subject_id=subject_id,
            paper_ids_by_student=papers_by_student,
        )
        matrix.pop("student_paper_order", None)
        progress_matrices.append(matrix)
    return jsonify({"ok": True, "data": {
        "resource_scope": resource_scope,
        "student_count": len(requested_student_ids),
        "items": items,
        "progress_matrices": progress_matrices,
    }})


def _distribute_resource_to_students(db, source, teacher_id: int, student_ids: list[int]):
    """Deliver personal references; retain existing nodes and practice identities."""
    canonical_source_uid = str(source["source_node_uid"] or source["node_uid"])
    resource_uid = str(source["source_resource_uid"] or source["resource_uid"] or "")
    source_category = str(source["source_category"] or "user_upload")
    category_folder_uid = str(_ensure_source_category_folder(db, source_category)["node_uid"])
    distributed: list[dict[str, Any]] = []
    skipped: list[int] = []
    for student_id in sorted(set(student_ids)):
        existing = db.execute(
            """
            SELECT node_uid
            FROM question_bank_resource_nodes
            WHERE bank_scope='student' AND owner_type='student' AND owner_id=?
              AND status='active'
              AND (source_node_uid=? OR (?<>'' AND (resource_uid=? OR source_resource_uid=?)))
            ORDER BY created_at, node_uid
            LIMIT 1
            """,
            (student_id, canonical_source_uid, resource_uid, resource_uid, resource_uid),
        ).fetchone()
        if existing:
            target_uid = str(existing["node_uid"])
            skipped.append(student_id)
        else:
            target_uid, copied_count = _copy_node_tree(
                db, source, category_folder_uid, "student", "student", student_id
            )
            distributed.append({
                "student_id": student_id, "target_node_uid": target_uid,
                "copied_node_count": copied_count,
            })
        # Reusing a personal copy still records the teacher delivery, so origin
        # filters and personal planning can trace it without replacing the node.
        db.execute(
            """
            INSERT INTO question_bank_resource_copy_events (
                source_node_uid, target_node_uid, copied_by_type, copied_by_id,
                target_owner_type, target_owner_id, copy_mode, copied_at,
                identifier_key, identifier_value
            )
            SELECT ?, ?, 'teacher', ?, 'student', ?, 'reference', datetime('now'), 'node_uid', ?
            WHERE NOT EXISTS (
                SELECT 1 FROM question_bank_resource_copy_events
                WHERE source_node_uid=? AND target_node_uid=? AND copied_by_type='teacher'
                  AND target_owner_type='student' AND target_owner_id=?
            )
            """,
            (str(source["node_uid"]), target_uid, teacher_id, student_id, str(source["node_uid"]),
             str(source["node_uid"]), target_uid, student_id),
        )
    return distributed, skipped


def _distribute_resource_to_classes(db, source, teacher_id: int, class_ids: list[int]):
    """A class delivery is a batch of personal deliveries in the same transaction."""
    assigned, skipped_classes = assign_resource_to_classes(
        db, source_node_uid=str(source["node_uid"]), teacher_id=teacher_id, class_ids=class_ids,
    )
    placeholders = ",".join("?" for _ in class_ids)
    student_ids = [int(row["student_id"]) for row in db.execute(
        f"""
        SELECT DISTINCT student_id FROM student_class_bindings
        WHERE class_id IN ({placeholders}) AND status='active'
        ORDER BY student_id
        """,
        class_ids,
    ).fetchall()]
    # An existing class assignment may come from the old metadata-only flow.
    # Always check its members as well, allowing a retry to fill missing copies.
    distributed, skipped_students = _distribute_resource_to_students(db, source, teacher_id, student_ids)
    return {
        "source_node_uid": str(source["node_uid"]),
        "target_type": "class",
        "distributed_class_ids": assigned,
        "skipped_class_ids": skipped_classes,
        "distributed_count": len(assigned),
        "recipient_student_count": len(student_ids),
        "distributed_student_count": len(distributed),
        "distributed": distributed,
        "skipped_student_ids": skipped_students,
    }


@bp.post("/school/question-bank/distribute")
def distribute_question_bank_node():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    node_uid = str(payload.get("node_uid") or payload.get("source_node_uid") or "").strip()
    if not node_uid:
        return jsonify({"ok": False, "error": "node_uid_required"}), 400
    target_type = str(payload.get("target_type") or "student").strip().lower()
    if target_type not in {"class", "student"}:
        return jsonify({"ok": False, "error": "invalid_distribution_target"}), 400

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    school_id = _teacher_school_id(db, teacher)
    visible_sql, visible_args = _node_visible_sql(teacher_id, school_id)
    source = _fetch_node(db, node_uid)
    if not source:
        return jsonify({"ok": False, "error": "node_not_found"}), 404
    allowed_source = db.execute(
        f"SELECT 1 FROM question_bank_resource_nodes WHERE node_uid=? AND {visible_sql} LIMIT 1",
        [node_uid, *visible_args],
    ).fetchone()
    if not allowed_source:
        return jsonify({"ok": False, "error": "node_not_allowed"}), 403
    if str(source["node_kind"] or "") == "question":
        return jsonify({"ok": False, "error": "question_node_copy_not_supported"}), 400
    if str(source["content_type"] or "") == "source_category_folder":
        return jsonify({"ok": False, "error": "source_category_folder_distribution_forbidden"}), 400

    if target_type == "class":
        raw_class_ids = payload.get("class_ids") or []
        if not isinstance(raw_class_ids, list):
            return jsonify({"ok": False, "error": "class_ids_required"}), 400
        try:
            requested_class_ids = sorted({int(value) for value in raw_class_ids if str(value).strip()})
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid_class_ids"}), 400
        if not requested_class_ids:
            return jsonify({"ok": False, "error": "class_ids_required"}), 400
        managed_class_ids = set(_teacher_class_ids(db, teacher_id))
        forbidden = [class_id for class_id in requested_class_ids if class_id not in managed_class_ids]
        if forbidden:
            return jsonify({"ok": False, "error": "class_not_managed", "class_ids": forbidden}), 403
        try:
            result = _distribute_resource_to_classes(db, source, teacher_id, requested_class_ids)
            db.commit()
        except Exception:
            db.rollback()
            raise
        return jsonify({"ok": True, "data": result})

    raw_student_ids = payload.get("student_ids") or []
    if not isinstance(raw_student_ids, list):
        return jsonify({"ok": False, "error": "student_ids_required"}), 400
    try:
        requested_student_ids = sorted({int(value) for value in raw_student_ids if str(value).strip()})
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_student_ids"}), 400
    if not requested_student_ids:
        return jsonify({"ok": False, "error": "student_ids_required"}), 400

    managed_student_ids = set(_teacher_student_ids(db, teacher_id))
    forbidden = [student_id for student_id in requested_student_ids if student_id not in managed_student_ids]
    if forbidden:
        return jsonify({"ok": False, "error": "student_not_managed", "student_ids": forbidden}), 403

    try:
        distributed, skipped = _distribute_resource_to_students(db, source, teacher_id, requested_student_ids)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify(
        {
            "ok": True,
            "data": {
                "source_node_uid": str(source["node_uid"]),
                "target_type": "student",
                "distributed": distributed,
                "skipped_student_ids": skipped,
                "distributed_count": len(distributed),
            },
        }
    )
