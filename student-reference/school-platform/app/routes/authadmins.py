# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from datetime import timedelta
from typing import Any

from flask import Blueprint, jsonify, request

from app.db import get_db
from app.routes.authteachers import create_jwt, decode_jwt, make_password_hash, verify_password

bp = Blueprint("authadmins", __name__)

ACCESS_EXPIRE = int(timedelta(hours=8).total_seconds())
_PLATFORM_ADMIN_SCHEMA_LOCK = threading.Lock()
_PLATFORM_ADMIN_SCHEMA_READY: set[str] = set()


def _initialize_platform_admin_tables(db) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_admin_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            last_login_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    username = str(os.getenv("PLATFORM_ADMIN_INITIAL_USERNAME") or "").strip()
    password = str(os.getenv("PLATFORM_ADMIN_INITIAL_PASSWORD") or "")
    if username and password:
        exists = db.execute("SELECT 1 FROM platform_admin_accounts WHERE username=?", (username,)).fetchone()
        if not exists:
            db.execute(
                "INSERT INTO platform_admin_accounts (username, name, password_hash) VALUES (?, ?, ?)",
                (username, str(os.getenv("PLATFORM_ADMIN_INITIAL_NAME") or "平台管理员"), make_password_hash(password)),
            )


def _platform_admin_database_key(db: sqlite3.Connection) -> str:
    for row in db.execute("PRAGMA database_list").fetchall():
        if str(row[1]) != "main":
            continue
        path = str(row[2] or "").strip()
        return str(Path(path).resolve()).casefold() if path and path != ":memory:" else ""
    return ""


def ensure_platform_admin_tables(db) -> None:
    """Run admin-account DDL once instead of on every authenticated request."""
    key = _platform_admin_database_key(db)
    if key and key in _PLATFORM_ADMIN_SCHEMA_READY:
        return
    with _PLATFORM_ADMIN_SCHEMA_LOCK:
        if key and key in _PLATFORM_ADMIN_SCHEMA_READY:
            return
        try:
            _initialize_platform_admin_tables(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
        if key:
            _PLATFORM_ADMIN_SCHEMA_READY.add(key)


def current_platform_admin() -> dict[str, Any] | None:
    auth = request.headers.get("Authorization", "")
    parts = auth.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    data = decode_jwt(parts[1])
    if not data or "platform_admin" not in data.get("roles", []):
        return None
    try:
        db = get_db()
        ensure_platform_admin_tables(db)
        row = db.execute(
            "SELECT id, username, name, status FROM platform_admin_accounts WHERE id=?",
            (int(data["uid"]),),
        ).fetchone()
        if not row or str(row["status"]) != "active":
            return None
        data = {**data, "username": str(row["username"]), "name": str(row["name"])}
    except Exception:
        return None
    return data


@bp.post("/login")
def login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    db = get_db()
    ensure_platform_admin_tables(db)
    row = db.execute(
        "SELECT id, username, name, password_hash, status FROM platform_admin_accounts WHERE username=?",
        (username,),
    ).fetchone()
    if not row or str(row["status"]) != "active" or not verify_password(row["password_hash"], password):
        return jsonify({"ok": False, "error": "invalid_admin_credentials"}), 401
    admin = {"id": int(row["id"]), "username": str(row["username"]), "name": str(row["name"]), "roles": ["platform_admin"]}
    token = create_jwt({"uid": admin["id"], "username": admin["username"], "name": admin["name"], "roles": admin["roles"]}, ACCESS_EXPIRE)
    db.execute("UPDATE platform_admin_accounts SET last_login_at=datetime('now'), updated_at=datetime('now') WHERE id=?", (admin["id"],))
    db.commit()
    return jsonify({"ok": True, "data": {"access_token": token, "admin": admin}})


@bp.get("/me")
def me():
    identity = current_platform_admin()
    if not identity:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    db = get_db()
    ensure_platform_admin_tables(db)
    row = db.execute(
        "SELECT id, username, name, status, last_login_at FROM platform_admin_accounts WHERE id=?",
        (int(identity["uid"]),),
    ).fetchone()
    if not row or str(row["status"]) != "active":
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    return jsonify({"ok": True, "data": {**dict(row), "roles": ["platform_admin"]}})
