# -*- coding: utf-8 -*-
"""Persist one concrete source record for every legacy formal qid."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.db import ensure_question_bank_question_core_schema, get_connection
from app.services.formal_question_canonical import backfill_formal_canonical_sources


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve legacy payload_uri metadata into strict canonical paper/source pointers."
    )
    parser.add_argument("--apply", action="store_true", help="Persist resolved pointers.")
    parser.add_argument("--qid", action="append", default=[], help="Limit to one formal qid; repeatable.")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        conn = get_connection()
        try:
            ensure_question_bank_question_core_schema(conn)
            conn.commit()
            report = backfill_formal_canonical_sources(
                conn,
                qids=args.qid,
                apply=bool(args.apply),
            )
        finally:
            conn.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["unresolved"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
