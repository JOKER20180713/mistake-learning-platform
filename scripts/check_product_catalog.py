"""Reverse-check current desktop navigation against documented role scenarios."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]

def check(rows):
    student = (ROOT/'student-reference/AI新苗学生档案/src/layouts/DefaultLayout.vue').read_text(encoding='utf8')
    teacher = (ROOT/'student-reference/学校端教师端V1/src/app.js').read_text(encoding='utf8').split('const MODULES = [', 1)[1].split('function teacherPreferenceOwner', 1)[0]
    menus = {'student': set(re.findall(r'<a-menu-item key="([^"]+)"', student)),
             'teacher': set(re.findall(r'id:\s*[\'"]([^\'"]+)', teacher))}
    assert len({(r['role'], r['key']) for r in rows}) == len(rows), 'duplicate scenario'
    routes = (ROOT/'student-reference/AI新苗学生档案/src/router/index.ts').read_text(encoding='utf8')
    for role, keys in menus.items():
        listed = {r['key'] for r in rows if r['role'] == role}
        assert keys == listed, f'{role}: undocumented/orphan pages {keys ^ listed}'
    for row in rows:
        assert row['trigger'] and row['label'] and row['role'] in menus
        expected = '/student/' + row['key'] if row['role'] == 'student' else '/teacher/#' + row['key']
        assert row['route'] == expected
        if row['role'] == 'student':
            assert f"name: '{row['key']}'" in routes

if __name__ == '__main__':
    rows = json.loads((ROOT/'docs/product/page-catalog.json').read_text(encoding='utf8'))
    check(rows)
    try:
        check(rows[1:])
    except AssertionError:
        print(f'PASS {len(rows)} role/page scenarios; deliberately omitted page detected')
    else:
        raise AssertionError('Violation detector failed')
