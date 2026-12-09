"""Question sub-item parsing shared by question-bank and paper APIs.

This module is the single backend authority for mistake-record checkboxes.  It
supports parent questions, numbered sub-questions, circled child questions,
and mixed blank/choice leaves inside the same sub-question.
"""
from __future__ import annotations

import html
import re
from typing import Any


_BLOCK_BREAK_RE = re.compile(
    r"<\s*(?:br|/p|p|/div|div|/li|li|/tr|tr)\b[^>]*>",
    flags=re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")
_BK_RE = re.compile(r"<bk\b[^>]*>[\s\S]*?</bk>", flags=re.IGNORECASE)
_BLANK_TOKEN = "[[QUESTION_BLANK]]"
_INLINE_MARK_RE = re.compile(
    r"(?:^|(?<=[\n。！？；：:．.!?]))[ \t]*"
    r"(?:[(（][ \t]*(?P<plain>[1-9]\d?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)[ \t]*[)）]"
    r"|(?P<circled>[①②③④⑤⑥⑦⑧⑨⑩]))",
    flags=re.MULTILINE,
)
_PARAGRAPH_MARK_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"(?P<paragraph_wrapped>[(（][ \t]*(?:[1-9０-９]\d?|[一二三四五六七八九十]{1,3}|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|X|IX|VIII|VII|VI|V|IV|III|II|I)[ \t]*[)）])"
    r"|(?P<paragraph_circled>[①②③④⑤⑥⑦⑧⑨⑩])"
    r"|(?P<paragraph_plain>(?:[1-9０-９]\d?|[一二三四五六七八九十]{1,3}|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|X|IX|VIII|VII|VI|V|IV|III|II|I))[ \t]*[.．、)）]"
    r")[ \t]*(?=\S)",
    flags=re.MULTILINE,
)
_CHOICE_RE = re.compile(
    r"选择题|单项选择|单选|多项选择|多选|不定项选择|choose|choice",
    flags=re.IGNORECASE,
)
_NON_CHOICE_RE = re.compile(r"解答题|填空题|实验题|综合题|材料题|计算题|简答题")
_CHOICE_CUE_RE = re.compile(
    r"下列|选择|正确的|错误的|不正确的|符合题意|选出|可选|分别是|依次是"
)
_OPTION_LABEL_RE = re.compile(
    r"(?:^|[\s\n；;])([A-HＡ-Ｈ])[ \t]*[.．、:：)）]",
    flags=re.MULTILINE | re.IGNORECASE,
)
_CIRCLED_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
_ROMAN_MAP = {
    "Ⅰ": "1",
    "Ⅱ": "2",
    "Ⅲ": "3",
    "Ⅳ": "4",
    "Ⅴ": "5",
    "Ⅵ": "6",
    "Ⅶ": "7",
    "Ⅷ": "8",
    "Ⅸ": "9",
    "Ⅹ": "10",
    "I": "1",
    "II": "2",
    "III": "3",
    "IV": "4",
    "V": "5",
    "VI": "6",
    "VII": "7",
    "VIII": "8",
    "IX": "9",
    "X": "10",
}
_CIRCLED_MAP = {
    "①": "1",
    "②": "2",
    "③": "3",
    "④": "4",
    "⑤": "5",
    "⑥": "6",
    "⑦": "7",
    "⑧": "8",
    "⑨": "9",
    "⑩": "10",
}
_CHINESE_NUMBER_MAP = {
    "一": "1",
    "二": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
    "十": "10",
    "十一": "11",
    "十二": "12",
    "十三": "13",
    "十四": "14",
    "十五": "15",
    "十六": "16",
    "十七": "17",
    "十八": "18",
    "十九": "19",
    "二十": "20",
}
_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


def _text_with_block_breaks(value: Any) -> str:
    source = _BK_RE.sub(_BLANK_TOKEN, str(value or ""))
    source = _BLOCK_BREAK_RE.sub("\n", source)
    source = _TAG_RE.sub("", source)
    source = html.unescape(source).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in source.splitlines()]
    return "\n".join(line for line in lines if line)


def _blank_count(value: Any) -> int:
    text = _text_with_block_breaks(value)
    token_count = text.count(_BLANK_TOKEN)
    if token_count:
        return token_count
    underline_count = len(re.findall(r"(?:_{2,}|＿{2,}|-{5,})", text))
    if underline_count:
        return underline_count
    return len(re.findall(r"(?:\(|（)\s*(?:\)|）)", text))


def _blank_leaf_types(value: Any, *, has_options: bool = False) -> list[str]:
    """Classify each blank independently so fill/choice leaves may coexist."""
    text = _text_with_block_breaks(value)
    positions = [match.start() for match in re.finditer(re.escape(_BLANK_TOKEN), text)]
    if not positions:
        positions = [
            match.start()
            for match in re.finditer(r"(?:_{2,}|＿{2,}|-{5,})", text)
        ]
    if not positions:
        return []
    result = ["blank"] * len(positions)
    if not has_options:
        return result

    if len(positions) == 1:
        result[0] = "choice"
        return result

    # Options normally belong to one response slot. Select the blank whose
    # local clause carries a choice cue; other blanks remain ordinary fills.
    choice_index = -1
    for index, position in enumerate(positions):
        clause_start = max(
            text.rfind("。", 0, position),
            text.rfind("；", 0, position),
            text.rfind("\n", 0, position),
        )
        local_clause = text[clause_start + 1 : position]
        if _CHOICE_CUE_RE.search(local_clause):
            choice_index = index
    if choice_index < 0:
        choice_index = len(positions) - 1
    result[choice_index] = "choice"
    return result


def _normalize_sub_no(value: Any) -> str:
    text = str(value or "").strip().translate(_FULLWIDTH_DIGITS)
    text = re.sub(r"^[（(]\s*", "", text)
    text = re.sub(r"\s*[)）.．、:：]\s*$", "", text)
    text = _ROMAN_MAP.get(
        text,
        _CIRCLED_MAP.get(text, _CHINESE_NUMBER_MAP.get(text, text)),
    )
    match = re.search(r"(?:^|[-－—])\s*([1-9]\d?)\s*$", text)
    return match.group(1) if match else text


def _question_no(record: dict[str, Any]) -> str:
    return str(
        record.get("qno")
        or record.get("question_no")
        or record.get("index")
        or ""
    ).strip()


def _question_qid(record: dict[str, Any]) -> str:
    return str(record.get("qid") or record.get("question_id") or "").strip()


def _is_choice_question(record: dict[str, Any]) -> bool:
    qtype = " ".join(
        str(record.get(key) or "")
        for key in ("section", "qtype", "question_type", "type_label")
    )
    if _CHOICE_RE.search(qtype):
        return True
    if _NON_CHOICE_RE.search(qtype):
        return False
    options = record.get("options")
    return isinstance(options, list) and len(options) >= 2


def _subject_allows_inline_scan(subject: str) -> bool:
    text = str(subject or "").lower()
    return not any(token in text for token in ("语文", "英语", "chinese", "english", "10_", "12_"))


def detect_inline_sub_question_numbers(stem_html: Any) -> list[str]:
    """Find real line/sentence-leading sub-question marks, in stable order."""
    return [str(item["qno"]) for item in _inline_sub_question_segments(stem_html)]


def _inline_sub_question_segments(stem_html: Any) -> list[dict[str, Any]]:
    """Return deduplicated structural marks plus their own text segments."""
    text = _text_with_block_breaks(stem_html)
    all_matches = sorted(
        [*_INLINE_MARK_RE.finditer(text), *_PARAGRAPH_MARK_RE.finditer(text)],
        key=lambda match: (match.start(), match.end()),
    )

    # The same marker may satisfy both expressions. Keep one occurrence and
    # normalize all supported forms before applying the structural checks.
    normalized_matches: list[tuple[re.Match[str], str]] = []
    occupied_starts: set[int] = set()
    for match in all_matches:
        if match.start() in occupied_starts:
            continue
        raw_label = next(
            (value for value in match.groupdict().values() if value),
            "",
        )
        label = _normalize_sub_no(raw_label)
        if not label.isdigit():
            continue
        occupied_starts.add(match.start())
        normalized_matches.append((match, label))

    def marker_family(match: re.Match[str]) -> str:
        groups = match.groupdict()
        if groups.get("circled") or groups.get("paragraph_circled"):
            return "circled"
        raw = next((value for value in groups.values() if value), "").strip()
        normalized_raw = re.sub(r"^[（(]\s*|\s*[)）.．、]\s*$", "", raw)
        if re.fullmatch(r"[0-9０-９]+", normalized_raw):
            numeral = "arabic"
        elif re.fullmatch(r"[一二三四五六七八九十]+", normalized_raw):
            numeral = "chinese"
        else:
            numeral = "roman"
        if groups.get("plain") or groups.get("paragraph_wrapped"):
            return f"wrapped:{numeral}"
        matched_text = match.group(0).strip()
        punctuation_match = re.search(r"[.．、)）]\s*$", matched_text)
        punctuation = punctuation_match.group(0).strip() if punctuation_match else ""
        return f"plain:{numeral}:{punctuation}"

    def leading_sequence(
        candidates: list[tuple[re.Match[str], str]],
    ) -> list[tuple[re.Match[str], str]]:
        result: list[tuple[re.Match[str], str]] = []
        expected = 1
        for candidate in candidates:
            number = int(candidate[1])
            if number == expected:
                result.append(candidate)
                expected += 1
            elif result:
                break
        return result

    # Build each numbering format independently. Different formats are valid
    # across different source questions, but must never be stitched together
    # inside one question (for example 1． + （2） + ③ + 四、 is invalid).
    family_candidates: dict[str, list[tuple[re.Match[str], str]]] = {}
    for candidate in normalized_matches:
        family_candidates.setdefault(marker_family(candidate[0]), []).append(candidate)
    family_sequences = [
        (family, leading_sequence(candidates))
        for family, candidates in family_candidates.items()
    ]
    non_circled_sequences = [
        sequence
        for family, sequence in family_sequences
        if family != "circled" and len(sequence) >= 2
    ]
    circled_sequences = [
        sequence
        for family, sequence in family_sequences
        if family == "circled" and len(sequence) >= 2
    ]
    eligible_sequences = non_circled_sequences or circled_sequences
    selected = max(eligible_sequences, key=len, default=[])
    accepted: list[tuple[str, int]] = []
    seen: set[str] = set()
    for match, label in selected:
        if not label or label in seen:
            continue
        seen.add(label)
        accepted.append((label, match.start()))
    if len(accepted) < 2:
        return []
    result: list[dict[str, Any]] = []
    for index, (label, start) in enumerate(accepted):
        end = accepted[index + 1][1] if index + 1 < len(accepted) else len(text)
        result.append(
            {
                "qno": label,
                "_text": text[start:end],
                "blank_count": _blank_count(text[start:end]),
            }
        )
    return result


def _circled_child_segments(
    value: Any,
    *,
    question_has_blank: bool | None = None,
) -> list[dict[str, Any]]:
    """Split real ①/② children inside an identified parent sub-question.

    Circled numbers are also commonly used as candidate statements for a
    blank in the parent question (for example, arranging experiment steps).
    When the whole question contains any response blank, a circled item is
    structural only when it owns a blank or an independent option group.
    Without any blank in the whole question, open-response circled children
    remain valid.
    """
    text = _text_with_block_breaks(value)
    matches = list(_CIRCLED_RE.finditer(text))
    if len(matches) < 2:
        return []
    upper_level_starts = [
        match.start()
        for match in _INLINE_MARK_RE.finditer(text)
        if match.group("plain")
    ]
    if question_has_blank is None:
        question_has_blank = _blank_count(text) > 0
    children: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, match in enumerate(matches):
        qno = _normalize_sub_no(match.group(0))
        if qno in seen:
            continue
        boundaries = [
            matches[index + 1].start() if index + 1 < len(matches) else len(text),
            *[start for start in upper_level_starts if start > match.start()],
        ]
        # A circled child owns only the content before the next sibling or
        # upper-level question. It must never borrow a blank from a later run
        # or from the next outer question.
        end = min(boundaries)
        segment_text = text[match.start() : end]
        blank_count = _blank_count(segment_text)
        option_labels = {
            option_match.group(1).upper()
            for option_match in _OPTION_LABEL_RE.finditer(segment_text)
        }
        has_independent_options = len(option_labels) >= 2
        if question_has_blank and not (blank_count or has_independent_options):
            continue
        # Mark a number as consumed only after its own bounded segment has
        # qualified. This allows a later real ①②③ answer group to be kept
        # when an earlier ①②③④ list merely states background conditions.
        seen.add(qno)
        children.append(
            {
                "qno": qno,
                "_text": segment_text,
                "blank_count": blank_count,
                "option_count": len(option_labels) if has_independent_options else 0,
            }
        )
    # A lone accepted marker is too weak to establish a nested numbered list.
    return children if len(children) >= 2 else []


def _leaf_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    leaves: list[dict[str, Any]] = []
    for node in nodes:
        children = node.get("children") or []
        if children:
            leaves.extend(_leaf_nodes(children))
        else:
            leaves.append(node)
    return leaves


def _assign_record_options(nodes: list[dict[str, Any]], options: Any) -> None:
    if not isinstance(options, list) or len(options) < 2:
        return
    leaves = _leaf_nodes(nodes)
    if not leaves:
        return
    candidates = [
        node for node in leaves if _CHOICE_CUE_RE.search(str(node.get("_text") or ""))
    ]
    target = candidates[-1] if candidates else leaves[-1]
    target["option_count"] = len(options)
    target["blank_types"] = _blank_leaf_types(
        target.get("_text") or "",
        has_options=True,
    )


def _public_node(node: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            **node,
            "children": [_public_node(child) for child in (node.get("children") or [])],
        }.items()
        if not key.startswith("_") and value not in (None, [], "")
    }


def build_fallback_sub_questions(
    record: dict[str, Any],
    subject: str = "",
) -> list[dict[str, Any]]:
    """Create minimal structured sub-questions when source JSON has none."""
    if _is_choice_question(record) or not _subject_allows_inline_scan(subject):
        return []
    parent_qid = _question_qid(record)
    parent_no = _question_no(record)
    stem_value = (
        record.get("stem_html")
        or record.get("question_content")
        or record.get("stem")
        or ""
    )
    question_has_blank = _blank_count(stem_value) > 0
    segments = _inline_sub_question_segments(stem_value)
    nodes = [
        {
            "qid": f"{parent_qid}-sub{index}",
            "qno": str(segment["qno"]),
            "label": f"{parent_no}-{segment['qno']}" if parent_no else str(segment["qno"]),
            "blank_count": int(segment.get("blank_count") or 0),
            "blank_types": _blank_leaf_types(segment.get("_text") or ""),
            "_text": segment.get("_text") or "",
            "children": [
                {
                    **child,
                    "label": (
                        f"{parent_no}-{segment['qno']}-{child['qno']}"
                        if parent_no
                        else f"{segment['qno']}-{child['qno']}"
                    ),
                    "blank_types": _blank_leaf_types(child.get("_text") or ""),
                }
                for child in _circled_child_segments(
                    segment.get("_text") or "",
                    question_has_blank=question_has_blank,
                )
            ],
        }
        for index, segment in enumerate(segments, start=1)
    ]
    _assign_record_options(nodes, record.get("options"))
    return [_public_node(node) for node in nodes]


def build_question_mistake_items(
    record: dict[str, Any],
    *,
    subject: str = "",
    structured_sub_questions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return the canonical checkbox records for one parent question."""
    parent_qid = _question_qid(record)
    parent_no = _question_no(record)
    if not parent_qid or not parent_no:
        return []

    sub_questions = structured_sub_questions
    if sub_questions is None:
        raw_subs = record.get("sub_questions")
        sub_questions = [item for item in raw_subs if isinstance(item, dict)] if isinstance(raw_subs, list) else []
        if not sub_questions:
            sub_questions = build_fallback_sub_questions(record, subject)

    def contains_blank(nodes: Any) -> bool:
        if not isinstance(nodes, list):
            return False
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if _blank_count(
                node.get("stem_html")
                or node.get("question_content")
                or node.get("stem")
                or ""
            ):
                return True
            if contains_blank(node.get("children") or node.get("sub_questions")):
                return True
        return False

    question_has_blank = bool(
        _blank_count(
            record.get("stem_html")
            or record.get("question_content")
            or record.get("stem")
            or ""
        )
        or contains_blank(sub_questions)
    )

    if not _is_choice_question(record) and sub_questions:
        items: list[dict[str, Any]] = []
        seen_labels: set[str] = set()

        def append_item(
            label: str,
            *,
            level: int,
            item_type: str,
            parent_key: str,
            option_count: int = 0,
        ) -> None:
            if not label or label in seen_labels:
                return
            seen_labels.add(label)
            item_key = f"{parent_qid}#{label}"
            item = {
                "key": item_key,
                "item_key": item_key,
                "label": label,
                "qid": parent_qid,
                "parent_qid": parent_qid,
                "parent_key": parent_key,
                "question_no": label,
                "paper_question_no": parent_no,
                "item_type": item_type,
                "level": level,
            }
            if option_count:
                item["option_count"] = option_count
            items.append(item)

        def emit_node(
            node: dict[str, Any],
            label: str,
            *,
            depth: int,
            parent_key: str,
        ) -> None:
            node_key = f"{parent_qid}#{label}"
            children = [
                child for child in (node.get("children") or []) if isinstance(child, dict)
            ]
            if not children:
                child_segments = _circled_child_segments(
                    node.get("stem") or "",
                    question_has_blank=question_has_blank,
                )
                children = [
                    {
                        **child,
                        "label": f"{label}-{child['qno']}",
                        "blank_types": _blank_leaf_types(child.get("_text") or ""),
                    }
                    for child in child_segments
                ]
                _assign_record_options(children, node.get("options"))
            if children:
                for child in children:
                    child_no = _normalize_sub_no(
                        child.get("qno") or child.get("no") or child.get("label") or ""
                    )
                    child_label = str(child.get("label") or "").strip()
                    if not child_label or child_label == child_no:
                        child_label = f"{label}-{child_no}"
                    emit_node(
                        child,
                        child_label,
                        depth=depth + 1,
                        parent_key=node_key,
                    )
                return

            options = node.get("options")
            option_count = int(node.get("option_count") or (len(options) if isinstance(options, list) else 0))
            blank_types = node.get("blank_types")
            if not isinstance(blank_types, list):
                blank_types = _blank_leaf_types(
                    node.get("stem") or "",
                    has_options=option_count >= 2,
                )
            if option_count >= 2 and blank_types and "choice" not in blank_types:
                blank_types = list(blank_types)
                blank_types[-1] = "choice"

            if len(blank_types) > 1:
                for blank_index, leaf_type in enumerate(blank_types, start=1):
                    append_item(
                        f"{label}-{blank_index}",
                        level=depth + 1,
                        item_type="choice" if leaf_type == "choice" else "blank",
                        parent_key=node_key,
                        option_count=option_count if leaf_type == "choice" else 0,
                    )
                return

            leaf_type = blank_types[0] if blank_types else ""
            append_item(
                label,
                level=depth,
                item_type=(
                    "choice"
                    if leaf_type == "choice" or option_count >= 2
                    else "blank"
                    if leaf_type == "blank"
                    else "sub_question"
                ),
                parent_key=parent_key,
                option_count=option_count if leaf_type == "choice" or option_count >= 2 else 0,
            )

        for sub in sub_questions:
            sub_no = _normalize_sub_no(
                sub.get("qno") or sub.get("no") or sub.get("label") or ""
            )
            if not sub_no:
                continue
            label = str(sub.get("label") or "").strip()
            if not label or label == sub_no:
                label = f"{parent_no}-{sub_no}"
            emit_node(sub, label, depth=1, parent_key=parent_qid)
        if items:
            return items

    return [
        {
            "key": parent_qid,
            "item_key": parent_qid,
            "label": parent_no,
            "qid": parent_qid,
            "parent_qid": "",
            "question_no": parent_no,
            "paper_question_no": parent_no,
            "item_type": "question",
            "level": 0,
        }
    ]
