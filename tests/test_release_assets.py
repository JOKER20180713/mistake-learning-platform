"""The distributed login page must not reference missing local assets."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

def test_login_entry_assets_exist_in_distribution():
    root = Path(__file__).resolve().parents[1]
    class Assets(HTMLParser):
        def __init__(self):
            super().__init__()
            self.paths = []
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            value = values.get('src') if tag == 'script' else values.get('href') if tag == 'link' else None
            if value and value.startswith('/assets/'):
                self.paths.append(urlsplit(value).path.removeprefix('/assets/'))
    parser = Assets()
    parser.feed((root / 'web/index.html').read_text(encoding='utf-8'))
    assert parser.paths, 'Entry page has no checked assets'
    missing = [name for name in parser.paths if not (root / 'web' / name).is_file()]
    assert not missing, f'Missing distributed login assets: {missing}'
