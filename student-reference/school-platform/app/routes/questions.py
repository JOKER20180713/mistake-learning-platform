# app/routes/questions.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import html
import json
import linecache
import os
import sqlite3
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request

from app.db import _default_review_sqlite_path, configure_sqlite_connection, get_request_db_connection
from app.postgres_db import postgres_enabled
from app.services.formal_question_canonical import formal_canonical_source
from app.services.question_subitems import (
    build_fallback_sub_questions,
    build_question_mistake_items,
)
from app.services.question_subitems import (
    build_fallback_sub_questions,
    build_question_mistake_items,
)

bp = Blueprint("questions", __name__)

PROJ_ROOT = Path(__file__).resolve().parents[1].parent
QB_ROOT = Path(os.getenv("QUESTION_BANK_ROOT", PROJ_ROOT / "data" / "question_bank")).resolve()
EMBEDDING_DIR = Path(
    os.getenv("EMBEDDING_DIR", PROJ_ROOT / "similar_model" / "相似度模型")
).resolve()


def _question_db_connection() -> sqlite3.Connection:
    if postgres_enabled():
        return get_request_db_connection(row_factory=True)
    db_path = _db_path()
    conn = sqlite3.connect(str(db_path))
    review_path = current_app.config.get("REVIEW_SQLITE_PATH") or _default_review_sqlite_path(db_path)
    return configure_sqlite_connection(conn, review_db_path=review_path)


def _pick_existing_path(*candidates: Path) -> Path:
    for p in candidates:
        try:
            if p.exists():
                return p.resolve()
        except Exception:
            continue
    return candidates[0].resolve()


MATH_ROOT = Path(
    os.getenv(
        "MATH_ROOT",
        PROJ_ROOT.parent / "章节练习" / "数学",
    )
).resolve()
if not os.getenv("MATH_ROOT"):
    MATH_ROOT = _pick_existing_path(
        PROJ_ROOT.parent / "章节练习" / "数学",
        PROJ_ROOT.parent / "数学",
        MATH_ROOT,
    )

REAL_PAPER_ROOT = Path(os.getenv("REAL_PAPER_ROOT") or _pick_existing_path(
    PROJ_ROOT.parent / "学校试卷",
    PROJ_ROOT.parent / "11_数学",
)).resolve()
REAL_PAPER_ASSET_BASE_URL = (os.getenv("REAL_PAPER_ASSET_BASE_URL") or "").rstrip("/")
REAL_PAPER_ASSET_PREFIX = (os.getenv("REAL_PAPER_ASSET_PREFIX") or "High-School-Exam-Paper-Database").strip("/")

_INDEX: Dict[str, Dict[str, Any]] = {}
_INDEX_MTIME: float = 0.0
_INDEX_BUILT_AT: float = 0.0
_MATH_QID_INDEX: Dict[str, Dict[str, Any]] = {}
_MATH_INDEX_MTIME: float = 0.0
_REAL_PAPER_QID_INDEX: Dict[str, Dict[str, Any]] = {}
_REAL_PAPER_INDEX_MTIME: float = 0.0

# 相似度模型目录（metadata.jsonl + id_to_index.json），用于按新模型 qid 回源 questions.json
_LATX_META_PATH: Optional[Path] = None
_LATX_ID_TO_IDX: Optional[Dict[str, int]] = None
_LATX_QID_TO_IDX: Optional[Dict[str, int]] = None

# 只给“数据库定位到的单个 paper.json”做轻量缓存，避免一次页面连续 by_qid 时反复打开同一份试卷 JSON。
# 不用于全量题库扫描，避免把几十万题一次性塞进内存。
_JSON_FILE_CACHE: Dict[str, Dict[str, Any]] = {}
_JSON_FILE_CACHE_MAX = 64


def _detect_latx_embedding_dir() -> Optional[Path]:
    for env_name in ("EMBEDDING_DIR", "LATX_EMBEDDING_DIR"):
        env = (os.getenv(env_name) or "").strip()
        if not env:
            continue
        p = Path(env).resolve()
        if p.is_dir() and (p / "id_to_index.json").exists() and (p / "metadata.jsonl").exists():
            return p
    if (
        EMBEDDING_DIR.is_dir()
        and (EMBEDDING_DIR / "id_to_index.json").exists()
        and (EMBEDDING_DIR / "metadata.jsonl").exists()
    ):
        return EMBEDDING_DIR
    try:
        for child in PROJ_ROOT.parent.iterdir():
            if not child.is_dir():
                continue
            if not child.name.lower().startswith("latx"):
                continue
            d = (child / "模型" / "相似度模型").resolve()
            if d.is_dir() and (d / "id_to_index.json").exists() and (d / "metadata.jsonl").exists():
                return d
    except Exception:
        pass
    return None


def _ensure_latx_index_loaded() -> None:
    global _LATX_META_PATH, _LATX_ID_TO_IDX, _LATX_QID_TO_IDX
    if _LATX_ID_TO_IDX is not None:
        return
    d = _detect_latx_embedding_dir()
    if not d:
        _LATX_ID_TO_IDX = {}
        _LATX_META_PATH = None
        return
    try:
        raw = json.loads((d / "id_to_index.json").read_text(encoding="utf-8"))
        _LATX_ID_TO_IDX = {str(k): int(v) for k, v in raw.items()}
        qid_path = d / "question_id_to_indices.json"
        qid_raw = json.loads(qid_path.read_text(encoding="utf-8")) if qid_path.exists() else {}
        _LATX_QID_TO_IDX = {
            str(k): int(v[0] if isinstance(v, list) and v else v)
            for k, v in qid_raw.items()
            if v != [] and v is not None
        }
        _LATX_META_PATH = d / "metadata.jsonl"
    except Exception:
        _LATX_ID_TO_IDX = {}
        _LATX_QID_TO_IDX = {}
        _LATX_META_PATH = None


def _lookup_latx_metadata(qid: str) -> Optional[Dict[str, Any]]:
    """从 latx 向量元数据取题干/选项纯文本（与相似检索 question_id 一致）。"""
    _ensure_latx_index_loaded()
    if not _LATX_META_PATH or not _LATX_ID_TO_IDX:
        return None
    q = str(qid).strip()
    idx = (_LATX_QID_TO_IDX or {}).get(q)
    if idx is None:
        idx = _LATX_ID_TO_IDX.get(q)
    if idx is None:
        return None
    line = linecache.getline(str(_LATX_META_PATH), idx + 1)
    if not line.strip():
        return None
    try:
        rec = json.loads(line)
    except Exception:
        return None
    return _lookup_latx_question_json(rec, q)


def _resolve_latx_json_path(raw: str) -> Optional[Path]:
    p = Path(str(raw or "").strip())
    if not p:
        return None
    if p.exists():
        return p
    s = str(p).replace("\\", "/")
    # Metadata can retain an old ``.../题库/数学/...`` absolute root while
    # this deployment mounts the same content below ``章节练习/数学``.
    for mark in ("/题库/数学/", "/数学/"):
        i = s.rfind(mark)
        if i < 0:
            continue
        rel = s[i + len(mark):].strip("/")
        cand = (MATH_ROOT / rel).resolve()
        if cand.exists():
            return cand
    return None


def _lookup_latx_question_json(meta_rec: Dict[str, Any], qid: str) -> Optional[Dict[str, Any]]:
    # The project retriever metadata stores this path as ``source_file``.
    # Older LATX indexes used ``json_path``; accept both so a retriever hit can
    # always be resolved by the regular question-detail endpoint.
    json_path = _resolve_latx_json_path(
        meta_rec.get("json_path") or meta_rec.get("source_file") or ""
    )
    if not json_path:
        return None
    arr = _safe_load_json(json_path)
    if not arr:
        return None
    hit = None
    for item in arr:
        if (
            str(item.get("qid") or "") == str(qid)
            or str(item.get("question_id") or "") == str(qid)
        ):
            hit = item
            break
    if not hit:
        return None

    stem_html_tex = (
        hit.get("stem_html_tex")
        or hit.get("stem_html")
        or hit.get("question_content")
        or ""
    )
    options_html_tex: List[str] = []
    for op in hit.get("options") or []:
        if isinstance(op, dict):
            options_html_tex.append(op.get("html_tex") or op.get("html") or "")
        elif isinstance(op, str):
            options_html_tex.append(op)

    images_map: Dict[str, str] = {}
    for key, rel in (hit.get("question_images") or {}).items():
        k = str(key or "").strip()
        v = str(rel or "").strip()
        if k and v:
            images_map[f"[[{k}]]"] = v

    paper = json_path.parent.name if json_path.parent else "latx-question-json"
    return {
        "stem_html_tex": stem_html_tex,
        "options_html_tex": options_html_tex,
        "paper": paper,
        "file": str(json_path),
        "subject_name": str(
            meta_rec.get("subject_name") or meta_rec.get("subject") or "数学"
        ).strip(),
        "_rec_full": {
            **hit,
            "stem_html_tex": stem_html_tex,
            "options": options_html_tex,
            "images_map": images_map,
        },
    }


def _iter_fixed_jsons() -> List[Path]:
    if not QB_ROOT.exists():
        return []
    return list(QB_ROOT.glob("**/out/fixed.json"))


def _iter_math_question_jsons() -> List[Path]:
    if not MATH_ROOT.exists():
        return []
    return list(MATH_ROOT.glob("**/questions.json"))


def _iter_real_paper_jsons() -> List[Path]:
    if not REAL_PAPER_ROOT.exists():
        return []
    return list(REAL_PAPER_ROOT.glob("**/paper.json"))


def _is_english_real_paper(fp: Path) -> bool:
    text = str(fp).lower()
    return "英语" in text or "english" in text


def _safe_load_json(p: Path) -> Optional[List[Dict[str, Any]]]:
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            return data["records"]
    except Exception:
        return None
    return None


def _safe_load_json_cached(p: Path) -> Optional[List[Dict[str, Any]]]:
    """
    单文件 JSON 缓存。

    /api/questions/by_qid 经常在一个页面里连续请求同一张试卷的多个 qid。
    数据库已经能把 qid 定位到具体 paper.json，所以这里只缓存被命中的少量 paper.json，
    不再为了找 qid 去 glob 扫描整个试卷库。
    """
    try:
        rp = p.resolve()
        key = str(rp)
        mtime = rp.stat().st_mtime
    except Exception:
        return _safe_load_json(p)

    cached = _JSON_FILE_CACHE.get(key)
    if cached and cached.get("mtime") == mtime:
        data = cached.get("data")
        return data if isinstance(data, list) else None

    data = _safe_load_json(rp)
    if data is not None:
        if len(_JSON_FILE_CACHE) >= _JSON_FILE_CACHE_MAX:
            _JSON_FILE_CACHE.clear()
        _JSON_FILE_CACHE[key] = {"mtime": mtime, "data": data}
    return data


def _db_path() -> Path:
    """与 Flask 主应用使用同一 education.db，避免扫 JSON 代替数据库查询。"""
    cfg = (
        current_app.config.get("SQLITE_PATH")
        or current_app.config.get("DB_PATH")
        or os.getenv("DB_PATH")
        or os.getenv("SQLITE_PATH")
    )
    return Path(cfg).resolve() if cfg else (PROJ_ROOT / "education.db").resolve()


def _strip_source_paper_id(paper_id: str) -> str:
    """兼容 11_数学::paper_002 这种前端/错题侧 paper_id。"""
    s = str(paper_id or "").strip()
    return s.split("::", 1)[1] if "::" in s else s


def _extract_parent_qid(qid: str) -> str:
    """
    把小问 item_key 还原成父题 qid。

    例：
    30263177-sub1      -> 30263177
    32750436#15-2-1   -> 32750436
    4584575           -> 4584575
    """
    s = str(qid or "").strip()
    m = re.match(r"^(\d+)", s)
    if m:
        return m.group(1)
    m = re.search(r"\d{5,}", s)
    return m.group(0) if m else s


def _resolve_db_json_path(raw: str, fallback_raw: str = "") -> Optional[Path]:
    """
    解析 paper_questions.source_json_path / papers.json_path。

    数据库里既可能是学校试卷路径，也可能是章节练习路径（例如
    数学/必修一/.../questions.json）。这里同时兼容这些数据源的相对路径。
    """
    candidates: List[Path] = []
    for value in (raw, fallback_raw):
        value = str(value or "").strip()
        if not value:
            continue
        p = Path(value)
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.extend([
                REAL_PAPER_ROOT / p,
                REAL_PAPER_ROOT.parent / p,
                MATH_ROOT / p,
                MATH_ROOT.parent / p,
                PROJ_ROOT.parent / "精品专辑" / p,
                PROJ_ROOT.parent / "专辑库" / p,
                PROJ_ROOT.parent / p,
                PROJ_ROOT / p,
            ])
    for cand in candidates:
        try:
            rp = cand.resolve()
            if rp.is_file():
                return rp
        except Exception:
            continue
    return None


def _find_record_in_records(records: List[Dict[str, Any]], qid: str, pos_hint: Optional[int] = None) -> Optional[dict]:
    k = str(qid or "").strip()
    if pos_hint is not None and 0 <= pos_hint < len(records):
        item = records[pos_hint]
        if isinstance(item, dict) and (
            str(item.get("qid") or "").strip() == k
            or str(item.get("question_id") or "").strip() == k
        ):
            return item
    for item in records:
        if not isinstance(item, dict):
            continue
        if (
            str(item.get("qid") or "").strip() == k
            or str(item.get("question_id") or "").strip() == k
        ):
            return item
    return None


def _resolve_question_bank_paper_id(paper_id: str) -> str:
    """把学生/教师题库的文件节点标识还原成通用题库 paper_id。"""
    value = str(paper_id or "").strip()
    if not value.startswith("QB-"):
        return value
    try:
        with _question_db_connection() as conn:
            row = conn.execute(
                """
                SELECT resource_id
                FROM question_bank_resource_nodes
                WHERE node_uid=? AND status='active'
                  AND node_kind='file' AND resource_table='question_bank_papers'
                LIMIT 1
                """,
                (value,),
            ).fetchone()
    except Exception:
        return value
    resolved = str(row[0] or "").strip() if row else ""
    return resolved or value


def _is_active_formal_qid(qid: str) -> bool:
    key = str(qid or "").strip()
    if not re.fullmatch(r"\d{10}", key):
        return False
    try:
        with _question_db_connection() as conn:
            return bool(conn.execute(
                "SELECT 1 FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1",
                (key,),
            ).fetchone())
    except Exception:
        return False


def _student_question_bank_asset_route(
    paper_id: str,
    student_id: str,
    account_key: str,
) -> tuple[str, str]:
    """Return the authenticated local asset base for a student's copied paper."""
    pid = str(paper_id or "").strip()
    sid = str(student_id or "").strip()
    key = str(account_key or "").strip()
    if not pid or not sid or not key:
        return "", ""
    try:
        sid_int = int(sid)
    except (TypeError, ValueError):
        return "", ""
    try:
        with _question_db_connection() as conn:
            identity = conn.execute(
                """
                SELECT 1 FROM identity_accounts
                WHERE account_type='student' AND status='active'
                  AND student_id=? AND account_key=?
                LIMIT 1
                """,
                (sid_int, key),
            ).fetchone()
            if not identity:
                return "", ""
            node = conn.execute(
                """
                SELECT node_uid
                FROM question_bank_resource_nodes
                WHERE status='active' AND node_kind='file'
                  AND resource_table='question_bank_papers'
                  AND bank_scope='student' AND owner_type='student'
                  AND owner_id=? AND resource_id=?
                ORDER BY created_at DESC, node_uid
                LIMIT 1
                """,
                (sid_int, pid),
            ).fetchone()
    except sqlite3.Error:
        return "", ""
    if not node or not node[0]:
        return "", ""
    node_uid = quote(str(node[0]), safe="")
    suffix = (
        f"?student_id={quote(sid, safe='')}"
        f"&account_key={quote(key, safe='')}"
    )
    return f"/api/student/question-bank/nodes/{node_uid}/assets/", suffix


def _question_bank_page_payload(
    qid: str,
    node_uid: str,
    *,
    student_id: str = "",
    account_key: str = "",
) -> Optional[Dict[str, Any]]:
    """复用题库 page.json 适配器，为通用错题本返回标准题面。"""
    if not str(node_uid or "").startswith("QB-"):
        return None
    parent_qid = _extract_parent_qid(qid)
    if not parent_qid:
        return None
    try:
        from app.routes.school_teacher.question_bank import _paper_assets_base, _paper_page_payload

        with _question_db_connection() as conn:
            conn.row_factory = sqlite3.Row
            paper = conn.execute(
                """
                SELECT p.*
                FROM question_bank_resource_nodes n
                JOIN question_bank_papers p ON p.paper_id=n.resource_id
                WHERE n.node_uid=? AND n.status='active'
                  AND n.node_kind='file' AND n.resource_table='question_bank_papers'
                LIMIT 1
                """,
                (node_uid,),
            ).fetchone()
        if not paper:
            return None
        student_id = str(student_id or "").strip()
        account_key = str(account_key or "").strip()
        student_assets_base = f"/api/student/question-bank/nodes/{quote(node_uid, safe='')}/assets/"
        assets_base = student_assets_base if student_id and account_key else _paper_assets_base(paper)
        page = _paper_page_payload(paper, assets_base)
        for question in page.get("questions") or []:
            if not isinstance(question, dict):
                continue
            candidates = {
                str(question.get("qid") or "").strip(),
                str(question.get("question_id") or "").strip(),
            }
            if parent_qid in candidates:
                payload = dict(question)
                payload["qid"] = parent_qid
                if student_id and account_key:
                    suffix = (
                        f"?student_id={quote(student_id, safe='')}"
                        f"&account_key={quote(account_key, safe='')}"
                    )
                    images_map_full: Dict[str, str] = {}
                    for placeholder, path in (payload.get("images_map") or {}).items():
                        rel = str(path or "").replace("\\", "/").lstrip("/")
                        if placeholder and rel:
                            images_map_full[str(placeholder)] = (
                                f"{student_assets_base}{quote(rel, safe='/')}{suffix}"
                            )
                    if images_map_full:
                        payload["images_map_full"] = images_map_full
                    payload["assets_base"] = student_assets_base
                return payload
    except Exception:
        try:
            current_app.logger.exception(
                "question-bank page payload lookup failed: node_uid=%s qid=%s",
                node_uid,
                qid,
            )
        except Exception:
            pass
    return None


def _select_sub_questions(hit: dict, original_qid: str) -> List[dict]:
    sub_questions_all = [x for x in (hit.get("sub_questions") or []) if isinstance(x, dict)]
    if not sub_questions_all:
        return []

    original = str(original_qid or "").strip()

    # 1. 子题本身有独立 qid 时，精确命中。
    for sub in sub_questions_all:
        if str(sub.get("qid") or "").strip() == original:
            return [sub]

    # 2. 兼容 30263177-sub1 / 30263177-sub2。
    m = re.search(r"(?:^|[-_])sub(\d+)$", original, flags=re.I)
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(sub_questions_all):
            return [sub_questions_all[idx]]

    # 3. 兼容 32750436#15-2-1 这类 item_key，用 # 后面的 label/qno 尝试匹配。
    if "#" in original:
        label = original.split("#", 1)[1].strip()
        for sub in sub_questions_all:
            candidates = {
                str(sub.get("label") or "").strip(),
                str(sub.get("qno") or "").strip(),
                str(sub.get("no") or "").strip(),
            }
            if label in candidates:
                return [sub]

    return sub_questions_all


def _lookup_qid_in_db_real_papers(qid: str, paper_id: str = "") -> Optional[Dict[str, Any]]:
    """
    优先使用数据库的 paper_questions / papers 定位 qid。

    旧逻辑会 glob 扫描 学校试卷/**/paper.json；这里改为：
    qid -> paper_questions.qid / 已登记的源题 qid -> source_json_path -> 只打开命中的 paper.json。

    平台 qid 与数据库内部 question_id 属于不同命名空间。即使 qid 全为数字，
    也绝不能转成整数后匹配 question_id，否则会串到另一道正式题。
    """
    parent_qid = _extract_parent_qid(qid)
    if not parent_qid:
        return None
    paper_id = str(paper_id or "").strip()
    source_paper_id = _strip_source_paper_id(paper_id)

    try:
        with _question_db_connection() as conn:
            conn.row_factory = sqlite3.Row
            formal_exists = conn.execute(
                "SELECT 1 FROM question_bank_questions WHERE qid=? AND status='active' LIMIT 1",
                (parent_qid,),
            ).fetchone()
            canonical = formal_canonical_source(conn, parent_qid) if formal_exists else None
            if formal_exists:
                if not canonical:
                    return None
                canonical["mapped_source_qids"] = str(canonical.get("canonical_source_qid") or "")
                rows = [canonical]
            else:
                params: List[Any] = []
                qid_filters = [
                    "pq.qid = ?",
                    "EXISTS (SELECT 1 FROM question_bank_source_qid_mappings sqm WHERE sqm.qid=pq.qid AND sqm.source_qid=?)",
                ]
                params.extend([parent_qid, parent_qid])
                where = "(" + " OR ".join(qid_filters) + ")"
                if paper_id:
                    where += " AND (pq.paper_id = ? OR pq.paper_id = ?)"
                    params.extend([paper_id, source_paper_id])
                rows = conn.execute(
                    f"""
                    SELECT
                        pq.paper_id,
                        pq.question_id,
                        pq.qid,
                        pq.question_order,
                        pq.question_no,
                        pq.section,
                        pq.question_type,
                        pq.score,
                        pq.source_json_path,
                        (
                            SELECT GROUP_CONCAT(sqm.source_qid, CHAR(31))
                            FROM question_bank_source_qid_mappings sqm
                            WHERE sqm.qid=pq.qid
                        ) AS mapped_source_qids,
                        p.paper_title,
                        p.subject_name,
                        p.json_path AS paper_json_path,
                        p.updated_at
                    FROM question_bank_paper_questions AS pq
                    LEFT JOIN question_bank_papers AS p ON p.paper_id = pq.paper_id
                    WHERE {where}
                    ORDER BY
                        CASE WHEN COALESCE(p.subject_name, '') = '数学' THEN 0 ELSE 1 END,
                        COALESCE(p.updated_at, '') DESC,
                        pq.paper_id ASC
                    LIMIT 20
                    """,
                    params,
                ).fetchall()
    except Exception as e:
        try:
            current_app.logger.warning("db qid lookup failed: qid=%s err=%s", qid, e)
        except Exception:
            pass
        return None

    for row in rows:
        fp = _resolve_db_json_path(row["source_json_path"], row["paper_json_path"])
        if not fp:
            continue
        records = _safe_load_json_cached(fp)
        if not records:
            continue

        pos_hint = None
        try:
            # question_order 多数从 1 开始，先用它快速定位；不匹配时再在当前 paper.json 内部扫描。
            if row["question_order"] is not None:
                pos_hint = int(row["question_order"]) - 1
        except Exception:
            pos_hint = None

        canonical_source_qid = str(row.get("canonical_source_qid") or "") if isinstance(row, dict) else ""
        lookup_candidates = (
            [canonical_source_qid]
            if canonical_source_qid
            else [parent_qid, str(row["qid"] or "")]
        )
        if not canonical_source_qid:
            lookup_candidates.extend(
                value
                for value in str(row["mapped_source_qids"] or "").split(chr(31))
                if value
            )
        hit = None
        for lookup_qid in dict.fromkeys(value for value in lookup_candidates if value):
            hit = _find_record_in_records(records, lookup_qid, pos_hint)
            if isinstance(hit, dict):
                break
        # 章节练习导入后使用平台统一 qid，源 questions.json 仍保留原始
        # question_id，因此两者不一定能直接相等。paper_questions 已保存精确的
        # source_json_path + question_order；ID 匹配失败时按该位置可靠回源。
        if (
            not canonical_source_qid
            and not isinstance(hit, dict)
            and pos_hint is not None
            and 0 <= pos_hint < len(records)
            and isinstance(records[pos_hint], dict)
        ):
            hit = records[pos_hint]
        if not isinstance(hit, dict):
            continue

        selected_sub_questions = _select_sub_questions(hit, qid)
        options_html_tex = _option_html_list(hit.get("options") or [])
        stem_html_tex = hit.get("stem_html_tex") or hit.get("stem_html") or hit.get("question_content") or ""
        stem_html_tex = stem_html_tex + _render_sub_questions_for_preview(selected_sub_questions)
        images_map = _merge_images_map(hit, *selected_sub_questions)

        paper_name = str(row["paper_title"] or "").strip() or (fp.parent.name if fp.parent else "real-paper-json")
        asset_folder_rel = _real_paper_asset_folder_rel(
            row["paper_json_path"] or row["source_json_path"],
            fp,
            row["subject_name"] or "",
        )
        return {
            "stem_html_tex": stem_html_tex,
            "options_html_tex": options_html_tex,
            "paper": paper_name,
            "file": str(fp),
            "source": "db_paper_questions",
            "paper_id": str(row["paper_id"] or ""),
            "subject_name": str(row["subject_name"] or "").strip(),
            "db_qid": str(row["qid"] or ""),
            "question_id": str(row["question_id"] or ""),
            "question_no": str(row["question_no"] or ""),
            "section": str(row["section"] or ""),
            "question_type": str(
                row["question_type"]
                or hit.get("question_type")
                or hit.get("type")
                or hit.get("type_label")
                or ""
            ),
            "asset_folder_rel": asset_folder_rel,
            "_rec_full": {
                **hit,
                "stem_html_tex": stem_html_tex,
                "options": options_html_tex,
                "images_map": images_map,
            },
        }

    return None


def _build_real_paper_qid_index(force: bool = False) -> None:
    global _REAL_PAPER_QID_INDEX, _REAL_PAPER_INDEX_MTIME
    files = _iter_real_paper_jsons()
    if not files:
        _REAL_PAPER_QID_INDEX = {}
        _REAL_PAPER_INDEX_MTIME = 0
        return
    newest_mtime = max(p.stat().st_mtime for p in files)
    if not force and _REAL_PAPER_QID_INDEX and newest_mtime <= _REAL_PAPER_INDEX_MTIME:
        return

    idx: Dict[str, Dict[str, Any]] = {}
    for fp in files:
        arr = _safe_load_json(fp)
        if not arr:
            continue
        for i, item in enumerate(arr):
            qid = str(item.get("qid") or item.get("question_id") or "").strip()
            if qid and qid not in idx:
                idx[qid] = {"file": str(fp), "pos": i}
            for sub_i, sub in enumerate(item.get("sub_questions") or []):
                if not isinstance(sub, dict):
                    continue
                sub_qid = str(sub.get("qid") or "").strip()
                if sub_qid and sub_qid not in idx:
                    idx[sub_qid] = {"file": str(fp), "pos": i, "sub_pos": sub_i}
    _REAL_PAPER_QID_INDEX = idx
    _REAL_PAPER_INDEX_MTIME = newest_mtime


def _option_html_list(options: Any) -> List[str]:
    out: List[str] = []
    for op in options or []:
        if isinstance(op, dict):
            out.append(op.get("html_tex") or op.get("html") or "")
        elif isinstance(op, str):
            out.append(op)
    return out


def _merge_images_map(*records: dict) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        for key, value in (record.get("images_map") or {}).items():
            k = str(key or "").strip()
            v = str(value or "").strip()
            if k and v:
                out[k] = v
        for key, value in (record.get("question_images") or {}).items():
            k = str(key or "").strip()
            v = str(value or "").strip()
            if k and v:
                out[f"[[{k}]]"] = v
    return out


def _strip_td_only(html_text: str) -> str:
    s = str(html_text or "").strip()
    s = re.sub(r"^<td\b[^>]*>", "", s, flags=re.I)
    s = re.sub(r"</td>$", "", s, flags=re.I)
    return s


def _render_sub_questions_for_preview(sub_questions: list[dict]) -> str:
    if not sub_questions:
        return ""
    blocks: list[str] = []
    for sub in sub_questions:
        if not isinstance(sub, dict):
            continue
        stem = sub.get("stem_html_tex") or sub.get("stem_html") or sub.get("question_content") or ""
        options = _option_html_list(sub.get("options") or [])
        if not str(stem).strip() and not options:
            continue
        option_html = "".join(
            f'<div class="question-option mathjax">{_strip_td_only(opt)}</div>'
            for opt in options
        )
        blocks.append(
            '<div class="sub-question-preview" '
            'style="margin-top:12px;padding:10px 12px;border:1px solid #e5edf8;border-radius:6px;background:#fbfdff;">'
            f'<div class="sub-question-stem">{stem}</div>'
            f'<div class="question-options" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 24px;margin-top:6px;">{option_html}</div>'
            '</div>'
        )
    if not blocks:
        return ""
    return '<div class="sub-question-list">' + "".join(blocks) + "</div>"


def _lookup_qid_in_real_papers(qid: str) -> Optional[Dict[str, Any]]:
    _build_real_paper_qid_index(force=False)
    k = str(qid).strip()
    rec = _REAL_PAPER_QID_INDEX.get(k)
    if not rec:
        return None
    fp = Path(rec.get("file") or "")
    arr = _safe_load_json(fp)
    if not arr:
        return None
    pos = int(rec.get("pos", -1))
    is_sub_hit = "sub_pos" in rec
    hit = arr[pos] if 0 <= pos < len(arr) else None
    if not isinstance(hit, dict) or (
        not is_sub_hit
        and str(hit.get("qid") or hit.get("question_id") or "").strip() != k
    ):
        hit = next(
            (
                x for x in arr
                if str(x.get("qid") or x.get("question_id") or "").strip() == k
            ),
            None,
        )
    if not isinstance(hit, dict):
        return None

    sub_pos_raw = rec.get("sub_pos")
    sub_questions_all = [x for x in (hit.get("sub_questions") or []) if isinstance(x, dict)]
    selected_sub_questions = sub_questions_all
    if isinstance(sub_pos_raw, int) and 0 <= sub_pos_raw < len(sub_questions_all):
        selected_sub_questions = [sub_questions_all[sub_pos_raw]]

    options_html_tex = _option_html_list(hit.get("options") or [])
    stem_html_tex = hit.get("stem_html_tex") or hit.get("stem_html") or hit.get("question_content") or ""
    stem_html_tex = stem_html_tex + _render_sub_questions_for_preview(selected_sub_questions)
    images_map = _merge_images_map(hit, *selected_sub_questions)
    paper = fp.parent.name if fp.parent else "real-paper-json"
    return {
        "stem_html_tex": stem_html_tex,
        "options_html_tex": options_html_tex,
        "paper": paper,
        "file": str(fp),
        "_rec_full": {
            **hit,
            "stem_html_tex": stem_html_tex,
            "options": options_html_tex,
            "images_map": images_map,
        },
    }


def _build_math_qid_index(force: bool = False) -> None:
    global _MATH_QID_INDEX, _MATH_INDEX_MTIME
    files = _iter_math_question_jsons()
    if not files:
        _MATH_QID_INDEX = {}
        _MATH_INDEX_MTIME = 0
        return
    newest_mtime = max(p.stat().st_mtime for p in files)
    if not force and _MATH_QID_INDEX and newest_mtime <= _MATH_INDEX_MTIME:
        return

    idx: Dict[str, Dict[str, Any]] = {}
    for fp in files:
        arr = _safe_load_json(fp)
        if not arr:
            continue
        for i, item in enumerate(arr):
            keys = [
                str(item.get("qid") or "").strip(),
                str(item.get("question_id") or "").strip(),
            ]
            for qid in keys:
                if not qid or qid in idx:
                    continue
                idx[qid] = {"file": str(fp), "pos": i}
    _MATH_QID_INDEX = idx
    _MATH_INDEX_MTIME = newest_mtime


def _lookup_qid_in_math_bank(qid: str) -> Optional[Dict[str, Any]]:
    _build_math_qid_index(force=False)
    k = str(qid).strip()
    rec = _MATH_QID_INDEX.get(k)
    if not rec:
        return None
    fp = Path(rec.get("file") or "")
    arr = _safe_load_json(fp)
    if not arr:
        return None
    pos = int(rec.get("pos", -1))
    hit = arr[pos] if 0 <= pos < len(arr) else None
    if not isinstance(hit, dict) or (
        str(hit.get("qid") or "").strip() != k
        and str(hit.get("question_id") or "").strip() != k
    ):
        hit = next(
            (
                x
                for x in arr
                if str(x.get("qid") or "").strip() == k
                or str(x.get("question_id") or "").strip() == k
            ),
            None,
        )
    if not isinstance(hit, dict):
        return None

    stem_html_tex = (
        hit.get("stem_html_tex")
        or hit.get("stem_html")
        or hit.get("question_content")
        or ""
    )
    options_html_tex: List[str] = []
    for op in hit.get("options") or []:
        if isinstance(op, dict):
            options_html_tex.append(op.get("html_tex") or op.get("html") or "")
        elif isinstance(op, str):
            options_html_tex.append(op)
    images_map: Dict[str, str] = {}
    for k2, v2 in (hit.get("question_images") or {}).items():
        kk = str(k2 or "").strip()
        vv = str(v2 or "").strip()
        if not kk or not vv:
            continue
        images_map[f"[[{kk}]]"] = vv

    paper = fp.parent.name if fp.parent else "math-question-json"
    return {
        "stem_html_tex": stem_html_tex,
        "options_html_tex": options_html_tex,
        "paper": paper,
        "file": str(fp),
        "_rec_full": {
            **hit,
            "stem_html_tex": stem_html_tex,
            "options": options_html_tex,
            "images_map": images_map,
        },
    }


def _build_index(force: bool = False) -> None:
    global _INDEX, _INDEX_MTIME, _INDEX_BUILT_AT
    files = _iter_fixed_jsons()
    if not files:
        _INDEX = {}
        _INDEX_MTIME = 0
        _INDEX_BUILT_AT = time.time()
        return

    newest_mtime = max(p.stat().st_mtime for p in files)
    if not force and _INDEX and newest_mtime <= _INDEX_MTIME:
        return

    idx: Dict[str, Dict[str, Any]] = {}
    for fp in files:
        arr = _safe_load_json(fp)
        if not arr:
            continue
        paper = fp.parent.parent.name
        for item in arr:
            qid = str(item.get("qid") or "")
            if not qid:
                continue
            stem_html_tex = item.get("stem_html_tex") or item.get("stem_html") or ""
            options_html_tex: List[str] = []
            for op in item.get("options") or []:
                if isinstance(op, dict) and ("html_tex" in op or "html" in op):
                    options_html_tex.append(op.get("html_tex") or op.get("html") or "")
            if qid not in idx:
                idx[qid] = {
                    "stem_html_tex": stem_html_tex,
                    "options_html_tex": options_html_tex,
                    "paper": paper,
                    "file": str(fp),
                }

    _INDEX = idx
    _INDEX_MTIME = newest_mtime
    _INDEX_BUILT_AT = time.time()


def _lookup_qid(qid: str) -> Optional[Dict[str, Any]]:
    _build_index(force=False)
    if qid in _INDEX:
        return _INDEX[qid]
    for fp in _iter_fixed_jsons():
        arr = _safe_load_json(fp)
        if not arr:
            continue
        paper = fp.parent.parent.name
        for item in arr:
            if str(item.get("qid") or "") == qid:
                stem_html_tex = item.get("stem_html_tex") or item.get("stem_html") or ""
                options_html_tex: List[str] = []
                for op in item.get("options") or []:
                    if isinstance(op, dict) and ("html_tex" in op or "html" in op):
                        options_html_tex.append(op.get("html_tex") or op.get("html") or "")
                return {
                    "stem_html_tex": stem_html_tex,
                    "options_html_tex": options_html_tex,
                    "paper": paper,
                    "file": str(fp),
                }
    return None


ZERO_WIDTH = {"\u200B", "\u200C", "\u200D", "\uFEFF"}
EXTRA_SPACES = {
    "\u00A0",
    "\u2000",
    "\u2001",
    "\u2002",
    "\u2003",
    "\u2004",
    "\u2005",
    "\u2006",
    "\u2007",
    "\u2008",
    "\u2009",
    "\u200A",
    "\u202F",
    "\u205F",
    "\u3000",
}


def _purge_all_spaces(s: str) -> str:
    if not s:
        return s
    out = []
    for ch in str(s):
        if ch in ZERO_WIDTH or ch in EXTRA_SPACES:
            continue
        cat = unicodedata.category(ch)
        if cat and cat[0] == "Z":
            continue
        out.append(ch)
    return "".join(out)


def _norm_rel(rel: str) -> str:
    r = str(rel or "").replace("\\", "/")
    r = _purge_all_spaces(r).strip().lstrip("/")
    return r


def _quote_rel_path(rel: str) -> str:
    return "/".join(quote(seg, safe="") for seg in _norm_rel(rel).split("/") if seg)


def _external_real_paper_asset_base(folder_rel: str) -> str:
    if not REAL_PAPER_ASSET_BASE_URL:
        return ""
    parts = [REAL_PAPER_ASSET_BASE_URL]
    if REAL_PAPER_ASSET_PREFIX:
        parts.append(_quote_rel_path(REAL_PAPER_ASSET_PREFIX))
    if folder_rel:
        parts.append(_quote_rel_path(folder_rel))
    return "/".join(part.strip("/") for part in parts if part).rstrip("/") + "/"


def _real_paper_asset_folder_rel(raw_json_path: str = "", file_path: Path | None = None, subject_name: str = "") -> str:
    """
    返回静态服务器里的试卷目录，例如：
    11_数学/paper_110__xxx

    注意：静态服务器根目录是 High-School-Exam-Paper-Database，
    所以这里必须保留 11_数学 这一层，不能只返回 paper_110__xxx。
    """
    def from_text(value: str) -> str:
        value = str(value or "").replace("\\", "/").strip()
        if not value:
            return ""
        # 去掉 query/fragment，避免极端情况下被拼进路径。
        value = value.split("?", 1)[0].split("#", 1)[0]
        parts = [x for x in value.split("/") if x and x not in {".", ".."}]
        if not parts:
            return ""
        # 如果路径里已经带 High-School-Exam-Paper-Database，只取它后面的部分。
        for i, seg in enumerate(parts):
            if seg == "High-School-Exam-Paper-Database" and i + 1 < len(parts):
                parts = parts[i + 1:]
                break
        # 优先从 11_数学 / 10_语文 这种学科目录开始截。
        start = None
        for i, seg in enumerate(parts):
            if re.match(r"^\d{1,2}_.+", seg):
                start = i
                break
        if start is not None:
            parts = parts[start:]
        # 去掉最后的 paper.json。
        if parts and parts[-1].lower().endswith(".json"):
            parts = parts[:-1]
        # 如果没有学科目录，但只有 paper_xxx，数学默认补 11_数学。
        if parts and parts[0].startswith("paper_"):
            subj = str(subject_name or "")
            if "数学" in subj or not subj:
                parts = ["11_数学", *parts]
        return "/".join(parts)

    rel = from_text(raw_json_path)
    if rel:
        return rel
    if file_path is not None:
        try:
            rel = from_text(str(file_path.resolve()))
            if rel:
                return rel
        except Exception:
            pass
    return ""


def _assets_base_url_from_file(file_path: Path, folder_rel: str = "") -> str | None:
    try:
        p = file_path.resolve()
        if str(p).startswith(str(REAL_PAPER_ROOT.resolve())):
            rel = p.relative_to(REAL_PAPER_ROOT.resolve())
            asset_rel = folder_rel or _real_paper_asset_folder_rel(file_path=p) or str(rel.parent).replace("\\", "/")
            external_base = _external_real_paper_asset_base(asset_rel)
            if external_base:
                return external_base
            parts = list(rel.parts)
            if parts and str(parts[0]).startswith("paper_"):
                paper_id = str(parts[0]).split("__", 1)[0]
            elif len(parts) >= 2:
                paper_id = str(parts[1]).split("__", 1)[0]
            else:
                paper_id = str(parts[0]).split("__", 1)[0]
            return f"/api/real-papers/{quote(paper_id, safe='')}/assets/"
        if str(p).startswith(str(MATH_ROOT.resolve())):
            rel = p.relative_to(MATH_ROOT.resolve())
            paper_parts = [str(seg) for seg in list(rel.parts[:-1]) if seg]
            # 数学目录存在中文与空格，这里按段编码，避免“清洗空格”导致路径失真
            paper_dir = "/".join(quote(seg, safe="") for seg in paper_parts)
            base = "/static/math/" + paper_dir + "/"
            return base
        rel = p.relative_to(QB_ROOT)
        parts = list(rel.parts)
        if "out" in parts:
            paper_parts = parts[: parts.index("out")]
        else:
            paper_parts = parts[:-1]
        paper_parts = [_purge_all_spaces(seg) for seg in paper_parts if seg]
        paper_dir = "/".join(paper_parts)
        base = "/static/qb/" + paper_dir + "/"
        return _purge_all_spaces(base)
    except Exception:
        return None


def _find_record_in_file(fp: Path, qid: str) -> Optional[dict]:
    arr = _safe_load_json(fp)
    if not arr:
        return None
    for item in arr:
        if (
            str(item.get("qid") or "") == str(qid)
            or str(item.get("question_id") or "") == str(qid)
        ):
            return item
    return None


PH_RE = re.compile(r"\[\[[^\]]+\]\]")


def _extract_phs(stem_html_tex: str, options_html_tex: List[str]) -> List[str]:
    seen, out = set(), []

    def feed(s: str):
        if not s:
            return
        for m in PH_RE.finditer(s):
            ph = m.group(0)
            if ph not in seen:
                seen.add(ph)
                out.append(ph)

    feed(stem_html_tex or "")
    for o in options_html_tex or []:
        feed(o or "")
    return out


def _is_image_ph(ph: str) -> bool:
    try:
        inner = ph.strip()[2:-2]
        rest = inner.split(":", 1)[1] if ":" in inner else inner
        return (
            rest.startswith("image_")
            or rest.startswith("formula_")
            or rest.startswith("q_image_")
            or rest.startswith("q_formula_")
            or ("image_" in rest)
            or ("formula_" in rest)
        )
    except Exception:
        return False


def _build_used_image_map(rec_full: dict) -> Dict[str, str]:
    stem_html_tex = rec_full.get("stem_html_tex") or rec_full.get("stem_html") or ""
    options_html_tex: List[str] = []
    for op in rec_full.get("options") or []:
        if isinstance(op, dict):
            options_html_tex.append(op.get("html_tex") or op.get("html") or "")
        elif isinstance(op, str):
            options_html_tex.append(op)
    used_phs = _extract_phs(stem_html_tex, options_html_tex)
    images_map_all: Dict[str, str] = rec_full.get("images_map") or {}
    if not images_map_all:
        images_map_all = {
            f"[[{str(k).strip()}]]": str(v).strip()
            for k, v in (rec_full.get("question_images") or {}).items()
            if str(k).strip() and str(v).strip()
        }
    out: Dict[str, str] = {}
    for ph in used_phs:
        if _is_image_ph(ph) and ph in images_map_all:
            out[ph] = _norm_rel(images_map_all[ph])
    return out


def _join_full_url(base: str, rel: str) -> str:
    if not base:
        return rel or ""
    base_clean = _purge_all_spaces(str(base)).rstrip("/")
    r = _norm_rel(rel)
    if not r:
        return base_clean + "/"
    if r.startswith("http://") or r.startswith("https://") or r.startswith("/"):
        return r
    return f"{base_clean}/{r}"


def _build_images_map_full(rec_full: dict, base_paper: str) -> Dict[str, str]:
    images_rel = _build_used_image_map(rec_full)
    base_paper = _purge_all_spaces(base_paper)
    return {ph: _join_full_url(base_paper, rel) for ph, rel in images_rel.items()}


def _image_size_style(rec_full: dict, ph: str) -> str:
    for item in rec_full.get("images_index") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("placeholder") or "").strip() != ph:
            continue
        pixel = item.get("pixel") if isinstance(item.get("pixel"), dict) else {}
        css = pixel.get("css") if isinstance(pixel.get("css"), dict) else {}
        try:
            css_w = float(css.get("w") or 0)
        except Exception:
            css_w = 0
        if css_w > 0:
            return f"width:{css_w:g}px;"
    return ""


def _normalize_images_index_for_response(rec_full: dict) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in rec_full.get("images_index") or []:
        if not isinstance(item, dict):
            continue
        out.append(dict(item))
    return out


def _replace_ph_with_img(html: str, url_map: Dict[str, str], rec_full: Optional[dict] = None) -> str:
    if not html:
        return ""
    rec_full = rec_full or {}

    def repl(m: re.Match):
        ph = m.group(0)
        if ph in url_map:
            src = url_map[ph]
            size_style = _image_size_style(rec_full, ph)
            return (
                f'<img src="{src}" alt="" '
                f'style="max-width:100%;height:auto;vertical-align:middle;display:inline-block;{size_style}" '
                f'loading="lazy">'
            )
        return ph

    return PH_RE.sub(repl, html)


def _answer_image_items(rec_full: dict) -> List[dict]:
    """Return all unique local answer-image records in stable display order."""
    items: List[dict] = []
    seen: set[str] = set()
    for key in ("answer_images", "answer_inline_images"):
        raw_images = rec_full.get(key) or []
        if isinstance(raw_images, dict):
            raw_images = [raw_images]
        if not isinstance(raw_images, list):
            continue
        for item in raw_images:
            if not isinstance(item, dict):
                continue
            path = _norm_rel(str(item.get("path") or ""))
            if not path or path in seen:
                continue
            seen.add(path)
            items.append(item)
    return items


def _replace_answer_images(html_text: str, rec_full: dict, assets_base: str, query: str = "") -> str:
    """用题库已落盘的答案图片元数据替换答案 HTML 中的上游图片地址。"""
    source = str(html_text or "")
    if not source or "<img" not in source.lower():
        return source

    paths = [
        _norm_rel(str(item.get("path") or ""))
        for item in _answer_image_items(rec_full)
        if isinstance(item, dict) and str(item.get("path") or "").strip()
    ]
    if not paths:
        return re.sub(r"<img\b[^>]*>", "", source, flags=re.I)

    index = 0

    def repl(match: re.Match) -> str:
        nonlocal index
        if index >= len(paths):
            return ""
        path = paths[index]
        index += 1
        src = _join_full_url(assets_base, path)
        if query and src.startswith("/"):
            src = f"{src}{query}"
        tag = match.group(0)
        if re.search(r"\ssrc\s*=", tag, flags=re.I):
            return re.sub(r"\ssrc\s*=\s*(['\"])[\s\S]*?\1", f' src="{src}"', tag, count=1, flags=re.I)
        return tag[:-1] + f' src="{src}">'

    return re.sub(r"<img\b[^>]*>", repl, source, flags=re.I)


def _answer_images_fallback_html(rec_full: dict, assets_base: str, query: str = "") -> str:
    """Render image-only answers used by chapter practice and premium albums."""
    tags: List[str] = []
    for item in _answer_image_items(rec_full):
        if not isinstance(item, dict):
            continue
        path = _norm_rel(str(item.get("path") or ""))
        if not path:
            continue
        src = _join_full_url(assets_base, path)
        if query and src.startswith("/"):
            src = f"{src}{query}"
        tags.append(
            f'<img src="{src}" alt="答案" loading="lazy" '
            'style="display:block;width:auto;height:auto;max-width:100%;margin:10px 0;">'
        )
    return "".join(tags)


def _local_answer_assets_base(paper_id: str, authenticated_local_base: str = "") -> str:
    """Answers always use a local asset route; remote bases are for question assets only."""
    local_base = str(authenticated_local_base or "").strip()
    if local_base:
        return local_base.rstrip("/") + "/"
    key = str(paper_id or "").strip()
    if not key:
        return ""
    return f"/api/real-papers/{quote(key, safe='')}/assets/"


def _build_question_subitem_payload(
    record: Dict[str, Any],
    *,
    qid: str,
    question_no: str,
    question_type: str,
    section: str,
    subject: str,
    stem_html: str,
    options: List[str],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build the shared sub-question outline and canonical mistake items.

    ``build_question_payload`` serves virtual sources (chapter practice and
    premium albums) that are later assembled into AI-generated books.  Keep
    their platform qid/question number here: the source JSON may still carry
    a legacy id, which must never leak into submitted mistake-item keys.

    Structured source sub-questions are already embedded into ``stem_html``
    by the universal question loader.  They are therefore used for canonical
    mistake parsing but not returned as separately renderable blocks.  Inline
    fallback nodes contain metadata only, so returning them is safe: the
    shared frontend renderer filters non-renderable outline nodes while the
    mistake sidebar consumes ``mistake_items`` directly.
    """
    canonical_qid = str(qid or "").strip()
    canonical_no = str(
        question_no
        or record.get("qno")
        or record.get("question_no")
        or record.get("index")
        or ""
    ).strip()
    parser_record: Dict[str, Any] = {
        **record,
        "qid": canonical_qid,
        "question_id": canonical_qid,
        "qno": canonical_no,
        "question_no": canonical_no,
        "qtype": str(question_type or record.get("qtype") or "").strip(),
        "question_type": str(
            question_type or record.get("question_type") or record.get("qtype") or ""
        ).strip(),
        "section": str(section or record.get("section") or "").strip(),
        "stem": stem_html,
        "stem_html": stem_html,
        "question_content": stem_html,
        "options": list(options or []),
    }

    structured_sub_questions = _select_sub_questions(record, canonical_qid)
    fallback_sub_questions: List[Dict[str, Any]] = []
    parser_sub_questions: List[Dict[str, Any]] = structured_sub_questions
    if not parser_sub_questions:
        fallback_sub_questions = build_fallback_sub_questions(parser_record, subject)
        parser_sub_questions = fallback_sub_questions

    mistake_items = build_question_mistake_items(
        parser_record,
        subject=subject,
        structured_sub_questions=parser_sub_questions,
    )
    return fallback_sub_questions, mistake_items


def build_question_payload(
    qid: str,
    paper_id: str = "",
    *,
    student_id: str = "",
    account_key: str = "",
) -> Optional[Dict[str, Any]]:
    qid = str(qid or "").strip()
    requested_paper_id = str(paper_id or "").strip()
    paper_id = _resolve_question_bank_paper_id(requested_paper_id)
    if not qid:
        return None

    # 训练题源已经统一为 paper_questions。
    # 这里不再扫描旧题库 / questions.json / legacy fixed.json，避免习题本打开时落入慢速兜底路径。
    is_formal_qid = _is_active_formal_qid(qid)
    hit = _lookup_qid_in_db_real_papers(qid, paper_id=paper_id)
    # AI search returns IDs from the embedding metadata, which includes the
    # chapter exercise bank as well as formal paper_questions. Resolve those
    # IDs through the same O(1) embedding index before declaring them missing.
    if not hit and not is_formal_qid:
        hit = _lookup_latx_metadata(qid)
    if not hit and not is_formal_qid:
        return _question_bank_page_payload(
            qid,
            requested_paper_id,
            student_id=student_id,
            account_key=account_key,
        )
    if not hit:
        # Formal qids are strict canonical references. A broken canonical
        # pointer is a data-integrity error, never permission to use a linked
        # occurrence with the same source qid.
        return None

    fp = Path(hit.get("file") or "")
    rec_full = hit.get("_rec_full") if isinstance(hit.get("_rec_full"), dict) else (_find_record_in_file(fp, qid) or {})

    asset_folder_rel = str(hit.get("asset_folder_rel") or "").strip()
    local_assets_base, local_asset_query = _student_question_bank_asset_route(
        str(hit.get("paper_id") or paper_id),
        student_id,
        account_key,
    )
    resolved_asset_paper_id = str(hit.get("paper_id") or paper_id or "").strip()
    virtual_local_assets_base = (
        f"/api/real-papers/{quote(resolved_asset_paper_id, safe='')}/assets/"
        if resolved_asset_paper_id.startswith(("chapter_practice::", "premium_album::"))
        else ""
    )
    assets_base = local_assets_base or (
        virtual_local_assets_base
        or (
            _external_real_paper_asset_base(asset_folder_rel)
            if asset_folder_rel and REAL_PAPER_ASSET_BASE_URL
            else (_assets_base_url_from_file(fp, asset_folder_rel) or "")
        )
    )
    answer_assets_base = _local_answer_assets_base(resolved_asset_paper_id, local_assets_base) or assets_base
    answer_asset_query = local_asset_query if local_assets_base else ""

    images_map_rel = _build_used_image_map(rec_full)
    images_map_full = _build_images_map_full(rec_full, assets_base)
    if local_asset_query:
        images_map_full = {
            placeholder: f"{url}{local_asset_query}"
            for placeholder, url in images_map_full.items()
        }

    stem_raw = hit.get("stem_html_tex", "") or ""
    options_raw = hit.get("options_html_tex", []) or []
    stem_resolved = _replace_ph_with_img(stem_raw, images_map_full, rec_full)
    options_resolved = [_replace_ph_with_img(o or "", images_map_full, rec_full) for o in options_raw]
    answer_raw = rec_full.get("answer_html") or rec_full.get("answer") or rec_full.get("answer_text") or ""
    analysis_raw = rec_full.get("analysis_html") or rec_full.get("analysis") or ""
    if not str(answer_raw).strip():
        answer_raw = _answer_images_fallback_html(rec_full, answer_assets_base, answer_asset_query)
    answer_resolved = _replace_answer_images(answer_raw, rec_full, answer_assets_base, answer_asset_query)
    analysis_resolved = _replace_answer_images(analysis_raw, rec_full, answer_assets_base, answer_asset_query)
    subject_name = str(
        hit.get("subject_name")
        or rec_full.get("subject_name")
        or rec_full.get("subject")
        or ""
    ).strip()
    sub_questions, mistake_items = _build_question_subitem_payload(
        rec_full,
        qid=qid,
        question_no=str(hit.get("question_no") or ""),
        question_type=str(hit.get("question_type") or ""),
        section=str(hit.get("section") or ""),
        subject=subject_name,
        stem_html=stem_raw,
        options=list(options_raw),
    )

    return {
        "qid": qid,
        "paper": hit.get("paper"),
        "paper_id": hit.get("paper_id", ""),
        "question_no": hit.get("question_no", ""),
        "section": hit.get("section", ""),
        "question_type": hit.get("question_type", ""),
        "subject": subject_name,
        "source": hit.get("source", ""),
        "file": str(fp),
        "stem": stem_resolved,
        "options": options_resolved,
        "assets_base": assets_base,
        "images_map": images_map_rel,
        "images_map_full": images_map_full,
        "images_index": _normalize_images_index_for_response(rec_full),
        "stem_resolved": stem_resolved,
        "options_resolved": options_resolved,
        "answer": answer_resolved,
        "analysis": analysis_resolved,
        "sub_questions": sub_questions,
        "mistake_items": mistake_items,
    }


@bp.get("/questions/by_qid")
def questions_by_qid():
    qid = request.args.get("qid", "").strip()
    if not qid:
        return jsonify({"ok": False, "error": "missing_qid"}), 400

    paper_id = request.args.get("paper_id", "").strip()
    resp = build_question_payload(
        qid,
        paper_id=paper_id,
        student_id=request.args.get("student_id", ""),
        account_key=request.args.get("account_key", ""),
    )
    if not resp:
        return jsonify(
            {
                "ok": True,
                "data": None,
                "reason": "qid_not_found_in_paper_questions",
            }
        )

    return jsonify({"ok": True, "data": resp})


@bp.post("/questions/reindex")
def questions_reindex():
    _build_index(force=True)
    return jsonify(
        {
            "ok": True,
            "data": {"count": len(_INDEX), "built_at": _INDEX_BUILT_AT, "mtime": _INDEX_MTIME},
        }
    )
