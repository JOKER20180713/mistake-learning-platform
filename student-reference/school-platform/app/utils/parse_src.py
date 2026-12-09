from pathlib import PurePath, PureWindowsPath
import re

SUBJECT_WORDS = ["数学","语文","英语","物理","化学","生物","历史","地理","政治"]
SUBJECT_RE = re.compile("|".join(map(re.escape, SUBJECT_WORDS)))

def parse_source_and_subject(src_path: str) -> tuple[str, str]:
    """
    输入示例：
      D:\\KeyiHaocheng\\jiaxiaogoutong-flask\\xxx数学试卷\\out\\fixed.json
    返回：(来源, 学科) = ("xxx数学试卷", "数学")
    """
    # 兼容 Win 路径：优先按 Windows 规则解析；失败再按通用
    try:
        p = PureWindowsPath(src_path)
    except Exception:
        p = PurePath(src_path)

    # fixed.json 的上两级通常为 ".../<考试包目录>/out/fixed.json>"
    parts = list(p.parts)
    # 找到 'out' 的上一级作为来源
    source = ""
    if "out" in [x.lower() for x in parts]:
        try:
            i = [x.lower() for x in parts].index("out")
            source = parts[i-1] if i-1 >= 0 else ""
        except Exception:
            pass
    if not source:
        # 兜底：去掉文件名后的最后一个目录名
        source = p.parent.name

    # 学科：优先在来源里匹配关键词，否则空
    m = SUBJECT_RE.search(source)
    subject = m.group(0) if m else ""

    return source, subject or ""