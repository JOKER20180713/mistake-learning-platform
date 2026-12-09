"""Small, dependency-free OMML to LaTeX converter for DOCX formulas."""
from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_SYMBOLS = {
    "−": "-", "–": "-", "×": r"\times ", "÷": r"\div ",
    "≤": r"\leq ", "≥": r"\geq ", "≠": r"\ne ", "∞": r"\infty ",
    "∈": r"\in ", "∉": r"\notin ", "∥": r"\parallel ",
    "∑": r"\sum ", "∏": r"\prod ", "∫": r"\int ",
    "√": r"\sqrt ", "π": r"\pi ", "α": r"\alpha ", "β": r"\beta ",
    "γ": r"\gamma ", "θ": r"\theta ", "Δ": r"\Delta ",
}


def _text(node: ET.Element) -> str:
    return "".join(node.itertext()).strip()


def _children(node: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in node if child.tag == M + name]


def _convert(node: ET.Element) -> str:
    tag = node.tag.split("}")[-1]
    if tag in {"oMath", "oMathPara", "e", "num", "den", "sub", "sup", "deg", "fName"}:
        return "".join(_convert(child) for child in node)
    if tag == "r":
        value = _text(node)
        return "".join(_SYMBOLS.get(char, char) for char in value)
    if tag == "t":
        return _text(node)
    if tag == "f":
        num = _children(node, "num")
        den = _children(node, "den")
        return rf"\frac{{{_convert(num[0]) if num else ''}}}{{{_convert(den[0]) if den else ''}}}"
    if tag in {"sSup", "sSub", "sSubSup"}:
        base = _children(node, "e")
        sub = _children(node, "sub")
        sup = _children(node, "sup")
        result = _convert(base[0]) if base else ""
        if sub:
            result += rf"_{{{_convert(sub[0])}}}"
        if sup:
            result += rf"^{{{_convert(sup[0])}}}"
        return result
    if tag == "rad":
        deg = _children(node, "deg")
        body = _children(node, "e")
        value = _convert(body[0]) if body else ""
        return rf"\sqrt[{_convert(deg[0])}]{{{value}}}" if deg else rf"\sqrt{{{value}}}"
    if tag == "d":
        body = _children(node, "e")
        return rf"\left({_convert(body[0]) if body else ''}\right)"
    if tag == "nary":
        props = next((child for child in node if child.tag == M + "naryPr"), None)
        char = "∑"
        if props is not None:
            chr_node = next((child for child in props if child.tag == M + "chr"), None)
            char = str(chr_node.attrib.get(M + "val") or char) if chr_node is not None else char
        symbol = _SYMBOLS.get(char, rf"\{char} ")
        body = _children(node, "e")
        sub = _children(node, "sub")
        sup = _children(node, "sup")
        result = symbol
        if sub:
            result += rf"_{{{_convert(sub[0])}}}"
        if sup:
            result += rf"^{{{_convert(sup[0])}}}"
        return result + (_convert(body[0]) if body else "")
    if tag in {"acc", "bar"}:
        body = _children(node, "e")
        value = _convert(body[0]) if body else ""
        return (rf"\hat{{{value}}}" if tag == "acc" else rf"\bar{{{value}}}")
    return "".join(_convert(child) for child in node)


def extract_docx_omml_latex(docx_path: Path) -> list[str]:
    """Return formulas in document order, omitting formulas we cannot safely convert."""
    with ZipFile(docx_path) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    values: list[str] = []
    for node in root.iter(M + "oMath"):
        value = _convert(node)
        if value and any(char.isalnum() for char in value):
            values.append(value)
    return values
