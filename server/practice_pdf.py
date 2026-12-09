"""Reuse the original practice-book renderer; block all outbound renderer requests."""
import html,json,subprocess,shutil,threading,os
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
LOCK=threading.Lock()

def render_pdf(title,items,practice_id=None):
    questions=[{'stem':html.escape(html.escape(q['stem'])).replace('\n','<br/>'),'options':[html.escape(html.escape(o)) for o in q.get('options',[])]} for q in items]
    node=shutil.which('node') or 'D:/nodeis/node.exe'
    meta=['姓名：____________　日期：____________','请逐题完成，订正另保留一轮记录。']
    if practice_id:meta += ['练习编号：'+practice_id,'题目版本：'+','.join(str(q.get('version',1)) for q in items)]
    content=subprocess.run([node,str(ROOT/'scripts/practice-html.mjs')],input=json.dumps({'title':title,'questions':questions,'mathjax_url':'https://pdf.local/mathjax/tex-chtml.js','meta_lines':meta},ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',check=True,timeout=15).stdout
    return render_html_pdf(content)


def render_html_pdf(content,footer=None):
    """Shared local-only Chromium/MathJax renderer for practices and feedback."""
    with LOCK,sync_playwright() as p:
        executable=os.environ.get('CHROMIUM_EXECUTABLE')
        if not executable and Path('C:/Program Files/Google/Chrome/Application/chrome.exe').is_file():executable='C:/Program Files/Google/Chrome/Application/chrome.exe'
        browser=p.chromium.launch(executable_path=executable,headless=True)
        try:
            page=browser.new_page()
            def route(r):
                u=urlsplit(r.request.url)
                if u.hostname!='pdf.local' or not u.path.startswith('/mathjax/'):r.abort();return
                base=(ROOT/'web/mathjax').resolve();path=(base/unquote(u.path[len('/mathjax/'):])).resolve()
                if not path.is_relative_to(base) or not path.is_file():r.abort();return
                r.fulfill(path=str(path))
            page.route('**/*',route)
            page.set_content(content,wait_until='load',timeout=30000)
            page.evaluate('() => window.__practiceBookReady')
            if page.locator('mjx-merror').count():raise ValueError('PDF公式排版失败，请核对数学表达式后重试')
            options=dict(format='A4',print_background=True,prefer_css_page_size=True)
            if footer:options.update(display_header_footer=True,header_template='<span></span>',footer_template=footer)
            return page.pdf(**options)
        finally:browser.close()
