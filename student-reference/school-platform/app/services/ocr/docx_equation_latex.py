"""Extract Word equations as LaTeX without rasterizing MathType objects.

Native Office formulas are read from OMML. Legacy MathType/Equation Editor
objects are read from their embedded MTEF ``Equation Native`` stream; the WMF
preview is deliberately not used as the primary source.
"""
from __future__ import annotations

import contextlib
import functools
import io
import posixpath
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from app.services.ocr.omml_to_latex import M, _convert as convert_omml_node
from app.vendor.mtef_py.mtef import MTEF


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
O = "{urn:schemas-microsoft-com:office:office}"
V = "{urn:schemas-microsoft-com:vml}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _clean_mtef_latex(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("$$") and text.endswith("$$"):
        text = text[2:-2].strip()
    elif text.startswith("$") and text.endswith("$"):
        text = text[1:-1].strip()
    return text


@functools.lru_cache(maxsize=4096)
def _parse_mtef_ole(data: bytes) -> tuple[str, bool, str]:
    """Return ``(latex, display, diagnostic)`` for one OLE equation object."""
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            equation, error = MTEF.OpenBytes(data)
            latex = equation.Translate() if equation is not None and error is None else ""
        diagnostic = captured.getvalue().strip()
        normalized = _clean_mtef_latex(latex)
        unsafe_diagnostic = diagnostic.upper()
        if error is not None:
            return "", False, f"mtef_error:{error}"
        if "NOT IMPLEMENT" in unsafe_diagnostic or "INVALID" in unsafe_diagnostic:
            return "", not bool(getattr(equation, "mInline", 1)), "mtef_template_not_supported"
        if not normalized:
            return "", not bool(getattr(equation, "mInline", 1)), "mtef_empty_result"
        if any(ord(char) < 32 and char not in "\t\n\r" for char in normalized):
            return "", not bool(getattr(equation, "mInline", 1)), "mtef_control_character"
        return normalized, not bool(getattr(equation, "mInline", 1)), ""
    except Exception as exc:  # third-party parsers must not abort the upload job
        return "", False, f"mtef_parse_exception:{type(exc).__name__}"


def _relationship_targets(archive: ZipFile) -> dict[str, str]:
    try:
        root = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
    except (KeyError, ET.ParseError):
        return {}
    return {
        str(node.attrib.get("Id") or ""): str(node.attrib.get("Target") or "")
        for node in root.findall(PR + "Relationship")
        if node.attrib.get("Id") and node.attrib.get("Target")
    }


def _archive_target(target: str) -> str:
    normalized = str(target or "").replace("\\", "/")
    if normalized.startswith("/"):
        return posixpath.normpath(normalized.lstrip("/"))
    return posixpath.normpath(posixpath.join("word", normalized))


def extract_docx_equation_latex(docx_path: Path) -> list[dict[str, Any]]:
    """Return logical DOCX equations in document order.

    Each result contains ``latex`` (without dollar delimiters), ``display``,
    ``source_type`` and a diagnostic for formulas that still need contextual
    OCR. AlternateContent is traversed through one logical branch so an OMML
    fallback and its OLE choice are never counted twice.
    """
    with ZipFile(docx_path) as archive:
        document = ET.fromstring(archive.read("word/document.xml"))
        relationships = _relationship_targets(archive)
        results: list[dict[str, Any]] = []

        def append_ole(node: ET.Element) -> bool:
            ole = next(node.iter(O + "OLEObject"), None)
            relationship_id = str(ole.attrib.get(R + "id") or "") if ole is not None else ""
            target = relationships.get(relationship_id, "")
            if not target:
                return False
            archive_path = _archive_target(target)
            preview = next(node.iter(V + "imagedata"), None)
            preview_relationship_id = str(preview.attrib.get(R + "id") or "") if preview is not None else ""
            preview_target = relationships.get(preview_relationship_id, "")
            preview_archive_path = _archive_target(preview_target) if preview_target else ""
            try:
                raw = archive.read(archive_path)
            except KeyError:
                results.append({
                    "latex": "", "display": False, "source_type": "mathtype_ole",
                    "relationship_id": relationship_id, "archive_path": archive_path,
                    "preview_archive_path": preview_archive_path,
                    "diagnostic": "ole_target_missing",
                })
                return True
            latex, display, diagnostic = _parse_mtef_ole(raw)
            results.append({
                "latex": latex, "display": display, "source_type": "mathtype_ole",
                "relationship_id": relationship_id, "archive_path": archive_path,
                "preview_archive_path": preview_archive_path,
                "diagnostic": diagnostic,
            })
            return True

        def walk(node: ET.Element, *, display_math: bool = False) -> None:
            if node.tag == MC + "AlternateContent":
                branches = list(node)
                selected = next(
                    (branch for branch in branches if any(child.tag == M + "oMath" for child in branch.iter())),
                    None,
                )
                if selected is None:
                    selected = next(
                        (branch for branch in branches if any(child.tag == W + "object" for child in branch.iter())),
                        branches[0] if branches else None,
                    )
                if selected is not None:
                    walk(selected, display_math=display_math)
                return
            if node.tag == M + "oMath":
                latex = str(convert_omml_node(node) or "").strip()
                results.append({
                    "latex": latex, "display": display_math, "source_type": "omml",
                    "relationship_id": "", "archive_path": "",
                    "preview_archive_path": "",
                    "diagnostic": "" if latex else "omml_empty_result",
                })
                return
            if node.tag == W + "object" and append_ole(node):
                return
            child_display = display_math or node.tag == M + "oMathPara"
            for child in node:
                walk(child, display_math=child_display)

        walk(document)
        return results
