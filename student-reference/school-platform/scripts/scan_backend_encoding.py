# -*- coding: utf-8 -*-
"""
Scan backend files for Chinese mojibake / non-UTF-8 text.

Usage on server:
    cd <project-root>
    python scripts/scan_backend_encoding.py

Or specify root:
    python scripts/scan_backend_encoding.py <project-root>
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TEXT_EXTS = {
    '.py', '.txt', '.md', '.sql', '.json', '.env', '.sh', '.ps1', '.log',
    '.ini', '.cfg', '.yml', '.yaml', '.toml', '.html', '.css', '.js', '.vue'
}
SKIP_DIRS = {'__pycache__', '.git', 'venv', '.venv', 'node_modules', 'dist', 'build'}
SKIP_EXTS = {'.pyc', '.pyo', '.db', '.sqlite', '.sqlite3', '.bak', '.png', '.jpg', '.jpeg', '.gif', '.pdf', '.docx', '.xlsx', '.zip', '.7z', '.rar'}

# Common mojibake patterns: utf-8 decoded as gbk/cp1252/cp437, replacement chars, box-drawing chars.
MOJIBAKE_RE = re.compile(
    r'(?:Ã.|Â.|â€|â€™|â€œ|â€\x9d|å.|æ.|ç.|ä.|è.|é.|鍔|熻|兘|锛|浠|鏂|瀵|叆|鈥|濆|棰|樻|湰|╜|┐|τ|Σ|µ|Φ|ÿ|Ä|ö|¿|»|¤|�)'
)


def is_text_candidate(path: Path) -> bool:
    if path.suffix.lower() in SKIP_EXTS:
        return False
    if path.suffix.lower() in TEXT_EXTS:
        return True
    if path.name in {'.env', 'requirements.txt'}:
        return True
    return False


def decode_best(data: bytes):
    """Return (encoding, text, utf8_ok)."""
    for enc in ('utf-8-sig', 'utf-8'):
        try:
            return enc, data.decode(enc), True
        except UnicodeDecodeError:
            pass
    for enc in ('utf-16', 'gbk', 'cp936'):
        try:
            return enc, data.decode(enc), False
        except UnicodeDecodeError:
            pass
    return 'latin-1-replace', data.decode('latin-1', errors='replace'), False


def scan(root: Path):
    suspicious_names = []
    non_utf8_files = []
    mojibake_files = []

    for path in root.rglob('*'):
        rel = path.relative_to(root).as_posix()
        if any(part in SKIP_DIRS for part in path.parts):
            continue

        if MOJIBAKE_RE.search(rel):
            suspicious_names.append(rel)

        if not path.is_file() or not is_text_candidate(path):
            continue

        data = path.read_bytes()
        if not data:
            continue
        if b'\x00' in data[:2048] and path.suffix.lower() != '.txt':
            # Probably binary or UTF-16; decode_best will handle requirements.txt-like files.
            pass

        encoding, text, utf8_ok = decode_best(data)
        if not utf8_ok:
            non_utf8_files.append((rel, encoding))

        hits = []
        for i, line in enumerate(text.splitlines(), 1):
            if MOJIBAKE_RE.search(line):
                hits.append((i, line[:240]))
                if len(hits) >= 8:
                    break
        if hits:
            mojibake_files.append((rel, encoding, hits))

    return suspicious_names, non_utf8_files, mojibake_files


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    root = root.resolve()
    print(f'[INFO] scan root: {root}')

    suspicious_names, non_utf8_files, mojibake_files = scan(root)

    print('\n===== suspicious filenames =====')
    if not suspicious_names:
        print('OK: none')
    else:
        for item in suspicious_names:
            print(item)

    print('\n===== non-utf8 text files =====')
    if not non_utf8_files:
        print('OK: none')
    else:
        for rel, enc in non_utf8_files:
            print(f'{rel}  [{enc}]')

    print('\n===== suspected mojibake content =====')
    if not mojibake_files:
        print('OK: none')
    else:
        for rel, enc, hits in mojibake_files:
            print(f'\n--- {rel} [{enc}] ---')
            for line_no, line in hits:
                print(f'L{line_no}: {line}')

    print('\n[SUMMARY]')
    print(f'suspicious filenames: {len(suspicious_names)}')
    print(f'non-utf8 text files: {len(non_utf8_files)}')
    print(f'suspected mojibake files: {len(mojibake_files)}')


if __name__ == '__main__':
    main()
