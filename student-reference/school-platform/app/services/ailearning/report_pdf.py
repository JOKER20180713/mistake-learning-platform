# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
from datetime import datetime
from io import BytesIO
from html import unescape
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .mastery_report import STAGE_TRAINING_THRESHOLD, _stage_status


# ============================================================
# 基础格式化
# ============================================================


def _pdf_rate_text(value: Any, digits: int = 1) -> str:
    try:
        return f"{float(value or 0) * 100:.{digits}f}%"
    except Exception:
        return "0.0%"


def _pdf_num_text(value: Any, digits: int = 1) -> str:
    try:
        n = float(value or 0)
    except Exception:
        return "0"
    if abs(n - int(n)) < 1e-9:
        return str(int(n))
    return f"{n:.{digits}f}"


def _pdf_text(value: Any, default: str = "-") -> str:
    text = str(value if value is not None else "").strip()
    return text if text else default


def _pdf_clean_text(value: Any) -> str:
    """清理大模型 Markdown / 客套语，让 PDF 更像正式报告。"""
    text = _pdf_text(value, "")
    text = text.replace("**", "").replace("__", "")
    text = text.replace("……", "").replace("…", "").replace("...", "")
    text = text.replace("好的，同学。", "").replace("好的，同学", "")
    text = re.sub(r"#+\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text



def _pdf_short_text(value: Any, max_chars: int = 80) -> str:
    """历史兼容函数：不再用省略号截断文字。需要控制长度的位置改用自动换行。"""
    return _pdf_clean_text(value)


def _pdf_problem_level(rate: float) -> str:
    try:
        r = float(rate or 0)
    except Exception:
        r = 0.0
    if r < 0.60:
        return "明显薄弱"
    if r < 0.75:
        return "薄弱"
    if r < 0.85:
        return "不稳定"
    return "掌握良好"


def _pdf_level_action(rate: float) -> str:
    try:
        r = float(rate or 0)
    except Exception:
        r = 0.0
    if r < 0.60:
        return "优先补差"
    if r < 0.85:
        return "巩固提升"
    return "培优"


def _pdf_join_question_nos(values: Any, limit: int = 4) -> str:
    arr = values or []
    out = []
    for x in arr[:limit]:
        try:
            out.append(f"第{int(x)}题")
        except Exception:
            s = str(x).strip()
            if s:
                out.append(f"第{s}题" if not s.startswith("第") else s)
    if not out:
        return "-"
    suffix = "等" if len(arr) > limit else ""
    return "、".join(out) + suffix


# ============================================================
# 数据挑选与摘要
# ============================================================


def _pdf_pick_weak_modules(report_data: Dict[str, Any], limit: int = 6) -> List[Dict[str, Any]]:
    rows = list(report_data.get("knowledge_section_overview") or [])
    rows = [row for row in rows if float(row.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD]
    rows.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )
    return rows[:limit]


def _pdf_training_days(rate: float, lost_score: float = 0.0, knowledge_count: int = 0, has_big_lost: bool = False) -> int:
    try:
        r = float(rate or 0)
    except Exception:
        r = 0.0
    try:
        lost = float(lost_score or 0)
    except Exception:
        lost = 0.0
    try:
        kc = int(knowledge_count or 0)
    except Exception:
        kc = 0

    if r < 0.60:
        days = 7
    elif r < 0.75:
        days = 5
    elif r < 0.85:
        days = 3
    else:
        days = 2
    if lost >= 10:
        days += 2
    if kc >= 5:
        days += 1
    if has_big_lost:
        days += 1
    return max(2, min(days, 10))


def _pdf_build_training_plan(report_data: Dict[str, Any]) -> Dict[str, Any]:
    weak_modules_all = [
        row for row in (report_data.get("knowledge_section_overview") or [])
        if float(row.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD
    ]
    weak_modules_all.sort(
        key=lambda x: (
            float(x.get("score_rate") or 0),
            -float(x.get("lost_score") or 0),
            -int(x.get("knowledge_count") or 0),
            str(x.get("section_path") or ""),
        )
    )

    weak_count = len(weak_modules_all)
    serious_count = sum(1 for row in weak_modules_all if float(row.get("score_rate") or 0) < 0.60)
    big_lost_count = sum(1 for row in (report_data.get("lost_questions") or []) if float(row.get("lost_score") or 0) >= 8)

    if weak_count <= 2 and serious_count == 0:
        weeks = 1
    elif weak_count <= 5 and serious_count <= 1:
        weeks = 2
    elif weak_count <= 9:
        weeks = 3
    else:
        weeks = 4
    if big_lost_count >= 2 and weeks < 3:
        weeks = 3

    modules = []
    for idx, row in enumerate(weak_modules_all[:5], start=1):
        rate = float(row.get("score_rate") or 0)
        days = _pdf_training_days(
            rate=rate,
            lost_score=float(row.get("lost_score") or 0),
            knowledge_count=int(row.get("knowledge_count") or 0),
            has_big_lost=big_lost_count > 0,
        )
        if rate < 0.60:
            daily = "20-30分钟 / 3-5题"
        elif rate < 0.75:
            daily = "15-25分钟 / 3-4题"
        else:
            daily = "10-20分钟 / 2-3题"
        modules.append(
            {
                "rank": idx,
                "module": row.get("section_path") or row.get("section_name") or "未关联模块",
                "rate": rate,
                "score_rate": rate,
                "days": days,
                "daily": daily,
                "finish": "回测达到85%以上",
                "focus": "概念+方法+基础题" if rate < 0.60 else "变式题+错题复盘",
            }
        )

    return {
        "weeks": weeks,
        "frequency": "每周5次",
        "duration": "每次30-45分钟",
        "target": "主要薄弱模块掌握度提升至85%以上",
        "modules": modules,
        "weekly_plan": [
            {"stage": "第1周", "focus": "明显薄弱补差", "description": "先补概念、公式和基础题型。"},
            {"stage": "第2周", "focus": "不稳定模块巩固", "description": "通过变式题和错题复盘提升稳定性。"},
            {"stage": "第3周", "focus": "综合题回测", "description": "围绕主要失分题和解答题做综合训练。"},
            {"stage": "第4周", "focus": "错题回炉", "description": "对未达标模块二次训练并回测。"},
        ][:weeks],
        "parent_tips": [
            "不要只看总分，重点看低于85%的模块是否减少。",
            "每周检查补差模块完成情况，不只看刷题数量。",
            "主要失分题要复盘错因，并让孩子说清正确方法。",
        ],
    }



def _pdf_parent_summary_cards(report_data: Dict[str, Any]) -> List[Tuple[str, str]]:
    overview = report_data.get("overview") or {}
    qtypes = report_data.get("question_type_stats") or []
    weak_modules = _pdf_pick_weak_modules(report_data, limit=3)
    lost_questions = list(report_data.get("lost_questions") or [])[:3]

    qtype_low = None
    if qtypes:
        qtype_low = min(qtypes, key=lambda x: float(x.get("score_rate") or 0))

    module_parts = []
    for row in weak_modules:
        module_parts.append(f"{_pdf_text(row.get('section_path') or row.get('section_name'))}（{_pdf_rate_text(row.get('score_rate'))}）")
    module_text = "；".join(module_parts) if module_parts else "暂未发现集中薄弱模块"

    lost_text = "、".join(f"第{row.get('question_no') or '-'}题" for row in lost_questions) or "主要失分题"
    low_type_text = _pdf_text((qtype_low or {}).get("question_type"), "解答题")
    low_type_rate = _pdf_rate_text((qtype_low or {}).get("score_rate"))

    return [
        (
            "整体表现",
            f"本阶段累计得分率为{_pdf_rate_text(overview.get('score_rate'))}，综合等级为{_pdf_text(overview.get('level'))}。从题型看，基础题表现整体较稳，说明常规概念、基本运算和简单应用具备一定稳定性。",
        ),
        (
            "主要问题",
            f"当前最需要关注的不是总分，而是局部模块短板。薄弱内容主要集中在：{module_text}。题型上需重点关注{low_type_text}，当前得分率为{low_type_rate}，说明综合应用、步骤组织或关键方法迁移仍有提升空间。",
        ),
        (
            "训练方向",
            f"建议先处理掌握度低于85%的模块，再围绕{lost_text}做错题复盘和回测。训练时不要只追求刷题数量，而要确认孩子能说清题目考查的知识点、关键转化方法和完整解题步骤。",
        ),
    ]


def _pdf_question_type_key(value: Any) -> str:
    text = _pdf_text(value, "")
    if "选" in text:
        return "choice"
    if "填" in text:
        return "blank"
    if "解" in text or "大" in text:
        return "solution"
    return "other"


def _pdf_question_type_label(key: str, fallback: str = "典型题") -> str:
    if key == "choice":
        return "选择题"
    if key == "blank":
        return "填空题"
    if key == "solution":
        return "解答题"
    return fallback or "典型题"


def _pdf_group_lost_by_type(report_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按选择、填空、解答归纳失分关联知识点，给 PDF 做策略分析。"""
    rows = list(report_data.get("lost_questions") or [])
    groups: Dict[str, Dict[str, Any]] = {
        "choice": {"type_key": "choice", "type_label": "选择题", "questions": [], "lost_score": 0.0, "knowledge_counter": {}},
        "blank": {"type_key": "blank", "type_label": "填空题", "questions": [], "lost_score": 0.0, "knowledge_counter": {}},
        "solution": {"type_key": "solution", "type_label": "解答题", "questions": [], "lost_score": 0.0, "knowledge_counter": {}},
    }
    for row in rows:
        key = _pdf_question_type_key(row.get("question_type"))
        if key not in groups:
            continue
        box = groups[key]
        box["questions"].append(row)
        try:
            box["lost_score"] += float(row.get("lost_score") or 0)
        except Exception:
            pass
        for name in row.get("knowledge_names") or []:
            name = _pdf_clean_text(name)
            if not name:
                continue
            box["knowledge_counter"][name] = box["knowledge_counter"].get(name, 0) + 1

    out = []
    for key in ["choice", "blank", "solution"]:
        box = groups[key]
        top_kps = sorted(box["knowledge_counter"].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        kps = [x[0] for x in top_kps]
        qnos = []
        for row in box["questions"][:6]:
            qno = row.get("question_no")
            if qno is not None and qno not in qnos:
                qnos.append(qno)
        out.append({
            "type_key": key,
            "type_label": box["type_label"],
            "question_count": len(box["questions"]),
            "lost_score": round(box["lost_score"], 2),
            "knowledge_names": kps,
            "question_nos": qnos,
            "strategy": _pdf_type_learning_strategy(key, kps),
        })
    return out


def _pdf_type_learning_strategy(type_key: str, knowledge_names: Sequence[str]) -> str:
    topic = "、".join([_pdf_clean_text(x) for x in knowledge_names if _pdf_clean_text(x)][:3]) or "相关知识点"
    if type_key == "choice":
        return f"选择题要先训练识别考点和排除干扰项。复习时围绕{topic}建立常见条件到方法的对应关系，再用限时小题巩固速度。"
    if type_key == "blank":
        return f"填空题要重点训练公式选择、计算稳定性和结果检查。复习时围绕{topic}整理易错条件，并要求每题写出关键中间量。"
    if type_key == "solution":
        return f"解答题要重点训练建模、步骤组织和推理表达。复习时围绕{topic}做分步训练，先补方法链，再补完整书写。"
    return f"这类题需要先回到{topic}，补清概念、典型方法和错题复盘。"


def _pdf_pick_typical_examples(report_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按题型各选一道典型失分题，避免大题按分值垄断。"""
    rows = list(report_data.get("lost_questions") or [])
    rows.sort(key=lambda r: (-float(r.get("lost_score") or 0), int(r.get("question_no") or 9999)))
    picked: List[Dict[str, Any]] = []
    used = set()
    for label, key in [("选择题", "choice"), ("填空题", "blank"), ("解答题", "solution")]:
        hit = None
        for row in rows:
            sig = (row.get("paper_id"), row.get("question_id"), row.get("question_no"))
            if sig in used:
                continue
            if _pdf_question_type_key(row.get("question_type")) == key:
                hit = dict(row)
                hit["example_type_label"] = label
                used.add(sig)
                break
        if hit is not None:
            picked.append(hit)

    for row in rows:
        if len(picked) >= 3:
            break
        sig = (row.get("paper_id"), row.get("question_id"), row.get("question_no"))
        if sig in used:
            continue
        extra = dict(row)
        extra["example_type_label"] = _pdf_text(row.get("question_type"), "典型题")
        picked.append(extra)
        used.add(sig)
    return picked[:3]


def _pdf_html_to_plain_text(value: Any) -> str:
    text = _pdf_text(value, "")
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p>|</div>|</li>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n+", "\n", text).strip()
    return _pdf_clean_text(text)


def _pdf_load_question_text(row: Dict[str, Any]) -> Dict[str, str]:
    """根据 qid 回源题干。失败时返回空文本，不影响 PDF 生成。"""
    qid = str(row.get("question_id") or "").strip()
    if not qid:
        return {"stem": "", "options": "", "paper": ""}
    try:
        from app.routes.questions import build_question_payload
        payload = build_question_payload(qid, paper_id=str(row.get("paper_id") or "")) or {}
        stem = _pdf_html_to_plain_text(payload.get("stem_html_tex") or payload.get("stem_html") or "")
        options = _pdf_html_to_plain_text(payload.get("options_html_tex") or "")
        paper = _pdf_clean_text(payload.get("paper") or row.get("paper_title") or "")
        return {"stem": stem, "options": options, "paper": paper}
    except Exception:
        return {"stem": "", "options": "", "paper": _pdf_text(row.get("paper_title"), "")}


_PDF_EXAMPLE_ANALYSIS_CACHE: Dict[str, Dict[str, str]] = {}


def _pdf_call_text_model_for_example(row: Dict[str, Any], question_text: Dict[str, str]) -> Optional[Dict[str, str]]:
    """调用文本模型生成错题分析。失败则返回 None，由规则兜底。"""
    cache_key = "|".join([str(row.get("paper_id") or ""), str(row.get("question_id") or ""), str(row.get("question_no") or "")])
    if cache_key in _PDF_EXAMPLE_ANALYSIS_CACHE:
        return _PDF_EXAMPLE_ANALYSIS_CACHE[cache_key]

    try:
        import json
        import requests
        from app.services.model_api_config import get_text_model_config

        cfg = get_text_model_config()
        api_key = str(cfg.get("api_key") or "").strip()
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
        model = str(cfg.get("model") or "").strip()
        if not api_key or not base_url or not model:
            return None

        kps = "、".join([_pdf_clean_text(x) for x in (row.get("knowledge_names") or []) if _pdf_clean_text(x)]) or "相关知识点"
        stem = question_text.get("stem") or ""
        options = question_text.get("options") or ""
        prompt = f"""请基于下面这道高中数学错题，写给家长看的学习报告内容。
要求：
1. 不要使用 Markdown，不要使用省略号。
2. 不要直接给最终答案，重点解释这道题考查什么、应该如何入手、孩子应该怎么补。
3. 语言正式、具体、有教学价值。
4. 输出严格 JSON，字段为 question_summary、knowledge_analysis、solution_strategy、study_strategy。
5. 每个字段 80 到 140 个中文字符。

题型：{row.get('question_type') or row.get('example_type_label') or ''}
题号：第{row.get('question_no') or '-'}题
得分：{_pdf_num_text(row.get('score'))}/{_pdf_num_text(row.get('total_score'))}
失分：{_pdf_num_text(row.get('lost_score'))}
关联知识点：{kps}
题干：{stem[:1400]}
选项：{options[:500]}
"""
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": float(cfg.get("temperature") or 0.2),
                "max_tokens": min(int(cfg.get("max_tokens") or 1200), 1600),
                "messages": [
                    {"role": "system", "content": "你是一名严谨的高中数学老师，正在为家长撰写阶段学情报告。"},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=int(cfg.get("timeout") or 45),
        )
        data = resp.json()
        content = str(data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content).strip()
        content = re.sub(r"\s*```$", "", content).strip()
        obj = json.loads(content)
        out = {
            "question_summary": _pdf_clean_text(obj.get("question_summary")),
            "knowledge_analysis": _pdf_clean_text(obj.get("knowledge_analysis")),
            "solution_strategy": _pdf_clean_text(obj.get("solution_strategy")),
            "study_strategy": _pdf_clean_text(obj.get("study_strategy")),
        }
        _PDF_EXAMPLE_ANALYSIS_CACHE[cache_key] = out
        return out
    except Exception:
        return None


def _pdf_fallback_example_analysis(row: Dict[str, Any], question_text: Dict[str, str]) -> Dict[str, str]:
    qtype_key = _pdf_question_type_key(row.get("question_type"))
    kps = [_pdf_clean_text(x) for x in (row.get("knowledge_names") or []) if _pdf_clean_text(x)]
    topic = "、".join(kps[:3]) if kps else "相关知识点"
    stem = question_text.get("stem") or ""
    if stem:
        # 不使用省略号；只取前两句作为题干要点，避免把整道长题挤满 PDF。
        parts = re.split(r"[。；;\n]", stem)
        summary = "；".join([p.strip() for p in parts if p.strip()][:2])
        if summary:
            question_summary = f"这道题的题干核心是：{summary}。报告中只保留题目要点，完整题面可在系统题目详情中查看。"
        else:
            question_summary = f"这道题主要考查{topic}，属于需要先识别模型再完成条件转化的题目。"
    else:
        question_summary = f"这道题主要考查{topic}，从得分情况看，孩子在识别考点和选择方法上还不够稳定。"

    if qtype_key == "choice":
        solution = f"解题时应先圈出题干中的限定条件，判断它对应{topic}中的哪一种常见模型，再逐项检验选项。选择题不要只凭直觉，应利用特值、代入、排除或图象判断缩小范围。"
        study = f"学习时先整理{topic}的基本结论和常见陷阱，再进行限时小题训练。每次错题复盘都要写清是概念误判、条件漏读还是计算错误。"
    elif qtype_key == "blank":
        solution = f"解题时应先把题目条件翻译成公式或等量关系，再围绕{topic}逐步计算。填空题没有过程分，因此最后必须检查取值范围、单位、符号和是否存在漏解。"
        study = f"学习时要把{topic}相关公式、适用条件和易错点整理成清单，并通过同类变式题训练计算稳定性，重点减少会做但算错的情况。"
    else:
        solution = f"解答题应先写出本题涉及的关键知识链，例如{topic}，再完成条件转化、核心计算和结论说明。过程书写要补齐依据，不能只写结果或跳过关键步骤。"
        study = f"学习时建议把{topic}拆成若干小步骤训练，先练单一方法，再练综合题。复盘时重点检查每一步是否有明确依据，逐步减少过程性失分。"

    return {
        "question_summary": question_summary,
        "knowledge_analysis": f"本题高度关联的知识点是{topic}。这些知识点往往不是孤立考查，而是与条件转化、模型识别和计算步骤结合出现，因此只背公式很难稳定得分。",
        "solution_strategy": solution,
        "study_strategy": study,
    }


def _pdf_build_example_analysis(row: Dict[str, Any]) -> Dict[str, str]:
    question_text = _pdf_load_question_text(row)
    ai = _pdf_call_text_model_for_example(row, question_text)
    if ai:
        return ai
    return _pdf_fallback_example_analysis(row, question_text)


def _pdf_draw_loss_type_summary_card(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str) -> float:
    from reportlab.lib import colors

    title = f"{item.get('type_label')}失分关联"
    kps = "、".join(item.get("knowledge_names") or []) or "暂无集中关联知识点"
    qnos = _pdf_join_question_nos(item.get("question_nos"), limit=5)
    body = (
        f"累计失分约{_pdf_num_text(item.get('lost_score'))}分，涉及{item.get('question_count') or 0}道题。"
        f"高频关联知识点：{kps}。涉及题目：{qnos}。{item.get('strategy') or ''}"
    )
    body_h = _pdf_text_height(body, w - 16, font, 7.2, 9.2, max_lines=None)
    h = max(58, 24 + body_h)
    _pdf_card(c, x, y, w, h, bg="#f8fafc", stroke="#e2e8f0", radius=5)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 8.2)
    c.drawString(x + 8, y - 12, title)
    c.setFillColor(colors.HexColor("#374151"))
    _pdf_draw_wrapped(c, body, x + 8, y - 25, w - 16, font, 7.2, 9.2, max_lines=None)
    c.setFillColor(colors.black)
    return y - h - 5


def _pdf_draw_example_analysis_card(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str) -> float:
    from reportlab.lib import colors

    analysis = _pdf_build_example_analysis(item)
    qno = f"第{item.get('question_no') or '-'}题"
    qtype = _pdf_text(item.get("example_type_label") or item.get("question_type"), "典型题")
    score = f"{_pdf_num_text(item.get('score'))}/{_pdf_num_text(item.get('total_score'))}"
    lost = _pdf_num_text(item.get("lost_score"))
    header = f"{qtype}典型错题｜{qno}｜得分 {score}｜失 {lost} 分"

    lines = [
        ("题目要点", analysis.get("question_summary") or "本题反映出相关知识点掌握不稳定，需要结合题目条件重新梳理。"),
        ("知识关联", analysis.get("knowledge_analysis") or "本题与多个知识点关联，需要从概念、方法和计算步骤三个层面复盘。"),
        ("解题思路", analysis.get("solution_strategy") or "先识别题型和考点，再完成条件转化、关键计算和结论说明。"),
        ("学习策略", analysis.get("study_strategy") or "建议先补基础方法，再做同类变式题和错题回测。"),
    ]
    body_w = w - 18
    h = 26
    for label, body in lines:
        h += 11 + _pdf_text_height(body, body_w - 42, font, 7.15, 9.0, max_lines=None)
    h += 7
    h = max(92, h)

    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#dbeafe", radius=6)
    c.setFillColor(colors.HexColor("#1d4ed8"))
    c.setFont(bold, 8.2)
    c.drawString(x + 9, y - 13, header)

    ty = y - 29
    for label, body in lines:
        c.setFillColor(colors.HexColor("#111827"))
        c.setFont(bold, 7.2)
        c.drawString(x + 9, ty, f"{label}：")
        c.setFillColor(colors.HexColor("#374151"))
        ty = _pdf_draw_wrapped(c, body, x + 49, ty, body_w - 42, font, 7.15, 9.0, max_lines=None)
        ty -= 2
    c.setFillColor(colors.black)
    return y - h - 6

# ============================================================
# 绘图基础工具
# ============================================================


def _pdf_register_font() -> Tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    # 优先使用 Noto CJK，渲染更稳；服务器没有时回退到内置 CID 字体。
    windows_fonts = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts")
    candidates = [
        ("NotoSansCJK", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        ("NotoSerifCJK", "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"),
        ("MicrosoftYaHei", os.path.join(windows_fonts, "msyh.ttc"), os.path.join(windows_fonts, "msyhbd.ttc")),
    ]
    for base, regular_path, bold_path in candidates:
        if os.path.exists(regular_path):
            try:
                pdfmetrics.registerFont(TTFont(base, regular_path, subfontIndex=0))
                if os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont(base + "-Bold", bold_path, subfontIndex=0))
                    return base, base + "-Bold"
                return base, base
            except Exception:
                pass

    regular = "STSong-Light"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(regular))
    except Exception:
        pass
    return regular, regular


def _pdf_string_width(text: str, font_name: str, font_size: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    try:
        return stringWidth(str(text), font_name, font_size)
    except Exception:
        return len(str(text)) * font_size


def _pdf_wrap_lines(text: Any, max_width: float, font_name: str, font_size: float, max_lines: Optional[int] = None) -> List[str]:
    """按宽度换行。max_lines=None 表示不截断，避免 PDF 文本被强行隐藏。"""
    raw = _pdf_clean_text(text)
    if not raw:
        return [""]

    lines: List[str] = []
    current = ""
    for ch in raw:
        candidate = current + ch
        if _pdf_string_width(candidate, font_name, font_size) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = ch
            if max_lines is not None and len(lines) >= max_lines:
                break
    if current and (max_lines is None or len(lines) < max_lines):
        lines.append(current)

    if max_lines is not None and _pdf_string_width(raw, font_name, font_size) > max_width * max_lines and lines:
        last = lines[-1]
        while last and _pdf_string_width(last + "", font_name, font_size) > max_width:
            last = last[:-1]
        lines[-1] = (last or "") + ""
    return lines or [""]


def _pdf_text_height(text: Any, max_width: float, font_name: str, font_size: float, leading: float, max_lines: Optional[int] = None) -> float:
    lines = _pdf_wrap_lines(text, max_width, font_name, font_size, max_lines=max_lines)
    return max(leading, len(lines) * leading)


def _pdf_draw_wrapped(c: Any, text: Any, x: float, y: float, width: float, font_name: str, font_size: float, leading: float, max_lines: Optional[int] = None) -> float:
    lines = _pdf_wrap_lines(text, width, font_name, font_size, max_lines=max_lines)
    c.setFont(font_name, font_size)
    for line in lines:
        c.drawString(x, y, line)
        y -= leading
    return y


def _pdf_draw_paragraph_card(
    c: Any,
    title: str,
    body: str,
    x: float,
    y: float,
    w: float,
    font: str,
    bold: str,
    bg: str = "#f8fafc",
    stroke: str = "#e5e7eb",
) -> float:
    """自适应高度的段落卡片，不强制裁剪正文。"""
    from reportlab.lib import colors

    body_w = w - 18
    body_h = _pdf_text_height(body, body_w, font, 8.0, 10.5, max_lines=None)
    h = max(42, 27 + body_h)
    _pdf_card(c, x, y, w, h, bg=bg, stroke=stroke, radius=6)
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont(bold, 8.5)
    c.drawString(x + 9, y - 13, title)
    c.setFillColor(colors.HexColor("#374151"))
    _pdf_draw_wrapped(c, body, x + 9, y - 27, body_w, font, 8.0, 10.5, max_lines=None)
    c.setFillColor(colors.black)
    return y - h - 7



def _pdf_draw_header(c: Any, title: str, page_no: int, font_name: str, width: float, height: float) -> None:
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    c.setFillColor(colors.HexColor("#111827"))
    c.setFont(font_name, 12)
    c.drawString(15 * mm, height - 13 * mm, title)
    c.setFont(font_name, 8)
    c.setFillColor(colors.HexColor("#6b7280"))
    c.drawRightString(width - 15 * mm, height - 13 * mm, f"{page_no}/3")
    c.setStrokeColor(colors.HexColor("#e5e7eb"))
    c.setLineWidth(0.6)
    c.line(15 * mm, height - 17 * mm, width - 15 * mm, height - 17 * mm)
    c.setFillColor(colors.black)


def _pdf_section_label(c: Any, text: str, x: float, y: float, font_name: str) -> float:
    from reportlab.lib import colors

    c.setFillColor(colors.HexColor("#1d4ed8"))
    c.setFont(font_name, 10)
    c.drawString(x, y, text)
    c.setFillColor(colors.black)
    return y - 12


def _pdf_card(c: Any, x: float, y: float, w: float, h: float, bg: str = "#f8fafc", stroke: str = "#e5e7eb", radius: float = 6) -> None:
    from reportlab.lib import colors

    c.setFillColor(colors.HexColor(bg))
    c.setStrokeColor(colors.HexColor(stroke))
    c.setLineWidth(0.5)
    c.roundRect(x, y - h, w, h, radius, stroke=1, fill=1)
    c.setFillColor(colors.black)


def _pdf_metric_card(c: Any, x: float, y: float, w: float, h: float, label: str, value: str, font: str, bold: str) -> None:
    from reportlab.lib import colors

    _pdf_card(c, x, y, w, h, bg="#f8fafc", stroke="#e2e8f0")
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont(font, 7.5)
    c.drawString(x + 7, y - 13, label)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 14)
    c.drawString(x + 7, y - 31, value)
    c.setFillColor(colors.black)


def _pdf_tiny_progress(c: Any, x: float, y: float, w: float, rate: float, color: str = "#2563eb") -> None:
    from reportlab.lib import colors

    rate = max(0.0, min(1.0, float(rate or 0)))
    c.setFillColor(colors.HexColor("#e5e7eb"))
    c.roundRect(x, y - 3, w, 4, 2, stroke=0, fill=1)
    c.setFillColor(colors.HexColor(color))
    c.roundRect(x, y - 3, max(2, w * rate), 4, 2, stroke=0, fill=1)
    c.setFillColor(colors.black)



def _pdf_rate_color(rate: float) -> str:
    """首页图表颜色：低于70%红色，70%-85%橙色，85%以上绿色。"""
    try:
        r = float(rate or 0)
    except Exception:
        r = 0.0
    if r < 0.70:
        return "#ef4444"
    if r < 0.85:
        return "#f97316"
    return "#16a34a"


def _pdf_short_module_name(row: Dict[str, Any]) -> str:
    """首页图表只展示模块短名，避免路径过长。"""
    for key in ("section_name", "module_name", "module", "section_path", "short_path"):
        text = _pdf_clean_text(row.get(key))
        if text:
            parts = [p.strip() for p in re.split(r"/|｜|>", text) if p.strip()]
            return parts[-1] if parts else text
    return "未关联模块"


def _pdf_pick_home_weak_modules(report_data: Dict[str, Any], limit: int = 5) -> List[Dict[str, Any]]:
    """第一页 Top5：优先展示低于85%的模块，按掌握度从低到高排序。"""
    rows = _pdf_pick_weak_modules(report_data, limit=limit)
    if len(rows) < limit:
        extras = list(report_data.get("knowledge_section_overview") or [])
        rows = list(rows)
        seen = {str(x.get("section_path") or x.get("section_name") or x.get("module_name") or "") for x in rows}
        extras.sort(
            key=lambda x: (
                float(x.get("score_rate") or 0),
                -float(x.get("lost_score") or 0),
                -int(x.get("knowledge_count") or 0),
                str(x.get("section_path") or ""),
            )
        )
        for item in extras:
            sig = str(item.get("section_path") or item.get("section_name") or item.get("module_name") or "")
            if sig in seen:
                continue
            rows.append(item)
            seen.add(sig)
            if len(rows) >= limit:
                break
    return rows[:limit]


def _pdf_home_summary_text(report_data: Dict[str, Any]) -> Dict[str, str]:
    """第一页右侧摘要：一句话结论 + 家长速览，不展开长段诊断。"""
    overview = report_data.get("overview") or {}
    rate = float(overview.get("score_rate") or 0)
    level = _pdf_text(overview.get("level"), _stage_status(rate))
    weak = _pdf_pick_home_weak_modules(report_data, limit=4)
    weak_names = [_pdf_short_module_name(x) for x in weak if float(x.get("score_rate") or 0) < STAGE_TRAINING_THRESHOLD]
    risk_text = "、".join(weak_names[:4]) or "暂无集中薄弱模块"

    if rate >= 0.85:
        state = "基础较稳，整体达标"
        lead = "本阶段整体表现良好"
    elif rate >= 0.70:
        state = "整体基本掌握，仍需巩固"
        lead = "本阶段已具备一定基础"
    else:
        state = "基础仍需补强"
        lead = "本阶段仍存在明显补差空间"

    return {
        "conclusion": (
            f"{lead}，阶段得分率{_pdf_rate_text(rate)}，综合等级为{level}。"
            f"当前不是只看总分，而是要关注{risk_text}等模块的稳定性。"
        ),
        "state": state,
        "risk": risk_text,
        "next": "进入专项训练，具体安排见第3页。",
    }


def _pdf_draw_overall_gauge(
    c: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    rate: float,
    level: str,
    font: str,
    bold: str,
) -> None:
    """首页左侧综合得分环形图。"""
    from reportlab.lib import colors
    import math

    rate = max(0.0, min(1.0, float(rate or 0)))
    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#dbeafe", radius=8)

    cx = x + w * 0.35
    cy = y - h * 0.52
    radius = min(w * 0.24, h * 0.30)
    line_w = 10

    c.setLineWidth(line_w)
    c.setStrokeColor(colors.HexColor("#e5e7eb"))
    c.circle(cx, cy, radius, stroke=1, fill=0)

    # ReportLab 的 arc 角度按逆时针绘制；这里用分段线稳定实现顺时针进度。
    c.setStrokeColor(colors.HexColor(_pdf_rate_color(rate)))
    steps = max(18, int(120 * rate))
    prev = None
    for i in range(steps + 1):
        a = math.radians(90 - 360 * rate * i / steps)
        px = cx + radius * math.cos(a)
        py = cy + radius * math.sin(a)
        if prev is not None:
            c.line(prev[0], prev[1], px, py)
        prev = (px, py)
    c.setLineWidth(0.5)

    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 21)
    c.drawCentredString(cx, cy + 3, _pdf_rate_text(rate))
    c.setFillColor(colors.HexColor("#2563eb"))
    c.setFont(bold, 9.5)
    c.drawCentredString(cx, cy - 18, level)

    tx = x + w * 0.62
    c.setFillColor(colors.HexColor("#1d4ed8"))
    c.setFont(bold, 10)
    c.drawString(tx, y - 22, "综合学习状态")
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont(font, 7.2)
    c.drawString(tx, y - 39, "目标线：85%")
    _pdf_tiny_progress(c, tx, y - 53, w * 0.30, rate, color=_pdf_rate_color(rate))

    labels = [("60%以下", "风险"), ("60%-85%", "巩固"), ("85%以上", "良好")]
    ly = y - 72
    for k, v in labels:
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 6.7)
        c.drawString(tx, ly, k)
        c.setFillColor(colors.HexColor("#0f172a"))
        c.setFont(bold, 6.7)
        c.drawString(tx + 45, ly, v)
        ly -= 12
    c.setFillColor(colors.black)


def _pdf_draw_parent_quick_panel(
    c: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    summary: Dict[str, str],
    font: str,
    bold: str,
) -> None:
    """首页右侧一句话结论和家长速览。"""
    from reportlab.lib import colors

    _pdf_card(c, x, y, w, h, bg="#f8fafc", stroke="#e2e8f0", radius=8)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 10)
    c.drawString(x + 10, y - 18, "一句话结论")
    c.setFillColor(colors.HexColor("#334155"))
    _pdf_draw_wrapped(c, summary.get("conclusion"), x + 10, y - 35, w - 20, font, 7.7, 10.2, max_lines=4)

    box_y = y - h + 52
    item_w = (w - 28) / 3
    items = [
        ("当前状态", summary.get("state") or "-", "#eff6ff", "#1d4ed8"),
        ("主要风险", summary.get("risk") or "-", "#fff7ed", "#c2410c"),
        ("下一步", summary.get("next") or "-", "#f0fdf4", "#15803d"),
    ]
    for idx, (label, value, bg, fg) in enumerate(items):
        bx = x + 10 + idx * (item_w + 4)
        _pdf_card(c, bx, box_y, item_w, 40, bg=bg, stroke="#e5e7eb", radius=5)
        c.setFillColor(colors.HexColor(fg))
        c.setFont(bold, 6.8)
        c.drawString(bx + 6, box_y - 10, label)
        c.setFillColor(colors.HexColor("#334155"))
        _pdf_draw_wrapped(c, value, bx + 6, box_y - 23, item_w - 12, font, 6.3, 8.0, max_lines=2)
    c.setFillColor(colors.black)


def _pdf_draw_weak_modules_bar_chart(
    c: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    modules: Sequence[Dict[str, Any]],
    font: str,
    bold: str,
) -> None:
    """首页薄弱模块 Top5 横向条形图。"""
    from reportlab.lib import colors

    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#e5e7eb", radius=8)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 10.5)
    c.drawString(x + 10, y - 18, "薄弱模块 Top 5")
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont(font, 7)
    c.drawString(x + 104, y - 18, "按掌握度从低到高排序，优先处理低于85%的模块")

    if not modules:
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 8)
        c.drawString(x + 10, y - 50, "暂无低于85%的集中薄弱模块。")
        c.setFillColor(colors.black)
        return

    label_w = min(145, w * 0.35)
    bar_x = x + 10 + label_w
    bar_w = w - label_w - 66
    row_gap = 19
    start_y = y - 42
    for idx, row in enumerate(modules[:5], start=1):
        rate = max(0.0, min(1.0, float(row.get("score_rate") or row.get("rate") or 0)))
        ry = start_y - (idx - 1) * row_gap
        name = f"{idx}. {_pdf_short_module_name(row)}"
        color = _pdf_rate_color(rate)
        c.setFillColor(colors.HexColor("#0f172a"))
        _pdf_draw_wrapped(c, name, x + 10, ry + 3, label_w - 8, font, 7.0, 8.2, max_lines=1)
        c.setFillColor(colors.HexColor("#e5e7eb"))
        c.roundRect(bar_x, ry - 3, bar_w, 7, 3.5, stroke=0, fill=1)
        c.setFillColor(colors.HexColor(color))
        c.roundRect(bar_x, ry - 3, max(4, bar_w * rate), 7, 3.5, stroke=0, fill=1)
        c.setFillColor(colors.HexColor(color))
        c.setFont(bold, 7.2)
        c.drawRightString(x + w - 12, ry - 1, _pdf_rate_text(rate))

    # 目标线 85%
    line_x = bar_x + bar_w * STAGE_TRAINING_THRESHOLD
    c.setStrokeColor(colors.HexColor("#94a3b8"))
    c.setDash(2, 2)
    c.line(line_x, start_y + 8, line_x, start_y - row_gap * 4 - 8)
    c.setDash()
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont(font, 6.5)
    c.drawCentredString(line_x, start_y - row_gap * 4 - 18, "85%目标线")
    c.setFillColor(colors.black)


def _pdf_draw_question_type_chart(
    c: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    stats: Sequence[Dict[str, Any]],
    font: str,
    bold: str,
) -> None:
    """首页题型/能力表现图。"""
    from reportlab.lib import colors

    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#e5e7eb", radius=8)
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 10.5)
    c.drawString(x + 10, y - 18, "题型表现")
    c.setFillColor(colors.HexColor("#64748b"))
    c.setFont(font, 7)
    c.drawString(x + 78, y - 18, "用于判断基础题、填空题和综合题的稳定性")

    rows = list(stats or [])[:4]
    if not rows:
        rows = [{"question_type": "暂无数据", "question_count": 0, "score_rate": 0}]

    gap = 8
    count = min(len(rows), 4)
    item_w = (w - 20 - gap * (count - 1)) / count
    top = y - 36
    for idx, row in enumerate(rows[:count]):
        rx = x + 10 + idx * (item_w + gap)
        rate = max(0.0, min(1.0, float(row.get("score_rate") or 0)))
        color = _pdf_rate_color(rate)
        _pdf_card(c, rx, top, item_w, h - 48, bg="#f8fafc", stroke="#e2e8f0", radius=5)
        c.setFillColor(colors.HexColor("#111827"))
        c.setFont(bold, 8.2)
        c.drawString(rx + 7, top - 13, _pdf_text(row.get("question_type"), "其他"))
        c.setFillColor(colors.HexColor(color))
        c.setFont(bold, 13)
        c.drawString(rx + 7, top - 31, _pdf_rate_text(rate))
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 6.6)
        c.drawString(rx + 7, top - 45, f"题数 {row.get('question_count') or 0}")
        _pdf_tiny_progress(c, rx + 7, top - 58, item_w - 14, rate, color=color)
    c.setFillColor(colors.black)



def _pdf_draw_chip(c: Any, text: str, x: float, y: float, font_name: str, font_size: float, bg: str, fg: str) -> float:
    from reportlab.lib import colors

    text = _pdf_clean_text(text)
    tw = _pdf_string_width(text, font_name, font_size)
    w = tw + 10
    c.setFillColor(colors.HexColor(bg))
    c.setStrokeColor(colors.HexColor(fg))
    c.setLineWidth(0.3)
    c.roundRect(x, y - 12, w, 13, 4, stroke=1, fill=1)
    c.setFillColor(colors.HexColor(fg))
    c.setFont(font_name, font_size)
    c.drawString(x + 5, y - 9, text)
    c.setFillColor(colors.black)
    return x + w + 5


def _pdf_draw_type_strip(c: Any, x: float, y: float, w: float, stats: Sequence[Dict[str, Any]], font: str, bold: str) -> float:
    from reportlab.lib import colors

    if not stats:
        stats = [{"question_type": "暂无数据", "question_count": 0, "score_rate": 0, "status": "-"}]
    gap = 7
    count = min(len(stats), 3)
    item_w = (w - gap * (count - 1)) / count
    h = 42
    for idx, row in enumerate(stats[:count]):
        rx = x + idx * (item_w + gap)
        rate = float(row.get("score_rate") or 0)
        color = "#16a34a" if rate >= 0.85 else ("#f59e0b" if rate >= 0.60 else "#ef4444")
        _pdf_card(c, rx, y, item_w, h, bg="#ffffff", stroke="#e5e7eb", radius=5)
        c.setFillColor(colors.HexColor("#111827"))
        c.setFont(bold, 9)
        c.drawString(rx + 7, y - 13, _pdf_text(row.get("question_type"), "其他"))
        c.setFont(font, 7)
        c.setFillColor(colors.HexColor("#64748b"))
        c.drawString(rx + 7, y - 27, f"题数 {row.get('question_count') or 0}")
        c.setFillColor(colors.HexColor("#111827"))
        c.setFont(font, 8)
        c.drawRightString(rx + item_w - 7, y - 13, _pdf_rate_text(rate))
        _pdf_tiny_progress(c, rx + 7, y - 34, item_w - 14, rate, color=color)
    c.setFillColor(colors.black)
    return y - h - 10



def _pdf_draw_module_item(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str, rank: int) -> float:
    from reportlab.lib import colors

    rate = float(item.get("score_rate") or item.get("rate") or 0)
    title = f"{rank}. {_pdf_text(item.get('section_path') or item.get('module') or item.get('section_name'), '未关联模块')}"
    body = f"题数 {item.get('question_count') or '-'}｜掌握度 {_pdf_rate_text(rate)}｜{_pdf_problem_level(rate)}｜{_pdf_level_action(rate)}"
    title_h = _pdf_text_height(title, w - 14, bold, 7.2, 8.6, max_lines=None)
    body_h = _pdf_text_height(body, w - 14, font, 6.8, 8.0, max_lines=None)
    h = max(44, 18 + title_h + body_h + 12)
    _pdf_card(c, x, y, w, h, bg="#fff7ed" if rate < 0.75 else "#fffbeb", stroke="#fed7aa")
    c.setFillColor(colors.HexColor("#9a3412"))
    _pdf_draw_wrapped(c, title, x + 7, y - 11, w - 14, bold, 7.2, 8.6, max_lines=None)
    c.setFillColor(colors.HexColor("#111827"))
    _pdf_draw_wrapped(c, body, x + 7, y - 13 - title_h, w - 14, font, 6.8, 8.0, max_lines=None)
    _pdf_tiny_progress(c, x + 7, y - h + 9, w - 14, rate, color="#f97316" if rate < 0.75 else "#f59e0b")
    c.setFillColor(colors.black)
    return y - h - 5



def _pdf_draw_kp_item(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str, rank: int) -> float:
    from reportlab.lib import colors

    rate = float(item.get("score_rate") or 0)
    title = f"{rank}. {_pdf_text(item.get('knowledge_name'), '未命名知识点')}"
    source = _pdf_text(item.get("section_path") or item.get("full_path") or "未关联章节")
    qnos = _pdf_join_question_nos(item.get("question_nos"), limit=3)
    body = f"来源：{source}｜掌握度 {_pdf_rate_text(rate)}｜题目：{qnos}"
    title_h = _pdf_text_height(title, w - 12, bold, 7.2, 8.5, max_lines=None)
    body_h = _pdf_text_height(body, w - 12, font, 6.2, 7.4, max_lines=None)
    h = max(42, 17 + title_h + body_h + 8)
    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#e5e7eb")
    c.setFillColor(colors.HexColor("#111827"))
    _pdf_draw_wrapped(c, title, x + 6, y - 10, w - 12, bold, 7.2, 8.5, max_lines=None)
    c.setFillColor(colors.HexColor("#64748b"))
    _pdf_draw_wrapped(c, body, x + 6, y - 12 - title_h, w - 12, font, 6.2, 7.4, max_lines=None)
    c.setFillColor(colors.black)
    return y - h - 4




def _pdf_draw_module_item_fixed(
    c: Any,
    item: Optional[Dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    font: str,
    bold: str,
    rank: int,
) -> None:
    """第二页固定高度薄弱模块卡片，用于和右侧知识点逐行对齐。"""
    from reportlab.lib import colors

    item = item or {}
    rate = float(item.get("score_rate") or item.get("rate") or 0)
    title = f"{rank}. {_pdf_text(item.get('section_path') or item.get('module') or item.get('section_name'), '暂无薄弱模块')}"
    q_count = item.get("question_count") or item.get("题量") or "-"
    k_count = item.get("knowledge_count") or item.get("knowledge_num") or "-"
    lost = item.get("lost_score") or item.get("lost") or item.get("失分") or "-"
    body = f"涉及{k_count}个知识点  题量{q_count}  失分{_pdf_num_text(lost)}"
    bg = "#fff7ed" if rate < 0.75 else "#fffbeb"
    _pdf_card(c, x, y, w, h, bg=bg, stroke="#fed7aa", radius=4)
    c.setFillColor(colors.HexColor("#9a3412"))
    _pdf_draw_wrapped(c, title, x + 7, y - 10, w - 54, bold, 6.7, 8.0, max_lines=2)
    c.setFillColor(colors.HexColor("#c2410c"))
    c.setFont(bold, 6.9)
    c.drawRightString(x + w - 8, y - 11, _pdf_rate_text(rate))
    c.setFillColor(colors.HexColor("#111827"))
    _pdf_draw_wrapped(c, body, x + 7, y - 30, w - 14, font, 6.2, 7.2, max_lines=1)
    _pdf_tiny_progress(c, x + 7, y - h + 8, w - 14, rate, color="#f97316" if rate < 0.75 else "#f59e0b")
    c.setFillColor(colors.black)


def _pdf_draw_kp_item_fixed(
    c: Any,
    item: Optional[Dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    font: str,
    bold: str,
    rank: int,
) -> None:
    """第二页固定高度薄弱知识点卡片，用于和左侧模块逐行对齐。"""
    from reportlab.lib import colors

    item = item or {}
    rate = float(item.get("score_rate") or 0)
    title = f"{rank}. {_pdf_text(item.get('knowledge_name'), '暂无薄弱知识点')}"
    source = _pdf_text(item.get("section_path") or item.get("full_path") or "未关联章节")
    qnos = _pdf_join_question_nos(item.get("question_nos"), limit=4)
    q_count = item.get("question_count") or item.get("题量") or "-"
    body = f"掌握度 {_pdf_rate_text(rate)}  题量{q_count}  题目 {qnos}"
    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#dbeafe", radius=4)
    c.setFillColor(colors.HexColor("#1e3a8a"))
    _pdf_draw_wrapped(c, title, x + 7, y - 10, w - 14, bold, 6.7, 8.0, max_lines=2)
    c.setFillColor(colors.HexColor("#334155"))
    _pdf_draw_wrapped(c, source, x + 7, y - 28, w - 14, font, 5.8, 6.9, max_lines=1)
    c.setFillColor(colors.HexColor("#111827"))
    _pdf_draw_wrapped(c, body, x + 7, y - 40, w - 14, font, 5.9, 7.0, max_lines=1)
    _pdf_tiny_progress(c, x + 7, y - h + 8, w - 14, rate, color=_pdf_rate_color(rate))
    c.setFillColor(colors.black)

def _pdf_draw_lost_row(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str) -> float:
    from reportlab.lib import colors

    h = 22
    _pdf_card(c, x, y, w, h, bg="#ffffff", stroke="#e5e7eb", radius=3)
    qno = f"第{item.get('question_no') or '-'}题"
    qtype = _pdf_text(item.get("question_type"), "其他")
    score = f"{_pdf_num_text(item.get('score'))}/{_pdf_num_text(item.get('total_score'))}"
    lost = _pdf_num_text(item.get("lost_score"))
    kps = "、".join((item.get("knowledge_names") or [])[:3]) or "-"
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont(bold, 7.5)
    c.drawString(x + 6, y - 14, qno)
    c.setFont(font, 7)
    c.drawString(x + 50, y - 14, qtype)
    c.drawString(x + 95, y - 14, score)
    c.setFillColor(colors.HexColor("#dc2626"))
    c.drawString(x + 145, y - 14, f"失{lost}")
    c.setFillColor(colors.HexColor("#374151"))
    _pdf_draw_wrapped(c, kps, x + 182, y - 9, w - 188, font, 6.8, 8, max_lines=1)
    c.setFillColor(colors.black)
    return y - h - 4



def _pdf_draw_plan_module(c: Any, item: Dict[str, Any], x: float, y: float, w: float, font: str, bold: str) -> float:
    from reportlab.lib import colors

    rate = float(item.get("rate") or item.get("score_rate") or 0)
    title = f"{item.get('rank') or '-'}. {_pdf_text(item.get('module') or item.get('module_path'), '未关联模块')}"
    body = f"掌握度 {_pdf_rate_text(rate)}｜建议 {item.get('days') or '-'}天｜{item.get('daily') or '针对训练'}｜完成标准：{item.get('finish') or '回测达标'}"
    title_h = _pdf_text_height(title, w - 12, bold, 7.2, 8.5, max_lines=None)
    body_h = _pdf_text_height(body, w - 12, font, 6.7, 8.0, max_lines=None)
    h = max(38, 17 + title_h + body_h + 8)
    _pdf_card(c, x, y, w, h, bg="#f8fafc", stroke="#e2e8f0", radius=5)
    c.setFillColor(colors.HexColor("#111827"))
    _pdf_draw_wrapped(c, title, x + 6, y - 10, w - 12, bold, 7.2, 8.5, max_lines=None)
    c.setFillColor(colors.HexColor("#475569"))
    _pdf_draw_wrapped(c, body, x + 6, y - 12 - title_h, w - 12, font, 6.7, 8.0, max_lines=None)
    c.setFillColor(colors.black)
    return y - h - 5


def _pdf_full_remedial_plan(remedial_plan: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """兼容完整补差训练接口返回结构：{created_books, plan, message}。"""
    if not remedial_plan:
        return {}
    if isinstance(remedial_plan.get("plan"), dict):
        return dict(remedial_plan.get("plan") or {})
    return dict(remedial_plan or {})


def _pdf_compact_qid(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "-"
    # qid 很长时会挤压表格，PDF 中保留后 8 位用于识别。
    return text if len(text) <= 10 else text[-10:]


def _pdf_join_unique(values: Sequence[Any], limit: int = 6) -> str:
    out: List[str] = []
    seen = set()
    for value in values:
        text = _pdf_clean_text(value)
        if not text or text in seen:
            continue
        out.append(text)
        seen.add(text)
        if len(out) >= limit:
            break
    if not out:
        return "-"
    suffix = "等" if len([v for v in values if _pdf_clean_text(v)]) > limit else ""
    return "、".join(out) + suffix


def _pdf_question_type_brief(selected: Sequence[Dict[str, Any]]) -> str:
    counts: Dict[str, int] = {}
    for item in selected:
        label = _pdf_text(item.get("question_type") or item.get("raw_question_type"), "其他")
        counts[label] = counts.get(label, 0) + 1
    if not counts:
        return "-"
    parts = [f"{k}{v}题" for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
    return "、".join(parts)


def _pdf_extract_question_knowledge(item: Dict[str, Any], limit: int = 4) -> List[str]:
    """从完整补差训练选题项中提取知识点名称，兼容不同字段命名。"""
    values: List[Any] = []
    for key in (
        "weak_knowledge_names",
        "knowledge_names",
        "matched_knowledge_names",
        "target_knowledge_names",
        "tag_names",
        "knowledge_points",
        "knowledge_list",
        "knowledges",
    ):
        raw = item.get(key)
        if isinstance(raw, (list, tuple)):
            for x in raw:
                if isinstance(x, dict):
                    values.append(x.get("knowledge_name") or x.get("name") or x.get("label") or x.get("title"))
                else:
                    values.append(x)
        elif isinstance(raw, dict):
            values.append(raw.get("knowledge_name") or raw.get("name") or raw.get("label") or raw.get("title"))
        elif raw:
            values.append(raw)
    for key in ("knowledge_name", "weak_knowledge_name", "tag_name"):
        if item.get(key):
            values.append(item.get(key))

    out: List[str] = []
    seen = set()
    for value in values:
        text = _pdf_clean_text(value)
        if not text or text in seen:
            continue
        out.append(text)
        seen.add(text)
        if len(out) >= limit:
            break
    return out


def _pdf_question_no_text(item: Dict[str, Any], idx: int) -> str:
    """第三页只展示当前补差训练卷内题号。

    这里不能使用题库原始 question_no，因为用户要看到的是这套训练卷中的 1-19 题。
    因此直接使用 selected_questions 的排列顺序作为题号。
    """
    return str(idx)


def _pdf_extract_question_modules(item: Dict[str, Any]) -> List[str]:
    """从完整补差训练选题项中提取该题涉及的所有训练模块。

    正常情况下完整补差 preview 的每道题只有 module_name/module_path；如果后续接口
    返回 module_names、module_paths 或 sections，也会在这里全部兼容。
    """
    raw_values: List[Any] = []

    # 兼容可能的一题多模块字段。
    for key in (
        "module_names",
        "module_paths",
        "section_names",
        "section_paths",
        "knowledge_sections",
        "weak_modules",
    ):
        value = item.get(key)
        if isinstance(value, (list, tuple)):
            raw_values.extend(value)
        elif value:
            raw_values.append(value)

    # 当前完整补差 preview 主要使用这些单模块字段。
    raw_values.extend([
        item.get("module_name"),
        item.get("module_path"),
        item.get("section_path"),
        item.get("section_name"),
        item.get("chapter_name"),
        item.get("knowledge_section"),
        item.get("weak_module"),
    ])

    out: List[str] = []
    seen = set()
    for value in raw_values:
        text = _pdf_clean_text(value)
        if not text:
            continue
        # 路径太长时保留最后一级，更适合 PDF 第三页。
        parts = [x.strip() for x in re.split(r"[/｜＞>]+", text) if x.strip()]
        name = parts[-1] if parts else text
        if name and name not in seen:
            out.append(name)
            seen.add(name)

    if out:
        return out

    kps = _pdf_extract_question_knowledge(item, limit=1)
    return kps if kps else ["未关联模块"]


def _pdf_extract_question_module(item: Dict[str, Any]) -> str:
    """兼容旧调用：返回第一个训练模块。"""
    modules = _pdf_extract_question_modules(item)
    return modules[0] if modules else "未关联模块"


def _pdf_group_questions_by_module(selected: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按模块聚合训练卷内题号：模块名称（1 2 3）。

    题号始终使用当前训练卷中的排列序号 1-19，不使用题库原始 question_no，
    并且一题如果涉及多个模块，会同时挂到多个模块下。
    """
    groups: List[Dict[str, Any]] = []
    index_by_name: Dict[str, int] = {}
    for idx, item in enumerate(selected, start=1):
        qno = _pdf_question_no_text(item, idx)
        for module in _pdf_extract_question_modules(item):
            if module not in index_by_name:
                index_by_name[module] = len(groups)
                groups.append({"module": module, "question_numbers": []})
            arr = groups[index_by_name[module]]["question_numbers"]
            if qno not in arr:
                arr.append(qno)
    return groups


def _pdf_module_question_line(module: str, qnos: Sequence[str]) -> str:
    """第三页模块行：模块名（1 2 3）。题号之间用空格，不写 qid。"""
    q_text = " ".join([str(x).replace("第", "").replace("题", "").strip() for x in qnos if str(x).strip()]) or "-"
    return f"{module}（{q_text}）"


def _pdf_build_seven_day_training_rows(training_plan: Dict[str, Any], report_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把完整补差训练的 papers 转为第三页七天逐行计划。

    第三页只展示每日训练模块与当前训练卷内题号，例如：
    5.3导数在研究函数中的应用（1 2 3）。
    不展示 qid，不使用题库原始题号。
    """
    plan = _pdf_full_remedial_plan(training_plan)
    papers = list(plan.get("papers") or [])
    modules = list(plan.get("modules") or [])
    fallback_modules = _pdf_pick_home_weak_modules(report_data, limit=7)

    rows: List[Dict[str, Any]] = []
    for day in range(1, 8):
        paper = papers[day - 1] if day - 1 < len(papers) else {}
        selected = list(
            paper.get("selected_questions")
            or paper.get("questions")
            or paper.get("items")
            or []
        )
        title = paper.get("title") or paper.get("paper_name") or f"第{day}天补差训练"
        q_count = int(paper.get("question_count") or len(selected) or 0)

        grouped = _pdf_group_questions_by_module(selected)

        # 如果完整补差 preview 暂时没返回逐题模块，也要给出当日训练模块。
        if not grouped:
            module_text = ""
            if day - 1 < len(modules):
                module_text = _pdf_clean_text(modules[day - 1].get("section_path") or modules[day - 1].get("section_name") or modules[day - 1].get("module_name"))
            if not module_text and day - 1 < len(fallback_modules):
                module_text = _pdf_clean_text(fallback_modules[day - 1].get("section_path") or fallback_modules[day - 1].get("section_name") or fallback_modules[day - 1].get("module_name"))
            module_text = module_text or "薄弱模块专项训练"
            if q_count:
                qnos = [str(i) for i in range(1, q_count + 1)]
                grouped = [{"module": module_text, "question_numbers": qnos}]
            else:
                grouped = [{"module": module_text, "question_numbers": []}]

        # 完整展示 1-19 题涉及的所有模块，不再限制 15 个，也不再写“其他模块见学生端”。
        module_lines = [
            _pdf_module_question_line(g.get("module") or "未关联模块", g.get("question_numbers") or [])
            for g in grouped
        ]
        module_text = "；".join(module_lines) if module_lines else "-"

        if day == 7:
            target = "综合回测：检查前6天薄弱模块是否接近或达到85%目标线。"
        elif selected:
            target = f"完成{q_count}题；按模块整理错因。"
        else:
            target = "围绕薄弱模块复盘错题，等待题库补充后再生成训练。"

        rows.append({
            "day": f"第{day}天",
            "title": title,
            "question_count": q_count,
            "module_lines": module_lines,
            "module_text": module_text,
            "target": target,
        })
    return rows


def _pdf_draw_seven_day_plan_table(
    c: Any,
    rows: Sequence[Dict[str, Any]],
    x: float,
    y: float,
    w: float,
    font: str,
    bold: str,
) -> float:
    """第三页：七天训练计划横向逐行排列；展示 1-19 题涉及的所有模块。"""
    from reportlab.lib import colors

    # A4 竖版可用宽度约 510pt。目标列保留足够宽度，模块列横向换行显示。
    col_day = 38
    col_task = 66
    col_target = 116
    col_modules = w - col_day - col_task - col_target
    cols = [col_day, col_task, col_modules, col_target]
    headers = ["天数", "训练名称", "练习模块与题号", "目标"]
    header_h = 18
    row_h = 74

    c.setFillColor(colors.HexColor("#eff6ff"))
    c.setStrokeColor(colors.HexColor("#bfdbfe"))
    c.roundRect(x, y - header_h, w, header_h, 5, stroke=1, fill=1)
    cx = x
    c.setFillColor(colors.HexColor("#1d4ed8"))
    c.setFont(bold, 7.4)
    for idx, head in enumerate(headers):
        c.drawString(cx + 5, y - 13, head)
        cx += cols[idx]

    y -= header_h + 4
    for ridx, row in enumerate(rows[:7]):
        bg = "#ffffff" if ridx % 2 == 0 else "#f8fafc"
        _pdf_card(c, x, y, w, row_h, bg=bg, stroke="#e5e7eb", radius=4)
        cx = x

        c.setFillColor(colors.HexColor("#2563eb"))
        c.setFont(bold, 8.2)
        c.drawString(cx + 5, y - 15, str(row.get("day") or "-"))
        cx += col_day

        c.setFillColor(colors.HexColor("#111827"))
        _pdf_draw_wrapped(c, row.get("title"), cx + 5, y - 12, col_task - 10, bold, 6.0, 7.0, max_lines=3)
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 5.8)
        c.drawString(cx + 5, y - 40, f"题量：{row.get('question_count') or 0}题")
        cx += col_task

        # 横向逐行显示：模块A（1 2 3）；模块B（4 5）……
        # 完整展示 1-19 题涉及的所有模块，不写 qid，不写“第1题”。
        c.setFillColor(colors.HexColor("#334155"))
        module_text = row.get("module_text") or "；".join(row.get("module_lines") or []) or "-"
        _pdf_draw_wrapped(c, module_text, cx + 5, y - 9, col_modules - 10, font, 4.65, 5.25, max_lines=11)
        cx += col_modules

        c.setFillColor(colors.HexColor("#334155"))
        _pdf_draw_wrapped(c, row.get("target"), cx + 5, y - 12, col_target - 10, font, 6.0, 7.2, max_lines=6)
        y -= row_h + 4

    c.setFillColor(colors.black)
    return y


def _generate_stage_report_pdf(report_data: Dict[str, Any], remedial_plan: Optional[Dict[str, Any]] = None, advanced_plan: Optional[Dict[str, Any]] = None) -> BytesIO:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    font, bold = _pdf_register_font()
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin_x = 15 * mm
    top_y = height - 24 * mm
    bottom_y = 15 * mm

    overview = report_data.get("overview") or {}
    subject_name = _pdf_text(report_data.get("subject_name"), "当前学科")
    student_id = _pdf_text(report_data.get("student_id"))
    date_range_label = _pdf_text((report_data.get("date_range") or {}).get("label"), "全部累计数据")
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M")
    question_type_stats = report_data.get("question_type_stats") or []
    weak_modules = _pdf_pick_weak_modules(report_data, limit=6)
    weak_points = list(report_data.get("weak_knowledge_points") or [])[:8]
    lost_questions = list(report_data.get("lost_questions") or [])[:5]
    training_plan = remedial_plan or _pdf_build_training_plan(report_data)

    # ---------------- Page 1 ----------------
    _pdf_draw_header(c, "家长速览：阶段学习总览", 1, font, width, height)
    y = top_y
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 18)
    c.drawString(margin_x, y, "AI阶段学习报告｜家长速览")
    y -= 17
    c.setFont(font, 8.5)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(margin_x, y, f"学生ID：{student_id} | 学科：{subject_name} | 范围：{date_range_label} | 生成时间：{now_text}")
    c.setFillColor(colors.black)
    y -= 20

    # 第一行：4个核心指标卡片
    card_w = (width - margin_x * 2 - 18) / 4
    card_h = 38
    score_text = f"{_pdf_num_text(overview.get('score'))} / {_pdf_num_text(overview.get('total_score'))}"
    metrics = [
        ("完成题量", _pdf_num_text(overview.get("question_count"))),
        ("阶段得分率", _pdf_rate_text(overview.get("score_rate"))),
        ("累计得分", score_text),
        ("综合等级", _pdf_text(overview.get("level"))),
    ]
    for idx, (label, value) in enumerate(metrics):
        _pdf_metric_card(c, margin_x + idx * (card_w + 6), y, card_w, card_h, label, value, font, bold)
    y -= card_h + 14

    # 第二行：左侧环形图 / 仪表盘，右侧一句话结论 + 家长速览
    row2_h = 128
    gap = 10
    left_w = (width - margin_x * 2 - gap) * 0.44
    right_w = (width - margin_x * 2 - gap) - left_w
    rate = float(overview.get("score_rate") or 0)
    level = _pdf_text(overview.get("level"), _stage_status(rate))
    _pdf_draw_overall_gauge(c, margin_x, y, left_w, row2_h, rate, level, font, bold)
    _pdf_draw_parent_quick_panel(
        c,
        margin_x + left_w + gap,
        y,
        right_w,
        row2_h,
        _pdf_home_summary_text(report_data),
        font,
        bold,
    )
    y -= row2_h + 12

    # 第三行：薄弱模块 Top 5 横向条形图
    row3_h = 136
    home_weak_modules = _pdf_pick_home_weak_modules(report_data, limit=5)
    _pdf_draw_weak_modules_bar_chart(c, margin_x, y, width - margin_x * 2, row3_h, home_weak_modules, font, bold)
    y -= row3_h + 12

    # 第四行：题型表现 / 能力表现图
    row4_h = 98
    _pdf_draw_question_type_chart(c, margin_x, y, width - margin_x * 2, row4_h, question_type_stats, font, bold)

    c.showPage()

    # ---------------- Page 2 ----------------
    # 保留“薄弱项明细”页：左侧薄弱模块 Top 10，右侧薄弱知识点 Top 10。
    # 该页用于老师和家长查看具体问题，不做失分题型分析和典型错题长文展开。
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont(bold, 7.5)
    c.drawString(margin_x, height - 14 * mm, "WEAKNESS DETAILS")
    c.setFillColor(colors.HexColor("#2563eb"))
    c.setFont(bold, 17)
    c.drawString(margin_x, height - 23 * mm, "第2页：薄弱项明细")
    c.setFillColor(colors.HexColor("#111827"))
    c.setFont(font, 6.8)
    c.drawRightString(width - margin_x, height - 23 * mm, "直接使用知识图谱掌握度，按从低到高排序，最多展示10项。")
    c.setStrokeColor(colors.HexColor("#dbeafe"))
    c.setLineWidth(0.8)
    c.line(margin_x, height - 27 * mm, width - margin_x, height - 27 * mm)

    y = height - 35 * mm
    col_gap = 8
    col_w = (width - margin_x * 2 - col_gap) / 2
    left_x = margin_x
    right_x = margin_x + col_w + col_gap

    c.setFillColor(colors.HexColor("#1d4ed8"))
    c.setFont(bold, 10)
    c.drawString(left_x, y, "1 薄弱模块（最多10项）")
    c.drawString(right_x, y, "2 薄弱知识点（最多10项）")
    item_top_y = y - 10

    module_rows = _pdf_pick_weak_modules(report_data, limit=10)
    kp_rows = list(
        report_data.get("weak_knowledge_top10")
        or report_data.get("weak_knowledge_points")
        or []
    )[:10]

    if not module_rows:
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 7.2)
        c.drawString(left_x, item_top_y - 18, "暂无低于85%的薄弱模块。")
    if not kp_rows:
        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont(font, 7.2)
        c.drawString(right_x, item_top_y - 18, "暂无低于85%的薄弱知识点。")

    # 只绘制真实薄弱项，不再用已掌握模块或“暂无”占位凑满十行。
    row_gap = 4
    available_h = item_top_y - bottom_y - 2
    row_count = max(len(module_rows), len(kp_rows), 1)
    row_h = (available_h - row_gap * max(row_count - 1, 0)) / row_count
    row_h = max(42, min(58, row_h))
    for idx in range(row_count):
        row_y = item_top_y - idx * (row_h + row_gap)
        module_item = module_rows[idx] if idx < len(module_rows) else None
        kp_item = kp_rows[idx] if idx < len(kp_rows) else None
        if module_item:
            _pdf_draw_module_item_fixed(c, module_item, left_x, row_y, col_w, row_h, font, bold, idx + 1)
        if kp_item:
            _pdf_draw_kp_item_fixed(c, kp_item, right_x, row_y, col_w, row_h, font, bold, idx + 1)

    c.showPage()

    # ---------------- Page 3 ----------------
    _pdf_draw_header(c, "七天补差训练计划", 3, font, width, height)
    y = top_y
    full_plan = _pdf_full_remedial_plan(training_plan)
    papers = list(full_plan.get("papers") or [])
    selected_count = int(full_plan.get("selected_count") or sum(int(p.get("question_count") or 0) for p in papers) or 0)
    paper_format = full_plan.get("paper_format") or {}
    format_brief = paper_format.get("brief") or full_plan.get("region_label") or "按当前题库结构生成"

    y = _pdf_section_label(c, "1. 七天训练总览", margin_x, y, bold)
    _pdf_card(c, margin_x, y, width - margin_x * 2, 44, bg="#eff6ff", stroke="#bfdbfe")
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont(bold, 9.2)
    c.drawString(margin_x + 10, y - 14, "调用完整补差训练逻辑生成真实训练题，不再使用简易计划。")
    c.setFont(font, 7.4)
    c.setFillColor(colors.HexColor("#334155"))
    c.drawString(margin_x + 10, y - 30, f"计划天数：7天 | 已选题量：{selected_count}题 | 卷型：{format_brief} | 目标线：85%")
    y -= 56

    y = _pdf_section_label(c, "2. 每日安排", margin_x, y, bold)
    c.setFont(font, 7.2)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(margin_x, y, "每一行对应一天训练：只展示练习模块和试卷内题号，例如“导数应用（1 2 3）”，不展示 qid。")
    c.setFillColor(colors.black)
    y -= 12

    seven_day_rows = _pdf_build_seven_day_training_rows(training_plan, report_data)
    y = _pdf_draw_seven_day_plan_table(c, seven_day_rows, margin_x, y, width - margin_x * 2, font, bold)

    if y > bottom_y + 18:
        c.setFont(font, 6.8)
        c.setFillColor(colors.HexColor("#64748b"))
        c.drawString(margin_x, bottom_y + 4, "说明：题号为当天补差训练卷内题号，不展示 qid；完整题面请在学生端对应练习本中查看。")
        c.setFillColor(colors.black)

    c.save()
    buffer.seek(0)
    return buffer



def generate_stage_report_pdf(report_data: Dict[str, Any], remedial_plan: Optional[Dict[str, Any]] = None, advanced_plan: Optional[Dict[str, Any]] = None) -> BytesIO:
    """生成三页阶段学情诊断报告 PDF。"""
    return _generate_stage_report_pdf(report_data, remedial_plan=remedial_plan, advanced_plan=advanced_plan)
