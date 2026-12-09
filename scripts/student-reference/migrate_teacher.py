"""Copy the teacher runtime only; no legacy prototype/student/question fixtures."""
from pathlib import Path
import hashlib, json, shutil, zipfile, re

ROOT=Path(__file__).resolve().parents[2]
SOURCE=Path('reference-input/学校端教师端V1')
DEST=ROOT/'student-reference/学校端教师端V1'
BASE=ROOT/'data/student-reference/baseline/teacher'
FILES=['package.json','package-lock.json','vite.config.js','index.html',
       'src/app.js','src/styles.css','src/question-block-renderer.js','public/ai-xinmiao-logo.png']

def main():
    if (BASE/'manifest.json').exists():
        raise SystemExit('Teacher baseline already exists; refusing to overwrite local edits.')
    BASE.mkdir(parents=True,exist_ok=True)
    manifest=[]
    with zipfile.ZipFile(BASE/'original-code.zip','w',zipfile.ZIP_DEFLATED) as archive:
        for relative in FILES:
            src=SOURCE/relative;dst=DEST/relative
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,dst);archive.write(src,relative)
            manifest.append({'path':relative,'sha256':hashlib.sha256(src.read_bytes()).hexdigest()})
    (BASE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    app=DEST/'src/app.js';s=app.read_text(encoding='utf8')
    s=re.sub(r'const DEFAULT_API_BASE =.*?;','const DEFAULT_API_BASE = "/api";',s,count=1,flags=re.S)
    # Namespace this local copy so the original application's stored endpoint is never reused.
    for name in ['teacher_api_base','teacher_token','teacher_refresh_token','teacher_user','teacher_last_login_account','teacher_view_preferences_v1:']:
        s=s.replace('"'+name+'"','"local_demo_'+name+'"')
    start=s.index('const MODULES = [');end=s.index('\n];',start)+3
    block=s[start:end]
    items=re.findall(r'  \{\n.*?\n  \},',block,flags=re.S)
    allowed={'knowledge','student','homework','questionbank','manage'}
    items=[item for item in items if re.search(r'id: "([^"]+)"',item)[1] in allowed]
    assert len(items)==5
    s=s[:start]+'const MODULES = [\n'+'\n'.join(items)+'\n];'+s[end:]
    s=s.replace('|| "dashboard"','|| "knowledge"').replace('? route : "dashboard"','? route : "knowledge"')
    start=s.index('function pageView() {');end=s.index('\nfunction dashboardView()',start)
    s=s[:start]+'''function pageView() {
  if (state.route === "student") return studentView();
  if (state.route === "homework") return homeworkView();
  if (state.route === "questionbank") return questionBankView();
  if (state.route === "manage") return manageView();
  return knowledgeView();
}
'''+s[end:]
    s=s.replace('src="/ai-xinmiao-logo.png"','src="/teacher/ai-xinmiao-logo.png"')
    s=s.replace('<span>班级学情</span>','<span>学生画像</span>').replace('<span>考试分析</span>','<span>学业规划</span>').replace('<span>AI 组卷</span>','<span>班级管理</span>')
    # Keep result indexes stable while omitting excluded modules' startup requests.
    for endpoint in ['/exam','/ranking','/score','/real-papers?sort=latest']:
        pattern=r'request\("'+re.escape(endpoint)+r'", \{ timeoutMs: 5000 \}\)\.then\([^)]*\)'
        s,n=re.subn(pattern,'Promise.resolve([])',s,count=1)
        assert n==1,endpoint
    s=s.replace('      loadTeacherExams(false),','')
    app.write_text(s,encoding='utf8')
    config=DEST/'vite.config.js';s=config.read_text(encoding='utf8')
    s=s.replace('export default defineConfig({','export default defineConfig({\n  base: "/teacher/",')
    s=s.replace('        formulaVectorAudit: resolve(projectDir, "formula-vector-audit.html"),\n','')
    config.write_text(s,encoding='utf8')
    print('Copied 8 runtime files; five teacher modules; excluded prototype and question audit fixtures.')

if __name__=='__main__':main()
