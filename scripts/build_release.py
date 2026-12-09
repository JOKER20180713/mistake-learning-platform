"""Create a core runtime artifact with prebuilt UI and a per-file SHA256 manifest.
Private data, environment files, model credentials and reference repositories are excluded.
"""
import hashlib,json,subprocess,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def build():
    files=[]
    for folder in ['server','web','frontend/shared']:
        for path in (ROOT/folder).rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix not in {'.map','.pyc'}:files.append(path)
    files += [ROOT/n for n in ['requirements.txt','run_portable.py','scripts/practice-html.mjs']]
    manifest={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    digest=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    metadata={'base_commit':revision,'source_state':'local uncommitted candidate','manifest_sha256':digest,'files':manifest,'scope':'core upload/review/practice/PDF; migrated PostgreSQL portal is not included'}
    out=ROOT/'dist';out.mkdir(exist_ok=True)
    target=out/('xinmiao-core-'+digest[:12]+'.zip')
    instructions='''# 核心流程独立运行制品

范围：登录权限、整图审核、练习发布/作答/订正、学习记录、PDF和运行观测。
本包不是8097迁移门户的完整部署包，不包含真实资料、题库和任何模型密钥。
运行前提：Python 3.12、Node 20+；Windows Chrome，或安装 Playwright Chromium。

在解压目录执行（PowerShell）：
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m playwright install chromium
.venv/Scripts/python.exe run_portable.py

访问 http://127.0.0.1:8080 ，使用合成演示账号：teacher_a / TeacherDemo123!；student_a1 / StudentDemo123!。
数据默认位于本目录 data/portable-demo。关闭进程后备份该目录。
模型默认不可用；可通过当前进程环境变量 DASHSCOPE_API_KEY 配置百炼。不会读取 J 盘凭据。
所有前端资源已构建，启动无需原仓库、npm、Vite或J盘项目。
release.json标识本地源码快照，不冒充已合并的Git提交。仅绑定127.0.0.1用于本机验收。
'''
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for p in files:z.write(p,p.relative_to(ROOT).as_posix())
        z.writestr('release.json',json.dumps(metadata,ensure_ascii=False,indent=2));z.writestr('README-release.txt',instructions)
    result={'artifact':target.name,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'bytes':target.stat().st_size,'files':len(files),'manifest_sha256':digest,'scope':metadata['scope']}
    (ROOT/'reports/evidence/release-artifact.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result));return target

if __name__=='__main__':build()
