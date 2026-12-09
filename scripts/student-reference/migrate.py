"""Read-only source snapshot; isolated PostgreSQL restore for the student UI.

Run with the reference backend's existing Python environment. Private settings,
database snapshots and manifests stay under ignored local data directories.
"""
from pathlib import Path
import argparse, hashlib, json, os, secrets, shutil, socket, subprocess, zipfile
from urllib.parse import urlsplit
from dotenv import dotenv_values
import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[2]
SOURCE=Path('reference-input')
WORK=ROOT/'student-reference'
DATA=ROOT/'data/student-reference'
BASELINE=DATA/'baseline'
BIN=Path('C:/Program Files/PostgreSQL/17/bin')

def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def copy_code():
    marker=BASELINE/'code-manifest.json'
    if marker.exists():raise RuntimeError('Code baseline already exists; will not overwrite it.')
    files=[]
    folders=['AI新苗学生档案/src','AI新苗学生档案/public','AI新苗学生档案/scripts',
             'school-platform/app','school-platform/scripts','school-platform/tests','question-block-shared']
    names=['AI新苗学生档案/'+n for n in ['package.json','package-lock.json','pnpm-lock.yaml','index.html','tsconfig.json','vite.config.ts','auto-imports.d.ts','components.d.ts']]
    names+=['school-platform/'+n for n in ['requirements.txt','run.py','run_local.py','wsgi.py']]
    for rel in folders:
        files.extend(p for p in (SOURCE/rel).rglob('*') if p.is_file() and '__pycache__' not in p.parts and 'node_modules' not in p.parts)
    files.extend(SOURCE/n for n in names if (SOURCE/n).is_file())
    rows=[];BASELINE.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(BASELINE/'original-code.zip','x',compression=zipfile.ZIP_DEFLATED) as z:
        for src in sorted(set(files)):
            rel=src.relative_to(SOURCE);dest=WORK/rel
            if dest.exists():raise RuntimeError(f'Will not overwrite existing destination: {rel}')
            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
            value=digest(src);assert value==digest(dest)
            rows.append({'path':rel.as_posix(),'bytes':src.stat().st_size,'sha256':value})
            z.write(src,rel.as_posix())
    save(marker,{'source':str(SOURCE),'files':rows})
    print('Original code copied and verified:',len(rows),flush=True)

def pg_env(url):
    u=urlsplit(url);env=os.environ.copy()
    env.update(PGHOST=u.hostname or '127.0.0.1',PGPORT=str(u.port or 5432),PGUSER=u.username or '',PGDATABASE=u.path.lstrip('/'),PGPASSWORD=u.password or '',PGCLIENTENCODING='UTF8')
    return env

def run(args,env=None,log='postgres-tools.log',timeout=600):
    DATA.mkdir(parents=True,exist_ok=True)
    with (DATA/log).open('ab') as f:
        p=subprocess.run([str(a) for a in args],env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode:raise RuntimeError(f'{Path(args[0]).name} failed ({p.returncode}); inspect private {log}')

def inventory(conn):
    tables=conn.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname IN ('public','virtual','review') ORDER BY 1,2").fetchall()
    counts={f'{s}.{t}':conn.execute(sql.SQL('SELECT COUNT(*) FROM {}.{}').format(sql.Identifier(s),sql.Identifier(t))).fetchone()[0] for s,t in tables}
    columns=conn.execute("SELECT table_schema,table_name,column_name,data_type,is_nullable,column_default FROM information_schema.columns WHERE table_schema IN ('public','virtual','review') ORDER BY 1,2,ordinal_position").fetchall()
    constraints=conn.execute("SELECT n.nspname,c.relname,k.conname,pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname IN ('public','virtual','review') ORDER BY 1,2,3").fetchall()
    seq=conn.execute("SELECT schemaname,sequencename,last_value FROM pg_sequences WHERE schemaname IN ('public','virtual','review') ORDER BY 1,2").fetchall()
    return {'counts':counts,'columns':columns,'constraints':constraints,'sequences':seq}

def copy_database():
    raise RuntimeError('Full-data migration cancelled. Use the existing small student_demo database.')

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('phase',choices=['code','database']);args=ap.parse_args()
    (copy_code if args.phase=='code' else copy_database)()
