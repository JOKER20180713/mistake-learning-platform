import sqlite3
import unittest

from app.services.paper_practice import canonicalize_historical_student_material_ids


def _connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE learning_data_migrations (
            migration_key TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            affected_rows INTEGER NOT NULL DEFAULT 0,
            detail TEXT,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE question_bank_resource_nodes (
            node_uid TEXT PRIMARY KEY,
            resource_table TEXT,
            resource_id TEXT
        );
        CREATE TABLE learning_student_question_attempts (
            id INTEGER PRIMARY KEY,
            student_id INTEGER,
            paper_id TEXT,
            question_id TEXT,
            sub_question TEXT,
            judgement_state TEXT,
            is_correct INTEGER
        );
        CREATE UNIQUE INDEX uq_attempt
        ON learning_student_question_attempts(student_id, paper_id, question_id, sub_question);
        CREATE TABLE learning_student_paper_practice_records (
            id INTEGER PRIMARY KEY,
            student_id INTEGER,
            paper_id TEXT,
            practice_count INTEGER
        );
        CREATE UNIQUE INDEX uq_practice
        ON learning_student_paper_practice_records(student_id, paper_id);
        CREATE TABLE learning_student_paper_mistake_items (
            id INTEGER PRIMARY KEY,
            student_id INTEGER,
            paper_id TEXT,
            item_key TEXT
        );
        CREATE UNIQUE INDEX uq_precise_mistake
        ON learning_student_paper_mistake_items(student_id, paper_id, item_key);
        CREATE TABLE learning_mistake_book_items (
            id INTEGER PRIMARY KEY,
            paper_id TEXT,
            item_key TEXT
        );
        CREATE TABLE learning_practice_book_items (
            id INTEGER PRIMARY KEY,
            paper_id TEXT,
            qid TEXT
        );

        INSERT INTO question_bank_resource_nodes VALUES
            ('QB-FL-OLD', 'question_bank_papers', 'premium_album::paper-1');
        INSERT INTO learning_student_question_attempts VALUES
            (1, 7, 'QB-FL-OLD', '101', '', 'correct', 1),
            (2, 7, 'QB-FL-OLD', '102', '', 'wrong', 0);
        INSERT INTO learning_student_paper_practice_records VALUES
            (10, 7, 'QB-FL-OLD', 1);
        INSERT INTO learning_student_paper_mistake_items VALUES
            (20, 7, 'QB-FL-OLD', '102');
        INSERT INTO learning_mistake_book_items VALUES
            (30, 'QB-FL-OLD', '102');
        INSERT INTO learning_practice_book_items VALUES
            (40, 'QB-FL-OLD', '101');
        """
    )
    return conn


class HistoricalPaperIdCanonicalizationTest(unittest.TestCase):
    def test_historical_material_ids_are_rewritten_without_losing_judgements(self):
        conn = _connection()
        before_count = conn.execute(
            "SELECT COUNT(*) FROM learning_student_question_attempts"
        ).fetchone()[0]

        result = canonicalize_historical_student_material_ids(conn)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            result["updated_by_table"]["learning_student_question_attempts"], 2
        )
        attempts = conn.execute(
            """
            SELECT paper_id, question_id, judgement_state, is_correct
            FROM learning_student_question_attempts ORDER BY id
            """
        ).fetchall()
        self.assertEqual(len(attempts), before_count)
        self.assertEqual(
            [tuple(row) for row in attempts],
            [
                ("premium_album::paper-1", "101", "correct", 1),
                ("premium_album::paper-1", "102", "wrong", 0),
            ],
        )
        for table_name in (
            "learning_student_paper_practice_records",
            "learning_student_paper_mistake_items",
            "learning_mistake_book_items",
            "learning_practice_book_items",
        ):
            self.assertEqual(
                conn.execute(f"SELECT paper_id FROM {table_name}").fetchone()[0],
                "premium_album::paper-1",
            )

        backup_count = conn.execute(
            "SELECT COUNT(*) FROM learning_material_id_migration_backup"
        ).fetchone()[0]
        self.assertEqual(backup_count, result["updated"])

        second = canonicalize_historical_student_material_ids(conn)
        self.assertTrue(second["skipped"])
        self.assertEqual(
            conn.execute(
                "SELECT COUNT(*) FROM learning_student_question_attempts"
            ).fetchone()[0],
            before_count,
        )

    def test_newer_canonical_attempt_is_never_overwritten_or_deleted(self):
        conn = _connection()
        conn.execute(
            """
            INSERT INTO learning_student_question_attempts
                (id, student_id, paper_id, question_id, sub_question, judgement_state, is_correct)
            VALUES (3, 7, 'premium_album::paper-1', '101', '', 'wrong', 0)
            """
        )

        result = canonicalize_historical_student_material_ids(conn)

        self.assertEqual(
            result["skipped_conflicts_by_table"]["learning_student_question_attempts"],
            1,
        )
        self.assertEqual(
            conn.execute(
                """
                SELECT judgement_state FROM learning_student_question_attempts
                WHERE id=3
                """
            ).fetchone()[0],
            "wrong",
        )
        self.assertEqual(
            conn.execute(
                "SELECT COUNT(*) FROM learning_student_question_attempts"
            ).fetchone()[0],
            3,
        )


if __name__ == "__main__":
    unittest.main()
