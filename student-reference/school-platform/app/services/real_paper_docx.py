# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

PROJ_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJ_ROOT.parent
DEFAULT_RENDER_SCRIPT = WORKSPACE_ROOT / "json文件生成试卷.py"

_LOCK = threading.Lock()


def generate_docx_for_folder(paper_folder: Path, force: bool = False) -> Path:
    """
    Generate a Word document for a real-paper folder by reusing the workspace
    renderer script.

    The original script keeps ROOT_DIR and SVG_CACHE_DIR as module globals, so
    this wrapper sets both before calling main_async().
    """
    folder = paper_folder.resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"paper folder not found: {folder}")

    out_docx = folder / "paper.docx"
    json_files = [p for p in folder.glob("*.json") if p.name not in {"report.json", "failed_assets.json"}]
    if out_docx.exists() and not force:
        if not json_files:
            return out_docx
        newest_json = max(p.stat().st_mtime for p in json_files)
        if out_docx.stat().st_mtime >= newest_json:
            return out_docx

    script_path = Path(os.getenv("REAL_PAPER_RENDER_SCRIPT", DEFAULT_RENDER_SCRIPT)).resolve()
    worker_path = Path(__file__).with_name("real_paper_docx_worker.py")
    timeout = float(os.getenv("REAL_PAPER_RENDER_TIMEOUT", "180"))

    # python-docx writes the same target path; serialize generation to avoid two
    # requests corrupting one output file.
    with _LOCK:
        try:
            proc = subprocess.run(
                [sys.executable, str(worker_path), str(script_path), str(folder)],
                cwd=str(PROJ_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise TimeoutError(f"docx generation timed out after {e.timeout:g} seconds") from e
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(detail or f"renderer exited with code {proc.returncode}")

    if not out_docx.is_file():
        raise RuntimeError(f"docx was not generated: {out_docx}")
    return out_docx
