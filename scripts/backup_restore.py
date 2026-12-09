"""Offline SQLite + private-file backup. Pause writers before invoking backup.
Restore only into a new empty directory. Tombstones must be supplied from current storage.
"""
import argparse,hashlib,json,shutil,sqlite3
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def backup(source,target):
    source=Path(source).resolve();target=Path(target).resolve()
    if target.exists():raise ValueError('Backup target already exists')
    if target.is_relative_to(source):raise ValueError('Backup target must be outside source')
    target.mkdir(parents=True)
    manifest={}
    for path in source.rglob('*'):
        rel=path.relative_to(source)
        if not path.is_file() or path.is_symlink() or any(x in {'logs','backups'} for x in rel.parts) or path.name.endswith(('-wal','-shm','-journal')):continue
        dest=target/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        if path.suffix in {'.sqlite3','.sqlite','.db'}:
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as a,sqlite3.connect(dest) as b:a.backup(b)
        else:shutil.copy2(path,dest)
        manifest[rel.as_posix()]=sha(dest)
    (target/'backup-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    return manifest

def restore(source,target,tombstones):
    source=Path(source).resolve();target=Path(target).resolve()
    if target.exists():raise ValueError('Restore target must not exist')
    manifest=json.loads((source/'backup-manifest.json').read_text(encoding='utf8'))
    deleted=json.loads(Path(tombstones).read_text(encoding='utf8'))
    if not isinstance(deleted,list) or any(not isinstance(x,str) for x in deleted):raise ValueError('Expected explicit path tombstone list')
    for name,digest in manifest.items():
        p=(source/name).resolve();dest=(target/name).resolve()
        if not p.is_relative_to(source) or not dest.is_relative_to(target) or p.is_symlink() or sha(p)!=digest:raise ValueError('Unsafe path or backup checksum mismatch')
    target.mkdir(parents=True)
    for name in manifest:
        if name in deleted:continue
        dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/name,dest)
        if dest.suffix in {'.db','.sqlite','.sqlite3'}:
            with sqlite3.connect(dest) as c:
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Restored database integrity failed')
    (target/'restore-tombstones.json').write_text(json.dumps(deleted),encoding='utf8')
    return {'verified_files':len(manifest),'excluded_deleted_files':sum(x in manifest for x in deleted)}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('operation',choices=['backup','restore']);p.add_argument('source');p.add_argument('target');p.add_argument('--tombstones');a=p.parse_args()
    if a.operation=='restore' and not a.tombstones:p.error('Current tombstone ledger required, even if empty')
    result=backup(a.source,a.target) if a.operation=='backup' else restore(a.source,a.target,a.tombstones)
    print(json.dumps({'operation':a.operation,'files':len(result)}))
