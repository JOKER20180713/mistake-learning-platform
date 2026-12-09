# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

MATH_SUBJECT_ID = 82
PHYSICS_SUBJECT_ID = 84
CHEMISTRY_SUBJECT_ID = 85
BIOLOGY_SUBJECT_ID = 86

# 数学卷型格式统一配置。
# 后续如果某地区题型结构调整，只改这里即可。
# 注意：顺序同时决定练习本里的题目排列顺序。
MATH_REGION_FORMATS: Dict[str, Dict[str, Any]] = {
    "beijing": {
        "region_rule": "beijing",
        "label": "北京卷",
        "total_questions": 21,
        "type_counts": [
            {"question_type": "单选题", "count": 10},
            {"question_type": "填空题", "count": 5},
            {"question_type": "解答题", "count": 6},
        ],
    },
    "national1": {
        "region_rule": "national1",
        "label": "全国1卷",
        "total_questions": 19,
        "type_counts": [
            {"question_type": "单选题", "count": 8},
            {"question_type": "多选题", "count": 3},
            {"question_type": "填空题", "count": 3},
            {"question_type": "解答题", "count": 5},
        ],
    },
    "national2": {
        "region_rule": "national2",
        "label": "全国2卷",
        "total_questions": 19,
        "type_counts": [
            {"question_type": "单选题", "count": 8},
            {"question_type": "多选题", "count": 3},
            {"question_type": "填空题", "count": 3},
            {"question_type": "解答题", "count": 5},
        ],
    },
    "shanghai": {
        "region_rule": "shanghai",
        "label": "上海卷",
        "total_questions": 21,
        "type_counts": [
            {"question_type": "单选题", "count": 4},
            {"question_type": "填空题", "count": 12},
            {"question_type": "解答题", "count": 5},
        ],
    },
    "tianjin": {
        "region_rule": "tianjin",
        "label": "天津卷",
        "total_questions": 20,
        "type_counts": [
            {"question_type": "单选题", "count": 9},
            {"question_type": "填空题", "count": 6},
            {"question_type": "解答题", "count": 5},
        ],
    },
}

# 物理、化学、生物的选择性考试由各省自主命题，并不存在与语数外相同的
# “全国 I / II 卷”。national1 / national2 在三科中因此只表示新高考通用
# 参考结构；北京、天津、上海使用当地公开卷面结构。科学学科的题库会把一
# 道综合题拆成实验题或解答题等不同粒度，因此这些格式只约束题量和展示，
# 不强制题型配额，避免教材范围较小时因缺少某一题型而误判生成失败。
SCIENCE_REGION_FORMATS: Dict[int, Dict[str, Dict[str, Any]]] = {
    PHYSICS_SUBJECT_ID: {
        "beijing": {
            "label": "北京物理卷",
            "total_questions": 20,
            "type_counts": [
                {"question_type": "单选题", "count": 14},
                {"question_type": "实验题", "count": 2},
                {"question_type": "解答题", "count": 4},
            ],
        },
        "tianjin": {
            "label": "天津物理卷",
            "total_questions": 12,
            "type_counts": [
                {"question_type": "单选题", "count": 5},
                {"question_type": "多选题", "count": 3},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 3},
            ],
        },
        "shanghai": {
            "label": "上海物理卷",
            "total_questions": 20,
            "type_counts": [
                {"question_type": "单选题", "count": 12},
                {"question_type": "填空题", "count": 5},
                {"question_type": "解答题", "count": 3},
            ],
        },
        "national1": {
            "label": "新高考物理通用卷（参考）",
            "total_questions": 15,
            "type_counts": [
                {"question_type": "单选题", "count": 7},
                {"question_type": "多选题", "count": 3},
                {"question_type": "实验题", "count": 2},
                {"question_type": "解答题", "count": 3},
            ],
        },
        "national2": {
            "label": "新高考物理通用卷（参考二）",
            "total_questions": 15,
            "type_counts": [
                {"question_type": "单选题", "count": 7},
                {"question_type": "多选题", "count": 3},
                {"question_type": "实验题", "count": 2},
                {"question_type": "解答题", "count": 3},
            ],
        },
    },
    CHEMISTRY_SUBJECT_ID: {
        "beijing": {
            "label": "北京化学卷",
            "total_questions": 19,
            "type_counts": [
                {"question_type": "单选题", "count": 14},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 4},
            ],
        },
        "tianjin": {
            "label": "天津化学卷",
            "total_questions": 16,
            "type_counts": [
                {"question_type": "单选题", "count": 12},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 3},
            ],
        },
        "shanghai": {
            "label": "上海化学卷",
            "total_questions": 24,
            "type_counts": [
                {"question_type": "单选题", "count": 20},
                {"question_type": "解答题", "count": 4},
            ],
            "note": "20道选择题 + 4个综合题组（综合题组内含若干小题）",
        },
        "national1": {
            "label": "新高考化学通用卷（参考）",
            "total_questions": 18,
            "type_counts": [
                {"question_type": "单选题", "count": 13},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 4},
            ],
        },
        "national2": {
            "label": "新高考化学通用卷（参考二）",
            "total_questions": 18,
            "type_counts": [
                {"question_type": "单选题", "count": 13},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 4},
            ],
        },
    },
    BIOLOGY_SUBJECT_ID: {
        "beijing": {
            "label": "北京生物卷",
            "total_questions": 21,
            "type_counts": [
                {"question_type": "单选题", "count": 15},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 5},
            ],
        },
        "tianjin": {
            "label": "天津生物卷",
            "total_questions": 17,
            "type_counts": [
                {"question_type": "单选题", "count": 12},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 4},
            ],
        },
        "shanghai": {
            "label": "上海生物卷",
            "total_questions": 26,
            "type_counts": [
                {"question_type": "单选题", "count": 20},
                {"question_type": "解答题", "count": 6},
            ],
            "note": "按选择题与六个情境化综合主题展示",
        },
        "national1": {
            "label": "新高考生物通用卷（参考）",
            "total_questions": 21,
            "type_counts": [
                {"question_type": "单选题", "count": 15},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 5},
            ],
        },
        "national2": {
            "label": "新高考生物通用卷（参考二）",
            "total_questions": 21,
            "type_counts": [
                {"question_type": "单选题", "count": 15},
                {"question_type": "实验题", "count": 1},
                {"question_type": "解答题", "count": 5},
            ],
        },
    },
}

REGION_ALIASES = {
    "normal": "national1",
    "default": "national1",
    "gaokao": "national1",
    "national": "national1",
    "全国": "national1",
    "全国卷": "national1",
    "全国1": "national1",
    "全国一": "national1",
    "全国i": "national1",
    "全国甲": "national1",
    "national1": "national1",
    "national-i": "national1",
    "national_1": "national1",
    "全国2": "national2",
    "全国二": "national2",
    "全国ii": "national2",
    "全国乙": "national2",
    "national2": "national2",
    "national-ii": "national2",
    "national_2": "national2",
    "北京": "beijing",
    "北京卷": "beijing",
    "beijing": "beijing",
    "bj": "beijing",
    "上海": "shanghai",
    "上海卷": "shanghai",
    "shanghai": "shanghai",
    "sh": "shanghai",
    "天津": "tianjin",
    "天津卷": "tianjin",
    "tianjin": "tianjin",
    "tj": "tianjin",
    "beijing-shanghai": "beijing",
}

QUESTION_TYPE_ALIASES = {
    "单选": "单选题",
    "单项选择": "单选题",
    "单项选择题": "单选题",
    "选择": "单选题",
    "选择题": "单选题",
    "客观题": "单选题",
    "多选": "多选题",
    "多项选择": "多选题",
    "多项选择题": "多选题",
    "填空": "填空题",
    "填空题": "填空题",
    "实验": "实验题",
    "实验题": "实验题",
    "实验探究": "实验题",
    "实验探究题": "实验题",
    "解答": "解答题",
    "解答题": "解答题",
    "大题": "解答题",
    "主观题": "解答题",
    "证明题": "解答题",
    "计算题": "解答题",
    "综合题": "解答题",
}

QUESTION_TYPE_ORDER = ["单选题", "多选题", "填空题", "实验题", "解答题", "其他"]
QUESTION_TYPE_RANK = {name: index for index, name in enumerate(QUESTION_TYPE_ORDER)}


def normalize_region_rule(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "national1"
    compact = text.replace(" ", "").replace("_", "-").lower()
    return REGION_ALIASES.get(text) or REGION_ALIASES.get(compact) or compact


def normalize_question_type(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "其他"
    compact = text.replace(" ", "")
    # “未限定”是组卷算法的内部哨兵，表示只按题型排序、不强制题型配额。
    # 必须在未知题型回退为“其他”之前保留，否则会被误判为要求整卷都是“其他”。
    if compact == "未限定":
        return "未限定"
    if compact in QUESTION_TYPE_ALIASES:
        return QUESTION_TYPE_ALIASES[compact]
    # 包含关系要先判断多选，否则“多项选择题”会被选择题误归为单选。
    if "多选" in compact or "多项" in compact:
        return "多选题"
    if "单选" in compact or "单项" in compact:
        return "单选题"
    if "实验" in compact or "探究" in compact:
        return "实验题"
    if "填空" in compact:
        return "填空题"
    if any(key in compact for key in ["解答", "简答", "非选择", "大题", "证明", "计算", "综合", "作图"]):
        return "解答题"
    if "选择" in compact:
        return "单选题"
    return "其他"


def question_type_rank(value: Any) -> int:
    return QUESTION_TYPE_RANK.get(normalize_question_type(value), 99)


def build_paper_format(
    subject_id: Any = MATH_SUBJECT_ID,
    region_rule: Any = None,
    fallback_questions: int = 19,
) -> Dict[str, Any]:
    try:
        sid = int(subject_id or 0)
    except Exception:
        sid = 0
    region = normalize_region_rule(region_rule)
    if sid == MATH_SUBJECT_ID and region in MATH_REGION_FORMATS:
        fmt = MATH_REGION_FORMATS[region]
        type_counts = [dict(item) for item in fmt["type_counts"]]
        total = int(fmt["total_questions"])
        return {
            "subject_id": sid,
            "region_rule": fmt["region_rule"],
            "region_label": fmt["label"],
            "total_questions": total,
            "type_counts": type_counts,
            "type_sequence": question_type_sequence(type_counts),
            "strict_format": True,
        }

    science_formats = SCIENCE_REGION_FORMATS.get(sid) or {}
    if science_formats:
        fmt = science_formats.get(region) or science_formats.get("national1")
        if fmt:
            type_counts = [dict(item) for item in fmt["type_counts"]]
            total = int(fmt["total_questions"])
            return {
                "subject_id": sid,
                "region_rule": region if region in science_formats else "national1",
                "region_label": fmt["label"],
                "total_questions": total,
                "type_counts": type_counts,
                "type_sequence": question_type_sequence(type_counts),
                "strict_format": False,
                "reference_format": True,
                "note": str(fmt.get("note") or "科学学科按地区参考结构展示，选题按实际题库题型生成并排序。"),
            }

    total = max(1, int(fallback_questions or 19))
    type_counts = [{"question_type": "未限定", "count": total}]
    return {
        "subject_id": sid,
        "region_rule": region or "custom",
        "region_label": "自定义卷",
        "total_questions": total,
        "type_counts": type_counts,
        "type_sequence": ["未限定"] * total,
        "strict_format": False,
    }


def question_type_sequence(type_counts: Sequence[Mapping[str, Any]]) -> List[str]:
    seq: List[str] = []
    for item in type_counts:
        qtype = normalize_question_type(item.get("question_type"))
        try:
            count = int(item.get("count") or 0)
        except Exception:
            count = 0
        if count > 0:
            seq.extend([qtype] * count)
    return seq


def question_type_counts(sequence: Sequence[Any]) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    for raw in sequence:
        qtype = normalize_question_type(raw)
        counts[qtype] = counts.get(qtype, 0) + 1
    return [
        {"question_type": qtype, "count": counts[qtype]}
        for qtype in sorted(counts, key=question_type_rank)
    ]


def format_brief(fmt: Mapping[str, Any]) -> str:
    parts = []
    for item in fmt.get("type_counts") or []:
        qtype = normalize_question_type(item.get("question_type"))
        count = int(item.get("count") or 0)
        if count > 0:
            parts.append(f"{qtype}{count}题")
    return " / ".join(parts)
