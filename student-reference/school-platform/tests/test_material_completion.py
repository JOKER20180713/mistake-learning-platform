import sqlite3
import unittest

from app.services.material_completion import save_student_material_completion
from app.routes.school_teacher.question_bank import _student_node_practice_map


class MaterialCompletionTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE learning_student_question_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                paper_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                sub_question TEXT NOT NULL DEFAULT '',
                judgement_state TEXT NOT NULL
            )
            """
        )

    def tearDown(self):
        self.conn.close()

    def test_material_is_complete_only_after_every_current_item_is_judged(self):
        self.conn.execute(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, judgement_state)
            VALUES (1, 'paper-1', 'q1', '', 'correct')
            """
        )
        partial = save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-1",
            current_item_keys={"q1", "q2#2-1"},
        )
        self.assertFalse(partial["is_complete"])
        self.assertEqual(partial["unjudged_item_count"], 1)

        self.conn.execute(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, judgement_state)
            VALUES (1, 'paper-1', 'q2', 'label:2-1', 'wrong')
            """
        )
        complete = save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-1",
            current_item_keys={"q1", "q2#2-1"},
        )
        self.assertTrue(complete["is_complete"])
        self.assertEqual(complete["judged_item_count"], 2)
        self.assertEqual(complete["unjudged_item_count"], 0)

    def test_empty_material_is_not_complete(self):
        result = save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-empty",
            current_item_keys=set(),
        )
        self.assertFalse(result["is_complete"])

    def test_folder_is_complete_only_when_all_descendant_files_are_complete(self):
        self.conn.execute(
            """
            CREATE TABLE question_bank_resource_nodes (
                node_uid TEXT PRIMARY KEY,
                parent_node_uid TEXT,
                node_kind TEXT NOT NULL,
                resource_table TEXT,
                resource_id TEXT,
                status TEXT NOT NULL
            )
            """
        )
        self.conn.executemany(
            """
            INSERT INTO question_bank_resource_nodes
                (node_uid, parent_node_uid, node_kind, resource_table, resource_id, status)
            VALUES (?, ?, ?, ?, ?, 'active')
            """,
            [
                ("folder", "", "folder", "", ""),
                ("file-1", "folder", "file", "question_bank_papers", "paper-1"),
                ("file-2", "folder", "file", "question_bank_papers", "paper-2"),
            ],
        )
        save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-1",
            current_item_keys={"q1"},
        )
        save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-2",
            current_item_keys={"q2"},
        )
        self.conn.execute(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, judgement_state)
            VALUES (1, 'paper-1', 'q1', '', 'correct')
            """
        )
        save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-1",
            current_item_keys={"q1"},
        )

        partial = _student_node_practice_map(
            self.conn, 1, ["folder", "file-1", "file-2"]
        )
        self.assertTrue(partial["file-1"]["has_practiced"])
        self.assertFalse(partial["file-2"]["has_practiced"])
        self.assertFalse(partial["folder"]["has_practiced"])

        self.conn.execute(
            """
            INSERT INTO learning_student_question_attempts
                (student_id, paper_id, question_id, sub_question, judgement_state)
            VALUES (1, 'paper-2', 'q2', '', 'wrong')
            """
        )
        save_student_material_completion(
            self.conn,
            student_id=1,
            paper_id="paper-2",
            current_item_keys={"q2"},
        )
        complete = _student_node_practice_map(self.conn, 1, ["folder"])
        self.assertTrue(complete["folder"]["has_practiced"])


if __name__ == "__main__":
    unittest.main()
