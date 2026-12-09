# app/routes/report.py
# -*- coding: utf-8 -*-
from __future__ import annotations
from flask import Blueprint, request, jsonify
import re
import sqlite3
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from app.algorithms.mastery import (
    DEFAULT_MASTERY_POLICY,
    is_weak,
    layer_code,
    layer_label,
    mastery_status,
)
from app.db import get_connection

bp = Blueprint("report", __name__)


def _mastery_tone(value: Any) -> str:
    code = layer_code(value)
    return "strong" if code == "A" else "weak" if code == "C" else "risk"


def _decorate_mastery_tree(node: Dict[str, Any]) -> Dict[str, Any]:
    value = node.get("mastery_score", node.get("rate"))
    if value is not None:
        node["mastery_status"] = mastery_status(value)
        node["mastery_tone"] = _mastery_tone(value)
        node["is_weak"] = is_weak(value)
        node["layer_code"] = layer_code(value)
        node["layer"] = layer_label(value)
    class_value = node.get("class_avg", node.get("avg"))
    if class_value is not None:
        node["class_mastery_status"] = mastery_status(class_value)
        node["class_mastery_tone"] = _mastery_tone(class_value)
    for child in node.get("children") or []:
        _decorate_mastery_tree(child)
    return node

# === 找数据库：优先 app/education.db，其次项目根目录/education.db ===
def _find_db_path() -> Path:
    here = Path(__file__).resolve()
    cand = [
        here.parents[1] / "education.db",   # app/education.db
        here.parents[2] / "education.db",   # 项目根目录/education.db
    ]
    for p in cand:
        if p.exists():
            return p
    # 若都不存在，也用 app/education.db 路径，交给上层初始化脚本创建
    return cand[0]

DB_PATH = _find_db_path()

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

# 你前端使用的 subject 别名 → subjects.id
SUBJECT_ALIAS = {
    "chinese": 81,  # 语文
    "math":    82,  # 数学
    "english": 83,  # 英语
    "physics": 84,  # 物理
    "chem":    85,  # 化学
    "bio":     86,  # 生物
    # "politics": 87, "history": 88, "geo": 89,
}

def _as_int(s: str | int | None) -> Optional[int]:
    if s is None:
        return None
    try:
        return int(s)
    except Exception:
        return None

def _get_subject_id(subject: str | int | None) -> Optional[int]:
    if subject is None:
        return None
    if isinstance(subject, int):
        return subject
    s = str(subject).strip()
    sid = _as_int(s)
    if sid:
        return sid
    return SUBJECT_ALIAS.get(s.lower())

def _mean(vals: List[Optional[float]]) -> float:
    arr = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(arr) / len(arr), 4) if arr else 0.0


def _mean_optional(vals: List[Optional[float]]) -> Optional[float]:
    arr = [float(v) for v in vals if isinstance(v, (int, float))]
    return round(sum(arr) / len(arr), 4) if arr else None

# ---------- SQLite 元信息 ----------
def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    # pragma_table_list covers main plus attached read-only catalog databases.
    # Looking only at main.sqlite_master made virtual-student requests treat
    # formal curriculum tables as missing even though they were attached.
    row = conn.execute(
        "SELECT name FROM pragma_table_list WHERE type='table' AND name=? LIMIT 1",
        (name,)
    ).fetchone()
    return bool(row)

def _first_existing_table(conn: sqlite3.Connection, candidates: List[str]) -> Optional[str]:
    for n in candidates:
        if _table_exists(conn, n):
            return n
    return None

def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    """返回表字段集合；表不存在时返回空集合。"""
    if not _table_exists(conn, table_name):
        return set()
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    cols: set[str] = set()
    for row in rows:
        try:
            cols.add(str(row["name"]))
        except Exception:
            cols.add(str(row[1]))
    return cols


def _rate01(value: Any) -> float:
    """
    把掌握度统一压到 0~1。
    兼容：
    - 0.83
    - 83
    - "83%"
    """
    if value is None:
        return 0.0
    try:
        if isinstance(value, str):
            text = value.strip().replace("%", "")
            if not text:
                return 0.0
            num = float(text)
        else:
            num = float(value)
    except Exception:
        return 0.0

    if num > 1:
        num = num / 100.0
    if num < 0:
        return 0.0
    if num > 1:
        return 1.0
    return num


def _weighted_mean(pairs: List[Tuple[float, float]]) -> float:
    """
    pairs: [(value_0_to_1, weight), ...]
    """
    clean: List[Tuple[float, float]] = []
    for v, w in pairs:
        vv = _rate01(v)
        try:
            ww = float(w)
        except Exception:
            ww = 1.0
        if ww <= 0:
            ww = 1.0
        clean.append((vv, ww))
    if not clean:
        return 0.0
    total_w = sum(w for _, w in clean)
    if total_w <= 0:
        return 0.0
    return round(sum(v * w for v, w in clean) / total_w, 4)


def _section_knowledge_descendants(
    conn: sqlite3.Connection,
    *,
    section_ids: List[int],
    subject_id: int,
) -> Dict[int, List[int]]:
    """Map textbook section IDs to their linked knowledge-point subtrees."""
    valid = [int(sid) for sid in section_ids if sid is not None and int(sid) != -1]
    if not valid:
        return {}
    kp_rows = conn.execute(
        "SELECT id, parent_id FROM curriculum_knowledge_points WHERE subject_id=?",
        (subject_id,),
    ).fetchall()
    children: Dict[int, List[int]] = {}
    kp_ids: set[int] = set()
    for row in kp_rows:
        kid = int(row["id"])
        kp_ids.add(kid)
        if row["parent_id"] is not None:
            children.setdefault(int(row["parent_id"]), []).append(kid)

    placeholders = ",".join("?" * len(valid))
    linked_rows = conn.execute(
        f"""
        SELECT section_id, knowledge_point_id
        FROM curriculum_textbook_section_knowledge_points
        WHERE section_id IN ({placeholders})
        """,
        valid,
    ).fetchall()
    roots: Dict[int, set[int]] = {sid: set() for sid in valid}
    for row in linked_rows:
        sid = int(row["section_id"])
        kid = int(row["knowledge_point_id"])
        if kid in kp_ids:
            roots.setdefault(sid, set()).add(kid)

    # Legacy datasets sometimes used a shared numeric ID. Preserve that
    # fallback only when no explicit section-to-knowledge mapping exists.
    for sid in valid:
        if not roots.get(sid) and sid in kp_ids:
            roots[sid] = {sid}

    result: Dict[int, List[int]] = {}
    for sid, root_ids in roots.items():
        seen: set[int] = set()
        stack = list(root_ids)
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(children.get(current, []))
        if seen:
            result[sid] = list(seen)
    return result


def _load_section_mastery_from_knowledge_points(
    conn: sqlite3.Connection,
    *,
    section_ids: List[int],
    subject_id: int,
    student_id: Optional[int] = None,
    class_id: Optional[int] = None,
) -> Dict[int, float]:
    """
    从知识点掌握度表回填教材 section 的掌握度。

    你的核心链路是：
    student_question_attempts
    -> student_knowledge_question_results
    -> student_knowledge_mastery
    -> class_knowledge_mastery

    但 report/tree 原来优先读取 student_section_mastery / class_section_mastery。
    当前数据库中 section/chapter/textbook 聚合表可能为空，所以这里使用 knowledge_points
    的父子树，把某个 section 对应知识点及其后代知识点的 mastery_score 聚合成 section.rate。

    返回值仍然是 0~1。
    """
    valid_section_ids = [int(sid) for sid in section_ids if sid is not None and int(sid) != -1]
    if not valid_section_ids:
        return {}

    if not _table_exists(conn, "curriculum_knowledge_points"):
        return {}

    if student_id is None and class_id is None:
        return {}

    mode = "student" if student_id is not None else "class"
    if mode == "student":
        if not _table_exists(conn, "analytics_student_knowledge_mastery"):
            return {}
        mastery_table = "analytics_student_knowledge_mastery"
        id_col = "student_id"
        id_val = int(student_id)
        score_col = "mastery_score"
    else:
        if not _table_exists(conn, "analytics_class_knowledge_mastery"):
            return {}
        mastery_table = "analytics_class_knowledge_mastery"
        id_col = "class_id"
        id_val = int(class_id)
        score_col = "avg_mastery"

    sec_to_kps = _section_knowledge_descendants(
        conn, section_ids=valid_section_ids, subject_id=subject_id
    )
    all_needed_kps = {kid for ids in sec_to_kps.values() for kid in ids}

    if not all_needed_kps:
        return {}

    # 直接按 student/class + subject 读取，避免构造超长 IN 参数。
    practice_col = "practice_count" if mode == "student" and "practice_count" in _table_columns(conn, mastery_table) else None
    if practice_col:
        rows = conn.execute(
            f"""
            SELECT m.knowledge_point_id, m.{score_col} AS score, COALESCE(m.{practice_col}, 1) AS weight
            FROM {mastery_table} AS m
            JOIN curriculum_knowledge_points AS kp
              ON kp.id = m.knowledge_point_id
            WHERE m.{id_col} = ?
              AND kp.subject_id = ?
            """,
            (id_val, subject_id),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT m.knowledge_point_id, m.{score_col} AS score, 1 AS weight
            FROM {mastery_table} AS m
            JOIN curriculum_knowledge_points AS kp
              ON kp.id = m.knowledge_point_id
            WHERE m.{id_col} = ?
              AND kp.subject_id = ?
            """,
            (id_val, subject_id),
        ).fetchall()

    kp_score: Dict[int, Tuple[float, float]] = {}
    for row in rows:
        kid = int(row["knowledge_point_id"])
        if kid not in all_needed_kps:
            continue
        kp_score[kid] = (_rate01(row["score"]), float(row["weight"] or 1))

    result: Dict[int, float] = {}
    for sid, ids in sec_to_kps.items():
        pairs = [kp_score[kid] for kid in ids if kid in kp_score]
        if pairs:
            result[sid] = _weighted_mean(pairs)

    return result


def _load_class_section_mastery_from_students(
    conn: sqlite3.Connection,
    *,
    section_ids: List[int],
    subject_id: int,
    class_id: int,
) -> Dict[int, float]:
    """按班级内“有练习数据的学生”计算各教材节点的算术平均掌握度。"""
    valid_section_ids = [int(sid) for sid in section_ids if sid is not None and int(sid) != -1]
    if not valid_section_ids or not _table_exists(conn, "analytics_student_knowledge_mastery"):
        return {}

    sec_to_kps = _section_knowledge_descendants(
        conn, section_ids=valid_section_ids, subject_id=subject_id
    )
    needed = {kid for ids in sec_to_kps.values() for kid in ids}
    if not needed:
        return {}

    rows = conn.execute(
        """
        SELECT m.student_id, m.knowledge_point_id, m.mastery_score,
               COALESCE(m.practice_count, 0) AS practice_count
        FROM analytics_student_knowledge_mastery AS m
        JOIN student_profiles AS student ON student.id=m.student_id
        JOIN curriculum_knowledge_points AS kp ON kp.id=m.knowledge_point_id
        WHERE student.class_id=? AND kp.subject_id=?
          AND COALESCE(m.practice_count, 0) > 0
        """,
        (class_id, subject_id),
    ).fetchall()
    by_student: Dict[int, Dict[int, Tuple[float, float]]] = {}
    for row in rows:
        kid = int(row["knowledge_point_id"])
        if kid not in needed:
            continue
        by_student.setdefault(int(row["student_id"]), {})[kid] = (
            _rate01(row["mastery_score"]),
            float(row["practice_count"] or 0),
        )

    result: Dict[int, float] = {}
    for sid, ids in sec_to_kps.items():
        student_values: List[float] = []
        for scores in by_student.values():
            pairs = [scores[kid] for kid in ids if kid in scores and scores[kid][1] > 0]
            if pairs:
                student_values.append(_weighted_mean(pairs))
        if student_values:
            # 班均的分母只包含该节点下确实有练习数据的学生，每名学生权重相同。
            result[sid] = _mean(student_values)
    return result


def _load_class_section_layer_mastery_from_students(
    conn: sqlite3.Connection,
    *,
    section_ids: List[int],
    class_id: int,
) -> Tuple[Dict[int, Dict[str, Optional[float]]], Dict[int, Dict[str, int]]]:
    """Re-layer students independently for every section mastery node."""
    valid = [int(sid) for sid in section_ids if sid is not None and int(sid) != -1]
    if not valid:
        return {}, {}
    placeholders = ",".join("?" * len(valid))
    rows = conn.execute(
        f"""
        SELECT section.student_id, section.section_id,
               section.mastery_score AS section_mastery
        FROM analytics_student_section_mastery AS section
        JOIN student_profiles AS student ON student.id=section.student_id
        WHERE student.class_id=?
          AND section.section_id IN ({placeholders})
          AND COALESCE(section.practice_count, 0) > 0
        """,
        (class_id, *valid),
    ).fetchall()
    by_section: Dict[int, Dict[str, List[float]]] = {
        sid: {"A": [], "B": [], "C": []} for sid in valid
    }
    for row in rows:
        layer = layer_code(row["section_mastery"])
        by_section[int(row["section_id"])][layer].append(
            _rate01(row["section_mastery"])
        )
    layer_avg_by_section: Dict[int, Dict[str, Optional[float]]] = {}
    layer_count_by_section: Dict[int, Dict[str, int]] = {}
    for section_id, buckets in by_section.items():
        layer_avg_by_section[section_id] = {
            layer: _mean_optional(values) for layer, values in buckets.items()
        }
        layer_count_by_section[section_id] = {
            layer: len(values) for layer, values in buckets.items()
        }
    return layer_avg_by_section, layer_count_by_section


def _load_student_section_practice_question_ids(
    conn: sqlite3.Connection,
    *,
    section_ids: List[int],
    subject_id: int,
    student_id: int,
) -> Dict[int, set[str]]:
    """Return unique practiced question IDs for every textbook section."""
    valid = [int(sid) for sid in section_ids if sid is not None and int(sid) != -1]
    if not valid:
        return {}
    sec_to_kps = _section_knowledge_descendants(
        conn, section_ids=valid, subject_id=subject_id
    )

    kp_questions: Dict[int, set[str]] = {}
    for row in conn.execute(
        """
        SELECT r.knowledge_point_id, r.question_id
        FROM analytics_student_knowledge_question_results AS r
        JOIN curriculum_knowledge_points AS kp ON kp.id=r.knowledge_point_id
        WHERE r.student_id=? AND kp.subject_id=?
        """,
        (student_id, subject_id),
    ).fetchall():
        qid = str(row["question_id"] or "").strip()
        if qid:
            kp_questions.setdefault(int(row["knowledge_point_id"]), set()).add(qid)
    result: Dict[int, set[str]] = {}
    for sid, knowledge_ids in sec_to_kps.items():
        qids: set[str] = set()
        for kid in knowledge_ids:
            qids.update(kp_questions.get(kid, set()))
        if qids:
            result[sid] = qids
    return result

# ---------- 12 位节 ID 工具：SSBBCCDDFFGG ----------
def _id12(n: int | str) -> str:
    s = str(n)
    return s.zfill(12)[:12]  # 防御：不足补零，超出截断

def _parts(id12: str) -> Tuple[int, int, int, int, int, int]:
    s = _id12(id12)
    return (
        int(s[0:2]),  # SS
        int(s[2:4]),  # BB
        int(s[4:6]),  # CC
        int(s[6:8]),  # DD
        int(s[8:10]), # FF
        int(s[10:12]) # GG
    )

def _sec_level(id12: str) -> int:
    """
    依据末尾 0 判级：
      ...0000 → L2（节，DD 有值、FF=00、GG=00）
      ...00   → L3（小节，FF 有值、GG=00）
      其他    → L4（小小节，GG 有值）
    """
    s = _id12(id12)
    if s.endswith("0000"):
        return 2
    if s.endswith("00"):
        return 3
    return 4

_SECTION_NO_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)")
_CHAPTER_SECTION_RE = re.compile(r"^\s*第\s*([0-9一二三四五六七八九十百千万零〇两]+)\s*[章节]")
_CN_ITEM_RE = re.compile(r"^\s*([一二三四五六七八九十百千万零〇两]+)(?=[\s　、，,.．])")

_CN_NUM_MAP = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

def _parse_cn_num(text: str | None) -> Optional[int]:
    s = str(text or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    section = 0
    number = 0
    units = {"十": 10, "百": 100, "千": 1000}
    for ch in s:
        if ch in _CN_NUM_MAP:
            number = _CN_NUM_MAP[ch]
        elif ch in units:
            unit = units[ch]
            section += (number or 1) * unit
            number = 0
        elif ch == "万":
            total += (section + number or 1) * 10000
            section = 0
            number = 0
        else:
            return None
    return total + section + number

def _section_no_parts(name: str | None) -> Tuple[int, ...]:
    """Parse section titles like 1.1 / 1.5.1 / 1.2.3.4."""
    m = _SECTION_NO_RE.match(str(name or ""))
    if not m:
        return ()
    try:
        return tuple(int(p) for p in m.group(1).split(".") if p != "")
    except Exception:
        return ()

def _section_cn_level(name: str | None) -> Tuple[int, Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]] | None:
    text = str(name or "")
    m = _CHAPTER_SECTION_RE.match(text)
    if m:
        n = _parse_cn_num(m.group(1))
        if n is not None:
            return 2, (n,), (n,), (n,)
    m = _CN_ITEM_RE.match(text)
    if m:
        n = _parse_cn_num(m.group(1))
        if n is not None:
            return 3, (), (n,), (n,)
    return None

def _section_hierarchy(row: sqlite3.Row) -> Tuple[int, Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]]:
    """
    Return (level, l2_key, l3_key, sort_key).
    Prefer numbering in section.name: 1.1 => L2, 1.5.1 => L3, 1.5.1.2 => L4.
    Fall back to the legacy 12-digit section id rule when the title has no number.
    """
    sid = int(row["id"])
    nums = _section_no_parts(row["name"])
    if nums:
        if len(nums) <= 2:
            return 2, nums, nums, nums
        if len(nums) == 3:
            return 3, nums[:2], nums, nums
        return 4, nums[:2], nums[:3], nums

    cn = _section_cn_level(row["name"])
    if cn:
        return cn

    lvl = _sec_level(sid)
    dd, ff, gg = _key_dd(sid), _key_ff(sid), _key_gg(sid)
    if lvl == 2:
        return 2, (dd,), (dd,), (dd,)
    if lvl == 3:
        return 3, (dd,), (dd, ff), (dd, ff)
    return 4, (dd,), (dd, ff), (dd, ff, gg)

def _key_dd(id12: str) -> int:
    return _parts(id12)[3]  # DD

def _key_ff(id12: str) -> int:
    return _parts(id12)[4]  # FF

def _key_gg(id12: str) -> int:
    return _parts(id12)[5]  # GG

# -----------------------------
# 1) 列书：GET /api/report/textbooks?subject=math|84
# -----------------------------
@bp.get("/report/books")
def list_books():
    subject = request.args.get("subject")
    subject_id = _get_subject_id(subject)
    if not subject_id:
        return jsonify({"ok": False, "error": "invalid_subject"}), 400

    # 与 catalog / Config.SQLITE_PATH 使用同一库，避免 app/education.db 与根目录 education.db 混用
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, name FROM curriculum_textbooks WHERE subject_id=? ORDER BY id",
            (subject_id,),
        ).fetchall()
    finally:
        conn.close()
    books = [{"id": str(r[0]), "name": r[1]} for r in rows]
    return jsonify({"ok": True, "data": {"subject_id": subject_id, "books": books}})


def _build_kp_forest_chapter(rows: List[Tuple[Any, ...]]) -> List[Dict[str, Any]]:
    """与 catalog 知识点树一致：rows 每行 (id, name, parent_id)，来自 get_connection 元组行"""
    triples: List[Tuple[int, str, Optional[int]]] = [
        (int(r[0]), r[1], (int(r[2]) if r[2] is not None else None)) for r in rows
    ]
    by_id: Dict[int, Dict[str, Any]] = {}
    for kid, name, pid in triples:
        by_id[kid] = {"id": str(kid), "title": name, "children": []}
    roots: List[Dict[str, Any]] = []
    for kid, name, pid in triples:
        node = by_id[kid]
        if pid is not None and pid in by_id:
            by_id[pid]["children"].append(node)
        else:
            roots.append(node)
    for node in roots:
        node["weight"] = "15%"
    return roots


@bp.get("/report/chapters")
def report_list_chapters():
    """与 GET /api/catalog/textbook_chapters 同结构；旧进程未注册 catalog 蓝图时前端可回退到此接口。"""
    book_id = request.args.get("book_id", type=int)
    if book_id is None:
        return jsonify({"code": 400, "message": "缺少 book_id", "data": []}), 400
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, name FROM curriculum_textbook_chapters
            WHERE book_id = ?
            ORDER BY COALESCE(order_num, id), id
            """,
            (book_id,),
        ).fetchall()
    finally:
        conn.close()
    data = [{"id": str(r[0]), "title": r[1]} for r in rows]
    return jsonify({"code": 200, "message": "操作成功", "data": data})


@bp.get("/report/chapter-knowledge-tree")
def report_chapter_knowledge_tree():
    """与 GET /api/catalog/knowledge-tree 同结构。"""
    chapter_id = request.args.get("chapter_id", type=int)
    if chapter_id is None:
        return jsonify({"code": 400, "message": "缺少 chapter_id", "data": []}), 400
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT kp.id, kp.name, kp.parent_id
            FROM curriculum_textbook_sections sec
            JOIN curriculum_textbook_section_knowledge_points skp ON skp.section_id = sec.id
            JOIN curriculum_knowledge_points kp ON kp.id = skp.knowledge_point_id
            WHERE sec.chapter_id = ?
            """,
            (chapter_id,),
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        return jsonify({"code": 200, "message": "操作成功", "data": []})
    forest = _build_kp_forest_chapter(rows)
    return jsonify({"code": 200, "message": "操作成功", "data": forest})


# --------------------------------------------
# 2) 树：GET /api/report/tree?student_id=...&subject=...&book_id=...
#    班级仅聚合：GET /api/report/tree?aggregate=class&class_id=...&subject=...&book_id=...
# 返回结构：{id,title,rate,avg,trend,children:[...] }  // 嵌套：章→节(L2)→小节(L3)→小小节(L4)
# --------------------------------------------
@bp.get("/report/tree")
def report_tree():
    class_id_param = _as_int(request.args.get("class_id"))
    student_id = _as_int(request.args.get("student_id"))
    # 前端可能传 subject（与 report 一致）或 subject_id（与 catalog 一致）
    subject = request.args.get("subject") or request.args.get("subject_id")
    book_id = _as_int(request.args.get("book_id"))
    subject_id = _get_subject_id(subject)

    # 班级整树：带 class_id 且不带 student_id（不依赖 aggregate=class，避免代理丢参）
    class_only = class_id_param is not None and student_id is None
    if not (subject_id and book_id):
        return jsonify({"ok": False, "error": "missing_params"}), 400
    if not class_only and not student_id:
        return jsonify({"ok": False, "error": "missing_params"}), 400
    if class_only and not class_id_param:
        return jsonify({"ok": False, "error": "missing_params"}), 400

    conn = get_connection()
    conn.row_factory = sqlite3.Row
    try:
        if class_only:
            class_id = int(class_id_param)
        else:
            # 学生所在班级（用于算班级均值）
            stu = conn.execute(
                "SELECT class_id FROM student_profiles WHERE id=?",
                (student_id,),
            ).fetchone()
            if not stu:
                return jsonify({"ok": False, "error": "student_not_found"}), 404
            class_id = int(stu["class_id"])

        # 书信息
        book = conn.execute(
            "SELECT id, name FROM curriculum_textbooks WHERE id=? AND subject_id=?",
            (book_id, subject_id),
        ).fetchone()
        if not book:
            return jsonify({"ok": False, "error": "book_not_found"}), 404

        # 章
        textbook_chapters = conn.execute(
            "SELECT id, name, COALESCE(order_num, 0) AS ord FROM curriculum_textbook_chapters WHERE book_id=? ORDER BY ord, id",
            (book_id,),
        ).fetchall()
        ch_ids = [int(r["id"]) for r in textbook_chapters] or [-1]

        # 章→节（注意：textbook_sections 表里混合了 L2/L3/L4；这里一次性拉出）
        q = f"""
            SELECT id, chapter_id, name, COALESCE(order_num, 0) AS ord
            FROM curriculum_textbook_sections
            WHERE chapter_id IN ({",".join("?"*len(ch_ids))})
            ORDER BY chapter_id, ord, id
        """
        sec_rows = conn.execute(q, ch_ids).fetchall()
        sec_ids = [int(r["id"]) for r in sec_rows] or [-1]

        # 班级节层均值直接读取提交时同步维护的物化汇总表。
        if sec_ids and sec_ids != [-1]:
            q = f"""
                SELECT section_id, avg_mastery, COALESCE(student_count, 0) AS student_count
                FROM analytics_class_section_mastery
                WHERE class_id=? AND section_id IN ({','.join('?'*len(sec_ids))})
            """
            csm_rows = conn.execute(q, (class_id, *sec_ids)).fetchall()
        else:
            csm_rows = []
        class_sec_avg: Dict[int, float] = {
            int(r["section_id"]): _rate01(r["avg_mastery"]) for r in csm_rows
        }
        class_sec_evidence: Dict[int, float] = {
            int(r["section_id"]): float(r["student_count"] or 0) for r in csm_rows
        }
        if class_only:
            class_sec_layer_avg, class_sec_layer_count = _load_class_section_layer_mastery_from_students(
                conn,
                section_ids=sec_ids,
                class_id=class_id,
            )
        else:
            class_sec_layer_avg, class_sec_layer_count = {}, {}

        # 学生节层掌握度（个人模式）；班级模式：节上 rate 用班级均值（与 avg 一致）
        if not class_only and sec_ids and sec_ids != [-1]:
            q = f"""
                SELECT section_id, mastery_score, COALESCE(practice_count, 0) AS practice_count
                FROM analytics_student_section_mastery
                WHERE student_id=? AND section_id IN ({','.join('?'*len(sec_ids))})
            """
            sec_rates_rows = conn.execute(q, (student_id, *sec_ids)).fetchall()
            sec_rate_map: Dict[int, float] = {
                int(r["section_id"]): _rate01(r["mastery_score"]) for r in sec_rates_rows
            }
            sec_weight_map: Dict[int, float] = {
                int(r["section_id"]): float(r["practice_count"] or 0) for r in sec_rates_rows
            }
        elif class_only and sec_ids and sec_ids != [-1]:
            sec_rate_map = {
                int(sid): float(class_sec_avg.get(int(sid), 0.0))
                for sid in sec_ids
                if sid != -1 and int(sid) in class_sec_avg
            }
            sec_weight_map = dict(class_sec_evidence)
        else:
            sec_rate_map = {}
            sec_weight_map = {}

        # 章层：个人用 student_chapter_mastery；班级模式用 class_chapter_mastery 作为「当前展示 rate」
        ch_avg_rows = conn.execute(
            "SELECT chapter_id, avg_mastery, COALESCE(student_count,0) AS student_count FROM analytics_class_chapter_mastery WHERE class_id=? AND chapter_id IN ({})".format(
                ",".join("?" * len(ch_ids))
            ),
            (class_id, *ch_ids),
        ).fetchall() if ch_ids and ch_ids != [-1] else []
        cls_ch_avg: Dict[int, float] = {
            int(r["chapter_id"]): _rate01(r["avg_mastery"]) for r in ch_avg_rows
        }
        cls_ch_weight: Dict[int, float] = {
            int(r["chapter_id"]): float(r["student_count"] or 0) for r in ch_avg_rows
        }
        if not class_only and ch_ids and ch_ids != [-1]:
            ch_rate_rows = conn.execute(
                "SELECT chapter_id, mastery_score, COALESCE(practice_count,0) AS practice_count FROM analytics_student_chapter_mastery WHERE student_id=? AND chapter_id IN ({})".format(
                    ",".join("?" * len(ch_ids))
                ),
                (student_id, *ch_ids),
            ).fetchall()
            stu_ch_rate: Dict[int, float] = {
                int(r["chapter_id"]): _rate01(r["mastery_score"]) for r in ch_rate_rows
            }
            chapter_weight_map: Dict[int, float] = {
                int(r["chapter_id"]): float(r["practice_count"] or 0) for r in ch_rate_rows
            }
        else:
            stu_ch_rate = dict(cls_ch_avg)
            chapter_weight_map = dict(cls_ch_weight)

        # 书层
        stu_book_row = None if class_only else conn.execute(
            "SELECT mastery_score, COALESCE(practice_count,0) AS practice_count FROM analytics_student_textbook_mastery WHERE student_id=? AND book_id=?",
            (student_id, book_id),
        ).fetchone()
        cls_book_row = conn.execute(
            "SELECT avg_mastery, COALESCE(student_count,0) AS student_count FROM analytics_class_textbook_mastery WHERE class_id=? AND book_id=?",
            (class_id, book_id),
        ).fetchone()

        # ========== 构造“真嵌套”：章 -> L2(DD..0000) -> L3(DDFF..00) -> L4(DDFFGG) ==========
        # 先把 textbook_sections 分到各章
        ch_to_secs: Dict[int, List[sqlite3.Row]] = {int(cid): [] for cid in ch_ids}
        for r in sec_rows:
            ch_to_secs.setdefault(int(r["chapter_id"]), []).append(r)

        def _mk_leaf_node(sec_id: int, title: str) -> Dict[str, Any]:
            """通用：用 sec_id 取 rate/avg（若无则 0），children=None 的叶子节点（用于 L4 或“没有子”的 L3/L2）。"""
            practice_count = float(sec_weight_map.get(sec_id, 0.0))
            rate = _rate01(sec_rate_map.get(sec_id, 0.0)) if practice_count > 0 or class_only else None
            avg = _rate01(class_sec_avg[sec_id]) if sec_id in class_sec_avg else None
            return {
                "id": f"sec:{sec_id}",
                "title": title,
                "rate": round(rate, 4) if rate is not None else None,
                "mastery_score": round(rate, 4) if rate is not None else None,
                "avg": round(avg, 4) if avg is not None else None,
                "class_avg": round(avg, 4) if avg is not None else None,
                "trend": 0,
                "practice_count": practice_count,
                "layer_avg": dict(class_sec_layer_avg.get(sec_id) or {}),
                "layer_count": dict(class_sec_layer_count.get(sec_id) or {}),
                "_weight": practice_count,
                "children": None
            }

        def _rollup_layer_stats(children: List[Dict[str, Any]]) -> Tuple[Dict[str, Optional[float]], Dict[str, int]]:
            averages: Dict[str, Optional[float]] = {}
            counts: Dict[str, int] = {}
            for layer in ("A", "B", "C"):
                pairs = []
                for child in children:
                    value = (child.get("layer_avg") or {}).get(layer)
                    count = int((child.get("layer_count") or {}).get(layer) or 0)
                    if value is not None and count > 0:
                        pairs.append((float(value), float(count)))
                averages[layer] = _weighted_mean(pairs) if pairs else None
                counts[layer] = max(
                    (int((child.get("layer_count") or {}).get(layer) or 0) for child in children),
                    default=0,
                )
            return averages, counts

        def _finalize_nonleaf(node: Dict[str, Any]) -> Dict[str, Any]:
            """
            非叶节点：rate/avg 优先用自身（若有该 sec_id 的掌握度），否则取 children 均值；
            children 为空则置为 None。
            """
            sid = None
            if isinstance(node.get("id"), str) and node["id"].startswith("sec:"):
                try:
                    sid = int(node["id"].split(":")[1])
                except Exception:
                    sid = None
            ch = node.get("children") or []
            if sid is not None and sid in sec_rate_map:
                # 个人掌握度只取个人缓存；学生未练时可由有证据的子节点回卷。
                node["_weight"] = float(sec_weight_map.get(sid, 0.0))
                node["rate"] = round(_rate01(sec_rate_map.get(sid, 0.0)), 4) if node["_weight"] > 0 or class_only else None
            else:
                weighted_children = [
                    (c.get("rate"), float(c.get("_weight") or 0.0))
                    for c in ch
                    if float(c.get("_weight") or 0.0) > 0
                ]
                node["_weight"] = sum(float(c.get("_weight") or 0.0) for c in ch)
                node["rate"] = _weighted_mean(weighted_children) if weighted_children else None

            # 班均与当前学生是否练过无关。只要班级汇总表有该小节，必须保留；
            # 仅在该节点没有自身班均缓存时，才从子节点回卷。
            if sid is not None and sid in class_sec_avg:
                node["avg"] = round(_rate01(class_sec_avg[sid]), 4)
            else:
                node["avg"] = _mean_optional([c.get("avg") for c in ch])
            if sid is not None and sid in class_sec_layer_avg:
                node["layer_avg"] = dict(class_sec_layer_avg.get(sid) or {})
                node["layer_count"] = dict(class_sec_layer_count.get(sid) or {})
            else:
                node["layer_avg"], node["layer_count"] = _rollup_layer_stats(ch)
            node["practice_count"] = node["_weight"]
            node["mastery_score"] = node["rate"]
            node["class_avg"] = node["avg"]
            node["children"] = ch or None
            return node

        def build_chapter_tree(ch_id: int, ch_name: str) -> Dict[str, Any]:
            secs = ch_to_secs.get(ch_id, [])  # 本章下所有 textbook_sections（含 L2/L3/L4）
            if not secs:
                # 空章：没有缓存证据时明确返回暂无数据，不伪造 0 分。
                rate = _rate01(stu_ch_rate[ch_id]) if ch_id in stu_ch_rate else None
                avg = _rate01(cls_ch_avg[ch_id]) if ch_id in cls_ch_avg else None
                return {
                    "id": f"ch:{ch_id}",
                    "title": ch_name,
                    "rate": round(rate, 4) if rate is not None else None,
                    "mastery_score": round(rate, 4) if rate is not None else None,
                    "avg": round(avg, 4) if avg is not None else None,
                    "class_avg": round(avg, 4) if avg is not None else None,
                    "trend": 0,
                    "children": [],
                    "_weight": 0.0,
                }

            # 1) 按层级拆桶
            section_meta = []
            current_l2_key: Tuple[int, ...] | None = None
            for s in secs:
                lvl, l2_key, l3_key, sort_key = _section_hierarchy(s)
                if lvl == 2:
                    current_l2_key = l2_key
                elif not l2_key:
                    parent_key = current_l2_key or (0,)
                    l2_key = parent_key
                    l3_key = parent_key + l3_key
                    sort_key = parent_key + sort_key
                section_meta.append(
                    {
                        "row": s,
                        "level": lvl,
                        "l2_key": l2_key,
                        "l3_key": l3_key,
                        "sort_key": sort_key,
                    }
                )

            L2_new = [m for m in section_meta if m["level"] == 2]
            L3_new = [m for m in section_meta if m["level"] == 3]
            L4_new = [m for m in section_meta if m["level"] == 4]
            l2_to_node: Dict[Tuple[int, ...], Dict[str, Any]] = {}
            l3_to_node: Dict[Tuple[int, ...], Dict[str, Any]] = {}

            def _virtual_node(key: Tuple[int, ...], title: str) -> Dict[str, Any]:
                return {
                    "id": f"virtual:{ch_id}:{'.'.join(str(x) for x in key)}",
                    "title": title,
                    "rate": 0.0,
                    "mastery_score": 0.0,
                    "avg": 0.0,
                    "class_avg": 0.0,
                    "trend": 0,
                    "children": [],
                    "_sort": key,
                }

            for m in L2_new:
                s = m["row"]
                sid = int(s["id"])
                node = _mk_leaf_node(sid, s["name"])
                node["children"] = []
                node["_sort"] = m["sort_key"]
                l2_to_node[m["l2_key"]] = node

            for m in L3_new:
                l2_key = m["l2_key"]
                if l2_key not in l2_to_node:
                    l2_to_node[l2_key] = _virtual_node(l2_key, "（未分节）")

            for m in L3_new:
                s = m["row"]
                sid = int(s["id"])
                node = _mk_leaf_node(sid, s["name"])
                node["children"] = []
                node["_sort"] = m["sort_key"]
                l3_to_node[m["l3_key"]] = node
                l2_to_node[m["l2_key"]]["children"].append(node)

            for m in L4_new:
                s = m["row"]
                sid = int(s["id"])
                leaf = _mk_leaf_node(sid, s["name"])
                leaf["_sort"] = m["sort_key"]
                l2_key = m["l2_key"]
                l3_key = m["l3_key"]
                if l2_key not in l2_to_node:
                    l2_to_node[l2_key] = _virtual_node(l2_key, "（未分节）")
                if l3_key not in l3_to_node:
                    new_L3 = _virtual_node(l3_key, "（未分小节）")
                    l2_to_node[l2_key]["children"].append(new_L3)
                    l3_to_node[l3_key] = new_L3
                l3_to_node[l3_key]["children"].append(leaf)

            for L2 in l2_to_node.values():
                L2["children"] = sorted(
                    L2.get("children") or [],
                    key=lambda n: tuple(n.get("_sort") or ()),
                )
                for L3 in L2["children"]:
                    L3["children"] = sorted(
                        L3.get("children") or [],
                        key=lambda n: tuple(n.get("_sort") or ()),
                    )

            L2_nodes_sorted = sorted(
                l2_to_node.values(),
                key=lambda n: tuple(n.get("_sort") or ()),
            )
            for L2 in L2_nodes_sorted:
                for L3 in (L2.get("children") or []):
                    _finalize_nonleaf(L3)
                _finalize_nonleaf(L2)

            chapter_pairs = [
                (node.get("rate"), float(node.get("_weight") or 0.0))
                for node in L2_nodes_sorted
                if float(node.get("_weight") or 0.0) > 0
            ]
            chapter_fallback = _weighted_mean(chapter_pairs) if chapter_pairs else 0.0
            chapter_weight = float(chapter_weight_map.get(ch_id, 0.0))

            def _drop_internal_sort(node: Dict[str, Any]) -> Dict[str, Any]:
                node.pop("_sort", None)
                node.pop("_weight", None)
                for child in node.get("children") or []:
                    _drop_internal_sort(child)
                return node

            for L2 in L2_nodes_sorted:
                _drop_internal_sort(L2)

            ch_rate = _rate01(stu_ch_rate.get(ch_id, chapter_fallback)) if chapter_weight > 0 or class_only else None
            ch_avg = _rate01(cls_ch_avg[ch_id]) if ch_id in cls_ch_avg else None
            chapter_layer_avg, chapter_layer_count = _rollup_layer_stats(L2_nodes_sorted)
            return {
                "id": f"ch:{ch_id}",
                "title": ch_name,
                "rate": round(ch_rate, 4) if ch_rate is not None else None,
                "mastery_score": round(ch_rate, 4) if ch_rate is not None else None,
                "avg": round(ch_avg, 4) if ch_avg is not None else None,
                "class_avg": round(ch_avg, 4) if ch_avg is not None else None,
                "layer_avg": chapter_layer_avg,
                "layer_count": chapter_layer_count,
                "trend": 0,
                "_weight": chapter_weight,
                "practice_count": chapter_weight,
                "children": L2_nodes_sorted,
            }

            L2_list: List[sqlite3.Row] = []  # DD..0000
            L3_list: List[sqlite3.Row] = []  # DDFF..00
            L4_list: List[sqlite3.Row] = []  # DDFFGG
            for s in secs:
                sid = int(s["id"])
                lvl = _sec_level(sid)
                if lvl == 2:
                    L2_list.append(s)
                elif lvl == 3:
                    L3_list.append(s)
                else:
                    L4_list.append(s)

            # 2) L2 建桶（按 DD）
            dd_to_L2node: Dict[int, Dict[str, Any]] = {}
            for s in L2_list:
                sid = int(s["id"])
                title = s["name"]
                node = _mk_leaf_node(sid, title)  # 先当叶，稍后若有 L3/L4 挂上再 finalize
                node["children"] = []  # 预留 children
                dd_to_L2node[_key_dd(sid)] = node

            # 3) 先为 L3 建父桶（L2），没有 L2 时补 “（未分节）”
            for s in L3_list:
                sid = int(s["id"]); dd = _key_dd(sid)
                if dd not in dd_to_L2node:
                    # 没有 L2 头，创建一个“未分节”占位（无 sec_id 掌握度，稍后按子均值算）
                    dd_to_L2node[dd] = {
                        "id": f"sec:{_id12(str(ch_id)[:6] + str(dd).zfill(2) + '0000')}",  # 构造一个规范 id
                        "title": "（未分节）",
                        "rate": 0.0,
                        "avg":  0.0,
                        "trend": 0,
                        "children": []
                    }

            # 4) 对 L3 建图：dd→(ff→L3node)
            ddff_to_L3node: Dict[Tuple[int, int], Dict[str, Any]] = {}
            for s in L3_list:
                sid = int(s["id"])
                dd, ff = _key_dd(sid), _key_ff(sid)
                title = s["name"]
                node = _mk_leaf_node(sid, title)
                node["children"] = []
                ddff_to_L3node[(dd, ff)] = node
                # 挂到对应 L2
                dd_to_L2node[dd]["children"].append(node)

            # 5) L4 归位：挂到 (dd,ff) 对应的 L3；若找不到 L3，就补一个“未分小节”再挂
            for s in L4_list:
                sid = int(s["id"])
                dd, ff = _key_dd(sid), _key_ff(sid)
                title = s["name"]
                leaf = _mk_leaf_node(sid, title)
                key = (dd, ff)
                if key not in ddff_to_L3node:
                    # 对应 L3 不存在，补一个“未分小节”
                    parent_L2 = dd_to_L2node.setdefault(dd, {
                        "id": f"sec:{_id12(str(ch_id)[:6] + str(dd).zfill(2) + '0000')}",
                        "title": "（未分节）",
                        "rate": 0.0, "avg": 0.0, "trend": 0, "children": []
                    })
                    new_L3 = {
                        "id": f"sec:{_id12(str(ch_id)[:6] + str(dd).zfill(2) + str(ff).zfill(2) + '00')}",
                        "title": "（未分小节）",
                        "rate": 0.0, "avg": 0.0, "trend": 0, "children": []
                    }
                    parent_L2["children"].append(new_L3)
                    ddff_to_L3node[key] = new_L3
                ddff_to_L3node[key]["children"].append(leaf)

            # 6) 排序：L2 按 dd；L3 按 ff；L4 按 gg
            for L2 in dd_to_L2node.values():
                # L3 children 排序
                L2["children"] = sorted(L2.get("children") or [], key=lambda n: _key_ff(n["id"].split(":")[1]))
                # 每个 L3 的 L4 排序
                for L3 in L2["children"]:
                    kids = L3.get("children") or []
                    kids_sorted = sorted(kids, key=lambda n: _key_gg(n["id"].split(":")[1]))
                    L3["children"] = kids_sorted

            L2_nodes_sorted = [dd_to_L2node[k] for k in sorted(dd_to_L2node.keys())]

            # 7) 回填非叶节点 rate/avg（优先自身掌握度，否则取子均值）
            for L2 in L2_nodes_sorted:
                for L3 in (L2.get("children") or []):
                    _finalize_nonleaf(L3)
                _finalize_nonleaf(L2)

            # 8) 章节点：rate/avg 优先聚合，否则用子均值
            ch_rate = _rate01(stu_ch_rate.get(ch_id, _mean([n["rate"] for n in L2_nodes_sorted])))
            ch_avg = 0.0 if not class_only else _rate01(cls_ch_avg.get(ch_id, _mean([n["avg"] for n in L2_nodes_sorted])))
            return {
                "id": f"ch:{ch_id}",
                "title": ch_name,
                "rate": round(ch_rate, 4),
                "mastery_score": round(ch_rate, 4),
                "avg": round(ch_avg, 4),
                "class_avg": round(ch_avg, 4),
                "trend": 0,
                "children": L2_nodes_sorted
            }

        # 构造所有章
        chapter_nodes: List[Dict[str, Any]] = []
        for ch in textbook_chapters:
            cid = int(ch["id"])
            node = build_chapter_tree(cid, ch["name"])
            chapter_nodes.append(node)

        # 书层
        root_rate = (
            _rate01(cls_book_row["avg_mastery"])
            if class_only and cls_book_row
            else _rate01(stu_book_row["mastery_score"])
            if stu_book_row
            else None
        )
        root_avg = _rate01(cls_book_row["avg_mastery"]) if cls_book_row else None
        root_weight = (
            float(cls_book_row["student_count"] or 0)
            if class_only and cls_book_row
            else float(stu_book_row["practice_count"] or 0)
            if stu_book_row
            else 0.0
        )
        root = {
            "id": f"book:{int(book['id'])}",
            "title": book["name"],
            "rate": round(root_rate, 4) if root_rate is not None else None,
            "mastery_score": round(root_rate, 4) if root_rate is not None else None,
            "avg": round(root_avg, 4) if root_avg is not None else None,
            "class_avg": round(root_avg, 4) if root_avg is not None else None,
            "trend": 0,
            "_weight": root_weight,
            "practice_count": root_weight,
            "children": chapter_nodes
        }
        _decorate_mastery_tree(root)

        return jsonify({
            "ok": True,
            "data": {
                "student_id": student_id,
                "class_id": class_id,
                "aggregate": "class" if class_only else "student",
                "subject_id": subject_id,
                "book": {"id": str(book["id"]), "name": book["name"]},
                "tree": root,
                "mastery_policy": DEFAULT_MASTERY_POLICY.payload(),
            },
        })
    finally:
        conn.close()
