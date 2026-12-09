# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from datetime import datetime

from repair_school_asset_shortages_from_source import RESULT_PATH, repair_one


def main() -> int:
    data = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    retry_rows = [
        row for row in data.get("results") or []
        if row.get("status") == "incomplete" and "拒绝访问" in str(row.get("reason") or "")
    ]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    replacements = {}
    for index, row in enumerate(retry_rows, start=1):
        candidates = [__import__("pathlib").Path(value) for value in row.get("source_candidates") or []]
        result = repair_one(row, candidates, stamp)
        replacements[str(row.get("paper_json") or "")] = result
        print(f"retry={index}/{len(retry_rows)} status={result.get('status')}", flush=True)

    merged = [replacements.get(str(row.get("paper_json") or ""), row) for row in data.get("results") or []]
    data["results"] = merged
    counts = {}
    for row in merged:
        status = str(row.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    data["status_counts"] = counts
    RESULT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
