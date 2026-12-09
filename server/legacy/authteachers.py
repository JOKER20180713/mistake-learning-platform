# Extracted unchanged functions from user-owned source. See reuse-manifest.json.
from __future__ import annotations
import base64, hashlib, hmac, json, secrets, string, time
from typing import Any, Dict, Optional
from flask import Blueprint, current_app, jsonify, request
from werkzeug.security import check_password_hash as _check_pw, generate_password_hash as _make_pw_hash
from ..db import get_db
bp = Blueprint("authteachers", __name__)
ACCESS_EXPIRE = 3600
REFRESH_EXPIRE = 86400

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

