"""User-directed local intake, isolated from demo accounts and all HTTP routes.

Personal input manifests and outputs must stay in the ignored data directory.
This stages a profile, not an enrollment, assessment, account or teacher upload.
"""
import argparse
import hashlib
import io
import json
import sqlite3
import uuid
import warnings
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / 'server/migrations/student_platform/001_local_drafts.sql'


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def required_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('Missing or invalid text field')
    return value.strip()


def inspect_manifest(manifest):
    import_key = required_text(manifest.get('import_key'), 120)
    fields = {key: required_text(manifest.get(key), limit) for key, limit in (
        ('name', 80), ('title', 240), ('subject_label', 40), ('material_kind', 40))}
    pages = manifest.get('pages')
    if not isinstance(pages, list) or not 1 <= len(pages) <= 20:
        raise ValueError('Expected 1 to 20 original pages')
    checked = []
    total_size = 0
    for order, page in enumerate(pages, 1):
        path = Path(required_text(page.get('path'), 2000))
        if path.stat().st_size > 12 * 1024 * 1024:
            raise ValueError('Original image exceeds 12 MiB')
        raw = path.read_bytes()
        if len(raw) > 12 * 1024 * 1024:
            raise ValueError('Original image exceeds 12 MiB')
        total_size += len(raw)
        if total_size > 30 * 1024 * 1024:
            raise ValueError('Combined original images exceed 30 MiB')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as img:
                if img.format not in ('JPEG', 'PNG') or img.width * img.height > 20_000_000:
                    raise ValueError('Expected a bounded JPEG/PNG image')
                mime, suffix = ('image/jpeg', '.jpg') if img.format == 'JPEG' else ('image/png', '.png')
                width, height = img.size
                img.verify()
            with Image.open(io.BytesIO(raw)) as img:
                img.load()
        printed_page = page.get('printed_page')
        if printed_page is not None:
            printed_page = required_text(printed_page, 30)
        observation = required_text(page.get('observation', '待识别确认'), 400)
        checked.append(dict(page_order=order, printed_page=printed_page,
                            observation=observation, mime=mime, suffix=suffix,
                            sha256=hashlib.sha256(raw).hexdigest(), byte_size=len(raw),
                            width=width, height=height, raw=raw))
    # Physical source paths are deliberately not identity or personal record fields.
    payload = {**fields, 'pages': [{k: v for k, v in p.items() if k != 'raw'} for p in checked]}
    return import_key, fields, checked, hashlib.sha256(encode(payload).encode()).hexdigest()


def initialize(db):
    sql = MIGRATION.read_text(encoding='utf-8')
    checksum = hashlib.sha256(sql.encode()).hexdigest()
    db.execute('CREATE TABLE IF NOT EXISTS student_platform_migrations '
               '(version INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)')
    db.commit()
    db.execute('BEGIN IMMEDIATE')
    previous = db.execute('SELECT sha256 FROM student_platform_migrations WHERE version=1').fetchone()
    if previous:
        if previous['sha256'] != checksum:
            db.rollback()
            raise ValueError('Applied migration differs from source; use a new migration')
    else:
        # This SQL migration consists only of simple statements, with no triggers.
        for statement in sql.split(';'):
            if statement.strip():
                db.execute(statement)
        db.execute('INSERT INTO student_platform_migrations VALUES(1,?,?)',
                   (checksum, datetime.now(timezone.utc).isoformat()))
    db.commit()


def export_snapshot(db, data_root, student_id):
    student = dict(db.execute('SELECT * FROM student_drafts WHERE id=?', (student_id,)).fetchone())
    materials = []
    for row in db.execute('SELECT * FROM material_drafts WHERE student_id=? ORDER BY created_at,id', (student_id,)):
        material = dict(row)
        material['files'] = [dict(p) for p in db.execute(
            'SELECT * FROM material_draft_files WHERE student_id=? AND material_id=? ORDER BY page_order',
            (student_id, row['id']))]
        for p in material['files']:
            stored = (data_root / p['storage_key']).resolve()
            if not stored.is_relative_to(data_root / 'private'):
                raise ValueError('Original file is outside private storage')
            if hashlib.sha256(stored.read_bytes()).hexdigest() != p['sha256']:
                raise ValueError('Original file checksum mismatch')
        materials.append(material)
    snapshot = dict(student=student, materials=materials,
                    processing=dict(recognition='not_started', latex='not_started', svg='not_started',
                                    assessment='not_started', mistake_count=None),
                    note='本地待补充档案；未绑定班级和账号，未接入当前演示网页。')
    folder = data_root / 'private' / student_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'profile.json').write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = [f"学生档案：{student['name']}", f"系统档案ID：{student_id}", '状态：已建本地档案，待补充机构/班级',
             '机构：待补充', '年级：待补充', '班级/报名：待补充，支持后续关联多个班级',
             '正式学号：未提供（系统ID不是学校学号）', '登录账号：未绑定',
             '建档来源：用户在当前对话中明确指定；由本地操作员导入',
             '作答日期：未提供；建档时间不代表作答日期', f"建档时间（UTC）：{student['created_at']}", '']
    for m in materials:
        lines.extend([f"材料：{m['title']}", f"学科：{m['subject_label']}", f"材料ID：{m['id']}",
                      f"原图：{len(m['files'])} 张（原始字节保存）", '独立参考答案：本次未提供',
                      '教师批改痕迹：尚未确认，不能把圈画直接认定为教师判错'])
        for p in m['files']:
            lines.extend([f"  第{p['page_order']}张 / 印刷页码：{p['printed_page'] or '待确认'} / {p['observation']}",
                          f"  文件：{(data_root / p['storage_key']).resolve()}", f"  SHA-256：{p['sha256']}"])
        lines.append('')
    lines.extend(['后续处理：整图分题 → 题干与学生作答分别转LaTeX → 配图转SVG → 原图对照确认 → 人工/AI审核及复核。',
                  '当前尚未识别、转换LaTeX/SVG或判分；错题数、正确率、掌握情况均未评定。',
                  '当前网页仍使用旧演示库；本档案暂不出现在演示账号中。',
                  '本目录及数据库仅存于本机，被Git排除。'])
    (folder / '档案摘要.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    return folder / '档案摘要.txt'


def create_draft(manifest, data_root):
    import_key, fields, pages, input_sha256 = inspect_manifest(manifest)
    data_root = Path(data_root).resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(data_root / 'platform.sqlite3', timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    made_files = []
    made_dirs = []
    committed = False
    try:
        initialize(db)
        previous = db.execute('SELECT * FROM draft_import_requests WHERE import_key=?', (import_key,)).fetchone()
        if previous:
            if previous['input_sha256'] != input_sha256:
                raise ValueError('Import key already used with different content')
            summary = export_snapshot(db, data_root, previous['student_id'])
            return dict(student_id=previous['student_id'], material_id=previous['material_id'],
                        created=False, summary_path=str(summary))
        student_id, material_id = 'stu_' + uuid.uuid4().hex, 'mat_' + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        originals = data_root / 'private' / student_id / material_id / 'originals'
        originals.mkdir(parents=True, exist_ok=False)
        made_dirs = [originals, originals.parent, originals.parent.parent]
        for p in pages:
            p['id'] = 'file_' + uuid.uuid4().hex
            target = originals / (p['id'] + p['suffix'])
            p['storage_key'] = target.relative_to(data_root).as_posix()
            made_files.append(target)
            with target.open('xb') as out:
                out.write(p['raw'])
        db.execute('BEGIN IMMEDIATE')
        # Unique import_key also arbitrates concurrent attempts after files are staged.
        db.execute('INSERT INTO student_drafts(id,name,status,created_at,created_by) '
                   "VALUES(?,?,'pending_enrollment',?,'local_operator')", (student_id, fields['name'], now))
        db.execute('INSERT INTO material_drafts(id,student_id,title,subject_label,material_kind,status,'
                   'reference_status,teacher_marks_status,imported_by,source_kind,created_at) '
                   "VALUES(?,?,?,?,?,'pending_class_and_recognition','not_separately_provided',"
                   "'unconfirmed','local_operator','user_provided',?)",
                   (material_id, student_id, fields['title'], fields['subject_label'], fields['material_kind'], now))
        for p in pages:
            db.execute('INSERT INTO material_draft_files VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (p['id'], material_id, student_id, 'work', p['page_order'], p['printed_page'],
                        p['observation'], p['storage_key'], p['mime'], p['sha256'], p['byte_size'], p['width'], p['height'], now))
        db.execute('INSERT INTO draft_import_requests VALUES(?,?,?,?,?)',
                   (import_key, input_sha256, student_id, material_id, now))
        db.execute("INSERT INTO draft_audit_events VALUES(?,?,?,'local_operator','user_requested_local_intake',?)",
                   ('evt_' + uuid.uuid4().hex, student_id, material_id, now))
        db.commit()
        committed = True
        summary = export_snapshot(db, data_root, student_id)
        return dict(student_id=student_id, material_id=material_id, created=True, summary_path=str(summary))
    except BaseException:
        db.rollback()
        if not committed:
            # Only exact files/directories created by this call, confined to private root.
            for path in made_files:
                if path.resolve().is_relative_to(data_root / 'private'):
                    path.unlink(missing_ok=True)
            for path in made_dirs:
                if path.resolve().is_relative_to(data_root / 'private') and path.exists():
                    path.rmdir()
        raise
    finally:
        db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data/student-platform')
    args = parser.parse_args()
    result = create_draft(json.loads(args.manifest.read_text(encoding='utf-8-sig')), args.data_dir)
    print(json.dumps(result, ensure_ascii=False))
