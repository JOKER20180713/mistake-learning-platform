"""Local intake staging checks; only synthetic identities and generated tiny images."""
import copy
import hashlib
import json
import sqlite3

import pytest
from PIL import Image

from scripts.create_student_draft import create_draft


@pytest.fixture
def intake(tmp_path):
    source = tmp_path / 'source.png'
    Image.new('RGB', (12, 16), 'white').save(source)
    manifest = dict(import_key='synthetic-test', name='合成测试学生', title='测试练习',
                    subject_label='数学', material_kind='exercise',
                    pages=[dict(path=str(source), printed_page='1', observation='待识别')])
    return manifest, tmp_path / 'new-business'


def connect(root):
    db = sqlite3.connect(root / 'platform.sqlite3')
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def test_intake_preserves_original_and_unknowns(intake):
    manifest, root = intake
    result = create_draft(manifest, root)
    assert result['created'] is True
    with connect(root) as db:
        student = db.execute('SELECT * FROM student_drafts').fetchone()
        assert student['organization_id'] is None
        assert student['official_student_number'] is None
        assert student['account_id'] is None
        assert student['status'] == 'pending_enrollment'
        material = db.execute('SELECT * FROM material_drafts').fetchone()
        assert material['student_id'] == result['student_id']
        assert material['class_id'] is None and material['work_date'] is None
        assert material['imported_by'] == 'local_operator'
        assert material['teacher_marks_status'] == 'unconfirmed'
        page = db.execute('SELECT * FROM material_draft_files').fetchone()
        raw = (root / page['storage_key']).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == page['sha256']
        assert page['width'] == 12 and page['height'] == 16
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        assert db.execute('SELECT count(*) FROM draft_audit_events').fetchone()[0] == 1
    snapshot = json.loads((root / 'private' / result['student_id'] / 'profile.json').read_text(encoding='utf-8'))
    assert snapshot['processing']['mistake_count'] is None
    assert snapshot['processing']['latex'] == 'not_started'


def test_idempotent_and_conflicting_replay(intake):
    manifest, root = intake
    first = create_draft(manifest, root)
    second = create_draft(manifest, root)
    assert second['created'] is False
    assert first['student_id'] == second['student_id']
    changed = {**manifest, 'name': '另一名合成学生'}
    with pytest.raises(ValueError, match='different content'):
        create_draft(changed, root)
    with connect(root) as db:
        assert db.execute('SELECT count(*) FROM student_drafts').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM material_drafts').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM student_platform_migrations').fetchone()[0] == 1


def test_identical_name_is_not_identity_and_files_cannot_cross_students(intake):
    manifest, root = intake
    first = create_draft(manifest, root)
    second = create_draft({**manifest, 'import_key': 'another-request'}, root)
    assert first['student_id'] != second['student_id']
    with connect(root) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('UPDATE material_draft_files SET student_id=? WHERE material_id=?',
                       (second['student_id'], first['material_id']))
        db.rollback()
        assert not db.execute('PRAGMA foreign_key_check').fetchall()


def test_invalid_later_page_leaves_no_partial_import(intake, tmp_path):
    manifest, root = intake
    invalid = tmp_path / 'not-really.jpg'
    invalid.write_text('not an image', encoding='utf-8')
    manifest = copy.deepcopy(manifest)
    manifest['pages'].append(dict(path=str(invalid)))
    with pytest.raises(OSError):
        create_draft(manifest, root)
    assert not root.exists()


def test_database_failure_removes_new_files_and_keeps_prior_data(intake):
    manifest, root = intake
    first = create_draft(manifest, root)
    with connect(root) as db:
        db.execute("CREATE TRIGGER injected_failure BEFORE INSERT ON draft_audit_events "
                   "BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match='simulated write failure'):
        create_draft({**manifest, 'import_key': 'fails'}, root)
    assert [p.name for p in (root / 'private').iterdir()] == [first['student_id']]
    with connect(root) as db:
        assert db.execute('SELECT count(*) FROM student_drafts').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM draft_import_requests').fetchone()[0] == 1


def test_replay_detects_corrupt_original(intake):
    manifest, root = intake
    create_draft(manifest, root)
    with connect(root) as db:
        storage_key = db.execute('SELECT storage_key FROM material_draft_files').fetchone()[0]
    (root / storage_key).write_bytes(b'broken')
    with pytest.raises(ValueError, match='checksum mismatch'):
        create_draft(manifest, root)
