"""One fail-closed entry point shared by local make and CI."""
import os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV=os.environ.copy()
(ROOT/'reports/evidence').mkdir(parents=True,exist_ok=True)

def run(args,timeout=600):
    print('+ '+' '.join(str(x) for x in args),flush=True)
    try:r=subprocess.run(args,env=ENV,timeout=timeout)
    except subprocess.TimeoutExpired:print('FAIL command timeout',flush=True);raise SystemExit(124)
    if r.returncode:raise SystemExit(r.returncode)

def static():
    run([sys.executable,'-X','utf8','scripts/source_audit.py'])

mode=sys.argv[1] if len(sys.argv)>1 else 'all'
if mode=='risk':run([sys.executable,'-X','utf8','-m','pytest','tests/test_high_risk.py','-q','--tb=short'])
elif mode=='security':
    static()
    run([sys.executable,'-X','utf8','-m','pytest','tests/test_identity.py','tests/test_high_risk.py','tests/test_source_audit.py','-q','--tb=short','--junitxml=reports/evidence/security-tests.xml'])
    run([sys.executable,'-m','pip_audit','-r','requirements.txt','-r','requirements-check.txt','--progress-spinner','off','--format','json','--output','reports/evidence/dependency-audit.json'],timeout=300)
elif mode=='perf':run([sys.executable,'-X','utf8','scripts/bench_course.py','--variant','after'],timeout=180)
elif mode=='all':
    static()
    run([sys.executable,'-X','utf8','-m','pytest','tests','-q','--tb=short','-o','faulthandler_timeout=60','--junitxml=reports/evidence/check-tests.xml','--cov=server.feedback','--cov=server.learning','--cov=server.student_workspace','--cov=server.feedback_document','--cov=server.application','--cov-report=term-missing:skip-covered','--cov-report=json:reports/evidence/coverage.json','--cov-fail-under=75'])
else:raise SystemExit('unknown check mode')
print('PASS check '+mode,flush=True)
