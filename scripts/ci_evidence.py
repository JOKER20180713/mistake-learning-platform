"""Record provenance and concise machine-readable outcomes; never synthesizes passes."""
import json,os,sys,platform,sqlite3,xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime,timezone
out=Path(__file__).resolve().parents[1]/'reports/evidence'
if sys.argv[1]=='--prepare':
 import shutil
 assert os.environ.get('GITHUB_ACTIONS')=='true', 'Only clean ephemeral GitHub runner evidence'
 assert out.resolve().parent==Path(__file__).resolve().parents[1]/'reports'
 if out.exists():shutil.rmtree(out)
 out.mkdir(parents=True)
 print('Fresh run evidence directory initialized; committed historical artifacts excluded')
 raise SystemExit(0)
out.mkdir(parents=True,exist_ok=True)
data={'job':sys.argv[1],'generated_utc':datetime.now(timezone.utc).isoformat(),'python':sys.version,'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),'cpu_count':os.cpu_count(),'run_id':os.environ.get('GITHUB_RUN_ID'),'run_attempt':os.environ.get('GITHUB_RUN_ATTEMPT'),'tested_sha':os.environ.get('GITHUB_SHA'),'ref':os.environ.get('GITHUB_REF'),'repository':os.environ.get('GITHUB_REPOSITORY'),'results':{}}
for name in ['check-tests.xml','security-tests.xml']:
 p=out/name
 if p.exists():data['results'][name]=[x.attrib for x in ET.parse(p).getroot().iter('testsuite')]
for name in ['coverage.json','bench-matrix.json','e2e-demo.json','dependency-audit.json','portal-dependency-audit.json']:
 p=out/name
 if p.exists():
  d=json.loads(p.read_text(encoding='utf-8'))
  data['results'][name]=d.get('totals',d)
target=out/('ci-'+sys.argv[1]+'.json');target.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(data,ensure_ascii=False))
summary=os.environ.get('GITHUB_STEP_SUMMARY')
if summary:
 with open(summary,'a',encoding='utf-8') as f:f.write('## '+sys.argv[1]+' provenance\nTested commit: `'+str(data['tested_sha'])+'`\n\n```json\n'+json.dumps(data,ensure_ascii=False,indent=2)+'\n```\n')
