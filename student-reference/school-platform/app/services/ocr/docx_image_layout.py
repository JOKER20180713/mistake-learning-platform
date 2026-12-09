from __future__ import annotations

import io
import json
import os
import re
import struct
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from xml.etree import ElementTree as ET

from PIL import Image, UnidentifiedImageError


RELATIONSHIPS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
VML_NS = "urn:schemas-microsoft-com:vml"
WORD_DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
CSS_SIZE_RE = re.compile(r"(?:^|;)\s*(width|height)\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|in|cm|mm)?", re.I)
PLACEHOLDER_RE = re.compile(r"\[\[(?P<part>[A-Za-z0-9_]+):(?P<kind>formula|image)_(?P<seq>\d{2,4})\]\]")


@dataclass(frozen=True)
class DocxImageLayout:
    media_path: str
    css_width: int
    css_height: int


def _css_pixels(value: str, unit: str) -> int:
    number = float(value)
    normalized_unit = str(unit or "px").lower()
    factors = {"px": 1.0, "pt": 96.0 / 72.0, "in": 96.0, "cm": 96.0 / 2.54, "mm": 96.0 / 25.4}
    return max(1, round(number * factors.get(normalized_unit, 1.0)))


def _vml_shape_size(style: str) -> tuple[int, int] | None:
    values: dict[str, int] = {}
    for match in CSS_SIZE_RE.finditer(str(style or "")):
        values[match.group(1).lower()] = _css_pixels(match.group(2), match.group(3) or "px")
    if values.get("width") and values.get("height"):
        return values["width"], values["height"]
    return None


def _drawing_size(node: ET.Element) -> tuple[int, int] | None:
    extent = node.find(f".//{{{WORD_DRAWING_NS}}}extent")
    if extent is None:
        return None
    try:
        width = round(int(extent.get("cx") or 0) / 914400 * 96)
        height = round(int(extent.get("cy") or 0) / 914400 * 96)
    except (TypeError, ValueError):
        return None
    return (max(1, width), max(1, height)) if width > 0 and height > 0 else None


def _normalized_zip_target(target: str) -> str:
    path = PurePosixPath("word") / PurePosixPath(str(target or "").replace("\\", "/"))
    parts: list[str] = []
    for part in path.parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def image_natural_size(source: bytes | bytearray | Path) -> tuple[int, int] | None:
    try:
        raw = source.read_bytes() if isinstance(source, Path) else bytes(source)
        if raw.startswith(b"\xd7\xcd\xc6\x9a\x00\x00") and len(raw) >= 22:
            left, top, right, bottom, units_per_inch = struct.unpack_from("<hhhhH", raw, 6)
            if units_per_inch > 0:
                return (
                    max(1, (right - left) * 72 // units_per_inch),
                    max(1, (bottom - top) * 72 // units_per_inch),
                )
        if raw.startswith(b"\x01\x00\x00\x00") and len(raw) >= 44 and raw[40:44] == b" EMF":
            left, top, right, bottom = struct.unpack_from("<iiii", raw, 8)
            return max(1, right - left), max(1, bottom - top)
        image = Image.open(io.BytesIO(raw))
        with image:
            if getattr(image, "n_frames", 1) > 1:
                image.seek(0)
            return int(image.width), int(image.height)
    except (OSError, ValueError, UnidentifiedImageError):
        return None


def extract_docx_image_layouts(docx_path: Path) -> dict[tuple[int, int], list[DocxImageLayout]]:
    """Index Word display sizes by source bitmap size and occurrence order."""
    with zipfile.ZipFile(docx_path) as archive:
        relationships = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
        document = ET.fromstring(archive.read("word/document.xml"))
        target_by_id = {
            str(node.get("Id") or ""): _normalized_zip_target(str(node.get("Target") or ""))
            for node in relationships.findall(f".//{{{RELATIONSHIPS_NS}}}Relationship")
        }

        occurrences: list[tuple[str, tuple[int, int]]] = []
        for node in document.iter():
            target = ""
            size: tuple[int, int] | None = None
            if node.tag == f"{{{VML_NS}}}shape":
                size = _vml_shape_size(str(node.get("style") or ""))
                image_data = node.find(f".//{{{VML_NS}}}imagedata")
                relationship_id = image_data.get(f"{{{OFFICE_REL_NS}}}id") if image_data is not None else ""
                target = target_by_id.get(str(relationship_id or ""), "")
            elif node.tag in {
                f"{{{WORD_DRAWING_NS}}}inline",
                f"{{{WORD_DRAWING_NS}}}anchor",
            }:
                size = _drawing_size(node)
                blip = node.find(f".//{{{DRAWING_NS}}}blip")
                relationship_id = blip.get(f"{{{OFFICE_REL_NS}}}embed") if blip is not None else ""
                target = target_by_id.get(str(relationship_id or ""), "")
            if target and size:
                occurrences.append((target, size))

        natural_size_by_target: dict[str, tuple[int, int] | None] = {}
        result: defaultdict[tuple[int, int], list[DocxImageLayout]] = defaultdict(list)
        for target, (width, height) in occurrences:
            if target not in natural_size_by_target:
                try:
                    natural_size_by_target[target] = image_natural_size(archive.read(target))
                except KeyError:
                    natural_size_by_target[target] = None
            natural_size = natural_size_by_target[target]
            if natural_size:
                result[natural_size].append(DocxImageLayout(target, width, height))
        return dict(result)


def choose_layout(layouts: Iterable[DocxImageLayout], occurrence: int) -> DocxImageLayout | None:
    candidates = list(layouts)
    if not candidates:
        return None
    return candidates[min(max(0, occurrence), len(candidates) - 1)]


def _read_page_payload(page_path: Path) -> dict[str, Any]:
    raw = page_path.read_text(encoding="utf-8-sig")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload, end = json.JSONDecoder().raw_decode(raw)
        # A synchronized Windows directory can retain these non-semantic bytes
        # from a slightly longer previous file after replacement. Other JSON
        # corruption must still fail validation instead of being hidden.
        if not re.fullmatch(r"\s*\[\s*\]\s*\}\s*", raw[end:]):
            raise
    if not isinstance(payload, dict):
        raise ValueError(f"page_json_root_must_be_object:{page_path}")
    return payload


def _write_page_payload(page_path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    temporary = page_path.with_suffix(".image-layout.tmp")
    temporary.write_bytes(encoded)
    os.replace(temporary, page_path)
    # Explicit truncation protects cloud/sync-backed directories that retain
    # bytes from the previous, longer target after os.replace().
    with page_path.open("r+b") as output:
        output.truncate(len(encoded))


def _preferred_layouts(item: dict[str, Any], layouts: Iterable[DocxImageLayout]) -> list[DocxImageLayout]:
    candidates = list(layouts)
    item_type = str(item.get("type") or "").lower()
    if not item_type:
        placeholder = str(item.get("placeholder") or item.get("key") or "").lower()
        item_type = "formula" if ":formula_" in placeholder else "image"
    vector_suffixes = {".wmf", ".emf"}
    if item_type == "formula":
        preferred = [layout for layout in candidates if PurePosixPath(layout.media_path).suffix.lower() in vector_suffixes]
    else:
        preferred = [layout for layout in candidates if PurePosixPath(layout.media_path).suffix.lower() not in vector_suffixes]
    return preferred or candidates


def enrich_output_image_layout_sizes(output_root: Path, input_root: Path) -> dict[str, int]:
    """Attach Word layout and restore each rendered asset's source media name.

    Formula JSON produced by the CLI does not always retain ``imageNN.wmf``.
    Matching the rendered natural size and occurrence order against the Word
    document recovers that identity without relying on a globally shifted
    formula ordinal.  The equation extractor can then map native MTEF/OMML to
    the correct formula even when the total object counts differ slightly.
    """
    stats = {
        "pages_changed": 0, "assets_enriched": 0, "documents_parsed": 0,
        "source_media_mapped": 0,
    }
    documents = {path.name: path for path in input_root.rglob("*.docx") if path.is_file()}
    layout_cache: dict[Path, dict[tuple[int, int], list[DocxImageLayout]]] = {}

    def placeholder(item: dict[str, Any]) -> str:
        return str(item.get("placeholder") or item.get("key") or "")

    def identity(item: dict[str, Any]) -> tuple[str, str]:
        return placeholder(item), str(item.get("path") or "").replace("\\", "/")

    def rendered_asset_items(record: dict[str, Any]) -> list[dict[str, Any]]:
        items = [
            item for field in ("images_index", "answer_images")
            for item in (record.get(field) or [])
            if isinstance(item, dict) and str(item.get("path") or "").strip()
        ]
        by_placeholder = {placeholder(item): item for item in items if placeholder(item)}
        ordered: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def include_from(value: Any) -> None:
            if isinstance(value, str):
                for match in PLACEHOLDER_RE.finditer(value):
                    item = by_placeholder.get(match.group(0))
                    item_identity = identity(item) if item is not None else ("", "")
                    if item is not None and item_identity not in seen:
                        ordered.append(item)
                        seen.add(item_identity)
            elif isinstance(value, dict):
                for child in value.values():
                    include_from(child)
            elif isinstance(value, list):
                for child in value:
                    include_from(child)

        for field in ("stem_html", "options", "answer_html", "answer", "analysis_html", "analysis"):
            include_from(record.get(field))
        for item in items:
            item_identity = identity(item)
            if item_identity not in seen:
                ordered.append(item)
                seen.add(item_identity)
        return ordered

    for page_path in output_root.rglob("page.json"):
        payload = _read_page_payload(page_path)
        source_name = Path(str(payload.get("source") or "")).name
        source = documents.get(source_name)
        if source is None:
            continue
        if source not in layout_cache:
            try:
                layout_cache[source] = extract_docx_image_layouts(source)
                stats["documents_parsed"] += 1
            except (OSError, KeyError, ET.ParseError, zipfile.BadZipFile):
                layout_cache[source] = {}
        layouts = layout_cache[source]
        occurrence_by_size_and_kind: dict[tuple[tuple[int, int], str], int] = defaultdict(int)
        page_changed = False
        for record in payload.get("records") or []:
            if not isinstance(record, dict):
                continue
            formulas_by_placeholder: dict[str, dict[str, Any]] = {}
            for formula in record.get("formula_index") or []:
                if not isinstance(formula, dict):
                    continue
                explicit = str(formula.get("placeholder") or "").strip()
                if explicit:
                    formulas_by_placeholder[explicit] = formula
                part = str(formula.get("part") or "").strip()
                try:
                    sequence = int(formula.get("index"))
                except (TypeError, ValueError):
                    sequence = 0
                if part and sequence > 0:
                    for width in (2, 3, 4):
                        formulas_by_placeholder[f"[[{part}:formula_{sequence:0{width}d}]]"] = formula
            copies_by_identity: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
            for field in ("images_index", "answer_images"):
                for copy in record.get(field) or []:
                    if isinstance(copy, dict):
                        copies_by_identity[identity(copy)].append(copy)
            for item in rendered_asset_items(record):
                natural_size = (int(item.get("width") or 0), int(item.get("height") or 0))
                if natural_size[0] <= 0 or natural_size[1] <= 0:
                    asset_path = page_path.parent / str(item.get("path") or "")
                    if not asset_path.is_file():
                        continue
                    natural_size = image_natural_size(asset_path) or (0, 0)
                if natural_size not in layouts:
                    continue
                candidates = _preferred_layouts(item, layouts[natural_size])
                kind = "vector" if candidates and PurePosixPath(candidates[0].media_path).suffix.lower() in {".wmf", ".emf"} else "raster"
                occurrence_key = (natural_size, kind)
                occurrence = occurrence_by_size_and_kind[occurrence_key]
                occurrence_by_size_and_kind[occurrence_key] += 1
                layout = choose_layout(candidates, occurrence)
                if layout is None:
                    continue
                pixel = item.get("pixel") if isinstance(item.get("pixel"), dict) else {}
                pixel["css"] = {"w": layout.css_width, "h": layout.css_height}
                if natural_size[0] > 0 and natural_size[1] > 0:
                    pixel["natural"] = {"w": natural_size[0], "h": natural_size[1]}
                media_name = PurePosixPath(layout.media_path).name
                for copy in copies_by_identity[identity(item)]:
                    copy["pixel"] = pixel
                    if media_name and not str(copy.get("source_media") or "").strip():
                        copy["source_media"] = media_name
                        stats["source_media_mapped"] += 1
                formula = formulas_by_placeholder.get(placeholder(item))
                if (
                    formula is not None
                    and media_name
                    and not str(formula.get("source_media") or "").strip()
                ):
                    formula["source_media"] = media_name
                    stats["source_media_mapped"] += 1
                stats["assets_enriched"] += 1
                page_changed = True
        if page_changed:
            _write_page_payload(page_path, payload)
            stats["pages_changed"] += 1
    return stats
