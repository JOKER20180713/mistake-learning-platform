import json,sqlite3,time
from pathlib import Path
import pytest
from test_identity import app,seeded
from test_learning import auth
from scripts.backup_restore import backup,restore,sha

def test_fault_alert_and_private_logs(app,tmp_path):
    teacher=auth(app,'teacher','teacher_a');student=auth(app)
    original=app.config['DATABASE'];app.config['DATABASE']=str(tmp_path/'missing'/'db.sqlite3')
    for _ in range(21):assert teacher.get('/health/ready').status_code==503
    assert teacher.get('/health/live').status_code==200
    app.config['DATABASE']=original
    assert teacher.get('/health/ready').status_code==200
    assert student.get('/api/v1/ops').status_code==403
    d=teacher.get('/api/v1/ops').json['data'];assert d['alerts'] and d['alerts'][0]['rule']=='http_5xx_5m'
    assert all(k in d['skills'] for k in ('recognize','review','feedback'))
    app.extensions['monitor'].close()
    logs=Path(original).parent/'logs/runtime.jsonl'
    events=[json.loads(line) for line in logs.read_text(encoding='utf8').splitlines()]
    assert any(e['event']=='alert' for e in events)
    assert all('password' not in e and 'cookie' not in e for e in events)
    evidence=Path('reports/evidence');evidence.mkdir(parents=True,exist_ok=True)
    (evidence/'operations-alert.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')

def test_restore_checksums_tombstones_and_legacy_reader(app,tmp_path):
    source=Path(app.config['DATABASE']).parent
    backupdir=tmp_path.parent/(tmp_path.name+'-backup');dest=tmp_path.parent/(tmp_path.name+'-restore')
    manifest=backup(source,backupdir)
    tomb=tmp_path/'deleted.json';tomb.write_text(json.dumps(['private/101.png']),encoding='utf8')
    start=time.perf_counter();result=restore(backupdir,dest,tomb)
    assert not (dest/'private/101.png').exists()
    assert sha(source/'private/102.png')==sha(dest/'private/102.png')
    with sqlite3.connect(dest/'demo.sqlite3') as c:
        assert c.execute('SELECT COUNT(*) FROM identity_accounts').fetchone()[0]==4
        # Old reader still works after additive version-3 expansion.
        assert c.execute('SELECT id,title,items FROM learning_practices').fetchall()==[]
        assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
    with pytest.raises(ValueError):restore(backupdir,dest,tomb)
    (Path('reports/evidence')/'restore-drill.json').write_text(json.dumps({**result,'elapsed_seconds':round(time.perf_counter()-start,3),'sqlite_integrity':'ok','foreign_keys':'ok','legacy_reader':'passed','scope':'offline synthetic SQLite + private files; not PostgreSQL production recovery'}),encoding='utf8')
