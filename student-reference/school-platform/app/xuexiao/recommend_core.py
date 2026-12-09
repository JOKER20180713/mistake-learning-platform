# recommend_core.py
import os
import random
import requests
import json
import re
import base64
import mimetypes
from collections import defaultdict
from math import ceil
from pathlib import Path
from urllib.parse import quote

from app.algorithms.recommendation import (
    PersonalizationContext,
    generate_personalized_questions,
)


def flatten_kp_tree(kp_node):
    uids = [kp_node["kp_uid"]]
    for child in kp_node.get("children", []):
        uids.extend(flatten_kp_tree(child))
    return uids


def extract_leaf_kps(kp_node):
    if not kp_node.get("children"):
        return [kp_node["kp_uid"]]
    leaf_uids = []
    for child in kp_node["children"]:
        leaf_uids.extend(extract_leaf_kps(child))
    return leaf_uids


def build_kp_tree_dict(kp_tree):
    tree_dict = {}

    def dfs(node):
        tree_dict[node["kp_uid"]] = node
        for child in node.get("children", []):
            dfs(child)

    for root in kp_tree:
        dfs(root)
    return tree_dict


def build_kp_forest_from_db(conn):
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, parent_id FROM curriculum_knowledge_points")
    rows = cursor.fetchall()
    all_kps = []
    for kid, title, parent_id in rows:
        uid = str(int(kid))
        pall = str(int(parent_id)) if parent_id is not None else None
        all_kps.append({"kp_uid": uid, "kp_name": title, "parent_uid": pall})
    kp_map = {kp["kp_uid"]: {**kp, "children": []} for kp in all_kps}
    for kp in kp_map.values():
        parent_id = kp.get("parent_uid")
        if parent_id and parent_id in kp_map:
            kp_map[parent_id]["children"].append(kp)
    return kp_map


def extract_kp_subtrees(target_kp_uids, kp_map):
    return [kp_map[uid] for uid in target_kp_uids if uid in kp_map]


def load_question_bank_from_folder(root_folder):
    question_bank = {}
    for kp in os.listdir(root_folder):
        kp_path = os.path.join(root_folder, kp)
        if not os.path.isdir(kp_path):
            continue
        question_ids = [
            os.path.splitext(f)[0]
            for f in os.listdir(kp_path)
            if os.path.isfile(os.path.join(kp_path, f))
        ]
        if question_ids:
            question_bank[kp] = question_ids
    return question_bank


def _flatten_mastery_trees(trees):
    out = {}

    def dfs(n):
        if not n:
            return
        out[n["kp_uid"]] = float(n.get("mastery", 0.0) or 0.0)
        for ch in n.get("children", []):
            dfs(ch)

    for tree in trees or []:
        dfs(tree)
    return out


def load_mastery_matrix_from_api(api_base_url, target_ids, target_type, target_kps):
    # JSON 里 target_ids 可能是 int，必须与 str(classId)/str(id) 同一套类型再比较
    target_id_set = {str(x) for x in (target_ids or [])}
    student_url = f"{api_base_url}/api/student"
    resp = requests.get(student_url, timeout=120)
    students = resp.json().get("data", [])
    filtered = [
        s
        for s in students
        if str(s["classId"] if target_type == "class" else s["id"]) in target_id_set
    ]
    student_ids = [s["id"] for s in filtered]
    id_to_name = {s["id"]: s["title"] for s in filtered}
    id_to_class = {s["id"]: s["className"] for s in filtered}
    id_to_grade = {s["id"]: s["gradeName"] for s in filtered}
    mastery_matrix = defaultdict(dict)
    if target_type == "class":
        url = f"{api_base_url}/api/class-knowledge-mastery"
        for cid in set(s["classId"] for s in filtered):
            resp = requests.post(
                url, json={"class_id": cid, "kp_uids": target_kps}, timeout=120
            ).json()
            class_mastery = _flatten_mastery_trees(resp.get("data", []))
            for s in filtered:
                if s["classId"] == cid:
                    for kp in target_kps:
                        mastery_matrix[s["id"]][kp] = class_mastery.get(kp, 0.0)
    else:
        url = f"{api_base_url}/api/student-knowledge-mastery"
        for sid in student_ids:
            resp = requests.post(
                url, json={"student_id": sid, "kp_uids": target_kps}, timeout=120
            ).json()
            one = _flatten_mastery_trees(resp.get("data", []))
            for kp_uid, m in one.items():
                mastery_matrix[sid][kp_uid] = m
    for sid in student_ids:
        for kp in target_kps:
            mastery_matrix[sid].setdefault(kp, 0.0)
    return dict(mastery_matrix), student_ids, id_to_name, id_to_class, id_to_grade


def get_layer_configs():
    return [(0.0, 0.3, 0.6, 8), (0.3, 0.6, 0.3, 5), (0.6, 0.9, 0.1, 3)]


def select_kps_by_layer_ratio(student_scores, target_kps, total_question_limit):
    configs = get_layer_configs()
    kp_layers = {i: [] for i in range(len(configs))}
    kp_to_layer_index = {}
    for kp in target_kps:
        mastery = student_scores.get(kp, 0.0)
        for i, (start, end, _, _) in enumerate(configs):
            if start <= mastery < end:
                kp_layers[i].append(kp)
                kp_to_layer_index[kp] = i
                break
    selected_kps = []
    for i, (_, _, ratio, per_kp_num) in enumerate(configs):
        candidates = kp_layers[i]
        total = int(total_question_limit * ratio)
        max_kp = ceil(total / per_kp_num)
        sampled = random.sample(candidates, min(max_kp, len(candidates)))
        selected_kps.extend(sampled)
    return selected_kps, kp_to_layer_index


def select_kps_with_fixed_layer_allocation(selected_kps, kp_to_layer_index, total_question_limit):
    configs = get_layer_configs()
    layer_kp_map = {i: [] for i in range(len(configs))}
    for kp in selected_kps:
        layer_kp_map[kp_to_layer_index[kp]].append(kp)
    allocations = {}
    for i, (_, _, ratio, _) in enumerate(configs):
        layer_kps = layer_kp_map[i]
        if not layer_kps:
            continue
        layer_total = int(total_question_limit * ratio)
        base = layer_total // len(layer_kps)
        remainder = layer_total % len(layer_kps)
        for j, kp in enumerate(layer_kps):
            allocations[kp] = base + (1 if j < remainder else 0)
    return allocations


def select_questions_from_bank(kp_allocation, kp_question_bank, root_folder, kp_tree_dict):
    def get_leaf_nodes(kp_uid):
        leaf_kps = []

        def dfs(node):
            if not node.get("children"):
                if node["kp_uid"] in kp_question_bank:
                    leaf_kps.append(node["kp_uid"])
            for child in node.get("children", []):
                dfs(child)

        if kp_uid in kp_tree_dict:
            dfs(kp_tree_dict[kp_uid])
        return leaf_kps

    selected = {}
    for kp, num in kp_allocation.items():
        leaf_kps = [kp] if kp in kp_question_bank else get_leaf_nodes(kp)
        questions = []
        for leaf in leaf_kps:
            qids = kp_question_bank.get(leaf, [])
            questions.extend([f"/static/image/{leaf}/{qid}.png" for qid in qids])
        selected[kp] = random.sample(questions, min(num, len(questions)))
    return selected


def run_recommendation(
    target_ids,
    target_type,
    target_kp_uids,
    question_root=None,
    api_base_url=None,
    total_question_limit=30,
    conn=None,
    uniform_exam=False,
    personalized_by_mistakes=False,
    question_type_counts=None,
    selected_titles=None,
    question_bank_root=None,
    public_base_url=None,
):
    if question_root is None:
        question_root = "./static/image"
    if api_base_url is None:
        api_base_url = "http://127.0.0.1:5000"
    if conn is None:
        raise ValueError("缺少数据库连接 conn")

    def _clean(v):
        return re.sub(r"[\\/:*?\"<>|]", "_", str(v or "").strip())

    def _build_kp_index(c):
        rows = c.execute("SELECT id, name, parent_id FROM curriculum_knowledge_points").fetchall()
        kp = {}
        for kid, name, parent_id in rows:
            kp[str(kid)] = {"name": str(name or "").strip(), "parent_id": None if parent_id is None else str(parent_id)}
        return kp

    def _kp_chain(kp_index, kp_uid):
        cur = str(kp_uid)
        chain = []
        seen = set()
        while cur and cur not in seen and cur in kp_index:
            seen.add(cur)
            node = kp_index[cur]
            if node["name"]:
                chain.append(node["name"])
            cur = node["parent_id"]
        chain.reverse()
        return chain

    def _match_type_bucket(type_label):
        s = str(type_label or "")
        if "单选" in s:
            return "single"
        if "多选" in s:
            return "multiple"
        if "填空" in s:
            return "fill"
        return "essay"

    def _norm_text(s):
        t = str(s or "").strip().lower()
        t = t.replace("，", ",").replace("、", ",").replace("：", ":")
        t = re.sub(r"\s+", "", t)
        t = re.sub(r"[^\w\u4e00-\u9fff]", "", t)
        return t

    def _render_inline_assets(html, image_map, rel_folder, base_url, bank_root):
        text = str(html or "")
        for key, rel in (image_map or {}).items():
            rel_norm = str(rel or "").replace("\\", "/").lstrip("/")
            full_rel = f"{rel_folder}/{rel_norm}".strip("/")
            src = f"{base_url}/static/math/{quote(full_rel, safe='/')}"
            abs_path = (bank_root / full_rel).resolve()
            if abs_path.exists() and abs_path.is_file():
                try:
                    mime = mimetypes.guess_type(str(abs_path))[0] or "application/octet-stream"
                    b64 = base64.b64encode(abs_path.read_bytes()).decode("ascii")
                    src = f"data:{mime};base64,{b64}"
                except Exception:
                    pass
            lower_rel = rel_norm.lower()
            is_formula = "formula" in lower_rel
            if is_formula:
                repl = (
                    f'<img src="{src}" alt="{key}" class="math-inline-formula" '
                    'style="display:inline-block;height:1.2em;vertical-align:-0.2em;max-width:none;" />'
                )
            else:
                repl = (
                    f'<img src="{src}" alt="{key}" class="math-block-image" '
                    'style="display:block;max-width:100%;margin:8px auto;" />'
                )
            text = text.replace(f"[[{key}]]", repl)
        return text

    def _strip_leading_question_no(text):
        s = str(text or "").lstrip()
        # 去掉题干前缀题号，如 "1. "、"2．"、"3、"
        s = re.sub(r"^(?:<[^>]+>\s*)*(\d+)\s*[\.．、]\s*", "", s, count=1)
        return s

    def _load_questions_from_math(kp_uids, type_counts, total_limit, picked_titles=None):
        if question_bank_root:
            root = Path(question_bank_root)
        else:
            root = Path(__file__).resolve().parents[3] / "数学"
        if not root.exists():
            return []

        kp_index = _build_kp_index(conn)
        kp_name_set = set()
        for kp_uid in kp_uids:
            node = kp_index.get(str(kp_uid))
            if node and node["name"]:
                kp_name_set.add(node["name"].strip())
        title_set = {str(t).strip() for t in (picked_titles or []) if str(t).strip()}
        for kp_uid in kp_uids:
            sid = str(kp_uid).strip()
            if not sid.isdigit():
                continue
            try:
                row = conn.execute("SELECT name FROM curriculum_textbook_sections WHERE id=?", (int(sid),)).fetchone()
            except Exception:
                row = None
            if row and row[0]:
                title_set.add(str(row[0]).strip())

        need_norm = {_norm_text(x) for x in (kp_name_set | title_set) if _norm_text(x)}

        candidate_files = []
        seen_files = set()
        for kp_uid in kp_uids:
            sid = str(kp_uid).strip()
            if not sid.isdigit():
                continue
            row = conn.execute(
                """
                SELECT b.name, c.name, s.name
                FROM curriculum_textbook_sections s
                JOIN curriculum_textbook_chapters c ON c.id = s.chapter_id
                JOIN curriculum_textbooks b ON b.id = c.book_id
                WHERE s.id=?
                """,
                (int(sid),),
            ).fetchone()
            if not row:
                continue
            bname, cname, sname = [str(x or "").strip() for x in row]
            sec_dir = root / bname / cname / sname
            if sec_dir.exists():
                for qf in sec_dir.rglob("questions.json"):
                    k = str(qf.resolve())
                    if k not in seen_files:
                        seen_files.add(k)
                        candidate_files.append(qf)
        if not candidate_files:
            for qf in root.rglob("questions.json"):
                k = str(qf.resolve())
                if k not in seen_files:
                    seen_files.add(k)
                    candidate_files.append(qf)

        all_items = []
        seen_qids = set()
        for qf in candidate_files:
            rel_folder = qf.parent.relative_to(root).as_posix()
            try:
                data = json.loads(qf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, list):
                continue
            folder_parts = {p.strip() for p in rel_folder.split("/") if p.strip()}
            folder_norm = {_norm_text(p) for p in folder_parts if _norm_text(p)}
            folder_hit = bool(need_norm & folder_norm)
            for item in data:
                tags = {str(t).strip() for t in (item.get("knowledge_tags") or []) if str(t).strip()}
                tags_norm = {_norm_text(t) for t in tags if _norm_text(t)}
                tag_hit = bool(need_norm & tags_norm)
                if not tag_hit and need_norm and tags_norm:
                    for n in need_norm:
                        if any((n in t or t in n) for t in tags_norm):
                            tag_hit = True
                            break
                if (kp_name_set or title_set) and not (tag_hit or folder_hit):
                    continue
                qid = str(item.get("question_id") or "").strip()
                if not qid or qid in seen_qids:
                    continue
                seen_qids.add(qid)
                bucket = _match_type_bucket(item.get("type_label"))
                base_url = (public_base_url or api_base_url or "http://127.0.0.1:5000").rstrip("/")
                rendered_content = _render_inline_assets(
                    item.get("question_content"),
                    item.get("question_images", {}),
                    rel_folder,
                    base_url,
                    root,
                )
                rendered_content = _strip_leading_question_no(rendered_content)
                rendered_options = [
                    _render_inline_assets(
                        opt,
                        item.get("question_images", {}),
                        rel_folder,
                        base_url,
                        root,
                    )
                    for opt in (item.get("options") or [])
                ]
                all_items.append(
                    {
                        "qid": qid,
                        "type_label": item.get("type_label", ""),
                        "difficulty_label": item.get("difficulty_label", ""),
                        "source": item.get("source", ""),
                        "bucket": bucket,
                        "question_content": rendered_content,
                        "options": rendered_options,
                        "knowledge_tags": list(tags),
                    }
                )

        if not all_items:
            return []

        by_bucket = defaultdict(list)
        for q in all_items:
            by_bucket[q["bucket"]].append(q)

        counts = type_counts or {}
        plan = {
            "single": max(int(counts.get("single", 0) or 0), 0),
            "multiple": max(int(counts.get("multiple", 0) or 0), 0),
            "fill": max(int(counts.get("fill", 0) or 0), 0),
            "essay": max(int(counts.get("essay", 0) or 0), 0),
        }
        selected = []
        if sum(plan.values()) > 0:
            for bucket, need in plan.items():
                pool = by_bucket.get(bucket, [])
                if need >= len(pool):
                    selected.extend(pool)
                elif need > 0:
                    selected.extend(random.sample(pool, need))
            # 配置的题型与 JSON 题库实际题型不一致时，上面可能一题都抽不到，避免退回空列表再走无图题库
            if not selected:
                limit = max(int(total_limit or 0), 0)
                if limit <= 0:
                    limit = min(len(all_items), sum(plan.values()))
                if limit <= 0 or limit >= len(all_items):
                    selected = list(all_items)
                else:
                    selected = random.sample(all_items, limit)
        else:
            limit = max(int(total_limit or 0), 0)
            if limit <= 0 or limit >= len(all_items):
                selected = all_items
            else:
                selected = random.sample(all_items, limit)
        random.shuffle(selected)
        return selected

    kp_map = build_kp_forest_from_db(conn)
    kp_tree = extract_kp_subtrees(target_kp_uids, kp_map)
    leaf_kps = []
    for root in kp_tree:
        leaf_kps.extend(extract_leaf_kps(root))
    kp_tree_dict = build_kp_tree_dict(kp_tree)

    mastery_matrix, student_ids, id_to_name, id_to_class, id_to_grade = (
        load_mastery_matrix_from_api(api_base_url, target_ids, target_type, leaf_kps)
    )

    result = {}

    typed_questions = _load_questions_from_math(
        kp_uids=leaf_kps,
        type_counts=question_type_counts,
        total_limit=0 if personalized_by_mistakes and not uniform_exam else total_question_limit,
        picked_titles=selected_titles,
    )
    if typed_questions:
        standard_questions = list(typed_questions)
        random.shuffle(standard_questions)
        standard_questions = standard_questions[: max(int(total_question_limit or 0), 0) or len(standard_questions)]
        for sid in (student_ids or []):
            if personalized_by_mistakes and not uniform_exam:
                personalized = generate_personalized_questions(
                    PersonalizationContext(
                        conn=conn,
                        student_id=sid,
                        candidates=typed_questions,
                        standard_questions=standard_questions,
                        mastery_scores=mastery_matrix.get(sid, {}),
                        total_limit=total_question_limit,
                    )
                )
                selected_for_student = personalized.questions
                personalization = personalized.metadata
                practice_mode = "personalized"
            else:
                selected_for_student = standard_questions
                personalization = {
                    "wrong_question_count": 0,
                    "personalized_question_count": 0,
                    "standardized_fallback_count": len(selected_for_student),
                }
                practice_mode = "standardized"
            result[sid] = {
                "selected_questions": selected_for_student,
                "question_allocation": {
                    "single": len([q for q in selected_for_student if q.get("bucket") == "single"]),
                    "multiple": len([q for q in selected_for_student if q.get("bucket") == "multiple"]),
                    "fill": len([q for q in selected_for_student if q.get("bucket") == "fill"]),
                    "essay": len([q for q in selected_for_student if q.get("bucket") == "essay"]),
                },
                "practice_mode": practice_mode,
                "personalization": personalization,
                "student_name": id_to_name.get(sid, ""),
                "class_name": id_to_class.get(sid, ""),
                "grade_name": id_to_grade.get(sid, ""),
            }
        if not student_ids:
            result["preview"] = {
                "selected_questions": standard_questions,
                "question_allocation": {
                    "single": len([q for q in standard_questions if q.get("bucket") == "single"]),
                    "multiple": len([q for q in standard_questions if q.get("bucket") == "multiple"]),
                    "fill": len([q for q in standard_questions if q.get("bucket") == "fill"]),
                    "essay": len([q for q in standard_questions if q.get("bucket") == "essay"]),
                },
                "practice_mode": "standardized",
                "student_name": "",
                "class_name": "",
                "grade_name": "",
            }
        return result

    question_bank = load_question_bank_from_folder(question_root)

    if uniform_exam:
        if not student_ids:
            return {}
        class_scores = mastery_matrix[student_ids[0]]
        selected_kps, kp_to_layer = select_kps_by_layer_ratio(
            class_scores, leaf_kps, total_question_limit
        )
        allocation = select_kps_with_fixed_layer_allocation(
            selected_kps, kp_to_layer, total_question_limit
        )
        questions = select_questions_from_bank(
            allocation, question_bank, question_root, kp_tree_dict
        )
        for sid in student_ids:
            result[sid] = {
                "selected_questions": questions,
                "question_allocation": allocation,
                "student_name": id_to_name.get(sid, ""),
                "class_name": id_to_class.get(sid, ""),
                "grade_name": id_to_grade.get(sid, ""),
            }
    else:
        for sid in student_ids:
            scores = mastery_matrix[sid]
            selected_kps, kp_to_layer = select_kps_by_layer_ratio(
                scores, leaf_kps, total_question_limit
            )
            allocation = select_kps_with_fixed_layer_allocation(
                selected_kps, kp_to_layer, total_question_limit
            )
            questions = select_questions_from_bank(
                allocation, question_bank, question_root, kp_tree_dict
            )
            result[sid] = {
                "selected_questions": questions,
                "question_allocation": allocation,
                "student_name": id_to_name.get(sid, ""),
                "class_name": id_to_class.get(sid, ""),
                "grade_name": id_to_grade.get(sid, ""),
            }

    return result
