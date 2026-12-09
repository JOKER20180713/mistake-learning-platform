from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
USER_UPLOAD_ROOT = Path(
    os.getenv("USER_UPLOAD_ROOT") or WORKSPACE_ROOT / "用户上传"
).resolve()
FORMAL_UPLOAD_ROOT = Path(
    os.getenv("QUESTION_BANK_USER_UPLOAD_ROOT")
    or Path(__file__).resolve().parents[2] / "data" / "question_bank" / "user_upload"
).resolve()
MANIFEST_NAME = "upload_manifest.json"
TERMINAL_BATCH_STATUSES = {"confirmed", "completed", "discarded"}


def _safe_segment(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return (text[:80] or fallback)


def _identity_segment(identifier: Any, name: Any, prefix: str) -> str:
    stable_id = _safe_segment(identifier, "unknown")
    label = _safe_segment(name, prefix)
    return f"{stable_id}_{label}"


def _owner_hierarchy(db, owner_type: str, owner_id: int) -> tuple[list[str], dict[str, Any]]:
    if owner_type == "teacher":
        row = db.execute(
            """
            SELECT t.id AS owner_id, t.name AS owner_name,
                   s.id AS school_id, s.name AS school_name
              FROM teacher_profiles t
              JOIN school_org_schools s ON s.id=t.school_id
             WHERE t.id=? LIMIT 1
            """,
            (owner_id,),
        ).fetchone()
        if not row:
            raise ValueError("teacher_school_required")
        data = dict(row)
        return [
            _identity_segment(data["school_id"], data["school_name"], "学校"),
            "教师",
            _identity_segment(data["owner_id"], data["owner_name"], "教师"),
        ], data

    if owner_type == "student":
        row = db.execute(
            """
            SELECT st.id AS owner_id, st.name AS owner_name,
                   c.id AS class_id, c.name AS class_name,
                   s.id AS school_id, s.name AS school_name
              FROM student_profiles st
              JOIN school_org_classes c ON c.id=st.class_id
              JOIN school_org_schools s ON s.id=c.school_id
             WHERE st.id=? LIMIT 1
            """,
            (owner_id,),
        ).fetchone()
        if not row:
            raise ValueError("student_class_school_required")
        data = dict(row)
        return [
            _identity_segment(data["school_id"], data["school_name"], "学校"),
            "班级",
            _identity_segment(data["class_id"], data["class_name"], "班级"),
            "学生",
            _identity_segment(data["owner_id"], data["owner_name"], "学生"),
        ], data

    if owner_type == "school":
        row = db.execute(
            "SELECT id AS school_id, name AS school_name FROM school_org_schools WHERE id=? LIMIT 1",
            (owner_id,),
        ).fetchone()
        if not row:
            raise ValueError("school_required")
        data = dict(row)
        return [
            _identity_segment(data["school_id"], data["school_name"], "学校"),
            "学校资料",
        ], data

    raise ValueError("invalid_upload_owner_type")


def create_cache_package(
    db,
    *,
    upload_id: str,
    owner_type: str,
    owner_id: int,
    source_name: str,
) -> tuple[Path, Path]:
    hierarchy, identity = _owner_hierarchy(db, owner_type, owner_id)
    package = USER_UPLOAD_ROOT.joinpath(*hierarchy, _safe_segment(upload_id, "upload")).resolve()
    if USER_UPLOAD_ROOT != package and USER_UPLOAD_ROOT not in package.parents:
        raise ValueError("invalid_upload_cache_path")
    if package.exists():
        raise ValueError("upload_cache_already_exists")
    material = package / "资料"
    material.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema_version": 1,
        "upload_id": upload_id,
        "owner_type": owner_type,
        "owner_id": int(owner_id),
        "source_name": str(source_name or ""),
        "identity": identity,
        "status": "cached",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (package / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return package, material


def cache_local_source(source: Path, material: Path) -> Path:
    source = source.resolve()
    if source.is_dir():
        target = material / _safe_segment(source.name, "资料")
        shutil.copytree(source, target)
        return target
    target = material / _safe_segment(source.name, "资料")
    shutil.copy2(source, target)
    return target


def _safe_relative_path(value: str, fallback: str) -> Path:
    raw = str(value or "").replace("\\", "/").strip("/")
    path = PurePosixPath(raw or fallback)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("invalid_upload_relative_path")
    return Path(*(_safe_segment(part, "file") for part in path.parts))


def cache_uploaded_files(
    files: Iterable[Any], relative_paths: list[str], material: Path
) -> list[Path]:
    saved: list[Path] = []
    file_list = list(files)
    if not file_list:
        raise ValueError("upload_files_required")
    if len(file_list) > 5000:
        raise ValueError("too_many_upload_files")
    for index, storage in enumerate(file_list):
        original = str(getattr(storage, "filename", "") or f"file-{index + 1}")
        relative = relative_paths[index] if index < len(relative_paths) else original
        relative_path = _safe_relative_path(relative, original)
        target = (material / relative_path).resolve()
        if material.resolve() not in target.parents:
            raise ValueError("invalid_upload_relative_path")
        target.parent.mkdir(parents=True, exist_ok=True)
        storage.save(target)
        saved.append(target)
    return saved


def remove_uncommitted_package(package: Path | None) -> None:
    if not package:
        return
    try:
        resolved = package.resolve()
        if USER_UPLOAD_ROOT in resolved.parents and (resolved / MANIFEST_NAME).is_file():
            shutil.rmtree(resolved)
    except OSError:
        pass


def _replace_paths(value: Any, old_root: str, new_root: str) -> Any:
    if isinstance(value, dict):
        return {key: _replace_paths(item, old_root, new_root) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace_paths(item, old_root, new_root) for item in value]
    if isinstance(value, str):
        return value.replace(old_root, new_root).replace(
            old_root.replace("\\", "/"), new_root.replace("\\", "/")
        )
    return value


def finalize_completed_cache(db, upload_id: str) -> dict[str, Any]:
    """Move a fully reviewed package into permanent QB storage, then remove cache."""
    batch = db.execute(
        "SELECT * FROM question_bank_upload_batches WHERE upload_id=? LIMIT 1", (upload_id,)
    ).fetchone()
    if not batch or str(batch["status"] or "") not in TERMINAL_BATCH_STATUSES:
        return {"cleaned": False, "reason": "batch_not_terminal"}
    pending = int(db.execute(
        """
        SELECT COUNT(*) FROM question_bank_upload_staging_items
         WHERE upload_id=? AND status NOT IN ('confirmed','discarded')
           AND COALESCE(review_action, '')<>'source_record_superseded'
        """,
        (upload_id,),
    ).fetchone()[0])
    if pending:
        return {"cleaned": False, "reason": "review_pending"}
    confirmed = int(db.execute(
        "SELECT COUNT(*) FROM question_bank_upload_staging_items WHERE upload_id=? AND status='confirmed'",
        (upload_id,),
    ).fetchone()[0])
    cache_text = str(batch["cache_path"] or "").strip()
    if not cache_text:
        return {"cleaned": False, "reason": "not_managed_cache"}
    cache_path = Path(cache_text).resolve()
    if USER_UPLOAD_ROOT not in cache_path.parents or not (cache_path / MANIFEST_NAME).is_file():
        return {"cleaned": False, "reason": "unsafe_cache_path"}
    manifest = json.loads((cache_path / MANIFEST_NAME).read_text(encoding="utf-8"))
    if str(manifest.get("upload_id") or "") != upload_id:
        return {"cleaned": False, "reason": "cache_manifest_mismatch"}

    material = cache_path / "资料"
    permanent = (FORMAL_UPLOAD_ROOT / _safe_segment(upload_id, "upload")).resolve()
    if FORMAL_UPLOAD_ROOT not in permanent.parents:
        return {"cleaned": False, "reason": "unsafe_formal_path"}
    if confirmed and material.exists() and not permanent.exists():
        permanent.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(material, permanent)

    old_root, new_root = str(material.resolve()), str(permanent)
    rows = db.execute(
        "SELECT id, payload_json FROM question_bank_upload_staging_items WHERE upload_id=?",
        (upload_id,),
    ).fetchall()
    for row in rows if confirmed else []:
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except Exception:
            payload = {}
        rewritten = _replace_paths(payload, old_root, new_root)
        db.execute(
            "UPDATE question_bank_upload_staging_items SET payload_json=?, updated_at=datetime('now') WHERE id=?",
            (json.dumps(rewritten, ensure_ascii=False), int(row["id"])),
        )
    if confirmed:
        db.execute(
            "UPDATE question_bank_question_sources SET source_path=REPLACE(source_path, ?, ?) WHERE upload_id=?",
            (old_root, new_root, upload_id),
        )
    db.execute(
        """
        UPDATE question_bank_upload_batches
           SET source_path=REPLACE(source_path, ?, ?), formal_path=?,
               cache_deleted_at=datetime('now'), cache_cleanup_error=NULL,
               updated_at=datetime('now')
         WHERE upload_id=?
        """,
        (old_root, new_root, new_root if confirmed else None, upload_id),
    )
    if confirmed:
        db.execute(
            "UPDATE question_bank_papers SET json_path=REPLACE(json_path, ?, ?), updated_at=datetime('now') WHERE upload_id=?",
            (old_root, new_root, upload_id),
        )
        db.execute(
            """
            UPDATE question_bank_paper_questions
               SET source_json_path=REPLACE(source_json_path, ?, ?)
             WHERE paper_id IN (SELECT paper_id FROM question_bank_papers WHERE upload_id=?)
            """,
            (old_root, new_root, upload_id),
        )
    db.commit()
    try:
        shutil.rmtree(cache_path)
    except OSError as exc:
        db.execute(
            "UPDATE question_bank_upload_batches SET cache_cleanup_error=?, updated_at=datetime('now') WHERE upload_id=?",
            (str(exc), upload_id),
        )
        db.commit()
        return {"cleaned": False, "reason": "cache_delete_failed", "error": str(exc)}
    return {"cleaned": True, "formal_path": new_root if confirmed else ""}
