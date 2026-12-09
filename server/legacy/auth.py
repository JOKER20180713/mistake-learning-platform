# Extracted unchanged functions from user-owned source. See reuse-manifest.json.
from __future__ import annotations
import base64, hashlib, hmac
from typing import Any, Dict, Optional
from flask import Blueprint, jsonify, request
from werkzeug.security import check_password_hash as _check_pw, generate_password_hash as _make_pw_hash
from ..db import get_db, ensure_user_account_tables
bp = Blueprint("authstudents", __name__)

def _normalize_account_key(v: Any) -> str:
    return str(v or "").strip()


def _b64_to_bytes(s: str) -> Optional[bytes]:
    try:
        pad = "=" * (-len(s) % 4)
        return base64.b64decode(s + pad, validate=False)
    except Exception:
        return None


def make_password_hash(plain: str) -> str:
    """生成新账号密码哈希。优先用 werkzeug；缺失时降级 sha256。"""
    if _make_pw_hash:
        try:
            return _make_pw_hash(plain, method="pbkdf2:sha256", salt_length=16)
        except Exception:
            pass
    return "sha256$" + hashlib.sha256(plain.encode("utf-8")).hexdigest()


def verify_password(stored_hash: Optional[str], plain: str) -> bool:
    """兼容项目里已有的 sha256$、werkzeug pbkdf2、旧 pbkdf2_sha256$ 和明文。"""
    if not stored_hash:
        return False

    s = str(stored_hash).strip()
    p = str(plain or "").encode("utf-8")

    # 兼容 "sha256$<hex>"
    if s.startswith("sha256$"):
        hex_str = s.split("$", 1)[1].strip().lower()
        calc = hashlib.sha256(p).hexdigest().lower()
        return hmac.compare_digest(hex_str, calc)

    # werkzeug: pbkdf2:sha256:xxxx$salt$hash 或 pbkdf2:sha256$salt$hash
    if s.startswith("pbkdf2:sha256"):
        if _check_pw:
            try:
                return bool(_check_pw(s, str(plain or "")))
            except Exception:
                pass
        try:
            parts = s.split("$")
            if len(parts) == 3:
                method, salt_txt, hx = parts
                method_parts = method.split(":")
                iters = int(method_parts[-1]) if method_parts[-1].isdigit() else 260000
                dk = hashlib.pbkdf2_hmac("sha256", p, salt_txt.encode("utf-8"), iters)
                return hmac.compare_digest(hx.lower(), dk.hex().lower())
        except Exception:
            return False

    # 项目教师表历史格式：pbkdf2_sha256$260000$saltBase64$hashBase64
    if s.startswith("pbkdf2_sha256$"):
        try:
            _algo, iters, salt_stored, b64_hash = s.split("$", 3)
            salt_bytes = _b64_to_bytes(salt_stored) or salt_stored.encode("utf-8")
            dk = hashlib.pbkdf2_hmac("sha256", p, salt_bytes, int(iters))
            calc_b64 = base64.b64encode(dk).decode("ascii").strip().rstrip("=")
            return hmac.compare_digest(b64_hash.strip().rstrip("="), calc_b64)
        except Exception:
            return False

    # 兜底：明文
    return hmac.compare_digest(s, str(plain or ""))


def _ensure_auth_tables(db) -> None:
    ensure_user_account_tables(db)


def _get_student_profile(db, sid: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        """
        SELECT s.id            AS student_id,
               s.id            AS id,
               s.name          AS student_name,
               s.name          AS name,
               s.class_id,
               s.password_hash AS password_hash,
               c.name          AS class_name,
               g.id            AS grade_id,
               g.name          AS grade_name,
               sc.name         AS school_name
          FROM student_profiles s
          JOIN school_org_classes  c  ON c.id = s.class_id
          JOIN school_org_grades   g  ON g.id = c.grade_id
          JOIN school_org_schools  sc ON sc.id = c.school_id
         WHERE s.id = ?
        """,
        (sid,),
    ).fetchone()
    return dict(row) if row else None


def _student_public(stu: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not stu:
        return None
    sid = stu.get("student_id", stu.get("id"))
    return {
        "id": sid,
        "student_id": sid,
        "name": stu.get("student_name") or stu.get("name"),
        "class_id": stu.get("class_id"),
        "class_name": stu.get("class_name"),
        "grade_id": stu.get("grade_id"),
        "grade_name": stu.get("grade_name"),
        "school_name": stu.get("school_name"),
    }


def _account_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id"),
        "account_type": row.get("account_type"),
        "username": row.get("account_key"),
        "account_key": row.get("account_key"),
        "phone": row.get("phone"),
        "student_bind_key": row.get("student_bind_key"),
        "student_id": row.get("student_id"),
        "teacher_id": row.get("teacher_id"),
        "status": row.get("status"),
        "created_at": row.get("created_at"),
        "last_login_at": row.get("last_login_at"),
    }


def _find_account(db, key_or_phone: str) -> Optional[Dict[str, Any]]:
    key = _normalize_account_key(key_or_phone)
    if not key:
        return None
    row = db.execute(
        """
        SELECT *
          FROM identity_accounts
         WHERE account_type = 'student'
           AND (account_key = ? OR phone = ?)
         LIMIT 1
        """,
        (key, key),
    ).fetchone()
    return dict(row) if row else None


def _auth_payload(db, account: Dict[str, Any]) -> Dict[str, Any]:
    stu = None
    if account.get("student_id") is not None:
        try:
            stu = _get_student_profile(db, int(account["student_id"]))
        except Exception:
            stu = None
    return {
        "account": _account_public(account),
        "student": _student_public(stu),
    }


@bp.post("/auth/login")
def login():
    """
    POST /api/auth/login
    新逻辑：{ username | account_key | phone | sid, password | pwd }
    兼容旧学生登录：旧 students.id + students.password_hash 会自动迁入 user_accounts。
    """
    payload = request.get_json(silent=True) or {}
    raw_username = (
        payload.get("username")
        or payload.get("account_key")
        or payload.get("phone")
        or payload.get("sid")
    )
    password = str(payload.get("password") if payload.get("password") is not None else payload.get("pwd") or "")
    account_key = _normalize_account_key(raw_username)

    if not account_key or not password:
        return jsonify({"ok": False, "error": "account_and_password_required"}), 400

    db = get_db()
    _ensure_auth_tables(db)
    account = _find_account(db, account_key)
    if not account:
        return jsonify({"ok": False, "error": "account_not_found"}), 404
    if str(account.get("status") or "active") != "active":
        return jsonify({"ok": False, "error": "account_disabled"}), 403
    if not verify_password(account.get("password_hash"), password):
        return jsonify({"ok": False, "error": "invalid_credentials"}), 401

    db.execute(
        "UPDATE identity_accounts SET last_login_at=datetime('now'), updated_at=datetime('now') WHERE id=?",
        (account["id"],),
    )
    db.commit()
    account = dict(db.execute("SELECT * FROM identity_accounts WHERE id=?", (account["id"],)).fetchone())
    return jsonify({"ok": True, "data": _auth_payload(db, account)})

