# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlparse

from flask import current_app

from app.db import get_request_db_connection, get_request_sqlite_path
from app.postgres_db import postgres_enabled

PROJ_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = PROJ_ROOT.parent

def _default_real_paper_root() -> Path:
    candidates = [
        WORKSPACE_ROOT / "学校试卷",
        WORKSPACE_ROOT / "11_数学",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]

REAL_PAPER_ROOT = Path(os.getenv("REAL_PAPER_ROOT") or _default_real_paper_root()).resolve()
REAL_PAPER_ASSET_BASE_URL = (os.getenv("REAL_PAPER_ASSET_BASE_URL") or "").rstrip("/")
REAL_PAPER_ASSET_PREFIX = (os.getenv("REAL_PAPER_ASSET_PREFIX") or "High-School-Exam-Paper-Database").strip("/")

# 答案图片显示降噪配置。只处理答案资源目录下的图片；题干图片、公式图片不受影响。
ANSWER_IMAGE_DENOISE_ENABLED = (os.getenv("ANSWER_IMAGE_DENOISE_ENABLED") or "1").strip() != "0"
ANSWER_IMAGE_DENOISE_THRESHOLD = 238
ANSWER_IMAGE_COLOR_DELTA_THRESHOLD = 25
ANSWER_IMAGE_REMOTE_FETCH_TIMEOUT = float(os.getenv("ANSWER_IMAGE_REMOTE_FETCH_TIMEOUT", "8"))
ANSWER_IMAGE_REMOTE_MAX_BYTES = int(os.getenv("ANSWER_IMAGE_REMOTE_MAX_BYTES", str(12 * 1024 * 1024)))

_CACHE: Dict[str, Any] = {"built_at": 0.0, "papers": []}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = max(30.0, float(os.getenv("REAL_PAPER_CACHE_TTL_SECONDS", "300")))

PROVINCES = [
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "上海",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "广西", "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西",
    "甘肃", "青海", "宁夏", "新疆", "全国",
]

EXAM_TYPES = [
    "期中", "期末", "月考", "联考", "质检", "质量检测", "素养测评", "学情检测",
    "开学测试", "分班考试", "阶段检测", "过程性诊断", "过程性评价", "模拟",
]


def _read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None

def _db_path() -> Path:
    return get_request_sqlite_path()


def _db_connect():
    if postgres_enabled():
        return get_request_db_connection(row_factory=True)
    conn = sqlite3.connect(str(_db_path()))
    conn.row_factory = sqlite3.Row
    return conn

def _source_paper_id(paper_id: str) -> str:
    parts = str(paper_id or "").split("::")
    return parts[1] if len(parts) >= 2 else parts[0]

def _real_paper_asset_folder_rel(raw_json_path: str = "", resolved_json_path: Path | None = None, subject_name: str = "") -> str:
    """
    返回静态服务器里的试卷目录，例如：
    11_数学/paper_110__xxx

    静态服务器根目录是 High-School-Exam-Paper-Database，
    所以这里必须保留 11_数学 这一层。
    """
    def from_text(value: str) -> str:
        value = str(value or "").replace("\\", "/").strip()
        if not value:
            return ""
        value = value.split("?", 1)[0].split("#", 1)[0]
        parts = [x for x in value.split("/") if x and x not in {".", ".."}]
        if not parts:
            return ""
        for i, seg in enumerate(parts):
            if seg == "High-School-Exam-Paper-Database" and i + 1 < len(parts):
                parts = parts[i + 1:]
                break
        start = None
        for i, seg in enumerate(parts):
            if re.match(r"^\d{1,2}_.+", seg):
                start = i
                break
        if start is not None:
            parts = parts[start:]
        if parts and parts[-1].lower().endswith(".json"):
            parts = parts[:-1]
        if parts and parts[0].startswith("paper_"):
            subj = str(subject_name or "")
            if "数学" in subj or not subj:
                parts = ["11_数学", *parts]
        return "/".join(parts)

    rel = from_text(raw_json_path)
    if rel:
        return rel
    if resolved_json_path is not None:
        try:
            rel = from_text(str(resolved_json_path.resolve()))
            if rel:
                return rel
        except Exception:
            pass
    return ""

def _resolve_paper_json_path(raw_path: str) -> Path:
    configured = Path(str(raw_path or "").strip())
    if configured.is_absolute():
        return configured.resolve()
    return (REAL_PAPER_ROOT / configured).resolve()

def _strip_prefix(folder_name: str) -> tuple[str, str]:
    m = re.match(r"^(paper_\d+)__(.+)$", folder_name)
    if m:
        return m.group(1), m.group(2).strip()
    return folder_name, folder_name

def _parse_region(title: str) -> tuple[str, str]:
    province = ""
    for p in PROVINCES:
        if title.startswith(p) or title.startswith(f"{p}省") or title.startswith(f"{p}市"):
            province = p
            break

    city = ""
    if province:
        rest = title[len(province):]
        rest = re.sub(r"^(省|市|自治区|特别行政区)", "", rest)
        m = re.match(r"([^，、\s]{1,8}?市)", rest)
        if m:
            city = m.group(1)
    return province, city

def _parse_grade_term(title: str) -> tuple[str, str, str]:
    grade = ""
    m = re.search(r"高([一二三123])", title)
    if m:
        n = m.group(1)
        grade = {
            "一": "高一",
            "二": "高二",
            "三": "高三",
            "1": "高一",
            "2": "高二",
            "3": "高三",
        }.get(n, f"高{n}")

    semester = ""
    if re.search(r"(上学期|第一学期)", title):
        semester = "上学期"
    elif re.search(r"(下学期|第二学期)", title):
        semester = "下学期"

    grade_term = f"{grade}{semester}" if grade and semester else grade or semester
    return grade, semester, grade_term

def _parse_school_year(title: str) -> tuple[str, str]:
    m = re.search(r"(20\d{2})\s*[-—至到]\s*(20\d{2})学年", title)
    if not m:
        return "", ""
    return f"{m.group(1)}-{m.group(2)}", m.group(2)

def _parse_exam_type(title: str) -> str:
    for t in EXAM_TYPES:
        if t in title:
            return t
    return ""

def _paper_json_path(folder: Path) -> Optional[Path]:
    preferred = folder / "paper.json"
    if preferred.is_file():
        return preferred
    files = sorted([p for p in folder.glob("*.json") if p.name not in {"report.json", "failed_assets.json"}])
    return files[0] if files else None

def _question_count(folder: Path, report: dict, paper_json: Optional[Path]) -> int:
    n = report.get("question_count")
    if isinstance(n, int):
        return n
    if not paper_json or not paper_json.is_file():
        return 0
    try:
        data = json.loads(paper_json.read_text(encoding="utf-8"))
        records = data.get("records") if isinstance(data, dict) else data
        return len(records) if isinstance(records, list) else 0
    except Exception:
        return 0

def _normalize_rel_path(path: str) -> str:
    return str(path or "").replace("\\", "/").lstrip("/")

def _quote_rel_path(path: str) -> str:
    parts = [quote(seg, safe="") for seg in _normalize_rel_path(path).split("/") if seg]
    return "/".join(parts)

def _is_forbidden_zujuan_url(value: str) -> bool:
    """判断一个 URL 是否来自组卷网/XKW。命中后绝不返回给前端、也绝不主动请求。"""
    raw = str(value or "").strip()
    if not raw:
        return False
    try:
        decoded = unquote(raw)
    except Exception:
        decoded = raw
    low = decoded.lower()
    if "getanswerandparse" in low:
        return True
    try:
        parsed = urlparse(decoded)
    except Exception:
        parsed = None
    host = (parsed.netloc if parsed else "").lower()
    if not host and low.startswith(("http://", "https://")):
        # urlparse 极端失败时的兜底，宁可拦截也不允许外链漏出。
        return "xkw.com" in low or "imzujuan" in low or "zujuan." in low
    return (
        host == "xkw.com"
        or host.endswith(".xkw.com")
        or "imzujuan" in host
        or "zujuan" in host
    )

def _strip_forbidden_zujuan_urls_from_text(value: str) -> str:
    """从普通文本/HTML 中移除残留的组卷网 URL 字符串。"""
    text = str(value or "")
    if not text:
        return text
    # 删除完整 URL。不要把本系统静态资源库里普通文件名误伤，只处理 http(s) 外链。
    text = re.sub(
        r"https?://[^\s'\"<>]*(?:xkw\.com|imzujuan|zujuan|getAnswerAndParse)[^\s'\"<>]*",
        "",
        text,
        flags=re.I,
    )
    return text

def _sanitize_html_no_zujuan_links(html: str) -> str:
    """最终安全网：任何题干/选项/答案 HTML 都不允许带组卷网图片或链接。"""
    out = str(html or "")
    if not out:
        return out

    def img_repl(match: re.Match[str]) -> str:
        tag = match.group(0)
        src_match = re.search(r"\ssrc\s*=\s*(['\"])([\s\S]*?)\1", tag, flags=re.I)
        src = src_match.group(2) if src_match else ""
        if _is_forbidden_zujuan_url(src):
            return ""
        return tag

    out = re.sub(r"<img\b[^>]*>", img_repl, out, flags=re.I)

    def attr_repl(match: re.Match[str]) -> str:
        attr = match.group(1)
        quote_char = match.group(2)
        url = match.group(3)
        if _is_forbidden_zujuan_url(url):
            return f" {attr}={quote_char}#{quote_char}"
        return match.group(0)

    out = re.sub(r"\s(href|src)\s*=\s*(['\"])([\s\S]*?)\2", attr_repl, out, flags=re.I)
    out = _strip_forbidden_zujuan_urls_from_text(out)
    return out

def _external_asset_base(folder_rel: str) -> str:
    if not REAL_PAPER_ASSET_BASE_URL:
        return ""
    # 静态资源库地址必须是我们自己的地址；任何组卷网/XKW 地址都直接禁用。
    if _is_forbidden_zujuan_url(REAL_PAPER_ASSET_BASE_URL):
        current_app.logger.warning("REAL_PAPER_ASSET_BASE_URL points to forbidden source, ignored")
        return ""
    encoded_rel = _quote_rel_path(folder_rel)
    parts = [REAL_PAPER_ASSET_BASE_URL]
    if REAL_PAPER_ASSET_PREFIX:
        parts.append(_quote_rel_path(REAL_PAPER_ASSET_PREFIX))
    if encoded_rel:
        parts.append(encoded_rel)
    return "/".join(part.strip("/") for part in parts if part).rstrip("/") + "/"

def _asset_base_for_paper(paper_id: str, folder_rel: str = "") -> str:
    return _external_asset_base(folder_rel) or f"/api/real-papers/{paper_id}/assets/"

def _normalize_images_index(items: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if not isinstance(item, dict):
            continue
        next_item = dict(item)
        raw_path = str(next_item.get("path") or "")
        raw_src = str(next_item.get("src") or "")
        if raw_path and _is_forbidden_zujuan_url(raw_path):
            # 不把组卷网图片路径下发给前端。
            continue
        if raw_src and _is_forbidden_zujuan_url(raw_src):
            next_item.pop("src", None)
        if next_item.get("path"):
            next_item["path"] = _normalize_rel_path(str(next_item.get("path") or ""))
        out.append(next_item)
    return out

def _local_asset_base_for_denoise(paper_id: str, fallback_asset_base: str) -> str:
    """
    答案图片降噪必须经过 Flask 的 /api/real-papers/<paper_id>/assets/... 路由。

    线上配置 REAL_PAPER_ASSET_BASE_URL 后，普通题干图会直接走 COS/静态服务器；
    但 COS 不会执行 denoise=1。答案图片如果继续使用外部 asset_base，
    URL 虽然带了 denoise 参数，实际返回的仍然是原图。
    因此：只要开启答案图片降噪，就把 answer_images 强制改回本地 API 路由。
    """
    key = str(paper_id or "").strip()
    if ANSWER_IMAGE_DENOISE_ENABLED and key:
        return f"/api/real-papers/{quote(key, safe='')}/assets/"
    return fallback_asset_base

def _answer_image_local_paths(rec: dict) -> list[str]:
    images: list[Any] = []
    for key in ("answer_images", "answer_inline_images"):
        raw = rec.get(key) or []
        if isinstance(raw, dict):
            raw = [raw]
        if isinstance(raw, list):
            images.extend(raw)
    out: list[str] = []
    seen: set[str] = set()
    for item in images:
        if not isinstance(item, dict):
            continue
        path = _normalize_rel_path(str(item.get("path") or ""))
        if (
            path
            and path not in seen
            and {"answer_images", "answer_line_image", "answer_inline_images"}
            & {seg.lower() for seg in path.split("/")}
        ):
            seen.add(path)
            out.append(path)
    return out

def _answer_image_proxy_src(paper_id: str, local_path: str) -> str:
    key = str(paper_id or "").strip()
    path = _normalize_rel_path(local_path)
    if not key or not path:
        return ""
    # 注意：URL 要走 Flask 代理路由；代理路由内部再去静态地址/COS 取原图并执行降噪。
    src = f"/api/real-papers/{quote(key, safe='')}/assets/{_quote_rel_path(path)}"
    if ANSWER_IMAGE_DENOISE_ENABLED:
        src = (
            f"{src}?denoise=1"
            f"&threshold={ANSWER_IMAGE_DENOISE_THRESHOLD}"
            f"&denoise_mode=color_aware_pil_keep_color_v1"
            f"&v=11"
        )
    return src

def _src_to_answer_local_path(src: str, local_paths: list[str]) -> str:
    raw = str(src or "").strip()
    if not raw or raw.lower().startswith("data:"):
        return ""

    # 已经是降噪代理地址，不再处理，避免重复拼接。
    if "/api/real-papers/" in raw and "denoise=1" in raw:
        return ""

    try:
        parsed = urlparse(raw)
        path = parsed.path or raw
    except Exception:
        path = raw
    path = unquote(path).replace("\\", "/").split("?", 1)[0].split("#", 1)[0]
    path = re.sub(r"/+$", "", path)

    # 先用 answer_images 元数据匹配，保证 out/answer_images 和 answer_images 两种目录都能对上。
    base_name = Path(path).name
    for local in local_paths:
        lp = _normalize_rel_path(local)
        if not lp:
            continue
        if path.endswith(lp) or Path(lp).name == base_name:
            return lp

    # 兜底：src 本身已经包含答案资源目录，就截出相对路径。
    lowered = path.lower()
    marker2 = "/out/answer_images/"
    pos2 = lowered.find(marker2)
    if pos2 >= 0:
        return _normalize_rel_path(path[pos2 + 1:])
    if lowered.startswith("out/answer_images/"):
        return _normalize_rel_path(path)

    marker = "/answer_images/"
    pos = lowered.find(marker)
    if pos >= 0:
        return _normalize_rel_path(path[pos + 1:])
    if lowered.startswith("answer_images/"):
        return _normalize_rel_path(path)

    marker3 = "/answer_line_image/"
    pos3 = lowered.find(marker3)
    if pos3 >= 0:
        return _normalize_rel_path(path[pos3 + 1:])
    if lowered.startswith("answer_line_image/"):
        return _normalize_rel_path(path)

    marker4 = "/answer_inline_images/"
    pos4 = lowered.find(marker4)
    if pos4 >= 0:
        return _normalize_rel_path(path[pos4 + 1:])
    if lowered.startswith("answer_inline_images/"):
        return _normalize_rel_path(path)

    return ""

def _replace_img_src(tag: str, src: str) -> str:
    if re.search(r"\ssrc\s*=", tag, flags=re.I):
        return re.sub(r"\ssrc\s*=\s*(['\"])[\s\S]*?\1", f' src="{src}"', tag, count=1, flags=re.I)
    return tag[:-1] + f' src="{src}">'

def _rewrite_answer_images(answer_html: str, rec: dict, asset_base: str, paper_id: str = "") -> str:
    """
    把答案/解析里的图片强制改为本地答案图片元数据对应的静态资源代理地址。

    硬规则：答案/解析区域的图片只能来自 rec.answer_images / rec.answer_inline_images。
    paper.json 里 answer_html / analysis_html 残留的任何原始 <img src>，包括
    组卷网 getAnswerAndParse 链接、其它外链、旧静态路径，都不能作为展示依据。

    处理方式：
    1. 按 HTML 中 <img> 出现顺序，逐一使用本地答案图片元数据中的 path 替换；
    2. 替换后的 src 统一为 /api/real-papers/<paper_id>/assets/<本地答案路径>；
    3. 如果本地答案图片元数据不存在，删除答案/解析里的所有 <img>；
    4. 如果 HTML 图片数量多于本地答案图片元数据，多出来的 <img> 直接删除；
    5. 不从原始 src 推断路径，不请求、不保留任何组卷网 / 外部图片。
    """
    html = str(answer_html or "")
    if not html:
        return html

    # 无论是否开启运行时降噪，答案图片都优先走本地 Flask 资源路由。
    # 缺少 paper_id 时无法构造受控本地地址，只保留非图片文本。
    if not str(paper_id or "").strip():
        return _sanitize_html_no_zujuan_links(re.sub(r"<img\b[^>]*>", "", html, flags=re.I))

    local_paths = _answer_image_local_paths(rec)
    if not local_paths:
        # 答案/解析图片必须有本地元数据支撑；没有本地答案图就不展示任何图片。
        return _sanitize_html_no_zujuan_links(re.sub(r"<img\b[^>]*>", "", html, flags=re.I))

    image_index = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal image_index
        tag = match.group(0)

        if image_index >= len(local_paths):
            # HTML 里多余的图片没有本地元数据支撑，不能展示。
            return ""

        local_path = local_paths[image_index]
        image_index += 1
        proxy_src = _answer_image_proxy_src(paper_id, local_path)
        if not proxy_src:
            return ""
        return _replace_img_src(tag, proxy_src)

    rewritten = re.sub(r"<img\b[^>]*>", repl, html, flags=re.I)
    return _sanitize_html_no_zujuan_links(rewritten)

def _sanitize_no_zujuan_deep(value: Any) -> Any:
    """递归清理接口返回体，防止 raw 数据里残留组卷网 URL。"""
    if isinstance(value, str):
        return _sanitize_html_no_zujuan_links(value)
    if isinstance(value, list):
        return [_sanitize_no_zujuan_deep(item) for item in value]
    if isinstance(value, dict):
        out: dict = {}
        for k, v in value.items():
            key = str(k)
            # 不下发组卷网原始图片字段；这些字段已通过 images_map/answer_images 转为本系统资源。
            if key.lower() in {"src", "url", "href"} and isinstance(v, str) and _is_forbidden_zujuan_url(v):
                continue
            out[k] = _sanitize_no_zujuan_deep(v)
        return out
    return value

def _paper_key(subject_dir: str, paper_id: str) -> str:
    # 统一只使用数据库里的 paper_XXX，不再生成 11_数学::paper_XXX。
    return str(paper_id or "").strip()

def _paper_folder(item: dict) -> Path:
    # assets 本地兜底接口使用真实 paper.json 所在目录；静态服务器路径只用于生成 URL。
    configured = _resolve_paper_json_path(str(item.get("json_path") or ""))
    if configured.is_file():
        return configured.parent.resolve()
    folder_name = str(item.get("folder_name") or "").strip()
    folder_rel = str(item.get("folder_rel") or "").strip()
    candidates = []
    if folder_rel:
        candidates.extend([
            REAL_PAPER_ROOT / folder_rel,
            REAL_PAPER_ROOT.parent / folder_rel,
            WORKSPACE_ROOT / folder_rel,
            # 精品专辑和旧版专辑库不在学校试卷目录下，但数据库仍使用
            # 相对于专辑根目录的 json_path/folder_rel。答案图片代理也必须
            # 能定位到这些已经落盘的本地资源。
            WORKSPACE_ROOT / "精品专辑" / folder_rel,
            WORKSPACE_ROOT / "专辑库" / folder_rel,
            WORKSPACE_ROOT / "章节练习" / folder_rel,
        ])
    if folder_name:
        candidates.extend([
            REAL_PAPER_ROOT / folder_name,
            REAL_PAPER_ROOT.parent / folder_name,
            WORKSPACE_ROOT / folder_name,
        ])
    for cand in candidates:
        try:
            if cand.exists():
                return cand.resolve()
        except Exception:
            continue
    return (REAL_PAPER_ROOT / (folder_rel or folder_name)).resolve()

def _paper_json_file(item: dict) -> Path:
    configured = _resolve_paper_json_path(str(item.get("json_path") or ""))
    if configured.is_file():
        return configured.resolve()
    return (_paper_folder(item) / (item.get("json_name") or "paper.json")).resolve()

def _iter_paper_folders() -> list[tuple[Path, str]]:
    if not REAL_PAPER_ROOT.exists():
        return []
    folders: list[tuple[Path, str]] = []
    for folder in sorted(REAL_PAPER_ROOT.rglob("paper_*"), key=lambda p: str(p)):
        if not folder.is_dir():
            continue
        try:
            rel_parts = folder.relative_to(REAL_PAPER_ROOT).parts
        except Exception:
            rel_parts = ()
        subject_dir = rel_parts[0] if len(rel_parts) > 1 else ""
        folders.append((folder, subject_dir))
    return folders


__all__ = [name for name in globals() if not name.startswith("__")]
