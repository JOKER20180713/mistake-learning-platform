"""Read curriculum only; execute the original tree builder against synthetic stats."""
import ast
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, request

SOURCE = Path('J:/BaiduNetdiskDownload/新建文件夹')
DEST = Path(__file__).resolve().parents[1] / 'data/student-platform/catalog'
FILES = [
    'AI新苗学生档案/src/pages/Knowledge.vue',
    'AI新苗学生档案/src/components/KnowledgeTree.vue',
    'AI新苗学生档案/src/api/report.ts',
    'school-platform/app/routes/report.py',
]
report_path = SOURCE / FILES[-1]
source = report_path.read_text(encoding='utf-8-sig')
module = ast.parse(source)
functions = {'_as_int', '_get_subject_id', '_rate01', '_weighted_mean', '_mean', '_mean_optional', '_id12', '_parts',
             '_sec_level', '_parse_cn_num', '_section_no_parts', '_section_cn_level',
             '_section_hierarchy', '_key_dd', '_key_ff', '_key_gg', 'report_tree'}
constants = {'SUBJECT_ALIAS', '_SECTION_NO_RE', '_CHAPTER_SECTION_RE', '_CN_ITEM_RE', '_CN_NUM_MAP'}
nodes = []
for node in module.body:
    if isinstance(node, ast.FunctionDef) and node.name in functions:
        node.decorator_list = []
        nodes.append(node)
    elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in node.targets):
        nodes.append(node)
assert {n.name for n in nodes if isinstance(n, ast.FunctionDef)} == functions

uri = (SOURCE / 'school-platform/education.db').as_uri() + '?mode=ro'
with sqlite3.connect(uri, uri=True) as original:
    original.row_factory = sqlite3.Row
    original.execute('PRAGMA query_only=ON')
    books = [dict(r) for r in original.execute('SELECT id,subject_id,name FROM curriculum_textbooks WHERE subject_id=82 ORDER BY id')]
    chapters = [dict(r) for r in original.execute('SELECT c.id,c.book_id,c.name,c.order_num FROM curriculum_textbook_chapters c JOIN curriculum_textbooks b ON b.id=c.book_id WHERE b.subject_id=82 ORDER BY c.order_num,c.id')]
    sections = [dict(r) for r in original.execute('SELECT s.id,s.chapter_id,s.name,s.order_num FROM curriculum_textbook_sections s JOIN curriculum_textbook_chapters c ON c.id=s.chapter_id JOIN curriculum_textbooks b ON b.id=c.book_id WHERE b.subject_id=82 ORDER BY s.chapter_id,s.order_num,s.id')]


def memory_connection():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript('''
    CREATE TABLE curriculum_textbooks(id INTEGER,subject_id INTEGER,name TEXT);
    CREATE TABLE curriculum_textbook_chapters(id INTEGER,book_id INTEGER,name TEXT,order_num INTEGER);
    CREATE TABLE curriculum_textbook_sections(id INTEGER,chapter_id INTEGER,name TEXT,order_num INTEGER);
    CREATE TABLE student_profiles(id INTEGER,class_id INTEGER);
    INSERT INTO student_profiles VALUES(-1,-1);
    CREATE TABLE analytics_class_section_mastery(class_id INTEGER,section_id INTEGER,avg_mastery REAL,student_count INTEGER);
    CREATE TABLE analytics_student_section_mastery(student_id INTEGER,section_id INTEGER,mastery_score REAL,practice_count INTEGER);
    CREATE TABLE analytics_class_chapter_mastery(class_id INTEGER,chapter_id INTEGER,avg_mastery REAL,student_count INTEGER);
    CREATE TABLE analytics_student_chapter_mastery(student_id INTEGER,chapter_id INTEGER,mastery_score REAL,practice_count INTEGER);
    CREATE TABLE analytics_class_textbook_mastery(class_id INTEGER,book_id INTEGER,avg_mastery REAL,student_count INTEGER);
    CREATE TABLE analytics_student_textbook_mastery(student_id INTEGER,book_id INTEGER,mastery_score REAL,practice_count INTEGER);
    ''')
    conn.executemany('INSERT INTO curriculum_textbooks VALUES(:id,:subject_id,:name)', books)
    conn.executemany('INSERT INTO curriculum_textbook_chapters VALUES(:id,:book_id,:name,:order_num)', chapters)
    conn.executemany('INSERT INTO curriculum_textbook_sections VALUES(:id,:chapter_id,:name,:order_num)', sections)
    return conn


namespace = dict(re=re, sqlite3=sqlite3, Any=Any, Dict=Dict, List=List, Optional=Optional, Tuple=Tuple,
                 jsonify=jsonify, request=request, get_connection=memory_connection,
                 _decorate_mastery_tree=lambda node: node,
                 DEFAULT_MASTERY_POLICY=SimpleNamespace(payload=lambda: {}))
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(report_path), 'exec'), namespace)
app = Flask('catalog_only')


def structure(node):
    return dict(id=node['id'], title=node['title'], children=[structure(n) for n in node.get('children') or []])


def flatten_leaves(node, path=None):
    path = (path or []) + [dict(id=node['id'], title=node['title'])]
    if node['children']:
        return [p for child in node['children'] for p in flatten_leaves(child, path)]
    if node['id'].startswith('sec:'):
        return [dict(node_id=node['id'], title=node['title'], path=path)]
    return []


trees = []
leaves = []
for book in books:
    with app.test_request_context(f"/report/tree?subject=82&book_id={book['id']}&student_id=-1"):
        response = namespace['report_tree']()
        assert response.status_code == 200
        tree = structure(response.get_json()['data']['tree'])
        trees.append(tree)
        leaves.extend(flatten_leaves(tree))
all_sections = {f"sec:{r['id']}": r['name'] for r in sections}
assert len({r['node_id'] for r in leaves}) == len(leaves)
assert all(all_sections[r['node_id']] == r['title'] for r in leaves)
payload = dict(subject_id='82', subject_name='数学', granularity='report_tree_terminal_sections',
               trees=trees, evaluation_nodes=leaves)
version = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
payload['graph_version'] = version
payload['origin'] = 'Original report_tree with curriculum-only data and empty synthetic statistics; only structure retained.'
DEST.mkdir(parents=True, exist_ok=True)
(DEST / 'math-visible-graph.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
manifest = []
for rel in FILES:
    raw = (SOURCE / rel).read_bytes()
    target = DEST / 'reuse-source' / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    assert hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(raw).digest()
    manifest.append(dict(source=rel, sha256=hashlib.sha256(raw).hexdigest()))
(DEST / 'reuse-manifest.json').write_text(json.dumps(dict(files=manifest, graph_version=version,
    books=len(books), curriculum_sections=len(sections), visible_terminal_sections=len(leaves)), ensure_ascii=False, indent=2), encoding='utf-8')
chapter_leaves = [r for r in leaves if any(p['id']=='ch:82001000349' for p in r['path'])]
assert any(r['node_id']=='sec:82001000542' for r in chapter_leaves)
print(json.dumps(dict(books=len(books), curriculum_sections=len(sections), visible_terminal_sections=len(leaves),
                     trigonometry_leaf_nodes=[dict(id=r['node_id'],title=r['title']) for r in chapter_leaves]), ensure_ascii=False, indent=2))
