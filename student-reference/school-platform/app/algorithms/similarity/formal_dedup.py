"""Formal question-bank duplicate detection only.

The implementation is loaded lazily because it owns a heavier, versioned
multi-vector model.  It never imports or reads the knowledge-search index.
"""

from __future__ import annotations

CAPABILITY = "formal_question_deduplication"


def build_formal_question_document(*args, **kwargs):
    from question_vector import build_question_document

    return build_question_document(*args, **kwargs)
