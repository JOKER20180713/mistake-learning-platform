from __future__ import annotations

import unittest
from unittest.mock import patch

from app.services.real_paper import generated_paper


class _Rows:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchall(self):
        return list(self._rows)


class _OptionsConnection:
    def __init__(self, *, paper_subjects=(), exam_rules=(), subject_rules=(), paper_counts=()):
        self.paper_subjects = list(paper_subjects)
        self.exam_rules = list(exam_rules)
        self.subject_rules = list(subject_rules)
        self.paper_counts = list(paper_counts)
        self.execute_calls: list[str] = []
        self.enter_count = 0
        self.exit_count = 0
        self.close_count = 0
        self.row_factory = None

    def __enter__(self):
        self.enter_count += 1
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.exit_count += 1
        return False

    def close(self):
        self.close_count += 1

    def execute(self, statement, params=()):
        compact = " ".join(str(statement).split())
        self.execute_calls.append(compact)
        if "FROM question_bank_exam_question_score_rules" in compact:
            return _Rows(self.exam_rules)
        if "FROM question_bank_subject_question_no_score_rules" in compact:
            return _Rows(self.subject_rules)
        if "COUNT(pq.question_id) AS question_count" in compact:
            return _Rows(self.paper_counts)
        if "FROM question_bank_papers" in compact:
            return _Rows({"subject_name": subject} for subject in self.paper_subjects)
        raise AssertionError(f"unexpected SQL: {compact}")


class GeneratedPaperOptionsTests(unittest.TestCase):
    def test_options_batch_rules_and_load_catalog_once(self):
        conn = _OptionsConnection(
            paper_subjects=["语文", "数学", "历史"],
            exam_rules=[
                {
                    "subject_name": "数学",
                    "paper_type": "北京卷",
                    "year": 2025,
                    "question_count": 21,
                },
                {
                    "subject_name": "数学",
                    "paper_type": "北京卷",
                    "year": 2024,
                    "question_count": 20,
                },
            ],
            subject_rules=[
                {"subject_name": "数学", "question_count": 19},
            ],
            paper_counts=[
                {"paper_title": "2025年北京高考语文", "subject_name": "语文", "question_count": 18},
                {"paper_title": "2025年北京高考历史", "subject_name": "历史", "question_count": 14},
                {"paper_title": "2024年北京高考历史", "subject_name": "历史", "question_count": 14},
                {"paper_title": "2023年北京高考历史", "subject_name": "历史", "question_count": 16},
            ],
        )

        with (
            patch.object(generated_paper, "_db_connect", return_value=conn),
            patch.object(
                generated_paper,
                "_database_papers",
                side_effect=AssertionError("options must not load the filesystem-backed catalog"),
            ),
            patch.object(
                generated_paper,
                "_fixed_question_count",
                side_effect=AssertionError("the options matrix must not query one cell at a time"),
            ),
        ):
            result = generated_paper._generated_paper_options()

        self.assertEqual(conn.enter_count, 0)
        self.assertEqual(conn.exit_count, 0)
        self.assertEqual(conn.close_count, 1)
        self.assertEqual(len(conn.execute_calls), 4)
        self.assertEqual(result["subjects"], ["语文", "数学", "物理", "化学", "生物", "历史"])
        self.assertEqual(
            result["question_counts"]["数学"]["北京卷"],
            {"question_count": 21, "source": "exam_question_score_rules"},
        )
        self.assertEqual(
            result["question_counts"]["数学"]["全国卷一"],
            {"question_count": 19, "source": "subject_question_no_score_rules"},
        )
        self.assertEqual(
            result["question_counts"]["物理"]["上海卷"],
            {"question_count": 15, "source": "fallback_fixed_rules"},
        )
        self.assertEqual(
            result["question_counts"]["语文"]["北京卷"],
            {"question_count": 18, "source": "paper_questions_mode"},
        )
        self.assertEqual(
            result["question_counts"]["历史"]["北京卷"],
            {"question_count": 14, "source": "paper_questions_mode"},
        )
        self.assertEqual(
            result["question_counts"]["历史"]["天津卷"],
            {"question_count": 19, "source": "default"},
        )

    def test_fallback_only_options_do_not_load_catalog(self):
        conn = _OptionsConnection()
        with (
            patch.object(generated_paper, "_db_connect", return_value=conn),
            patch.object(
                generated_paper,
                "_database_papers",
                side_effect=AssertionError("fallback-covered subjects need no paper catalog"),
            ),
        ):
            result = generated_paper._generated_paper_options()

        self.assertEqual(result["subjects"], ["数学", "物理", "化学", "生物"])
        self.assertEqual(len(conn.execute_calls), 4)
        self.assertEqual(conn.close_count, 1)
        self.assertTrue(
            all(
                cell["source"] == "fallback_fixed_rules"
                for subject_counts in result["question_counts"].values()
                for cell in subject_counts.values()
            )
        )

    def test_database_checkout_failure_is_attempted_only_once(self):
        with (
            patch.object(
                generated_paper,
                "_db_connect",
                side_effect=RuntimeError("pool unavailable"),
            ) as connect,
            patch.object(
                generated_paper,
                "_database_papers",
                side_effect=AssertionError("fallback-covered subjects need no paper catalog"),
            ),
        ):
            result = generated_paper._generated_paper_options()

        connect.assert_called_once_with()
        self.assertEqual(result["subjects"], ["数学", "物理", "化学", "生物"])
        self.assertEqual(
            result["question_counts"]["数学"]["北京卷"],
            {"question_count": 21, "source": "fallback_fixed_rules"},
        )

    def test_loaded_paper_mode_uses_larger_count_as_tie_breaker(self):
        papers = [
            {"subject": "历史", "region": "北京", "question_count": 19},
            {"subject": "历史", "region": "北京", "question_count": 19},
            {"subject": "历史", "region": "北京", "question_count": 21},
            {"subject": "历史", "region": "北京", "question_count": 21},
            {"subject": "历史", "region": "北京", "question_count": 0},
        ]

        self.assertEqual(
            generated_paper._fixed_question_count_from_loaded_papers(papers, "历史", "北京卷"),
            (21, "paper_questions_mode"),
        )


if __name__ == "__main__":
    unittest.main()
