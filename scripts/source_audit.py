"""Fail-closed publish-scope scan that also works outside a Git checkout."""
import ast, hashlib, json, re
from pathlib import Path

SOURCE_DIRS=('server','frontend','scripts','tests','.github','docs','openspec')
TEXT={'.py','.js','.mjs','.cjs','.jsx','.ts','.tsx','.vue','.json','.yaml','.yml','.md','.txt','.html','.css','.sql'}
PATTERNS=(r'\bsk-[A-Za-z0-9_-]{24,}\b',r'\b(?:ghp_|github_pat_)[A-Za-z0-9_]{30,}\b',r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')

def audit(root):
    root=Path(root).resolve();paths=set()
    for name in SOURCE_DIRS:
        folder=root/name
        if folder.is_dir():
            for p in folder.rglob('*'):
                if p.is_file() and not p.is_symlink() and p.suffix in TEXT and '__pycache__' not in p.parts:paths.add(p)
    for p in root.iterdir():
        if p.is_file() and p.suffix in TEXT and not p.name.startswith('.env'):paths.add(p)
    # Generated assets, reports, runtime data and ignored reference copies are not publish-scope source.
    count=0;issues=[];manifest={}
    for p in sorted(paths):
        name=p.relative_to(root).as_posix();raw=p.read_bytes();body=raw.decode('utf-8-sig')
        manifest[name]=hashlib.sha256(raw).hexdigest()
        if p.suffix=='.py':
            count+=1
            try:ast.parse(body,filename=name)
            except SyntaxError:issues.append({'file':name,'issue':'invalid_python_syntax'})
        if any(re.search(pattern,body) for pattern in PATTERNS):issues.append({'file':name,'issue':'possible_credential'})
    if not count:issues.append({'file':'.','issue':'no_python_source_scanned'})
    return {'python_files':count,'text_files':len(paths),'issues':issues,'files_sha256':manifest,
            'scope':'main project source only; excludes student-reference, generated web assets, data and report evidence'}

def main():
    root=Path(__file__).resolve().parents[1];result=audit(root)
    out=root/'reports/evidence/source-audit.json';out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='files_sha256'},ensure_ascii=False))
    return 1 if result['issues'] else 0

if __name__=='__main__':raise SystemExit(main())
