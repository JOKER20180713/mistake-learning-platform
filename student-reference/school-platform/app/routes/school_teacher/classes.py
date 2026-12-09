# -*- coding: utf-8 -*-
from __future__ import annotations

import secrets
import re
from difflib import SequenceMatcher
from typing import Any

from flask import Blueprint, jsonify, request

from app.db import (
    BIND_KEY_ALPHABET,
    BIND_KEY_FORMAT,
    BIND_KEY_GENERATION_NOTE,
    BIND_KEY_GROUP_LEN,
    BIND_KEY_GROUPS,
    BIND_KEY_PREFIX,
    _make_unique_student_bind_key,
    get_db,
)
from app.routes.authteachers import decode_jwt, _valid_or_first_id

bp = Blueprint("school_teacher_classes", __name__)


def _current_teacher() -> dict[str, Any] | None:
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    data = decode_jwt(parts[1])
    if not data or "school" not in data.get("roles", []):
        return None
    return data


def _ensure_tables(db) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS teacher_class_roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id INTEGER NOT NULL,
            class_id INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT 'owner',
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE(teacher_id, class_id),
            FOREIGN KEY(teacher_id) REFERENCES teacher_profiles(id) ON DELETE CASCADE,
            FOREIGN KEY(class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS school_org_class_student_bind_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL,
            teacher_id INTEGER NOT NULL,
            bind_key TEXT NOT NULL COLLATE NOCASE UNIQUE,
            is_active INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE,
            FOREIGN KEY(teacher_id) REFERENCES teacher_profiles(id) ON DELETE CASCADE
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS school_org_class_teacher_bind_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL,
            created_by_teacher_id INTEGER NOT NULL,
            bind_key TEXT NOT NULL COLLATE NOCASE UNIQUE,
            is_active INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE,
            FOREIGN KEY(created_by_teacher_id) REFERENCES teacher_profiles(id) ON DELETE CASCADE
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS student_class_bindings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            class_id INTEGER NOT NULL,
            bind_key_id INTEGER,
            bound_by_account_id INTEGER,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE(student_id, class_id),
            FOREIGN KEY(student_id) REFERENCES student_profiles(id) ON DELETE CASCADE,
            FOREIGN KEY(class_id) REFERENCES school_org_classes(id) ON DELETE CASCADE,
            FOREIGN KEY(bind_key_id) REFERENCES school_org_class_student_bind_keys(id) ON DELETE SET NULL,
            FOREIGN KEY(bound_by_account_id) REFERENCES identity_accounts(id) ON DELETE SET NULL
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_teacher_class_teacher ON teacher_class_roles(teacher_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_teacher_class_key_class ON school_org_class_teacher_bind_keys(class_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_student_class_student ON student_class_bindings(student_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_student_class_class ON student_class_bindings(class_id)")
    _ensure_owned_source_columns(db, "school_org_classes")
    _ensure_owned_source_columns(db, "student_profiles")


def _ensure_owned_source_columns(db, table: str) -> None:
    columns = {str(row["name"] if hasattr(row, "keys") else row[1]) for row in db.execute(f"PRAGMA table_info({table})").fetchall()}
    if "is_virtual" not in columns:
        db.execute(f"ALTER TABLE {table} ADD COLUMN is_virtual INTEGER NOT NULL DEFAULT 0")
    if "source_type" not in columns:
        db.execute(f"ALTER TABLE {table} ADD COLUMN source_type TEXT NOT NULL DEFAULT 'admin_import'")
    if "created_by_teacher_id" not in columns:
        db.execute(f"ALTER TABLE {table} ADD COLUMN created_by_teacher_id INTEGER")


def _make_class_key() -> str:
    parts = [
        "".join(secrets.choice(BIND_KEY_ALPHABET) for _ in range(BIND_KEY_GROUP_LEN))
        for _ in range(BIND_KEY_GROUPS)
    ]
    return f"{BIND_KEY_PREFIX}-" + "-".join(parts)


def _unique_class_key(db) -> str:
    for _ in range(50):
        key = _make_class_key()
        row = db.execute("SELECT 1 FROM school_org_class_student_bind_keys WHERE bind_key=? LIMIT 1", (key,)).fetchone()
        if not row:
            return key
    raise RuntimeError("failed_to_generate_class_key")


def _make_teacher_class_key() -> str:
    parts = [
        "".join(secrets.choice(BIND_KEY_ALPHABET) for _ in range(BIND_KEY_GROUP_LEN))
        for _ in range(BIND_KEY_GROUPS)
    ]
    return "TC-" + "-".join(parts)


def _unique_teacher_class_key(db) -> str:
    for _ in range(50):
        key = _make_teacher_class_key()
        row = db.execute("SELECT 1 FROM school_org_class_teacher_bind_keys WHERE bind_key=? LIMIT 1", (key,)).fetchone()
        if not row:
            return key
    raise RuntimeError("failed_to_generate_teacher_class_key")


def _make_school_bind_key() -> str:
    parts = [
        "".join(secrets.choice(BIND_KEY_ALPHABET) for _ in range(BIND_KEY_GROUP_LEN))
        for _ in range(BIND_KEY_GROUPS)
    ]
    return "SC-" + "-".join(parts)


def _unique_school_bind_key(db) -> str:
    for _ in range(50):
        key = _make_school_bind_key()
        row = db.execute("SELECT 1 FROM school_org_schools WHERE bind_key=? LIMIT 1", (key,)).fetchone()
        if not row:
            return key
    raise RuntimeError("failed_to_generate_school_bind_key")


def _teacher_owns_class(db, teacher_id: int, class_id: int) -> bool:
    row = db.execute(
        """
        SELECT 1
        FROM teacher_class_roles
        WHERE teacher_id=? AND class_id=?
        LIMIT 1
        """,
        (teacher_id, class_id),
    ).fetchone()
    return bool(row)


def _teacher_created_class(db, teacher_id: int, class_id: int) -> bool:
    row = db.execute(
        """
        SELECT 1
        FROM school_org_classes
        WHERE id=? AND created_by_teacher_id=?
        LIMIT 1
        """,
        (class_id, teacher_id),
    ).fetchone()
    return bool(row)


def _ensure_school_name_unique_index(db) -> None:
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_schools_name_unique ON school_org_schools(name)")


def _ensure_school_source_columns(db) -> None:
    columns = {str(row["name"]) for row in db.execute("PRAGMA table_info(school_org_schools)").fetchall()}
    if "is_virtual" not in columns:
        db.execute("ALTER TABLE school_org_schools ADD COLUMN is_virtual INTEGER NOT NULL DEFAULT 0")
    if "source_type" not in columns:
        db.execute("ALTER TABLE school_org_schools ADD COLUMN source_type TEXT NOT NULL DEFAULT 'admin_import'")
    if "created_by_teacher_id" not in columns:
        db.execute("ALTER TABLE school_org_schools ADD COLUMN created_by_teacher_id INTEGER")
    if "verified_at" not in columns:
        db.execute("ALTER TABLE school_org_schools ADD COLUMN verified_at TEXT")
    if "bind_key" not in columns:
        db.execute("ALTER TABLE school_org_schools ADD COLUMN bind_key TEXT COLLATE NOCASE")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_schools_bind_key_unique ON school_org_schools(bind_key)")
    else:
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_schools_bind_key_unique ON school_org_schools(bind_key)")


def _ensure_school_bind_keys(db) -> None:
    _ensure_school_source_columns(db)
    rows = db.execute("SELECT id FROM school_org_schools WHERE bind_key IS NULL OR TRIM(bind_key)=''").fetchall()
    for row in rows:
        db.execute("UPDATE school_org_schools SET bind_key=? WHERE id=?", (_unique_school_bind_key(db), int(row["id"])))


def _normalize_school_name(name: str) -> str:
    text = re.sub(r"\s+", "", str(name or "").strip().lower())
    for suffix in ("学校", "中学校", "中学", "高级中学", "实验学校"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    return text


def _school_similarity(left: str, right: str) -> float:
    a = _normalize_school_name(left)
    b = _normalize_school_name(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    return SequenceMatcher(None, a, b).ratio()


def _school_payload(row) -> dict[str, Any]:
    data = dict(row)
    data["id"] = int(data["id"])
    data["is_virtual"] = bool(data.get("is_virtual"))
    data["source_type"] = data.get("source_type") or ("teacher_created" if data["is_virtual"] else "admin_import")
    data["school_kind"] = "virtual" if data["is_virtual"] else "official"
    data["school_kind_label"] = "虚拟学校" if data["is_virtual"] else "真实学校"
    return data


def _school_candidates(db, name: str, province_code: str = "", city_code: str = "", county_code: str = "") -> list[dict[str, Any]]:
    _ensure_school_bind_keys(db)
    rows = db.execute(
        """
        SELECT id, name, province_code, city_code, county_code, address,
               COALESCE(is_virtual, 0) AS is_virtual,
               COALESCE(source_type, 'admin_import') AS source_type,
               created_by_teacher_id
        FROM school_org_schools
        ORDER BY COALESCE(is_virtual, 0), id
        LIMIT 1000
        """
    ).fetchall()
    candidates = []
    for row in rows:
        item = _school_payload(row)
        score = _school_similarity(name, item["name"])
        if item["province_code"] == province_code:
            score += 0.06
        if item["city_code"] == city_code:
            score += 0.06
        if item["county_code"] == county_code:
            score += 0.04
        if score >= 0.62:
            item["similarity"] = round(min(score, 1.0), 3)
            candidates.append(item)
    candidates.sort(key=lambda x: (-float(x["similarity"]), int(x["is_virtual"]), x["id"]))
    return candidates[:8]


def _teacher_can_view_school_key(db, teacher_id: int, school_id: int) -> bool:
    row = db.execute(
        """
        SELECT 1
        FROM school_org_schools
        WHERE id=? AND created_by_teacher_id=?
        LIMIT 1
        """,
        (school_id, teacher_id),
    ).fetchone()
    return bool(row)


def _delete_teacher_class(db, teacher_id: int, class_id: int) -> None:
    student_ids = [
        int(row["student_id"])
        for row in db.execute(
            """
            SELECT DISTINCT student_id
            FROM student_class_bindings
            WHERE class_id=?
            UNION
            SELECT id AS student_id
            FROM student_profiles
            WHERE class_id=?
            """,
            (class_id, class_id),
        ).fetchall()
    ]
    db.execute("DELETE FROM school_org_class_student_bind_keys WHERE class_id=? AND teacher_id=?", (class_id, teacher_id))
    db.execute("DELETE FROM teacher_class_roles WHERE class_id=? AND teacher_id=?", (class_id, teacher_id))
    db.execute("UPDATE student_class_bindings SET status='deleted', updated_at=datetime('now') WHERE class_id=?", (class_id,))

    for student_id in student_ids:
        active_other = db.execute(
            "SELECT class_id FROM student_class_bindings WHERE student_id=? AND status='active' LIMIT 1",
            (student_id,),
        ).fetchone()
        linked_account = db.execute("SELECT id FROM identity_accounts WHERE student_id=? LIMIT 1", (student_id,)).fetchone()
        if active_other:
            db.execute(
                "UPDATE student_profiles SET class_id=? WHERE id=?",
                (int(active_other["class_id"]), student_id),
            )
        else:
            if linked_account:
                db.execute(
                    "UPDATE identity_accounts SET student_id=NULL, student_bind_key=NULL, updated_at=datetime('now') WHERE student_id=?",
                    (student_id,),
                )
            db.execute("DELETE FROM student_bind_keys WHERE student_id=?", (student_id,))
            db.execute("DELETE FROM student_profiles WHERE id=?", (student_id,))

    db.execute("DELETE FROM student_class_bindings WHERE class_id=?", (class_id,))
    db.execute("DELETE FROM school_org_classes WHERE id=?", (class_id,))


def _region_defaults(db) -> tuple[str, str, str, str]:
    row = db.execute(
        """
        SELECT province_code, city_code, county_code, address
        FROM school_org_schools
        ORDER BY id
        LIMIT 1
        """
    ).fetchone()
    if row:
        return str(row["province_code"]), str(row["city_code"]), str(row["county_code"]), str(row["address"] or "")
    return "110000", "110000", "110000", ""


def _valid_region_code(db, table: str, code: Any) -> str | None:
    text = str(code or "").strip()
    if not text:
        return None
    row = db.execute(f"SELECT code FROM {table} WHERE code=? LIMIT 1", (text,)).fetchone()
    return str(row["code"]) if row else None


@bp.get("/school/regions")
def school_regions():
    db = get_db()
    provinces = [dict(row) for row in db.execute("SELECT code, name FROM school_org_regions_provinces ORDER BY code").fetchall()]
    cities = [
        dict(row)
        for row in db.execute("SELECT code, name, province_code FROM school_org_regions_cities ORDER BY province_code, code").fetchall()
    ]
    counties = [
        dict(row)
        for row in db.execute("SELECT code, name, city_code FROM school_org_regions_counties ORDER BY city_code, code").fetchall()
    ]
    return jsonify({"ok": True, "data": {"provinces": provinces, "cities": cities, "counties": counties}})


@bp.get("/school/schools/suggestions")
def school_suggestions():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    name = str(request.args.get("name") or request.args.get("school_name") or "").strip()
    if not name:
        return jsonify({"ok": True, "data": {"candidates": []}})
    db = get_db()
    _ensure_school_name_unique_index(db)
    province_code = str(request.args.get("province_code") or "").strip()
    city_code = str(request.args.get("city_code") or "").strip()
    county_code = str(request.args.get("county_code") or "").strip()
    candidates = _school_candidates(db, name, province_code, city_code, county_code)
    return jsonify({"ok": True, "data": {"candidates": candidates}})


@bp.post("/school/teacher/school")
def bind_teacher_school():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or payload.get("school_name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "school_name_required"}), 400

    db = get_db()
    _ensure_tables(db)
    _ensure_school_name_unique_index(db)
    _ensure_school_source_columns(db)
    _ensure_school_bind_keys(db)
    default_province, default_city, default_county, default_address = _region_defaults(db)
    province_code = _valid_region_code(db, "school_org_regions_provinces", payload.get("province_code")) or default_province
    city_code = _valid_region_code(db, "school_org_regions_cities", payload.get("city_code")) or default_city
    county_code = _valid_region_code(db, "school_org_regions_counties", payload.get("county_code")) or default_county
    address = str(payload.get("address") or default_address or "").strip()
    requested_school_id = payload.get("school_id") or payload.get("schoolId")
    row = None
    if requested_school_id:
        try:
            row = db.execute(
                """
                SELECT id, name, COALESCE(is_virtual, 0) AS is_virtual,
                       COALESCE(source_type, 'admin_import') AS source_type,
                       created_by_teacher_id,
                       bind_key
                FROM school_org_schools
                WHERE id=?
                LIMIT 1
                """,
                (int(requested_school_id),),
            ).fetchone()
        except Exception:
            row = None
        if not row:
            return jsonify({"ok": False, "error": "school_not_found"}), 404
    if row is None:
        row = db.execute(
            """
            SELECT id, name, COALESCE(is_virtual, 0) AS is_virtual,
                   COALESCE(source_type, 'admin_import') AS source_type,
                   created_by_teacher_id,
                   bind_key
            FROM school_org_schools
            WHERE name=?
            LIMIT 1
            """,
            (name,),
        ).fetchone()
    school_bind_key = ""
    if row:
        supplied_key = str(
            payload.get("school_bind_key") or payload.get("bind_key") or payload.get("schoolKey") or ""
        ).strip().upper()
        expected_key = str(row["bind_key"] or "").strip().upper()
        if not supplied_key:
            return jsonify({"ok": False, "error": "school_bind_key_required"}), 400
        if supplied_key != expected_key:
            return jsonify({"ok": False, "error": "invalid_school_bind_key"}), 403
        school_id = int(row["id"])
        school_name = str(row["name"])
        school_kind = "virtual" if int(row["is_virtual"] or 0) else "official"
        school_created_by = row["created_by_teacher_id"]
        if _teacher_can_view_school_key(db, int(teacher["uid"]), school_id):
            school_bind_key = expected_key
    else:
        create_virtual = bool(payload.get("create_virtual") or payload.get("createVirtual"))
        candidates = _school_candidates(db, name, province_code, city_code, county_code)
        if candidates and not create_virtual:
            return jsonify({"ok": False, "error": "similar_schools_found", "data": {"candidates": candidates}}), 409
        new_school_bind_key = _unique_school_bind_key(db)
        cur = db.execute(
            """
            INSERT INTO school_org_schools (
                name, province_code, city_code, county_code, address,
                is_virtual, source_type, created_by_teacher_id,
                bind_key, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, 1, 'teacher_created', ?, ?, datetime('now'), datetime('now'))
            """,
            (name, province_code, city_code, county_code, address, int(teacher["uid"]), new_school_bind_key),
        )
        school_id = int(cur.lastrowid)
        school_name = name
        school_kind = "virtual"
        school_created_by = int(teacher["uid"])
        school_bind_key = new_school_bind_key

    teacher_id = int(teacher["uid"])
    db.execute(
        "UPDATE teacher_profiles SET school_id=?, updated_at=datetime('now') WHERE id=?",
        (school_id, teacher_id),
    )
    db.commit()
    can_delete_school = school_kind == "virtual" and int(school_created_by or 0) == teacher_id
    user = {
        "id": teacher_id,
        "uid": teacher_id,
        "name": teacher.get("name"),
        "roles": ["school"],
        "school_id": school_id,
        "school_name": school_name,
        "school_kind": school_kind,
        "school_kind_label": "虚拟学校" if school_kind == "virtual" else "真实学校",
        "is_virtual": school_kind == "virtual",
        "source_type": "teacher_created" if school_kind == "virtual" else "admin_import",
        "school_created_by_teacher_id": school_created_by,
        "can_delete_school": can_delete_school,
        "subject_id": int(teacher.get("subject_id") or 82),
        "teacher_code": teacher.get("teacher_code"),
    }
    return jsonify(
        {
            "ok": True,
            "data": {
                "school_id": school_id,
                "school_name": school_name,
                "school_kind": school_kind,
                "school_kind_label": user["school_kind_label"],
                "school_bind_key": school_bind_key,
                "user": user,
            },
        }
    )


@bp.post("/school/classes")
def create_class():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or payload.get("class_name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "class_name_required"}), 400

    db = get_db()
    _ensure_tables(db)
    grade_id = _valid_or_first_id(db, "school_org_grades", payload.get("grade_id") or payload.get("gradeId"))
    subject_id = _valid_or_first_id(db, "curriculum_subjects", payload.get("subject_id") or payload.get("subjectId") or teacher.get("subject_id") or 82)
    teacher_id = int(teacher["uid"])
    teacher_row = db.execute("SELECT school_id FROM teacher_profiles WHERE id=? LIMIT 1", (teacher_id,)).fetchone()
    school_id = _valid_or_first_id(
        db,
        "school_org_schools",
        payload.get("school_id") or payload.get("schoolId") or (teacher_row["school_id"] if teacher_row else None) or teacher.get("school_id"),
    )
    cur = db.execute(
        """
        INSERT INTO school_org_classes (
            name, school_id, grade_id, subject_id, class_size,
            is_virtual, source_type, created_by_teacher_id
        )
        VALUES (?, ?, ?, ?, 0, 1, 'teacher_created', ?)
        """,
        (name, school_id, grade_id, subject_id, teacher_id),
    )
    class_id = cur.lastrowid
    db.execute(
        "INSERT OR IGNORE INTO teacher_class_roles (teacher_id, class_id, role) VALUES (?, ?, 'owner')",
        (teacher_id, class_id),
    )
    teacher_bind_key = _unique_teacher_class_key(db)
    db.execute(
        """
        INSERT INTO school_org_class_teacher_bind_keys (
            class_id, created_by_teacher_id, bind_key, is_active, created_at, updated_at
        )
        VALUES (?, ?, ?, 1, datetime('now'), datetime('now'))
        """,
        (class_id, teacher_id, teacher_bind_key),
    )
    db.commit()
    return jsonify(
        {
            "ok": True,
            "data": {
                "id": str(class_id),
                "class_id": str(class_id),
                "name": name,
                "teacher_class_bind_key": teacher_bind_key,
            },
        }
    )


@bp.delete("/school/classes/<int:class_id>")
def delete_class(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_created_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_created_by_teacher"}), 403
    cls = db.execute(
        """
        SELECT id, COALESCE(is_virtual, 0) AS is_virtual,
               COALESCE(source_type, 'admin_import') AS source_type,
               created_by_teacher_id
        FROM school_org_classes
        WHERE id=?
        LIMIT 1
        """,
        (class_id,),
    ).fetchone()
    if not cls:
        return jsonify({"ok": False, "error": "class_not_found"}), 404
    if not int(cls["is_virtual"] or 0) or str(cls["source_type"] or "") != "teacher_created":
        return jsonify({"ok": False, "error": "official_class_cannot_be_deleted"}), 400
    created_by = cls["created_by_teacher_id"]
    if created_by is not None and int(created_by) != teacher_id:
        return jsonify({"ok": False, "error": "class_not_created_by_teacher"}), 403
    real_students = db.execute(
        """
        SELECT COUNT(*)
        FROM student_profiles s
        WHERE s.class_id=?
          AND (COALESCE(s.is_virtual, 0)=0 OR COALESCE(s.source_type, 'admin_import') <> 'teacher_created')
        """,
        (class_id,),
    ).fetchone()[0]
    if int(real_students or 0) > 0:
        return jsonify({"ok": False, "error": "class_has_real_students"}), 409
    _delete_teacher_class(db, teacher_id, class_id)
    db.commit()
    return jsonify({"ok": True, "data": {"class_id": str(class_id), "deleted": True}})


@bp.delete("/school/teacher/school")
def delete_teacher_school():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    _ensure_school_source_columns(db)
    teacher_id = int(teacher["uid"])
    teacher_row = db.execute("SELECT school_id FROM teacher_profiles WHERE id=? LIMIT 1", (teacher_id,)).fetchone()
    school_id = int((teacher_row["school_id"] if teacher_row else None) or teacher.get("school_id") or 0)
    row = db.execute(
        """
        SELECT id, name, COALESCE(is_virtual, 0) AS is_virtual,
               COALESCE(source_type, 'admin_import') AS source_type,
               created_by_teacher_id
        FROM school_org_schools
        WHERE id=?
        LIMIT 1
        """,
        (school_id,),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "school_not_found"}), 404
    if not int(row["is_virtual"] or 0) or str(row["source_type"] or "") != "teacher_created":
        return jsonify({"ok": False, "error": "official_school_cannot_be_deleted"}), 400
    created_by = row["created_by_teacher_id"]
    if created_by is None or int(created_by) != teacher_id:
        return jsonify({"ok": False, "error": "school_not_created_by_teacher"}), 403
    class_count = db.execute(
        "SELECT COUNT(*) FROM school_org_classes WHERE school_id=?",
        (school_id,),
    ).fetchone()[0]
    if int(class_count or 0) > 0:
        return jsonify({"ok": False, "error": "delete_classes_first", "data": {"class_count": int(class_count)}}), 409
    other_teachers = db.execute(
        "SELECT COUNT(*) FROM teacher_profiles WHERE school_id=? AND id<>?",
        (school_id, teacher_id),
    ).fetchone()[0]
    if int(other_teachers or 0) > 0:
        return jsonify({"ok": False, "error": "school_used_by_other_teachers"}), 409
    replacement = db.execute(
        """
        SELECT id, name,
               COALESCE(is_virtual, 0) AS is_virtual,
               COALESCE(source_type, 'admin_import') AS source_type,
               created_by_teacher_id
        FROM school_org_schools
        WHERE id<>?
          AND COALESCE(is_virtual, 0)=0
          AND COALESCE(source_type, 'admin_import')='admin_import'
        ORDER BY id
        LIMIT 1
        """,
        (school_id,),
    ).fetchone()
    if not replacement:
        return jsonify({"ok": False, "error": "official_school_required_before_delete"}), 409
    replacement_id = int(replacement["id"])
    replacement_name = str(replacement["name"] or "")
    db.execute("UPDATE teacher_profiles SET school_id=?, updated_at=datetime('now') WHERE id=?", (replacement_id, teacher_id))
    db.execute("DELETE FROM school_org_schools WHERE id=?", (school_id,))
    db.commit()
    user = {
        **teacher,
        "id": teacher_id,
        "uid": teacher_id,
        "school_id": replacement_id,
        "school_name": replacement_name,
        "school_kind": "official",
        "school_kind_label": "真实学校",
        "is_virtual": False,
        "source_type": "admin_import",
        "school_created_by_teacher_id": replacement["created_by_teacher_id"],
        "can_delete_school": False,
    }
    return jsonify(
        {
            "ok": True,
            "data": {
                "deleted_school_id": school_id,
                "school_id": replacement_id,
                "school_name": replacement_name,
                "school_kind": "official",
                "school_kind_label": "真实学校",
                "user": user,
            },
        }
    )

@bp.post("/school/classes/<int:class_id>/students")
def create_class_student(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or payload.get("student_name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "student_name_required"}), 400

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_created_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_created_by_teacher"}), 403

    cur = db.execute(
        """
        INSERT INTO student_profiles (
            name, class_id, base_level,
            is_virtual, source_type, created_by_teacher_id
        )
        VALUES (?, ?, 3, 1, 'teacher_created', ?)
        """,
        (name, class_id, teacher_id),
    )
    student_id = int(cur.lastrowid)
    bind_key = _make_unique_student_bind_key(db)
    key_cur = db.execute(
        """
        INSERT INTO student_bind_keys (
            bind_key, student_id, is_active, key_format, generated_by, generation_note, created_at, updated_at
        )
        VALUES (?, ?, 1, ?, 'school_teacher.add_student', ?, datetime('now'), datetime('now'))
        """,
        (bind_key, student_id, BIND_KEY_FORMAT, BIND_KEY_GENERATION_NOTE),
    )
    db.execute(
        """
        INSERT OR IGNORE INTO student_class_bindings (
            student_id, class_id, bind_key_id, status, created_at, updated_at
        )
        VALUES (?, ?, NULL, 'active', datetime('now'), datetime('now'))
        """,
        (student_id, class_id),
    )
    db.execute(
        """
        UPDATE school_org_classes
           SET class_size=(SELECT COUNT(*) FROM student_class_bindings WHERE class_id=? AND status='active')
         WHERE id=?
        """,
        (class_id, class_id),
    )
    db.commit()
    return jsonify(
        {
            "ok": True,
            "data": {
                "id": str(student_id),
                "student_id": str(student_id),
                "name": name,
                "title": name,
                "class_id": str(class_id),
                "classId": str(class_id),
                "student_bind_key": bind_key,
                "bind_key": bind_key,
                "bind_key_id": key_cur.lastrowid,
                "bind_status": "未绑定",
                "account_status": "未开通",
                "student_status": "在读",
            },
        }
    )


@bp.delete("/school/classes/<int:class_id>/students/<int:student_id>")
def delete_class_student(class_id: int, student_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_owns_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_owned_by_teacher"}), 403

    student = db.execute(
        """
        SELECT s.id, s.name, COALESCE(s.is_virtual, 0) AS is_virtual,
               COALESCE(s.source_type, 'admin_import') AS source_type,
               s.created_by_teacher_id
        FROM student_profiles s
        LEFT JOIN student_class_bindings scb
          ON scb.student_id=s.id AND scb.class_id=? AND scb.status='active'
        WHERE s.id=? AND (s.class_id=? OR scb.id IS NOT NULL)
        LIMIT 1
        """,
        (class_id, student_id, class_id),
    ).fetchone()
    if not student:
        return jsonify({"ok": False, "error": "student_not_in_class"}), 404
    if not int(student["is_virtual"] or 0) or str(student["source_type"] or "") != "teacher_created":
        return jsonify({"ok": False, "error": "official_student_cannot_be_deleted"}), 400
    created_by = student["created_by_teacher_id"]
    if created_by is not None and int(created_by) != teacher_id:
        return jsonify({"ok": False, "error": "student_not_created_by_teacher"}), 403

    db.execute(
        """
        UPDATE student_class_bindings
           SET status='deleted', updated_at=datetime('now')
         WHERE class_id=? AND student_id=? AND status='active'
        """,
        (class_id, student_id),
    )
    db.execute(
        """
        UPDATE student_bind_keys
           SET is_active=0, updated_at=datetime('now')
         WHERE student_id=?
           AND used_by_account_id IS NULL
        """,
        (student_id,),
    )

    remaining_bindings = db.execute(
        """
        SELECT COUNT(*)
        FROM student_class_bindings
        WHERE student_id=? AND status='active'
        """,
        (student_id,),
    ).fetchone()[0]
    linked_accounts = db.execute(
        "SELECT COUNT(*) FROM identity_accounts WHERE student_id=?",
        (student_id,),
    ).fetchone()[0]

    deleted_student = False
    if int(remaining_bindings or 0) == 0 and int(linked_accounts or 0) == 0:
        db.execute("DELETE FROM student_bind_keys WHERE student_id=?", (student_id,))
        db.execute("DELETE FROM student_profiles WHERE id=?", (student_id,))
        deleted_student = True
    elif int(remaining_bindings or 0) == 0:
        db.execute(
            "UPDATE identity_accounts SET student_id=NULL, student_bind_key=NULL, updated_at=datetime('now') WHERE student_id=?",
            (student_id,),
        )
        db.execute("DELETE FROM student_bind_keys WHERE student_id=?", (student_id,))
        db.execute("DELETE FROM student_profiles WHERE id=?", (student_id,))
        deleted_student = True
    else:
        next_class = db.execute(
            "SELECT class_id FROM student_class_bindings WHERE student_id=? AND status='active' ORDER BY class_id LIMIT 1",
            (student_id,),
        ).fetchone()
        if next_class:
            db.execute("UPDATE student_profiles SET class_id=? WHERE id=?", (int(next_class["class_id"]), student_id))

    db.execute(
        """
        UPDATE school_org_classes
           SET class_size=(SELECT COUNT(*) FROM student_class_bindings WHERE class_id=? AND status='active')
         WHERE id=?
        """,
        (class_id, class_id),
    )
    db.commit()
    return jsonify(
        {
            "ok": True,
            "data": {
                "student_id": str(student_id),
                "class_id": str(class_id),
                "removed_from_class": True,
                "deleted_student": deleted_student,
            },
        }
    )


@bp.post("/school/classes/<int:class_id>/bind-key")
def generate_class_bind_key(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_owns_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_owned_by_teacher"}), 403
    key = _unique_class_key(db)
    cur = db.execute(
        """
        INSERT INTO school_org_class_student_bind_keys (class_id, teacher_id, bind_key, is_active, created_at, updated_at)
        VALUES (?, ?, ?, 1, datetime('now'), datetime('now'))
        """,
        (class_id, teacher_id, key),
    )
    db.commit()
    return jsonify({"ok": True, "data": {"id": cur.lastrowid, "class_id": str(class_id), "bind_key": key}})


@bp.post("/school/classes/<int:class_id>/bind-keys")
def generate_class_bind_keys(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    count = int(payload.get("count") or payload.get("n") or 10)
    count = max(1, min(100, count))

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_owns_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_owned_by_teacher"}), 403

    keys = []
    for _ in range(count):
        key = _unique_class_key(db)
        cur = db.execute(
            """
            INSERT INTO school_org_class_student_bind_keys (class_id, teacher_id, bind_key, is_active, created_at, updated_at)
            VALUES (?, ?, ?, 1, datetime('now'), datetime('now'))
            """,
            (class_id, teacher_id, key),
        )
        keys.append({"id": cur.lastrowid, "class_id": str(class_id), "bind_key": key})
    db.commit()
    return jsonify({"ok": True, "data": {"class_id": str(class_id), "keys": keys}})


@bp.get("/school/classes/<int:class_id>/bind-key")
def get_class_bind_key(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_owns_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_owned_by_teacher"}), 403
    rows = db.execute(
        """
        SELECT id, class_id, bind_key, created_at
        FROM school_org_class_student_bind_keys
        WHERE class_id=? AND teacher_id=? AND is_active=1
        ORDER BY id DESC
        LIMIT 100
        """,
        (class_id, teacher_id),
    ).fetchall()
    keys = [dict(row) for row in rows]
    return jsonify({"ok": True, "data": {"class_id": str(class_id), "keys": keys, "latest": keys[0] if keys else None}})


@bp.post("/school/classes/<int:class_id>/teacher-bind-key")
def generate_teacher_class_bind_key(class_id: int):
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    if not _teacher_created_class(db, teacher_id, class_id):
        return jsonify({"ok": False, "error": "class_not_created_by_teacher"}), 403
    key = _unique_teacher_class_key(db)
    cur = db.execute(
        """
        INSERT INTO school_org_class_teacher_bind_keys (
            class_id, created_by_teacher_id, bind_key, is_active, created_at, updated_at
        )
        VALUES (?, ?, ?, 1, datetime('now'), datetime('now'))
        """,
        (class_id, teacher_id, key),
    )
    db.commit()
    return jsonify({"ok": True, "data": {"id": cur.lastrowid, "class_id": str(class_id), "bind_key": key}})


@bp.post("/school/teacher/classes/bind")
def bind_teacher_to_class():
    teacher = _current_teacher()
    if not teacher:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    bind_key = str(payload.get("bind_key") or payload.get("teacher_class_bind_key") or "").strip().upper()
    if not bind_key:
        return jsonify({"ok": False, "error": "teacher_class_bind_key_required"}), 400

    db = get_db()
    _ensure_tables(db)
    teacher_id = int(teacher["uid"])
    key_row = db.execute(
        """
        SELECT tk.id, tk.class_id, c.name AS class_name, c.school_id, s.name AS school_name
        FROM school_org_class_teacher_bind_keys tk
        JOIN school_org_classes c ON c.id=tk.class_id
        LEFT JOIN school_org_schools s ON s.id=c.school_id
        WHERE tk.bind_key=? AND tk.is_active=1
          AND (tk.expires_at IS NULL OR tk.expires_at='' OR tk.expires_at >= datetime('now'))
        LIMIT 1
        """,
        (bind_key,),
    ).fetchone()
    if not key_row:
        return jsonify({"ok": False, "error": "invalid_teacher_class_bind_key"}), 404

    class_id = int(key_row["class_id"])
    db.execute(
        """
        INSERT OR IGNORE INTO teacher_class_roles (teacher_id, class_id, role, created_at)
        VALUES (?, ?, 'member', datetime('now'))
        """,
        (teacher_id, class_id),
    )
    school_id = key_row["school_id"]
    if school_id is not None:
        db.execute("UPDATE teacher_profiles SET school_id=?, updated_at=datetime('now') WHERE id=?", (int(school_id), teacher_id))
    db.commit()
    return jsonify(
        {
            "ok": True,
            "data": {
                "class_id": str(class_id),
                "class_name": key_row["class_name"],
                "school_id": str(school_id) if school_id is not None else "",
                "school_name": key_row["school_name"] or "",
            },
        }
    )


@bp.post("/auth/bind-class")
def bind_student_to_class():
    payload = request.get_json(silent=True) or {}
    account_key = str(payload.get("username") or payload.get("account_key") or payload.get("phone") or "").strip()
    bind_key = str(payload.get("bind_key") or payload.get("class_bind_key") or "").strip().upper()
    student_name = str(payload.get("student_name") or payload.get("name") or account_key or "").strip()
    if not account_key:
        return jsonify({"ok": False, "error": "account_required"}), 400
    if not bind_key:
        return jsonify({"ok": False, "error": "class_bind_key_required"}), 400

    db = get_db()
    _ensure_tables(db)
    account = db.execute(
        "SELECT * FROM identity_accounts WHERE account_key=? OR phone=? LIMIT 1",
        (account_key, account_key),
    ).fetchone()
    if not account:
        return jsonify({"ok": False, "error": "account_not_found"}), 404
    account = dict(account)
    if str(account.get("account_type") or "student") != "student":
        return jsonify({"ok": False, "error": "only_student_account_can_bind_class"}), 400

    key_row = db.execute(
        """
        SELECT *
        FROM school_org_class_student_bind_keys
        WHERE bind_key=? AND is_active=1
          AND (expires_at IS NULL OR expires_at='' OR expires_at >= datetime('now'))
        LIMIT 1
        """,
        (bind_key,),
    ).fetchone()
    if not key_row:
        return jsonify({"ok": False, "error": "invalid_class_bind_key"}), 404
    key_row = dict(key_row)
    class_id = int(key_row["class_id"])
    used_row = db.execute(
        """
        SELECT student_id, bound_by_account_id
        FROM student_class_bindings
        WHERE bind_key_id=? AND status='active'
        LIMIT 1
        """,
        (key_row["id"],),
    ).fetchone()
    if used_row:
        used_student_id = int(used_row["student_id"])
        used_account_id = used_row["bound_by_account_id"]
        current_student_id = account.get("student_id")
        same_account = used_account_id is not None and int(used_account_id) == int(account["id"])
        same_student = current_student_id is not None and int(current_student_id) == used_student_id
        if not (same_account or same_student):
            return jsonify({"ok": False, "error": "class_bind_key_already_used"}), 409

    student_id = account.get("student_id")
    if student_id is None:
        if not student_name:
            return jsonify({"ok": False, "error": "student_name_required"}), 400
        cur = db.execute(
        """
        INSERT INTO student_profiles (
            name, class_id, base_level,
            is_virtual, source_type, created_by_teacher_id
        )
        VALUES (?, ?, 3, 1, 'teacher_created', ?)
        """,
        (student_name, class_id, int(key_row["teacher_id"])),
        )
        student_id = cur.lastrowid
        db.execute(
            """
            UPDATE identity_accounts
            SET student_id=?, student_bind_key=COALESCE(student_bind_key, ?), updated_at=datetime('now')
            WHERE id=?
            """,
            (student_id, bind_key, account["id"]),
        )
    else:
        student_id = int(student_id)

    db.execute(
        """
        INSERT INTO student_class_bindings (student_id, class_id, bind_key_id, bound_by_account_id, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'active', datetime('now'), datetime('now'))
        ON CONFLICT(student_id, class_id) DO UPDATE SET
            bind_key_id=excluded.bind_key_id,
            bound_by_account_id=excluded.bound_by_account_id,
            status='active',
            updated_at=datetime('now')
        """,
        (student_id, class_id, key_row["id"], account["id"]),
    )
    db.execute("UPDATE school_org_classes SET class_size=(SELECT COUNT(*) FROM student_class_bindings WHERE class_id=? AND status='active') WHERE id=?", (class_id, class_id))
    db.commit()
    return jsonify({"ok": True, "data": {"student_id": str(student_id), "class_id": str(class_id), "bind_key": bind_key}})
