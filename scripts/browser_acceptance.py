"""Real Chromium/HTTP acceptance: no model override and no fabricated AI response."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]


def walkthrough(page, base, directory, evidence, pause=lambda text: None):
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.set_default_timeout(15000)
    credentials=json.loads((directory/'local-access.json').read_text())['teacher']
    page.goto(base);expect(page.locator('input[name=username]')).to_be_visible()
    pause('登录：使用本地演示教师账号')
    page.locator('input[name=username]').fill(credentials['username'])
    page.locator('input[name=password]').fill(credentials['password'])
    page.get_by_role('button',name='登录',exact=True).click()
    page.locator('.student-card').click()
    page.get_by_role('button',name='为该学生上传材料',exact=True).click()
    page.locator('input[name=title]').fill('课堂演示 · 加法练习')
    page.locator('input[name=work]').set_input_files(str(directory/'exercise.png'))
    pause('上传：原图归当前学生所有，服务端保留原始图片')
    page.get_by_role('button',name='上传并生成批改 PDF',exact=True).click()
    page.wait_for_url('**/feedback/*')
    expect(page.locator('[role=alert]').first).to_contain_text('照片已保存')
    pause('离线状态如实返回：图片已保存，模型凭据不可用；继续人工核验')
    page.screenshot(path=str(evidence/'upload.png'),full_page=True)
    page.get_by_role('button',name='学习材料',exact=True).click()
    card=page.locator('.material-list article').filter(has_text='课堂演示 · 加法练习')
    card.get_by_role('button',name='识别与审核',exact=True).click();page.wait_for_url('**/review/*')
    page.get_by_role('button',name='手工补题',exact=True).click()
    page.locator('.question-content-field textarea').first.fill('计算 $1+1$。')
    page.locator('textarea').nth(3).fill('3')
    page.get_by_role('button',name='确认识别内容',exact=True).click()
    expect(page.get_by_text('识别内容已确认，可进行图谱评价。')).to_be_visible()
    pause('人工核验：原图与学生原答分开保存；确认内容后进入复核')
    page.screenshot(path=str(evidence/'review-content.png'),full_page=True)
    page.get_by_role('button',name='2 图谱评价与复核').click()
    page.get_by_role('button',name='错误',exact=True).click()
    page.locator('.node-checks input').first.check();page.locator('.node-checks input').nth(1).check()
    page.locator('textarea').nth(0).fill('1+1=2，学生写为3。')
    page.locator('textarea').nth(1).fill('3')
    page.locator('textarea').nth(2).fill('用两个实物核对加法。')
    page.get_by_role('button',name='保存人工结论',exact=True).click()
    expect(page.get_by_text('人工复核已保存，旧结论与图谱关联保留在历史中。')).to_be_visible()
    pause('复核：结论引用原答证据，错误知识点与普通相关知识点分开记录')
    page.get_by_role('link',name='知识图谱与错题').click()
    expect(page.get_by_text('已人工复核',exact=True)).to_be_visible()
    pause('知识图谱：有效复核进入练习记录；一次答错不直接等同于未掌握')
    page.screenshot(path=str(evidence/'knowledge.png'),full_page=True)
    assert not errors, errors
    assert page.request.get(base+'/api/v1/students/not-owned').status==404
    page.context.clear_cookies()
    assert page.request.get(base+'/api/v1/students/not-owned').status==401
    return {'login':True,'upload':True,'offline_error_visible':True,'manual_confirmation':True,'manual_review':True,'knowledge_projection':True,'cross_student_404':True,'anonymous_401':True,'javascript_errors':errors}


def start_server(directory):
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    env=dict(os.environ);env.pop('DASHSCOPE_API_KEY',None);env['ALLOW_LOCAL_MODEL_CONFIG']='0'
    process=subprocess.Popen([sys.executable,str(ROOT/'run_demo.py'),'--port',str(port),'--data-dir',str(directory)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    base=f'http://127.0.0.1:{port}'
    from urllib.request import build_opener, ProxyHandler
    from urllib.error import URLError
    probe = build_opener(ProxyHandler({}))
    for _ in range(100):
        if process.poll() is not None:raise RuntimeError('Demo startup failed')
        try:
            with probe.open(base+'/health/ready',timeout=1) as response:
                if response.status == 200: return process,base
        except (URLError, TimeoutError):pass
        time.sleep(.1)
    process.terminate();raise RuntimeError('Demo readiness deadline exceeded')

if __name__=='__main__':
    evidence=ROOT/'reports/evidence/browser';evidence.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        directory=Path(temp);process,base=start_server(directory)
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE') or p.chromium.executable_path,headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1000})
                result=walkthrough(page,base,directory,evidence)
                browser.close()
            (evidence/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
        finally:process.terminate();process.wait(timeout=10)
