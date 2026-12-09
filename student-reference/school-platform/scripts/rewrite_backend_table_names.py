from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

from table_module_mapping import TABLE_MODULE_MAPPING


ROOT = Path(__file__).resolve().parents[1]
TARGETS = [ROOT / "app"]
EXTRA_FILES = [ROOT / "scripts" / "upsert_database_modules.sql"]

SQL_MARKERS = (
    "select ",
    " from ",
    "\nfrom ",
    " join ",
    "\njoin ",
    "insert into ",
    "update ",
    "delete from ",
    "create table",
    "alter table",
    "drop table",
    "references ",
    "pragma table_info",
    "sqlite_master",
    "create index",
    "create unique index",
)

HELPER_NAMES = (
    "_table_exists",
    "table_exists",
    "_column_exists",
    "column_exists",
    "_ensure_column",
    "ensure_column",
    "_table_columns",
    "table_columns",
    "add_column_if_missing",
    "_valid_or_first_id",
    "_valid_region_code",
    "_column_names",
    "_insertable_columns",
    "_count_table_by_student",
    "_delete_rows_by_student_id",
)

REPLACEMENTS = sorted(
    [(old, new) for old, new in TABLE_MODULE_MAPPING if old != new],
    key=lambda item: len(item[0]),
    reverse=True,
)


def replace_table_names(text: str) -> str:
    out = text
    for old, new in REPLACEMENTS:
        out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(old)}(?![A-Za-z0-9_])", new, out)
    return out


def literal_body(token_text: str) -> str:
    lower = token_text.lower()
    return lower


def looks_like_sql_string(token_text: str) -> bool:
    body = literal_body(token_text)
    return any(marker in body for marker in SQL_MARKERS)


def rewrite_python_file(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    changed = False
    new_tokens: list[tokenize.TokenInfo] = []

    for index, token in enumerate(tokens):
        text = token.string
        if token.type == tokenize.STRING and looks_like_sql_string(text):
            replaced = replace_table_names(text)
            if replaced != text:
                token = tokenize.TokenInfo(token.type, replaced, token.start, token.end, token.line)
                changed = True
        new_tokens.append(token)

    rewritten = tokenize.untokenize(new_tokens)

    # Catch helper calls where table names appear as standalone string args.
    for helper in HELPER_NAMES:
        for old, new in REPLACEMENTS:
            patterns = [
                (rf"({helper}\s*\([^,\n]+,\s*)([\"']){re.escape(old)}\2", rf"\1\2{new}\2"),
                (rf"({helper}\s*\(\s*)([\"']){re.escape(old)}\2", rf"\1\2{new}\2"),
            ]
            for pattern, replacement in patterns:
                next_text = re.sub(pattern, replacement, rewritten)
                if next_text != rewritten:
                    rewritten = next_text
                    changed = True

    if changed:
        path.write_text(rewritten, encoding="utf-8", newline="")
    return changed


def rewrite_text_file(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    rewritten = replace_table_names(source)
    if rewritten != source:
        path.write_text(rewritten, encoding="utf-8", newline="")
        return True
    return False


def rewrite_sql_clauses(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    rewritten = source
    clauses = r"(FROM|JOIN|UPDATE|INSERT(?:\s+OR\s+\w+)?\s+INTO|DELETE\s+FROM|REFERENCES)"
    for old, new in REPLACEMENTS:
        pattern = re.compile(
            rf"(\b{clauses}\s+)([`\"\[]?)({re.escape(old)})([`\"\]]?)(?=\b|\s|,|\)|;)",
            re.IGNORECASE,
        )
        rewritten = pattern.sub(lambda match: f"{match.group(1)}{match.group(3)}{new}{match.group(5)}", rewritten)

    if rewritten != source:
        path.write_text(rewritten, encoding="utf-8", newline="")
        return True
    return False


def main() -> None:
    changed: list[Path] = []
    for target in TARGETS:
        for path in target.rglob("*.py"):
            did_change = rewrite_python_file(path)
            did_change = rewrite_sql_clauses(path) or did_change
            if did_change:
                changed.append(path)
    for path in EXTRA_FILES:
        if path.exists() and rewrite_text_file(path):
            changed.append(path)

    print(f"changed={len(changed)}")
    for path in changed:
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
