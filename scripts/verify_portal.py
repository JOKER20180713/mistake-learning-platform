"""Real HTTP verification of a running standalone portal; synthetic accounts only."""
import argparse, json, os, sys, re, http.cookiejar, urllib.request, urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def verify(base, password):
    checks=[]
    def client():
        opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        def call(path,body=None,headers=None,method=None):
            req=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),{'Origin':base,'Content-Type':'application/json',**(headers or {})},method=method)
            try:
                with opener.open(req,timeout=20) as r:return r.status,r.read()
            except urllib.error.HTTPError as e:return e.code,e.read()
        return call
    public=client()
    for path in ['/health/live','/health/ready','/student/','/teacher/']:
        status,raw=public(path);assert status==200,(path,status);checks.append(path)
    for i,sid in enumerate((10001,10003,10004),1):
        c=client();status,raw=c('/api/auth/login',{'username':f'student_{i}','password':password});assert status==200 and json.loads(raw)['ok']
        checks.append(f'student_{i}_login')
        status,raw=c('/api/photo-feedback/session',{'role':'student','student_id':sid});assert status==200,raw[:300]
        path=json.loads(raw)['url'];assert c(path)[0]==200
        status,raw=c('/photo-feedback/student/api/v1/auth/me');assert status==200
        assert c('/photo-feedback/student/api/v1/students/not-mine')[0]==404
        assert c('/api/photo-feedback/session',{'role':'student','student_id':999999})[0]==403
        checks.append(f'student_{i}_photo_scope')
        if i == 2:
            sessions = '/api/ai-learning/planning/sessions'
            status, raw = c(sessions, {'student_id': sid, 'total_questions': 1, 'correct_questions': 1})
            assert status == 200, (status, raw[:200])
            session_id = json.loads(raw)['data']['id']
            status, raw = c(f'{sessions}/{session_id}?student_id={sid}', method='DELETE')
            assert status == 200 and json.loads(raw)['deleted'], (status, raw[:200])
            checks.append('student_planning_session_create_delete')
    t=client();status,raw=t('/api/authteachers/login',{'username':'teacher_demo','password':password});assert status==200,raw[:200]
    payload=json.loads(raw);token=payload.get('access_token') or payload.get('token') or payload.get('data',{}).get('access_token');assert token,'teacher login token missing'
    h={'Authorization':'Bearer '+token}
    status,raw=t('/api/photo-feedback/session',{'role':'teacher','student_id':10001},h);assert status==200,raw[:200]
    assert t(json.loads(raw)['url'])[0]==200;checks.append('teacher_login_photo_scope')
    for path in ['/api/catalog/books?subject_id=82','/api/catalog/chapters?book_id=8201','/api/catalog/knowledge-tree?chapter_id=820101']:
        assert public(path)[0]==200,path
        checks.append(path.split('?')[0])
    from server.practice_pdf import render_pdf
    pdf=render_pdf('独立门户验收',[{'stem':'求 $1+1$ 的值。','version':1}],practice_id='CI-PORTAL')
    assert pdf.startswith(b'%PDF');checks.append('real_pdf')
    from playwright.sync_api import sync_playwright
    out=Path('reports/evidence');out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for role,user in [('student','student_1'),('teacher','teacher_demo')]:
            ctx=browser.new_context(viewport={'width':1440,'height':900})
            page=ctx.new_page();page.set_default_timeout(30000)
            page.goto(base+'/'+role+'/')
            account=page.get_by_placeholder('请输入账号',exact=True) if role=='student' else page.locator('input[name=username]')
            account.fill(user)
            page.get_by_placeholder('请输入密码',exact=True).fill(password)
            page.locator('button[type=submit]').click()
            logout=page.locator('.logout-btn') if role=='student' else page.locator('#logoutBtn')
            logout.wait_for(state='visible')
            page.reload();logout.wait_for(state='visible')
            page.screenshot(path=str(out/(role+'-login.png')))
            checks.append(role+'_browser_login_and_refresh')
            logout.click();account.wait_for(state='visible')
            page.reload();account.wait_for(state='visible')
            assert logout.count()==0 or not logout.is_visible()
            page.screenshot(path=str(out/(role+'-logout.png')))
            checks.append(role+'_browser_logout_and_refresh')
            ctx.close()
        browser.close()
    result={'passed':True,'checks':checks,'scope':'full student/teacher portal boot + PostgreSQL + integrated photo identity + real PDF + browser login/refresh/logout; synthetic data, no live model call'}
    out=Path('reports/evidence');out.mkdir(parents=True,exist_ok=True)
    (out/'portal-standalone.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',default='http://127.0.0.1:8080');a=p.parse_args();verify(a.base,os.environ['DEMO_PASSWORD'])
