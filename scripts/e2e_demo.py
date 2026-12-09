"""Real browser acceptance and optional recording. Browser plugin not available: Playwright fallback."""
import argparse,json,os,sys,tempfile,threading,time,subprocess,html
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from waitress import create_server
from playwright.sync_api import sync_playwright
from server.application import create_app
from server.db import get_db
from server.learning_store import dumps
from PIL import Image

def main():
 p=argparse.ArgumentParser();p.add_argument('--ci',action='store_true');p.add_argument('--with-checks',action='store_true');a=p.parse_args()
 out=Path('reports/evidence');out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='xinmiao-e2e-') as directory:
  app=create_app(directory,True)
  check_process=None;check_stream=None;command=None
  if a.with_checks:
   command=[sys.executable,'-X','utf8','-m','pytest','tests/test_high_risk.py','-q','--tb=short']
   check_log=out/'recorded-check.log';check_stream=check_log.open('w',encoding='utf8')
   check_process=subprocess.Popen(command,cwd=Path(__file__).resolve().parents[1],stdout=check_stream,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONUTF8':'1'})
   @app.get('/verification-evidence')
   def verification_evidence():
    result=check_process.poll();log=check_log.read_text(encoding='utf8',errors='replace')
    return '<html lang="zh"><meta charset="utf-8"><meta http-equiv="refresh" content="2"><style>body{font:22px Consolas,sans-serif;padding:35px;background:#081a30;color:#e8f0ff}pre{white-space:pre-wrap;font-size:18px}</style><h1>本机实际执行验证命令</h1><p>验收录制面板 · 合成测试数据</p><p>'+html.escape(' '.join(command))+'</p><p>'+('运行中' if result is None else '进程退出码：'+str(result))+'</p><pre>'+html.escape(log[-16000:])+'</pre></html>'
  with app.app_context():
   db=get_db()
   for i in (1,2):db.execute('INSERT INTO learning_bank VALUES(?,1,?)',(str(i),dumps({'id':str(i),'qid':str(i),'stem':f'计算 {i}+1 的结果。','options':[],'knowledge_tags':['整数加法'],'source_label':'合成验收样例','version':1})))
   db.commit()
  image=Path(directory)/'synthetic.png';Image.new('RGB',(400,300),'white').save(image)
  server=create_server(app,host='127.0.0.1',port=0,threads=8);thread=threading.Thread(target=server.run,daemon=True);thread.start();url='http://127.0.0.1:'+str(server.effective_port)
  checks=[];errors=[]
  try:
   with sync_playwright() as pw:
    chrome=os.environ.get('CHROMIUM_EXECUTABLE') or ('C:/Program Files/Google/Chrome/Application/chrome.exe' if Path('C:/Program Files/Google/Chrome/Application/chrome.exe').exists() else None)
    browser=pw.chromium.launch(executable_path=chrome,headless=True,slow_mo=100 if a.ci else 400)
    options={'viewport':{'width':1440,'height':900},'accept_downloads':True}
    if not a.ci:options.update(record_video_dir=str(out/'video'),record_video_size={'width':1440,'height':900})
    ctx=browser.new_context(**options);page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    if check_process:page.goto(url+'/verification-evidence');page.wait_for_timeout(2500)
    def hold():
     if not a.ci:page.wait_for_timeout(1800)
    def login(role,user,password):
     page.goto(url);page.get_by_role('tab',name='教师' if role=='teacher' else '学生',exact=True).click();page.locator('[name=username]').fill(user);page.locator('[name=password]').fill(password);page.locator('#loginForm button[type=submit]').click();page.wait_for_selector('.sidebar');page.goto(url+'/learning');page.get_by_role('button',name='推荐与练习',exact=True).wait_for()
    login('teacher','teacher_a','TeacherDemo123!');hold();page.get_by_role('button',name='推荐与练习',exact=True).click()
    page.locator('.bank-question input').first.check();page.locator('input[name=title]').fill('课堂验收练习');page.locator('input[name=student][value="101"]').check();page.get_by_role('button',name='发布所选 1 题').click();page.get_by_text('练习已发布，接收学生可以下载和反馈。').wait_for();checks.append('teacher_draft_publish');hold()
    page.get_by_role('button',name='退出',exact=True).click();login('student','student_a1','StudentDemo123!');hold()
    page.locator('input[name=title]').fill('浏览器上传验收');page.locator('input[name=work]').set_input_files(str(image));page.get_by_role('button',name='上传并开始核对').click();page.get_by_role('button',name='手动补题').wait_for();checks.append('student_upload');hold()
    page.get_by_role('button',name='推荐与练习',exact=True).click();page.get_by_role('button',name='打开练习').click();page.locator('.practice-question textarea').fill('2');page.locator('.practice-question select').select_option('correct');page.locator('input[name=reason]').fill('独立完成并核对');page.get_by_role('button',name='提交逐题反馈').click();page.get_by_text('逐题反馈已保存，订正历史保留。').wait_for();checks.append('student_submission');hold()
    page.locator('input[name=reason]').fill('保留作答，补充订正说明');page.get_by_role('button',name='提交逐题反馈').click();page.get_by_text('逐题反馈已保存，订正历史保留。').wait_for();checks.append('student_revision')
    with page.expect_download() as d:page.get_by_role('link',name='下载练习 PDF').click()
    d.value.save_as(str(out/'e2e-practice.pdf'));assert (out/'e2e-practice.pdf').read_bytes().startswith(b'%PDF');checks.append('authorized_pdf');hold()
    page.screenshot(path=str(out/'e2e-demo.png'),full_page=False)
    if check_process:
     page.goto(url+'/verification-evidence')
     while check_process.poll() is None:page.wait_for_timeout(1000)
     assert check_process.returncode==0
     page.reload();page.get_by_text('进程退出码：0').wait_for();page.wait_for_timeout(3500);page.screenshot(path=str(out/'recorded-check.png'))
     checks.append('recorded_risk_checks')
    video=page.video;ctx.close()
    if video:video.save_as(str(out/'功能演示_真实浏览器.webm'))
    browser.close()
   assert not errors,errors
   (out/'e2e-demo.json').write_text(json.dumps({'checks':checks,'page_errors':errors,'passed':True,'data':'synthetic','browser':'Chromium','scope':'core teacher publication and student upload/submission/revision/PDF; not all migrated portal modules'},ensure_ascii=False,indent=2),encoding='utf8')
   print(json.dumps({'passed':True,'checks':checks}))
  finally:
   if check_process and check_process.poll() is None:check_process.terminate();check_process.wait(timeout=10)
   if check_stream:check_stream.close()
   server.close();thread.join(5);app.extensions['monitor'].close()
if __name__=='__main__':main()
