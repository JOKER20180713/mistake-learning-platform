# -*- coding: utf-8 -*-
# app/routes/auth.py
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import time
import traceback
from typing import Any, Dict, Optional

import requests
from flask import Blueprint, jsonify, request

from ..db import ensure_user_account_tables, get_db

try:
    from werkzeug.security import check_password_hash as _check_pw  # type: ignore
    from werkzeug.security import generate_password_hash as _make_pw_hash  # type: ignore
except Exception:  # pragma: no cover
    _check_pw = None
    _make_pw_hash = None


bp = Blueprint("authstudents", __name__)   # /api/auth/* + /api/authstudents/*

DEBUG_WX = os.getenv("DEBUG_WX", "0") == "1"      # 打开后返回体会带 debug
WX_SANDBOX = os.getenv("WX_SANDBOX", "0") == "1"  # 打开后 /wx/phone-login 直接返回假手机号


# ============================================================
# 通用工具
# ============================================================
def _wx_cfg() -> tuple[str, str]:
    """运行时读取，避免导入时读死 .env。"""
    return os.getenv("WECHAT_APPID", ""), os.getenv("WECHAT_SECRET", "")


def _dbg(label: str, **kw):
    if DEBUG_WX:
        print(f"[WXDBG] {label} :: {kw}")


def _err(msg: str, http=500, **extra):
    payload = {"ok": False, "error": msg}
    if DEBUG_WX and extra:
        payload["debug"] = extra
    return jsonify(payload), http


def _normalize_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    p = str(phone).strip().replace(" ", "").replace("-", "")
    return p or None


def _normalize_account_key(v: Any) -> str:
    return str(v or "").strip()


def _is_probably_phone(v: str) -> bool:
    return bool(re.fullmatch(r"\d{11}", str(v or "").strip()))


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


# ============================================================
# 学生档案 / 账号表
# ============================================================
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


# ============================================================
# Web 账号注册 / 登录 / 绑定
# ============================================================
@bp.post("/auth/register")
def register_account():
    """
    POST /api/auth/register
    Body: { username | account_key | phone, password }

    账号先创建在 user_accounts；student_id 可以为空。
    后续通过 /api/auth/bind-student 绑定学生档案。
    """
    payload = request.get_json(silent=True) or {}
    raw_username = payload.get("username") or payload.get("account_key") or payload.get("phone")
    account_key = _normalize_account_key(raw_username)
    phone = _normalize_phone(payload.get("phone") or (account_key if _is_probably_phone(account_key) else None))
    password = str(payload.get("password") or payload.get("pwd") or "")

    if not account_key:
        return jsonify({"ok": False, "error": "account_required"}), 400
    if len(account_key) < 3:
        return jsonify({"ok": False, "error": "account_too_short"}), 400
    if not password or len(password) < 6:
        return jsonify({"ok": False, "error": "password_too_short"}), 400

    db = get_db()
    _ensure_auth_tables(db)

    existed = _find_account(db, account_key)
    if existed:
        return jsonify({"ok": False, "error": "account_exists"}), 409
    if phone:
        existed_phone = db.execute(
            "SELECT 1 FROM identity_accounts WHERE phone = ? LIMIT 1", (phone,)
        ).fetchone()
        if existed_phone:
            return jsonify({"ok": False, "error": "phone_exists"}), 409

    pw_hash = make_password_hash(password)
    cur = db.execute(
        """
        INSERT INTO identity_accounts (
            account_type,
            account_key,
            phone,
            password_hash,
            status,
            created_at,
            updated_at
        ) VALUES ('student', ?, ?, ?, 'active', datetime('now'), datetime('now'))
        """,
        (account_key, phone, pw_hash),
    )
    db.commit()

    account = dict(db.execute("SELECT * FROM identity_accounts WHERE id=?", (cur.lastrowid,)).fetchone())
    return jsonify({"ok": True, "data": _auth_payload(db, account)})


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


@bp.post("/auth/bind-student")
def bind_student_account():
    """
    POST /api/auth/bind-student
    Body: { username | account_key | phone, bind_key }

    bind_key 是 student_bind_keys 中自动生成的唯一随机密钥，不再使用学生 id。
    同一个密钥默认只能被一个账号占用；同一账号重复输入自己的密钥允许通过。
    """
    payload = request.get_json(silent=True) or {}
    account_key = _normalize_account_key(
        payload.get("username") or payload.get("account_key") or payload.get("phone")
    )
    bind_key = _normalize_account_key(payload.get("bind_key") or payload.get("student_bind_key")).upper()

    if not account_key:
        return jsonify({"ok": False, "error": "account_required"}), 400
    if not bind_key:
        return jsonify({"ok": False, "error": "bind_key_required"}), 400

    db = get_db()
    _ensure_auth_tables(db)
    account = _find_account(db, account_key)
    if not account:
        return jsonify({"ok": False, "error": "account_not_found"}), 404
    if str(account.get("account_type") or "student") != "student":
        return jsonify({"ok": False, "error": "only_student_account_can_bind"}), 400

    key_row_raw = db.execute(
        """
        SELECT *
          FROM student_bind_keys
         WHERE bind_key = ?
           AND is_active = 1
           AND (expires_at IS NULL OR expires_at = '' OR expires_at >= datetime('now'))
         LIMIT 1
        """,
        (bind_key,),
    ).fetchone()
    if not key_row_raw:
        return jsonify({"ok": False, "error": "invalid_bind_key"}), 404

    key_row = dict(key_row_raw)
    used_by = key_row.get("used_by_account_id")
    if used_by is not None and int(used_by) != int(account["id"]):
        return jsonify({"ok": False, "error": "bind_key_already_used"}), 409

    student_id = int(key_row["student_id"])
    stu = _get_student_profile(db, student_id)
    if not stu:
        return jsonify({"ok": False, "error": "student_not_found"}), 404

    # 如果当前账号之前占用过其他学生密钥，先释放旧密钥，避免一号多占。
    db.execute(
        """
        UPDATE student_bind_keys
           SET used_by_account_id=NULL,
               used_at=NULL,
               updated_at=datetime('now')
         WHERE used_by_account_id=?
           AND id<>?
        """,
        (account["id"], key_row["id"]),
    )

    db.execute(
        """
        UPDATE identity_accounts
           SET student_bind_key=?,
               student_id=?,
               updated_at=datetime('now')
         WHERE id=?
        """,
        (bind_key, student_id, account["id"]),
    )
    db.execute(
        """
        UPDATE student_bind_keys
           SET used_by_account_id=?,
               used_at=COALESCE(used_at, datetime('now')),
               updated_at=datetime('now')
         WHERE id=?
        """,
        (account["id"], key_row["id"]),
    )
    db.commit()

    account = dict(db.execute("SELECT * FROM identity_accounts WHERE id=?", (account["id"],)).fetchone())
    return jsonify({"ok": True, "data": _auth_payload(db, account)})


@bp.post("/auth/unbind-student")
def unbind_student_account():
    """POST /api/auth/unbind-student  Body: { username | account_key | phone }"""
    payload = request.get_json(silent=True) or {}
    account_key = _normalize_account_key(
        payload.get("username") or payload.get("account_key") or payload.get("phone")
    )
    if not account_key:
        return jsonify({"ok": False, "error": "account_required"}), 400

    db = get_db()
    _ensure_auth_tables(db)
    account = _find_account(db, account_key)
    if not account:
        return jsonify({"ok": False, "error": "account_not_found"}), 404

    db.execute(
        """
        UPDATE student_bind_keys
           SET used_by_account_id=NULL,
               used_at=NULL,
               updated_at=datetime('now')
         WHERE used_by_account_id=?
        """,
        (account["id"],),
    )
    db.execute(
        """
        UPDATE identity_accounts
           SET student_bind_key=NULL,
               student_id=NULL,
               updated_at=datetime('now')
         WHERE id=?
        """,
        (account["id"],),
    )
    db.commit()
    account = dict(db.execute("SELECT * FROM identity_accounts WHERE id=?", (account["id"],)).fetchone())
    return jsonify({"ok": True, "data": _auth_payload(db, account)})


@bp.post("/auth/logout")
def auth_logout():
    """当前学生端仍使用前端本地会话；服务端只返回成功。"""
    return jsonify({"ok": True})


@bp.get("/auth/me")
def auth_me():
    """无服务端 session/token 时无法恢复身份。保留接口避免前端 404。"""
    return jsonify({"ok": False, "error": "no_server_session"})


# ============================================================
# 兼容旧路径
# ============================================================
@bp.post("/authstudents/login")
def login_students_legacy():
    return login()


@bp.post("/authstudents/bind")
def bind_bulk():
    """旧批量校验接口：仍按 students.id + students.password_hash 校验。"""
    payload = request.get_json(silent=True) or {}
    items = payload.get("students")
    if not isinstance(items, list) or not items:
        return jsonify({"ok": False, "error": "students_required"}), 400

    db = get_db()
    _ensure_auth_tables(db)
    results = []
    for it in items:
        sid = it.get("sid")
        pwd = it.get("pwd")
        name_input = (it.get("name") or "").strip()
        try:
            sid_int = int(str(sid).strip())
        except Exception:
            results.append({"sid": sid, "ok": False, "error": "invalid_sid"})
            continue

        stu = _get_student_profile(db, sid_int)
        if not stu:
            results.append({"sid": sid, "ok": False, "error": "student_not_found"})
            continue

        if not verify_password(stu.get("password_hash"), str(pwd or "")):
            results.append({"sid": sid, "ok": False, "error": "invalid_credentials"})
            continue

        name_mismatch = bool(name_input) and name_input != stu["student_name"]
        results.append({
            "sid": sid,
            "ok": True,
            "student": _student_public(stu),
            "nameMismatch": bool(name_mismatch),
        })

    return jsonify({"ok": True, "results": results})


@bp.post("/auth/bind")
def bind_alias():
    """旧 /api/auth/bind 路径，保留给旧页面批量校验。"""
    return bind_bulk()


# ============================================================
# 手机号 ↔ 学生ID 绑定：保留原小程序/微信相关接口，同时同步 user_accounts
# ============================================================
_WECHAT_USER_TABLE = "identity_wechat_accounts"


def _link_by_phone(db, *, phone: str, student_id: int) -> dict:
    """先 UPDATE 按 phone 命中；未命中则 INSERT 一条新记录。"""
    cur = db.execute(
        f"UPDATE {_WECHAT_USER_TABLE} "
        "   SET student_id = ?, updated_at = datetime('now') "
        " WHERE phone = ?",
        (student_id, phone),
    )
    if cur.rowcount and cur.rowcount > 0:
        return {"action": "updated", "affected": 1}

    db.execute(
        f"INSERT INTO {_WECHAT_USER_TABLE} (phone, student_id, created_at, updated_at, last_phone_at) "
        "VALUES (?, ?, datetime('now'), datetime('now'), datetime('now'))",
        (phone, student_id),
    )
    return {"action": "inserted", "affected": 1}


@bp.post("/authstudents/link-phone")
def link_phone_to_student():
    payload = request.get_json(silent=True) or {}
    raw_phone = payload.get("phone") or payload.get("phoneNumber")
    phone = _normalize_phone(raw_phone)
    sid_val = payload.get("student_id", payload.get("sid"))

    if not phone:
        return jsonify({"ok": False, "error": "phone_required"}), 400
    if sid_val is None:
        return jsonify({"ok": False, "error": "student_id_required"}), 400

    try:
        student_id = int(str(sid_val).strip())
    except Exception:
        return jsonify({"ok": False, "error": "invalid_student_id"}), 400

    db = get_db()
    _ensure_auth_tables(db)
    stu = _get_student_profile(db, student_id)
    if not stu:
        return jsonify({"ok": False, "error": "student_not_found"}), 404

    try:
        result = _link_by_phone(db, phone=phone, student_id=student_id)
        db.execute(
            """
            UPDATE identity_accounts
               SET phone=?, student_id=?, student_bind_key=COALESCE(student_bind_key, ?), updated_at=datetime('now')
             WHERE account_key=? OR phone=?
            """,
            (phone, student_id, str(student_id), phone, phone),
        )
        db.commit()
        return jsonify({"ok": True, "data": {"phone": phone, "student_id": student_id, **result}})
    except Exception:
        db.rollback()
        return jsonify({"ok": False, "error": "db_write_failed"}), 500


# ============================================================
# 微信换手机号（不落库）
# ============================================================
_token_cache = {"value": None, "expire_at": 0}


def _get_access_token() -> Optional[str]:
    now = int(time.time())
    if _token_cache["value"] and _token_cache["expire_at"] - now > 120:
        return _token_cache["value"]
    appid, secret = _wx_cfg()
    if not appid or not secret:
        return None
    try:
        r = requests.get(
            "https://api.weixin.qq.com/cgi-bin/token",
            params={"grant_type": "client_credential", "appid": appid, "secret": secret},
            timeout=5,
        )
        if DEBUG_WX:
            print("WX token status=", r.status_code, "body=", r.text[:300])
        j = r.json()
        token = j.get("access_token")
        if not token:
            return None
        _token_cache["value"] = token
        _token_cache["expire_at"] = now + int(j.get("expires_in", 7200)) - 120
        return token
    except Exception as ex:
        if DEBUG_WX:
            print("get_access_token exception:", ex)
            traceback.print_exc()
        return None


@bp.post("/authstudents/phone-login")
def wx_phone_login():
    """
    前端 <button open-type="getPhoneNumber"> 触发后，调用本接口：
      Body: { "phone_code": e.detail.code, "js_code": wx.login()返回的code(可选) }
    返回: { ok, phoneNumber, openid? }
    """
    try:
        body = request.get_json(silent=True) or {}
        _dbg("request_body", body=body)

        phone_code = body.get("phone_code")
        js_code = body.get("js_code")
        if not phone_code:
            return _err("phone_code_required", 400)

        if WX_SANDBOX:
            fake_phone = "13900001234"
            _dbg("sandbox_return", phone=fake_phone)
            return jsonify({"ok": True, "phoneNumber": fake_phone, "openid": "sandbox-openid", "token": None})

        appid, secret = _wx_cfg()
        _dbg("env_check", appid_set=bool(appid), secret_set=bool(secret))
        if not appid or not secret:
            return _err("wechat_appid_or_secret_missing", 500, appid=bool(appid), secret=bool(secret))

        access_token = _get_access_token()
        _dbg("get_access_token_done", ok=bool(access_token))
        if not access_token:
            return _err("get_access_token_failed", 500)

        r = requests.post(
            f"https://api.weixin.qq.com/wxa/business/getuserphonenumber?access_token={access_token}",
            json={"code": phone_code},
            timeout=5,
        )
        _dbg("wx_phone_resp", status=r.status_code, text=r.text[:300])
        j = r.json()
        if j.get("errcode") != 0:
            return _err(f"wx_error:{j.get('errmsg') or j.get('errcode')}", 400, wx=j)

        phone_info = j.get("phone_info") or {}
        phone_number = phone_info.get("phoneNumber")
        _dbg("phone_info", mask=(phone_number[:3] + "****" + phone_number[-4:]) if phone_number else None)
        if not phone_number:
            return _err("phone_number_missing", 500, wx=j)

        openid = None
        if js_code:
            sess = requests.get(
                "https://api.weixin.qq.com/sns/jscode2session",
                params={"appid": appid, "secret": secret, "js_code": js_code, "grant_type": "authorization_code"},
                timeout=5,
            )
            _dbg("jscode2session_resp", status=sess.status_code, text=sess.text[:300])
            sj = sess.json()
            openid = sj.get("openid")

        return jsonify({"ok": True, "phoneNumber": phone_number, "openid": openid, "token": None})

    except Exception as ex:
        if DEBUG_WX:
            trace = traceback.format_exc()
            print("[WXDBG] exception ::", ex)
            print(trace)
            return jsonify({"ok": False, "error": "internal_server_error", "debug": {"trace": trace}}), 500
        return _err("internal_server_error", 500)
