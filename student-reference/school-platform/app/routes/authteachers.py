# -*- coding: utf-8 -*-
# app/routes/authteachers.py — 教师端认证（与学生 /api/auth* 分离）
# 注册：url_prefix="/api/authteachers" → /api/authteachers/login 等
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import string
import time
from datetime import timedelta
from typing import Any, Dict, Optional

from flask import Blueprint, current_app, jsonify, request

from ..db import get_db

try:
    from werkzeug.security import check_password_hash as _check_pw
    from werkzeug.security import generate_password_hash as _make_pw_hash
except Exception:
    _check_pw = None
    _make_pw_hash = None

bp = Blueprint("authteachers", __name__)


def _b64_to_bytes(s: str) -> Optional[bytes]:
    try:
        pad = "=" * (-len(s) % 4)
        return base64.b64decode(s + pad, validate=False)
    except Exception:
        return None


def verify_password(stored_hash: Optional[str], plain: str) -> bool:
    if not stored_hash:
        return False
    s = str(stored_hash).strip()
    p = plain.encode("utf-8")

    if s.startswith("sha256$"):
        hex_str = s.split("$", 1)[1].strip().lower()
        calc = hashlib.sha256(p).hexdigest().lower()
        return hmac.compare_digest(hex_str, calc)

    if s.startswith("pbkdf2:sha256:"):
        if _check_pw:
            try:
                return bool(_check_pw(s, plain))
            except Exception:
                pass
        try:
            _algo, rest = s.split(":", 2)[1:]
            iters, salt_txt, hx = rest.split("$", 2)
            salt_bytes = salt_txt.encode("utf-8")
            dk = hashlib.pbkdf2_hmac("sha256", p, salt_bytes, int(iters))
            return hmac.compare_digest(hx.lower(), dk.hex().lower())
        except Exception:
            return False

    if s.startswith("pbkdf2_sha256$"):
        try:
            _algo, iters, salt_stored, b64_hash = s.split("$", 3)
            salt_bytes = _b64_to_bytes(salt_stored) or salt_stored.encode("utf-8")
            dk = hashlib.pbkdf2_hmac("sha256", p, salt_bytes, int(iters))
            calc_b64 = base64.b64encode(dk).decode("ascii").strip().rstrip("=")
            return hmac.compare_digest(b64_hash.strip().rstrip("="), calc_b64)
        except Exception:
            return False

    return s == plain


def make_password_hash(plain: str) -> str:
    if _make_pw_hash:
        try:
            return _make_pw_hash(plain, method="pbkdf2:sha256", salt_length=16)
        except Exception:
            pass
    return "sha256$" + hashlib.sha256(str(plain or "").encode("utf-8")).hexdigest()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def create_jwt(payload: Dict[str, Any], exp_seconds: int) -> str:
    secret = (current_app.config.get("SECRET_KEY") or "dev-secret").encode("utf-8")
    header = {"alg": "HS256", "typ": "JWT"}
    payload = dict(payload)
    payload["exp"] = int(time.time()) + exp_seconds
    seg1 = _b64url(json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    seg2 = _b64url(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing = f"{seg1}.{seg2}".encode("utf-8")
    sig = hmac.new(secret, signing, digestmod="sha256").digest()
    seg3 = _b64url(sig)
    return f"{seg1}.{seg2}.{seg3}"


def decode_jwt(token: str) -> Optional[Dict[str, Any]]:
    try:
        secret = (current_app.config.get("SECRET_KEY") or "dev-secret").encode("utf-8")
        seg1, seg2, seg3 = token.split(".")
        signing = f"{seg1}.{seg2}".encode("utf-8")
        expected = hmac.new(secret, signing, digestmod="sha256").digest()
        if not hmac.compare_digest(expected, _b64url_decode(seg3)):
            return None
        payload = json.loads(_b64url_decode(seg2))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


ACCESS_EXPIRE = int(timedelta(hours=2).total_seconds())
REFRESH_EXPIRE = int(timedelta(days=14).total_seconds())


def _get_teacher_by_account(db, username: str) -> Optional[Dict[str, Any]]:
    username = (username or "").strip()
    _ensure_school_bind_keys(db)
    row = db.execute(
        """
        SELECT t.id, t.teacher_code, t.name, t.school_id, t.subject_id, t.password_hash,
               s.name AS school_name,
               COALESCE(s.is_virtual, 0) AS school_is_virtual,
               COALESCE(s.source_type, 'admin_import') AS school_source_type,
               s.created_by_teacher_id AS school_created_by_teacher_id,
               s.bind_key AS school_bind_key
        FROM teacher_profiles t
        LEFT JOIN school_org_schools s ON s.id = t.school_id
        WHERE TRIM(t.teacher_code) = ? OR CAST(t.id AS TEXT) = ?
        LIMIT 1
        """,
        (username, username),
    ).fetchone()
    return dict(row) if row else None


def _valid_or_first_id(db, table: str, value: Any, fallback_name: str | None = None) -> int:
    try:
        ivalue = int(value)
        row = db.execute(f"SELECT id FROM {table} WHERE id=? LIMIT 1", (ivalue,)).fetchone()
        if row:
            return int(row["id"])
    except Exception:
        pass
    row = db.execute(f"SELECT id FROM {table} ORDER BY id LIMIT 1").fetchone()
    if row:
        return int(row["id"])
    if table == "school_org_schools":
        _ensure_school_source_columns(db)
        cur = db.execute(
            """
            INSERT INTO school_org_schools (
                name, province_code, city_code, county_code, address,
                is_virtual, source_type, created_at, updated_at
            )
            VALUES (?, '000000', '000000', '000000', '', 1, 'teacher_created', datetime('now'), datetime('now'))
            """,
            (fallback_name or "默认学校",),
        )
        return int(cur.lastrowid)
    raise ValueError(f"{table}_empty")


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


def _make_school_bind_key() -> str:
    alphabet = string.ascii_uppercase + string.digits
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "SC-" + "-".join(groups)


def _ensure_school_bind_keys(db) -> None:
    _ensure_school_source_columns(db)
    rows = db.execute("SELECT id FROM school_org_schools WHERE bind_key IS NULL OR TRIM(bind_key)=''").fetchall()
    for row in rows:
        for _ in range(80):
            key = _make_school_bind_key()
            exists = db.execute("SELECT 1 FROM school_org_schools WHERE bind_key=? LIMIT 1", (key,)).fetchone()
            if not exists:
                db.execute("UPDATE school_org_schools SET bind_key=? WHERE id=?", (key, int(row["id"])))
                break


def _unique_school_name(db, base_name: str, username: str) -> str:
    base = (base_name or "我的学校").strip()
    candidates = [base]
    if username:
        candidates.append(f"{base}-{username}")
    for i in range(2, 100):
        candidates.append(f"{base}-{i}")
    for name in candidates:
        row = db.execute("SELECT 1 FROM school_org_schools WHERE name=? LIMIT 1", (name,)).fetchone()
        if not row:
            return name
    return f"{base}-{int(time.time())}"


def _school_id_for_teacher_registration(db, value: Any, teacher_name: str, username: str) -> int:
    _ensure_school_name_unique_index(db)
    _ensure_school_source_columns(db)
    try:
        ivalue = int(value)
        row = db.execute("SELECT id FROM school_org_schools WHERE id=? LIMIT 1", (ivalue,)).fetchone()
        if row:
            return int(row["id"])
    except Exception:
        pass
    school_name = _unique_school_name(db, f"{teacher_name}的学校" if teacher_name else "我的学校", username)
    region = db.execute(
        """
        SELECT province_code, city_code, county_code, address
        FROM school_org_schools
        ORDER BY id
        LIMIT 1
        """
    ).fetchone()
    province_code = str(region["province_code"] if region else "110000")
    city_code = str(region["city_code"] if region else province_code)
    county_code = str(region["county_code"] if region else city_code)
    address = str(region["address"] if region else "")
    cur = db.execute(
        """
        INSERT INTO school_org_schools (
            name, province_code, city_code, county_code, address,
            is_virtual, source_type, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, 1, 'teacher_created', datetime('now'), datetime('now'))
        """,
        (school_name, province_code, city_code, county_code, address),
    )
    return int(cur.lastrowid)


@bp.post("/register")
def register():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or payload.get("teacher_name") or "").strip()
    username = str(payload.get("username") or payload.get("teacher_code") or "").strip()
    password = str(payload.get("password") or "").strip()
    school_id = payload.get("school_id")
    subject_id = payload.get("subject_id")

    if not name:
        return jsonify({"error": "teacher_name_required"}), 400
    if not username or len(username) < 3:
        return jsonify({"error": "teacher_account_required"}), 400
    if not password or len(password) < 6:
        return jsonify({"error": "password_too_short"}), 400

    db = get_db()
    _ensure_school_bind_keys(db)
    school_id = _school_id_for_teacher_registration(db, school_id, name, username)
    subject_id = _valid_or_first_id(db, "curriculum_subjects", subject_id or 82)
    existed = db.execute(
        "SELECT 1 FROM teacher_profiles WHERE TRIM(teacher_code)=? LIMIT 1",
        (username,),
    ).fetchone()
    if existed:
        return jsonify({"error": "teacher_account_exists"}), 409

    cur = db.execute(
        """
        INSERT INTO teacher_profiles (teacher_code, name, school_id, subject_id, password_hash, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        """,
        (username, name, int(school_id), int(subject_id), make_password_hash(password)),
    )
    teacher_id = cur.lastrowid
    db.execute(
        """
        UPDATE school_org_schools
           SET created_by_teacher_id=?
         WHERE id=?
           AND COALESCE(is_virtual, 0)=1
           AND COALESCE(source_type, 'admin_import')='teacher_created'
           AND created_by_teacher_id IS NULL
        """,
        (teacher_id, int(school_id)),
    )
    db.commit()
    school_row = db.execute(
        """
        SELECT name,
               COALESCE(is_virtual, 0) AS is_virtual,
               COALESCE(source_type, 'admin_import') AS source_type,
               created_by_teacher_id
          FROM school_org_schools
         WHERE id=?
        """,
        (school_id,),
    ).fetchone()
    school_is_virtual = bool(school_row["is_virtual"]) if school_row else True
    school_source_type = str(school_row["source_type"]) if school_row else "teacher_created"
    school_created_by = school_row["created_by_teacher_id"] if school_row else teacher_id
    can_delete_school = school_is_virtual and school_source_type == "teacher_created" and int(school_created_by or 0) == int(teacher_id)

    claim = {
        "uid": teacher_id,
        "name": name,
        "roles": ["school"],
        "school_id": int(school_id),
        "school_name": str(school_row["name"]) if school_row else "",
        "school_kind": "virtual" if school_is_virtual else "official",
        "school_kind_label": "虚拟学校" if school_is_virtual else "真实学校",
        "is_virtual": school_is_virtual,
        "source_type": school_source_type,
        "school_created_by_teacher_id": school_created_by,
        "can_delete_school": can_delete_school,
        "subject_id": int(subject_id),
        "teacher_code": username,
    }
    token = create_jwt({"typ": "access", **claim}, ACCESS_EXPIRE)
    refresh_token = create_jwt({"typ": "refresh", "uid": teacher_id}, REFRESH_EXPIRE)
    return jsonify({
        "token": token,
        "refresh_token": refresh_token,
        "user": {"id": teacher_id, **claim},
    })


@bp.post("/login")
def login():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = (payload.get("password") or "").strip()
    if not username or not password:
        return jsonify({"error": "username_and_password_required"}), 400

    db = get_db()
    t = _get_teacher_by_account(db, username)
    if not t:
        return jsonify({"error": "teacher_not_found"}), 404
    if not verify_password(t.get("password_hash"), password):
        return jsonify({"error": "invalid_credentials"}), 401

    claim = {
        "uid": t["id"],
        "name": t["name"],
        "roles": ["school"],
        "school_id": t["school_id"],
        "school_name": t.get("school_name") or "",
        "school_kind": "virtual" if t.get("school_is_virtual") else "official",
        "school_kind_label": "虚拟学校" if t.get("school_is_virtual") else "真实学校",
        "is_virtual": bool(t.get("school_is_virtual")),
        "source_type": t.get("school_source_type") or "admin_import",
        "school_created_by_teacher_id": t.get("school_created_by_teacher_id"),
        "can_delete_school": bool(t.get("school_is_virtual"))
        and (t.get("school_source_type") or "admin_import") == "teacher_created"
        and int(t.get("school_created_by_teacher_id") or 0) == int(t["id"]),
        "subject_id": t["subject_id"],
        "teacher_code": t["teacher_code"],
    }
    token = create_jwt({"typ": "access", **claim}, ACCESS_EXPIRE)
    refresh_token = create_jwt({"typ": "refresh", "uid": t["id"]}, REFRESH_EXPIRE)

    return jsonify(
        {
            "token": token,
            "refresh_token": refresh_token,
            "user": {
                "id": t["id"],
                "name": t["name"],
                "roles": ["school"],
                "school_id": t["school_id"],
                "school_name": t.get("school_name") or "",
                "school_kind": "virtual" if t.get("school_is_virtual") else "official",
                "school_kind_label": "虚拟学校" if t.get("school_is_virtual") else "真实学校",
                "is_virtual": bool(t.get("school_is_virtual")),
                "source_type": t.get("school_source_type") or "admin_import",
                "school_created_by_teacher_id": t.get("school_created_by_teacher_id"),
                "can_delete_school": bool(t.get("school_is_virtual"))
                and (t.get("school_source_type") or "admin_import") == "teacher_created"
                and int(t.get("school_created_by_teacher_id") or 0) == int(t["id"]),
                "subject_id": t["subject_id"],
                "teacher_code": t["teacher_code"],
            },
        }
    )


@bp.post("/refresh")
def refresh():
    payload = request.get_json(silent=True) or {}
    rt = payload.get("refresh_token") or payload.get("refreshToken")
    data = decode_jwt(str(rt or ""))
    if not data or data.get("typ") != "refresh":
        return jsonify({"error": "invalid_refresh_token"}), 401

    db = get_db()
    _ensure_school_bind_keys(db)
    t = db.execute(
        """
        SELECT t.id, t.name, t.school_id, t.subject_id, t.teacher_code,
               s.name AS school_name,
               COALESCE(s.is_virtual, 0) AS school_is_virtual,
               COALESCE(s.source_type, 'admin_import') AS school_source_type,
               s.created_by_teacher_id AS school_created_by_teacher_id
          FROM teacher_profiles t
          LEFT JOIN school_org_schools s ON s.id=t.school_id
         WHERE t.id = ?
        """,
        (data["uid"],),
    ).fetchone()
    if not t:
        return jsonify({"error": "user_not_found"}), 404

    t = dict(t)
    can_delete_school = bool(t.get("school_is_virtual")) and (t.get("school_source_type") or "admin_import") == "teacher_created" and int(t.get("school_created_by_teacher_id") or 0) == int(t["id"])
    visible_school_bind_key = str(t.get("school_bind_key") or "") if can_delete_school else ""
    claim = {
        "uid": t["id"],
        "name": t["name"],
        "roles": ["school"],
        "school_id": t["school_id"],
        "school_name": t.get("school_name") or "",
        "school_kind": "virtual" if t.get("school_is_virtual") else "official",
        "school_kind_label": "虚拟学校" if t.get("school_is_virtual") else "真实学校",
        "is_virtual": bool(t.get("school_is_virtual")),
        "source_type": t.get("school_source_type") or "admin_import",
        "school_created_by_teacher_id": t.get("school_created_by_teacher_id"),
        "can_delete_school": can_delete_school,
        "school_bind_key": visible_school_bind_key,
        "subject_id": t["subject_id"],
        "teacher_code": t["teacher_code"],
    }
    new_access = create_jwt({"typ": "access", **claim}, ACCESS_EXPIRE)
    return jsonify({"token": new_access, "user": {"id": t["id"], **claim}})


@bp.get("/profile")
def profile():
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    data = None
    if len(parts) == 2 and parts[0].lower() == "bearer":
        data = decode_jwt(parts[1])
    if not data:
        return jsonify({"error": "unauthorized"}), 401
    db = get_db()
    _ensure_school_bind_keys(db)
    row = db.execute(
        """
        SELECT t.id, t.name, t.school_id, t.subject_id, t.teacher_code,
               s.name AS school_name,
               COALESCE(s.is_virtual, 0) AS school_is_virtual,
               COALESCE(s.source_type, 'admin_import') AS school_source_type,
               s.created_by_teacher_id AS school_created_by_teacher_id,
               s.bind_key AS school_bind_key
          FROM teacher_profiles t
          LEFT JOIN school_org_schools s ON s.id=t.school_id
         WHERE t.id=?
         LIMIT 1
        """,
        (data.get("uid"),),
    ).fetchone()
    if not row:
        return jsonify({"error": "user_not_found"}), 404
    row = dict(row)
    can_delete_school = bool(row.get("school_is_virtual")) and (row.get("school_source_type") or "admin_import") == "teacher_created" and int(row.get("school_created_by_teacher_id") or 0) == int(row["id"])
    visible_school_bind_key = str(row.get("school_bind_key") or "") if can_delete_school else ""
    return jsonify(
        {
            "id": row["id"],
            "uid": row["id"],
            "name": row["name"],
            "roles": data.get("roles", []),
            "school_id": row["school_id"],
            "school_name": row.get("school_name") or "",
            "school_kind": "virtual" if row.get("school_is_virtual") else "official",
            "school_kind_label": "虚拟学校" if row.get("school_is_virtual") else "真实学校",
            "is_virtual": bool(row.get("school_is_virtual")),
            "source_type": row.get("school_source_type") or "admin_import",
            "school_created_by_teacher_id": row.get("school_created_by_teacher_id"),
            "can_delete_school": can_delete_school,
            "school_bind_key": visible_school_bind_key,
            "subject_id": row["subject_id"],
            "teacher_code": row["teacher_code"],
        }
    )


@bp.post("/logout")
def logout():
    return jsonify({"ok": True})
