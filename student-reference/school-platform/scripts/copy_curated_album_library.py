# -*- coding: utf-8 -*-
"""Build a compact album library while preserving the original hierarchy."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path


ALBUM_DIRECTORY_NAMES = (
    "高中数学专辑",
    "高中物理专辑",
    "高中化学专辑",
    "高中生物专辑",
)
ALLOWED_DIRECTORIES = frozenset(
    {
        "answer_images",
        "options_images",
        "page_images",
        "question_images",
        "failed_images",
    }
)
ALLOWED_FILES = frozenset({"page.json"})


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def copy_verified(source: Path, destination: Path, source_root: Path) -> dict[str, object]:
    if source.is_symlink() or not source.is_file() or not is_within(source, source_root):
        raise ValueError(f"unsafe_source_file:{source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.partial")
    if temporary.exists():
        temporary.unlink()
    shutil.copy2(source, temporary)
    source_hash = sha256_file(source)
    target_hash = sha256_file(temporary)
    if source_hash != target_hash or source.stat().st_size != temporary.stat().st_size:
        temporary.unlink(missing_ok=True)
        raise OSError(f"copy_verification_failed:{source}")
    temporary.replace(destination)
    return {
        "relative_path": str(source.relative_to(source_root)),
        "size": int(source.stat().st_size),
        "sha256": source_hash,
    }


def selected_material_directories(album_root: Path) -> list[Path]:
    selected: list[Path] = []
    for current, directory_names, file_names in os.walk(album_root, topdown=True, followlinks=False):
        current_path = Path(current)
        directory_names[:] = [
            name
            for name in directory_names
            if not name.startswith(".") and not (current_path / name).is_symlink()
        ]
        immediate_allowed = ALLOWED_DIRECTORIES.intersection(directory_names)
        has_page = any(name.lower() in ALLOWED_FILES for name in file_names)
        if immediate_allowed or has_page:
            selected.append(current_path)
            # These are payload directories, not album hierarchy levels.
            directory_names[:] = [name for name in directory_names if name not in ALLOWED_DIRECTORIES]
    return sorted(set(selected), key=lambda path: str(path).lower())


def copy_album(album_root: Path, destination_root: Path) -> tuple[list[dict[str, object]], int]:
    manifest: list[dict[str, object]] = []
    selected = selected_material_directories(album_root)
    for index, material_root in enumerate(selected, start=1):
        relative_material_root = material_root.relative_to(album_root)
        target_material_root = destination_root / album_root.name / relative_material_root
        page_path = material_root / "page.json"
        if page_path.is_file() and not page_path.is_symlink():
            item = copy_verified(page_path, target_material_root / "page.json", album_root)
            item["album"] = album_root.name
            manifest.append(item)
        for directory_name in sorted(ALLOWED_DIRECTORIES):
            source_directory = material_root / directory_name
            if not source_directory.is_dir() or source_directory.is_symlink():
                continue
            target_directory = target_material_root / directory_name
            target_directory.mkdir(parents=True, exist_ok=True)
            for source_file in sorted(source_directory.rglob("*"), key=lambda path: str(path).lower()):
                if not source_file.is_file() or source_file.is_symlink():
                    continue
                item = copy_verified(
                    source_file,
                    target_directory / source_file.relative_to(source_directory),
                    album_root,
                )
                item["album"] = album_root.name
                manifest.append(item)
        if index % 100 == 0 or index == len(selected):
            print(f"[{album_root.name}] 已处理资料目录 {index}/{len(selected)}，文件 {len(manifest)}", flush=True)
    return manifest, len(selected)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    destination = args.destination.resolve()
    if not source.is_dir():
        raise SystemExit(f"源目录不存在：{source}")
    if source == destination or is_within(destination, source):
        raise SystemExit("目标目录不能等于源目录或位于源目录内部")
    destination.mkdir(parents=True, exist_ok=True)

    all_files: list[dict[str, object]] = []
    album_stats: list[dict[str, object]] = []
    for album_name in ALBUM_DIRECTORY_NAMES:
        album_root = source / album_name
        if not album_root.is_dir():
            print(f"[跳过] 未找到 {album_root}", flush=True)
            continue
        files, material_count = copy_album(album_root, destination)
        all_files.extend(files)
        album_stats.append(
            {
                "album": album_name,
                "material_directory_count": material_count,
                "file_count": len(files),
                "total_bytes": sum(int(item["size"]) for item in files),
            }
        )

    report = {
        "operation": "verified_copy",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": str(source),
        "destination": str(destination),
        "allowed_directories": sorted(ALLOWED_DIRECTORIES),
        "allowed_files": sorted(ALLOWED_FILES),
        "albums": album_stats,
        "total_material_directories": sum(int(item["material_directory_count"]) for item in album_stats),
        "total_files": len(all_files),
        "total_bytes": sum(int(item["size"]) for item in all_files),
        "files": all_files,
    }
    report_path = destination / "_复制校验清单.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "files"}, ensure_ascii=False, indent=2))
    print(f"校验清单：{report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
