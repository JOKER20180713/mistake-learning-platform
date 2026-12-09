"""A performance fix must preserve durable committed writes and rollback semantics."""
import sqlite3
from server.application import create_app
from server.db import get_db


def test_wal_keeps_full_sync_and_committed_rows_across_connections(tmp_path):
    app = create_app(tmp_path, True)
    try:
        with app.app_context():
            db = get_db()
            version = sqlite3.sqlite_version_info
            safe = version >= (3,51,3) or (version[:2] == (3,50) and version[2]>=7) or (version[:2] == (3,44) and version[2]>=6)
            assert db.execute('PRAGMA journal_mode').fetchone()[0] == ('wal' if safe else 'delete')
            assert db.execute('PRAGMA synchronous').fetchone()[0] == 2
            db.execute('CREATE TABLE durability_probe (value INTEGER)')
            db.execute('INSERT INTO durability_probe VALUES (1)')
            db.commit()
            db.execute('INSERT INTO durability_probe VALUES (2)')
            db.rollback()
            with sqlite3.connect(app.config['DATABASE']) as separate:
                assert separate.execute('SELECT value FROM durability_probe').fetchall() == [(1,)]
    finally:
        app.extensions['monitor'].close()
