import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from app.routes.school_teacher import question_bank as bank


class StudentUploadMaterialsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE question_bank_resource_nodes (
                node_uid TEXT PRIMARY KEY,node_kind TEXT,parent_node_uid TEXT,title TEXT,
                resource_table TEXT,resource_id TEXT,source_category TEXT,source_ref_id TEXT,
                source_label TEXT,content_type TEXT,bank_scope TEXT,owner_type TEXT,owner_id INTEGER,
                sort_order INTEGER,depth INTEGER,copy_policy TEXT,visibility TEXT,status TEXT,
                created_at TEXT,updated_at TEXT);
            CREATE TABLE question_bank_upload_batches (
                upload_id TEXT PRIMARY KEY,source_filename TEXT,paper_title TEXT,status TEXT,
                owner_type TEXT,owner_id TEXT,bank_scope TEXT,paper_id TEXT,subject_name TEXT,
                cache_path TEXT,source_path TEXT);
            CREATE TABLE question_bank_upload_staging_items (
                id INTEGER PRIMARY KEY,upload_id TEXT,tmp_qid TEXT,item_order INTEGER,
                payload_json TEXT,status TEXT,review_action TEXT);
            CREATE TABLE identity_accounts (account_type TEXT,status TEXT,account_key TEXT,student_id INTEGER);
            CREATE TABLE question_bank_resource_copy_events (target_node_uid TEXT,copied_by_type TEXT);
            INSERT INTO identity_accounts VALUES ('student','active','one',1),('student','active','two',2);
            INSERT INTO question_bank_upload_batches VALUES
                ('UP-ONE','V7','V7','pending_review','student','1','student','USER-UP-ONE','数学',NULL,NULL),
                ('UP-TWO','other','other','pending_review','student','2','student','USER-UP-TWO','数学',NULL,NULL);
        ''')
        self.patches = [
            patch.object(bank, 'get_db', return_value=self.db),
            patch.object(bank, 'ensure_question_upload_staging_tables'),
            patch.object(bank, '_ensure_tables'),
            patch.object(bank, '_ensure_source_category_folder', return_value={'node_uid': 'UPLOAD-ROOT'}),
        ]
        for item in self.patches:
            item.start()
        self.app = Flask(__name__)
        self.app.register_blueprint(bank.bp, url_prefix='/api')

        @self.app.before_request
        def connection():
            g.db = self.db

        self.client = self.app.test_client()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.db.close()

    def sync(self):
        bank._sync_student_upload_nodes(self.db, 1)

    def test_owner_scoped_idempotent_catalog_updates_title(self):
        self.sync()
        self.db.execute("UPDATE question_bank_upload_batches SET paper_title='V8' WHERE upload_id='UP-ONE'")
        self.sync()
        rows = self.db.execute('SELECT * FROM question_bank_resource_nodes').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['title'], 'V8')
        self.assertEqual(rows[0]['owner_id'], 1)
        self.assertEqual(rows[0]['parent_node_uid'], 'UPLOAD-ROOT')

    def test_discarded_or_deleted_upload_disappears(self):
        self.sync()
        self.db.execute("UPDATE question_bank_upload_batches SET status='discarded' WHERE upload_id='UP-ONE'")
        self.sync()
        self.assertEqual(self.db.execute('SELECT status FROM question_bank_resource_nodes').fetchone()[0], 'inactive')
        self.db.execute("DELETE FROM question_bank_upload_batches WHERE upload_id='UP-ONE'")
        self.sync()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM question_bank_resource_nodes WHERE status='active'").fetchone()[0], 0)

    def test_formal_material_replaces_pending_entry(self):
        self.sync()
        self.db.execute("""INSERT INTO question_bank_resource_nodes
            (node_uid,resource_table,resource_id,bank_scope,owner_type,owner_id,status)
            VALUES ('FORMAL','question_bank_papers','USER-UP-ONE','student','student',1,'active')""")
        self.sync()
        self.assertEqual(self.db.execute("SELECT status FROM question_bank_resource_nodes WHERE node_uid='QB-FL-UP-ONE'").fetchone()[0], 'inactive')

    def test_preview_preserves_json_worked_solution_and_blocks_other_owner(self):
        answer = '【答案】$2$。\n\n【解析】$1+1=2$。'
        payload = json.dumps({'raw_record': {'qid': 'TEMP1', 'qno': 'T01', 'stem_html': '$1+1=?$', 'answer': answer}})
        self.db.execute("INSERT INTO question_bank_upload_staging_items VALUES (1,'UP-ONE','tmp00000001',1,?,'parsed',NULL)", (payload,))
        self.sync()
        url = '/api/student/question-bank/nodes/QB-FL-UP-ONE/preview'
        own = self.client.get(url, query_string={'student_id': 1, 'account_key': 'one'})
        self.assertEqual(own.status_code, 200)
        data = own.get_json()['data']
        self.assertEqual(data['questions'][0]['answer'], answer)
        self.assertEqual(data['questions'][0]['qid'], 'tmp00000001')
        self.assertFalse(data['can_practice'])
        self.assertEqual(self.client.get(url, query_string={'student_id': 2, 'account_key': 'two'}).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_preview_preserves_string_and_structured_subquestions(self):
        payload = json.dumps({'raw_record': {'qid': 'TEMP1', 'qno': 'T04', 'stem': '如图所示，求解。',
            'sub_questions': ['证明：$AA_1\\parallel \\text{平面 }BC_1D$。',
                              '（2）求三棱锥的体积。', {'stem': '求 $PQ$ 的长度。'}]}})
        self.db.execute("INSERT INTO question_bank_upload_staging_items VALUES (1,'UP-ONE','tmp00000001',1,?,'parsed',NULL)", (payload,))
        self.sync()
        data = self.client.get('/api/student/question-bank/nodes/QB-FL-UP-ONE/preview',
                               query_string={'student_id': 1, 'account_key': 'one'}).get_json()['data']
        question = data['questions'][0]
        self.assertEqual(question['stem'], '如图所示，求解。')
        subs = question['sub_questions']
        self.assertEqual(len(subs), 3)
        self.assertTrue(subs[0]['stem'].startswith('（1）证明'))
        self.assertEqual(subs[1]['stem'], '（2）求三棱锥的体积。')
        self.assertEqual(subs[2]['stem'], '求 $PQ$ 的长度。')
        self.assertEqual([sub['qno'] for sub in subs], ['1', '2', '3'])

    def test_upload_grading_counts_corrections_as_wrong_without_guessing_missing_results(self):
        cases = [({}, 'unknown'), ({'is_wrong': False}, 'unknown'),
                 ({'grading': {'current_answer_is_correct': True}}, 'correct'),
                 ({'is_wrong': True, 'grading': {'current_answer_is_correct': True}}, 'wrong'),
                 ({'grading': {'status': 'wrong_corrected', 'current_answer_is_correct': True}}, 'wrong'),
                 ({'is_wrong': False, 'grading': {'status': 'corrected_correct', 'current_answer_is_correct': True}}, 'correct'),
                 ({'grading': {'corrected_after_grading': True, 'current_answer_is_correct': True}}, 'wrong'),
                 ({'grading': {'status': 'correct', 'has_visible_revision': True}}, 'correct'),
                 ({'grading': {'needs_confirmation': True}}, 'needs_review')]
        for index, (record, expected) in enumerate(cases, 1):
            with self.subTest(record=record):
                self.assertEqual(bank._student_upload_grading(record)['state'], expected)
            self.db.execute("INSERT INTO question_bank_upload_staging_items VALUES (?,'UP-ONE',?,?,?,'parsed',NULL)",
                            (index, f'tmp{index:08}', index, json.dumps({'raw_record': record})))
        self.sync()
        response = self.client.get('/api/student/question-bank/nodes/QB-FL-UP-ONE/preview',
                                   query_string={'student_id': 1, 'account_key': 'one'})
        self.assertEqual([q['source_grading']['state'] for q in response.get_json()['data']['questions']],
                         [expected for record, expected in cases])

    def test_upload_asset_requires_owner_and_confines_path(self):
        self.sync()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / 'UP-ONE'
            source = package / '资料'
            source.mkdir(parents=True)
            (source / 'image.png').write_bytes(b'image')
            (package / 'private.png').write_bytes(b'private')
            (source / 'paper.json').write_text('{}')
            self.db.execute("UPDATE question_bank_upload_batches SET cache_path=?,source_path=? WHERE upload_id='UP-ONE'", (str(package), str(source)))
            with patch('app.services.user_upload_cache.USER_UPLOAD_ROOT', root):
                base = '/api/student/question-bank/nodes/QB-FL-UP-ONE/assets/'
                identity = {'student_id': 1, 'account_key': 'one'}
                response = self.client.get(base + 'image.png', query_string=identity)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b'image')
                response.close()
                self.assertEqual(self.client.get(base + '../private.png', query_string=identity).status_code, 404)
                self.assertEqual(self.client.get(base + 'paper.json', query_string=identity).status_code, 404)
                self.assertEqual(self.client.get(base + 'image.png', query_string={'student_id': 2, 'account_key': 'two'}).status_code, 404)

    def test_legacy_answer_image_uses_pending_upload_asset_route(self):
        payload = json.dumps({'raw_record': {
            'qid': 'TEMP1', 'stem_html': '题干',
            'answer_html': '<img src="old-answer.png">',
            'answer_images': [{'path': 'answer_images/answer.png'}],
        }})
        self.db.execute("INSERT INTO question_bank_upload_staging_items VALUES (1,'UP-ONE','tmp00000001',1,?,'parsed',NULL)", (payload,))
        self.sync()
        response = self.client.get('/api/student/question-bank/nodes/QB-FL-UP-ONE/preview', query_string={'student_id': 1, 'account_key': 'one'})
        self.assertEqual(response.status_code, 200)
        answer = response.get_json()['data']['questions'][0]['answer']
        self.assertIn('/api/student/question-bank/nodes/QB-FL-UP-ONE/assets/answer_images/answer.png', answer)
        self.assertNotIn('/api/real-papers/', answer)


if __name__ == '__main__':
    unittest.main()
