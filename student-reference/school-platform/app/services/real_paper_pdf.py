# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import html
import json
import os
import re
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _paper_json_path(folder: Path) -> Path | None:
    preferred = folder / "paper.json"
    if preferred.is_file():
        return preferred
    files = sorted([p for p in folder.glob("*.json") if p.name not in {"report.json", "failed_assets.json"}])
    return files[0] if files else None


def _strip_td(html_text: str) -> str:
    text = str(html_text or "").strip()
    text = re.sub(r"^<td\b[^>]*>", "", text, flags=re.I)
    text = re.sub(r"</td>$", "", text, flags=re.I)
    return text


def _file_uri(path: Path) -> str:
    return path.resolve().as_uri()


def _placeholder_map(record: dict[str, Any], folder: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for source in (record.get("images_map") or {}, record.get("latex_map") or {}):
        if not isinstance(source, dict):
            continue
        for key, value in source.items():
            if not key or not value:
                continue
            value_s = str(value)
            if value_s.startswith(("http://", "https://", "file:///")):
                out[str(key)] = value_s
            else:
                out[str(key)] = _file_uri(folder / value_s.replace("\\", "/"))
    for item in record.get("images_index") or []:
        if not isinstance(item, dict):
            continue
        placeholder = str(item.get("placeholder") or "")
        rel = str(item.get("path") or item.get("rel_path") or item.get("value") or "")
        if placeholder and rel:
            out[placeholder] = _file_uri(folder / rel.replace("\\", "/"))
    return out


def _placeholder_index(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in record.get("images_index") or []:
        if not isinstance(item, dict):
            continue
        placeholder = str(item.get("placeholder") or "")
        if placeholder:
            out[placeholder] = item
    return out


def _image_style(meta: dict[str, Any] | None) -> str:
    pixel = meta.get("pixel") if isinstance(meta, dict) else {}
    css = pixel.get("css") if isinstance(pixel, dict) else {}
    try:
        css_w = float(css.get("w") or 0)
    except Exception:
        css_w = 0
    if css_w > 0:
        return f"width:{css_w:g}px;max-width:100%;height:auto;max-height:none;"
    return ""


def _replace_placeholders(html_text: str, mapping: dict[str, str], index: dict[str, dict[str, Any]] | None = None) -> str:
    if not html_text:
        return ""
    index = index or {}

    def repl(match: re.Match[str]) -> str:
        ph = match.group(0)
        src = mapping.get(ph)
        if not src:
            return ph
        style = _image_style(index.get(ph))
        style_attr = f' style="{html.escape(style, quote=True)}"' if style else ""
        return f'<img src="{html.escape(src, quote=True)}" alt="" class="inline-img"{style_attr}>'

    return re.sub(r"\[\[[^\]]+\]\]", repl, str(html_text))


def _render_options(options: list[Any], mapping: dict[str, str], index: dict[str, dict[str, Any]]) -> str:
    if not options:
        return ""
    parts = ['<div class="options">']
    for option in options:
        if isinstance(option, dict):
            raw = option.get("html") or ""
        else:
            raw = str(option or "")
        parts.append(f'<div class="option">{_replace_placeholders(_strip_td(raw), mapping, index)}</div>')
    parts.append("</div>")
    return "\n".join(parts)


def _render_question(record: dict[str, Any], folder: Path, index: int) -> str:
    mapping = _placeholder_map(record, folder)
    image_index = _placeholder_index(record)
    stem = _replace_placeholders(record.get("stem_html") or record.get("question_content") or "", mapping, image_index)
    options = _render_options(record.get("options") or [], mapping, image_index)
    parts = [f'<article class="question"><div class="stem">{stem}</div>{options}']

    sub_questions = record.get("sub_questions") or []
    if isinstance(sub_questions, list) and sub_questions:
        parts.append('<div class="sub-questions">')
        for sub in sub_questions:
            if not isinstance(sub, dict):
                continue
            sub_mapping = dict(mapping)
            sub_mapping.update(_placeholder_map(sub, folder))
            sub_image_index = dict(image_index)
            sub_image_index.update(_placeholder_index(sub))
            sub_stem = _replace_placeholders(sub.get("stem_html") or "", sub_mapping, sub_image_index)
            sub_options = _render_options(sub.get("options") or [], sub_mapping, sub_image_index)
            if sub_stem.strip() or sub_options.strip():
                parts.append(f'<section class="sub-question"><div class="stem">{sub_stem}</div>{sub_options}</section>')
        parts.append("</div>")

    parts.append("</article>")
    return "\n".join(parts)


def _build_html(folder: Path, data: dict[str, Any]) -> str:
    title = str(data.get("paper_title") or data.get("title") or folder.name)
    records = data.get("records") if isinstance(data.get("records"), list) else []
    groups = data.get("groups") if isinstance(data.get("groups"), list) else []
    group_counts: dict[str, int] = {}
    for group in groups:
        if isinstance(group, dict):
            group_counts[str(group.get("section") or "")] = int(group.get("count") or 0)

    body: list[str] = []
    last_section = None
    for idx, record in enumerate(records, 1):
        if not isinstance(record, dict):
            continue
        section = str(record.get("section") or "")
        if section and section != last_section:
            count = group_counts.get(section)
            suffix = f"（共 {count} 题）" if count else ""
            body.append(f'<h2 class="section-title">{html.escape(section)}{suffix}</h2>')
            last_section = section
        body.append(_render_question(record, folder, idx))

    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <style>
    @page {{ size: A4; margin: 18mm 16mm; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: #111827;
      font-family: "Microsoft YaHei", "SimSun", "Noto Sans CJK SC", Arial, sans-serif;
      font-size: 12pt;
      line-height: 1.72;
      background: #fff;
    }}
    h1 {{
      margin: 0 0 18px;
      text-align: center;
      font-size: 18pt;
      line-height: 1.35;
      font-weight: 700;
    }}
    .section-title {{
      margin: 22px 0 10px;
      padding-bottom: 5px;
      border-bottom: 1px solid #d8dee9;
      font-size: 14pt;
      page-break-after: avoid;
    }}
    .question {{
      margin: 0 0 16px;
      page-break-inside: avoid;
    }}
    .stem p {{
      margin: 4px 0 8px;
    }}
    .options {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 4px 18px;
      margin-top: 6px;
    }}
    .option {{
      min-width: 0;
      page-break-inside: avoid;
    }}
    .sub-questions {{
      margin-top: 12px;
    }}
    .sub-question {{
      margin: 8px 0 12px;
      padding: 8px 10px;
      border: 1px solid #e5e7eb;
      border-radius: 4px;
      page-break-inside: avoid;
    }}
    table {{
      max-width: 100%;
      border-collapse: collapse;
      margin: 8px 0;
    }}
    td, th {{
      border: 1px solid #444;
      padding: 4px 6px;
      vertical-align: middle;
    }}
    img {{
      max-width: 100%;
      height: auto;
      vertical-align: middle;
    }}
    .inline-img {{
      max-height: 2.4em;
      object-fit: contain;
    }}
    .stem > .inline-img,
    p .inline-img {{
      max-height: 320px;
    }}
  </style>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  {"".join(body)}
</body>
</html>"""


async def _html_to_pdf(html_text: str, out_pdf: Path) -> None:
    pyppeteer_home = out_pdf.parent / ".pyppeteer"
    pyppeteer_home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PYPPETEER_HOME", str(pyppeteer_home))

    from pyppeteer import launch

    chrome = os.getenv("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    executable = chrome if Path(chrome).is_file() else None
    browser = await launch(
        executablePath=executable,
        headless=True,
        userDataDir=str(pyppeteer_home / "profile"),
        autoClose=False,
        handleSIGINT=False,
        handleSIGTERM=False,
        handleSIGHUP=False,
        args=["--no-sandbox", "--disable-dev-shm-usage", "--allow-file-access-from-files"],
    )
    try:
        page = await browser.newPage()
        await page.setContent(html_text)
        await page.waitFor(500)
        await page.pdf({
            "path": str(out_pdf),
            "format": "A4",
            "printBackground": True,
            "margin": {"top": "18mm", "right": "16mm", "bottom": "18mm", "left": "16mm"},
        })
    finally:
        await browser.close()


def generate_pdf_for_folder(paper_folder: Path, force: bool = False) -> Path:
    folder = paper_folder.resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"paper folder not found: {folder}")

    paper_json = _paper_json_path(folder)
    if not paper_json or not paper_json.is_file():
        raise FileNotFoundError(f"paper json not found: {folder}")

    out_pdf = folder / "paper.pdf"
    if out_pdf.exists() and not force and out_pdf.stat().st_mtime >= paper_json.stat().st_mtime:
        return out_pdf

    data = _read_json(paper_json)
    html_text = _build_html(folder, data)
    asyncio.run(_html_to_pdf(html_text, out_pdf))
    if not out_pdf.is_file():
        raise RuntimeError(f"pdf was not generated: {out_pdf}")
    return out_pdf
