# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: real_paper_docx_worker.py <render_script> <paper_folder>", file=sys.stderr)
        return 2

    script_path = Path(sys.argv[1]).resolve()
    paper_folder = Path(sys.argv[2]).resolve()
    if not script_path.is_file():
        print(f"render script not found: {script_path}", file=sys.stderr)
        return 2
    if not paper_folder.is_dir():
        print(f"paper folder not found: {paper_folder}", file=sys.stderr)
        return 2

    spec = importlib.util.spec_from_file_location("real_paper_word_renderer_worker", script_path)
    if spec is None or spec.loader is None:
        print(f"failed to load render script: {script_path}", file=sys.stderr)
        return 2

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT_DIR = paper_folder
    module.SVG_CACHE_DIR = paper_folder / ".cache_png"
    module.DEBUG_LOG = False

    asyncio.run(module.main_async())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
