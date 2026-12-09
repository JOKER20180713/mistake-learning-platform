"""Allowlisted complete runtime: both portals, photo worker and DB bootstrap assets."""
import hashlib,json,zipfile,re,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def build():
    paths=set()
    for directory in ['server','web','frontend/shared','student-reference/school-platform/app',
                      'student-reference/AI新苗学生档案/dist','student-reference/学校端教师端V1/dist','deploy/seed']:
        paths.update(p for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix not in {'.pyc','.map','.log','.db','.sqlite3'})
    for name in ['run_portal.py','requirements.txt','requirements-portal.txt','scripts/init_portal_demo.py',
                 'scripts/verify_portal.py','scripts/monitor_gate.py','docs/workflows/github-portal-verification.md',
                 'scripts/create_student_draft.py','scripts/practice-html.mjs',
                 'scripts/student-reference/feedback_bridge.py','scripts/student-reference/math_demo_access.py',
                 'scripts/student-reference/sequences.py']:
        paths.add(ROOT/name)
    for p in paths:
        if p.suffix in {'.py','.json','.js','.html','.sql'}:
            text=p.read_text(encoding='utf8',errors='replace')
            if re.search(r'\b(?:sk-[A-Za-z0-9_-]{24,}|ghp_[A-Za-z0-9]{30,})\b',text):raise ValueError('Possible credential: '+str(p.relative_to(ROOT)))
    manifest={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}
    digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    target=ROOT/'dist'/('xinmiao-portal-'+digest[:12]+'.zip');target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(paths):z.write(p,p.relative_to(ROOT).as_posix())
        z.writestr('release.json',json.dumps({'files':manifest,'source_revision':os.environ.get('GITHUB_SHA','local candidate'),'scope':'student + teacher + PostgreSQL bootstrap + integrated photo worker; synthetic data only'},indent=2))
    evidence={'artifact':target.name,'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'files':len(paths)}
    (ROOT/'reports/evidence/portal-artifact.json').write_text(json.dumps(evidence,indent=2),encoding='utf8')
    print(json.dumps(evidence));return target

if __name__=='__main__':build()
