from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, send_from_directory

from app.db import get_db
from .authteachers import decode_jwt


bp = Blueprint("video_explanations", __name__)

# 高中视频使用独立目录，绝不复用考研阶段的视频资源。
VIDEO_ROOT = Path(
    os.getenv(
        "HIGH_SCHOOL_VIDEO_ROOT",
        Path(__file__).resolve().parents[3] / "高中视频讲解",
    )
).resolve()
VIDEO_SUFFIXES = {".mp4", ".webm", ".m4v", ".mov"}
CHAPTER_SCAN_BYTES = 1024 * 1024
VIDEO_LINK_EXPIRE_SECONDS = 4 * 60 * 60


def _natural_key(value: str) -> list[object]:
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value)]


def _student_identity() -> dict[str, object] | None:
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    payload = decode_jwt(auth.split(" ", 1)[1].strip())
    if not payload or payload.get("typ") != "student_access" or payload.get("role") != "student":
        return None
    return payload


def _student_id_from_identity(identity: dict[str, object] | None) -> int | None:
    if not identity:
        return None


def _bound_student_id() -> int | None:
    """兼容高中学生端现有的 student_id + account_key 绑定鉴权。"""
    jwt_student_id = _student_id_from_identity(_student_identity())
    if jwt_student_id is not None:
        return jwt_student_id
    try:
        student_id = int(request.args.get("student_id") or 0)
    except (TypeError, ValueError):
        return None
    account_key = str(
        request.headers.get("X-Student-Account-Key")
        or request.args.get("account_key")
        or ""
    ).strip()
    if not student_id or not account_key:
        return None
    row = get_db().execute(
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
    try:
        account_id = int(identity.get("uid") or 0)
    except (TypeError, ValueError):
        return None
    row = get_db().execute(
        """
        SELECT student_id
        FROM identity_accounts
        WHERE id=? AND account_type='student' AND status='active'
        LIMIT 1
        """,
        (account_id,),
    ).fetchone()
    try:
        return int(row["student_id"]) if row and row["student_id"] else None
    except (TypeError, ValueError):
        return None


def _authorized_video_ids(student_id: int) -> set[str]:
    rows = get_db().execute(
        """
        SELECT DISTINCT resource_id
        FROM question_bank_resource_nodes
        WHERE status='active' AND bank_scope='student' AND owner_type='student'
          AND owner_id=? AND source_category='video_explanation'
          AND node_kind='file' AND resource_table='video_explanations'
        """,
        (student_id,),
    ).fetchall()
    return {str(row["resource_id"] or "") for row in rows if str(row["resource_id"] or "")}


def _video_signature(relative_path: str, expires: int) -> str:
    secret = str(current_app.config.get("SECRET_KEY") or "dev-secret").encode("utf-8")
    message = f"{relative_path}\n{expires}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _valid_video_signature(relative_path: str) -> bool:
    try:
        expires = int(request.args.get("expires") or 0)
    except (TypeError, ValueError):
        return False
    if expires < int(time.time()):
        return False
    supplied = str(request.args.get("signature") or "")
    return bool(supplied) and hmac.compare_digest(supplied, _video_signature(relative_path, expires))


def _video_metadata(path: Path, expires: int) -> dict[str, object]:
    relative = path.relative_to(VIDEO_ROOT)
    parts = path.stem.split("__")
    collection = relative.parts[0] if len(relative.parts) > 1 else (parts[0] if parts else "专属讲义")
    chapter = parts[1] if len(parts) > 1 else "未分类章节"
    lesson_type = parts[2] if len(parts) > 2 else "视频"
    item_no = parts[3] if len(parts) > 3 else ""
    title = f"{chapter} · {lesson_type}{item_no}" if item_no else f"{chapter} · {lesson_type}"
    relative_url = quote(relative.as_posix(), safe="/")
    signature = _video_signature(relative.as_posix(), expires)
    return {
        "id": relative.as_posix(),
        "collection": collection,
        "chapter": chapter,
        "lesson_type": lesson_type,
        "item_no": item_no,
        "title": title,
        "filename": path.name,
        "size": path.stat().st_size,
        "url": f"/api/video-explanations/file/{relative_url}?expires={expires}&signature={signature}",
    }


@lru_cache(maxsize=512)
def _cached_mp4_chapters(path_value: str, modified_ns: int, file_size: int) -> tuple[tuple[float, str], ...]:
    """读取 Nero 风格 MP4 `chpl` 元数据，无需扫描整个视频。"""
    del modified_ns
    path = Path(path_value)
    with path.open("rb") as stream:
        stream.seek(max(0, file_size - CHAPTER_SCAN_BYTES))
        tail = stream.read()

    marker = tail.rfind(b"chpl")
    if marker < 4:
        return ()
    atom_start = marker - 4
    atom_size = int.from_bytes(tail[atom_start:marker], "big")
    atom_end = atom_start + atom_size
    if atom_size < 17 or atom_end > len(tail):
        return ()

    cursor = marker + 12
    chapter_count = tail[cursor]
    cursor += 1
    chapters: list[tuple[float, str]] = []
    for _ in range(chapter_count):
        if cursor + 9 > atom_end:
            return ()
        timestamp = int.from_bytes(tail[cursor:cursor + 8], "big")
        cursor += 8
        title_size = tail[cursor]
        cursor += 1
        if cursor + title_size > atom_end:
            return ()
        title = tail[cursor:cursor + title_size].decode("utf-8", errors="replace").strip()
        cursor += title_size
        chapters.append((timestamp / 10_000_000, title or f"章节 {len(chapters) + 1}"))
    return tuple(chapters)


def _mp4_chapters(path: Path) -> list[dict[str, object]]:
    stat = path.stat()
    chapters = _cached_mp4_chapters(str(path), stat.st_mtime_ns, stat.st_size)
    return [
        {"index": index, "start": round(start, 3), "title": title}
        for index, (start, title) in enumerate(chapters)
    ]


def _safe_video_path(relative_path: str) -> Path | None:
    candidate = (VIDEO_ROOT / relative_path).resolve()
    try:
        candidate.relative_to(VIDEO_ROOT)
    except ValueError:
        return None
    if not candidate.is_file() or candidate.suffix.lower() not in VIDEO_SUFFIXES:
        return None
    return candidate


@bp.get("/video-explanations")
def video_catalog():
    student_id = _bound_student_id()
    if student_id is None:
        return jsonify({"ok": False, "error": "student_login_required"}), 401
    if not VIDEO_ROOT.exists():
        return jsonify({"ok": True, "data": {"count": 0, "videos": []}})

    authorized_ids = _authorized_video_ids(student_id)
    paths = sorted(
        (
            path
            for path in VIDEO_ROOT.rglob("*")
            if path.is_file()
            and path.suffix.lower() in VIDEO_SUFFIXES
            and path.relative_to(VIDEO_ROOT).as_posix() in authorized_ids
        ),
        key=lambda path: _natural_key(path.relative_to(VIDEO_ROOT).as_posix()),
    )
    expires = int(time.time()) + VIDEO_LINK_EXPIRE_SECONDS
    videos = [_video_metadata(path, expires) for path in paths]
    return jsonify({"ok": True, "data": {"count": len(videos), "videos": videos}})


@bp.get("/video-explanations/file/<path:relative_path>")
def video_file(relative_path: str):
    candidate = _safe_video_path(relative_path)
    if candidate is None:
        return jsonify({"ok": False, "error": "video_not_found"}), 404
    if not _valid_video_signature(relative_path):
        return jsonify({"ok": False, "error": "video_link_expired_or_invalid"}), 403
    response = send_from_directory(VIDEO_ROOT, relative_path, conditional=True)
    response.headers["Cache-Control"] = "private, no-store, max-age=0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Disposition"] = "inline"
    return response


@bp.get("/video-explanations/chapters/<path:relative_path>")
def video_chapters(relative_path: str):
    student_id = _bound_student_id()
    if student_id is None:
        return jsonify({"ok": False, "error": "student_login_required"}), 401
    if relative_path not in _authorized_video_ids(student_id):
        return jsonify({"ok": False, "error": "video_not_assigned"}), 403
    candidate = _safe_video_path(relative_path)
    if candidate is None:
        return jsonify({"ok": False, "error": "video_not_found"}), 404
    chapters = _mp4_chapters(candidate)
    return jsonify({"ok": True, "data": {"count": len(chapters), "chapters": chapters}})
