"""Approved quick-check table and corrections, using the original local PDF renderer."""
import html
import json
import re
from datetime import datetime,timedelta
from pathlib import Path

LABELS={'correct':'正确','incorrect':'错误','partial':'部分正确','unanswered':'未完成','pending_review':'待确认'}
SOURCES={'image_reference':'依据用户提供的参考内容','ai_derived':'参考解答：AI 推导','none':'参考依据待确认'}


def esc(value):
    return html.escape(str(value or '')).replace('\n','<br>')


def summary_rows(questions):
    """Only merge consecutive, unambiguous single-choice correct answers."""
    rows=[];i=0
    while i<len(questions):
        q=questions[i];group=[q]
        def choice(x):
            return x['result']=='correct' and x.get('question_type')=='choice' and re.fullmatch(r'\d+',x['number']) and re.fullmatch(r'[A-H]',x['reference_answer'])
        if choice(q):
            while i+len(group)<len(questions):
                nxt=questions[i+len(group)]
                if not choice(nxt) or nxt['page']!=q['page'] or int(nxt['number'])!=int(group[-1]['number'])+1:break
                group.append(nxt)
        if len(group)>1:
            number=q['number']+'—'+group[-1]['number'];detail='正确答案依次为 <strong>'+esc('、'.join(x['reference_answer'] for x in group))+'</strong>。'
        else:
            number=q['number'];detail=esc(q['reason'])
            if q['result']!='pending_review':
                if q.get('question_type')=='choice' and q['result']!='correct':detail='学生作答：'+esc(q['student_answer'])+'。'+detail
                detail+=('<br>' if detail else '')+'正确答案：<strong>'+esc(q['reference_answer'])+'</strong>'
        rows.append({'number':number,'result':q['result'],'html':detail})
        i+=len(group)
    return rows


def local_date(date):
    return (datetime.fromisoformat(date)+timedelta(hours=8)).strftime('%Y-%m-%d')


def report_html(record,meta,date):
    css=(Path(__file__).parents[1]/'web/feedback-print.css').read_text(encoding='utf-8')
    rows=''.join('<tr><th scope="row">'+esc(q['number'])+'</th><td><strong>'+LABELS[q['result']]+'</strong></td><td>'+q['html']+'</td></tr>' for q in summary_rows(record['questions']))
    details=[];pending=[]
    for q in record['questions']:
        if q['result']=='correct':continue
        if q['result']=='pending_review':
            pending.append('<li><strong>第 '+esc(q['number'])+' 题：</strong>'+esc(q['reason'])+'（作答图第 '+str(q['page'])+' 页）</li>');continue
        hint=q['result']=='unanswered'
        student=q['student_answer'] or '未作答'
        parts=[f'<p><b>学生作答：</b>{esc(student)}</p>',f'<p><b>{"解题提示" if hint else "问题在哪里"}：</b>{esc(q["question_summary"] if hint else q["reason"])}</p>']
        parts+=['<h4>正确解法</h4><ol class="solution-steps">'+''.join('<li>'+esc(s)+'</li>' for s in q.get('solution_steps',[]))+'</ol>',
                '<p class="final-answer"><b>正确答案：'+esc(q['reference_answer'])+'</b></p>',
                '<p><b>订正提醒：</b>'+esc(q['suggestion'])+'</p>']
        details.append('<article class="question-feedback"><h3>第 '+esc(q['number'])+' 题｜'+LABELS[q['result']]+'</h3><p class="source-note">'+SOURCES[q['reference_source']]+' · 作答图第 '+str(q['page'])+' 页</p>'+''.join(parts)+'</article>')
    detail_html='<section class="corrections"><h2>错题详解与未完成题指导</h2>'+''.join(details)+'</section>' if details else '<p>本次没有需要展开的错题。'+('请先核对下方待确认事项。' if pending else '')+'</p>'
    pending_html='<section class="pending"><h2>待确认事项</h2><ul>'+''.join(pending)+'</ul></section>' if pending else ''
    config={'loader':{'load':['ui/safe']},'tex':{'inlineMath':[['$','$'],['\\(','\\)']],'displayMath':[['$$','$$'],['\\[','\\]']]},'options':{'safeOptions':{'allow':{'URLs':'none','classes':'none','cssIDs':'none','styles':'none'}}},'startup':{'typeset':False}}
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><title>作业批改反馈</title><style>{css}</style>
<script>window.MathJax={json.dumps(config)};</script><script src="https://pdf.local/mathjax/tex-chtml.js"></script></head>
<body><main class="print-page"><header class="report-header"><h1>作业批改反馈</h1><p>AI 批改 · {esc(meta['student'])} · {esc(meta['grade'])} · {esc(meta['class_name'])}</p><p>材料：{esc(meta['title'])}<br>{esc(meta['organization'])} · {esc(local_date(date))}</p></header>
<h2>批改速查表</h2><table class="quickcheck"><colgroup><col style="width:13%"><col style="width:18%"><col style="width:69%"></colgroup><thead><tr><th>题号</th><th>核对结果</th><th>具体说明</th></tr></thead><tbody>{rows}</tbody></table>
{detail_html}{pending_html}</main><script>window.__practiceBookReady=(async()=>{{await window.MathJax.startup.promise;await window.MathJax.typesetPromise();await document.fonts.ready;return true;}})();</script></body></html>'''


def render_feedback_pdf(content):
    from .practice_pdf import render_html_pdf
    footer='<div style="width:100%;font-family:Arial,Microsoft YaHei,sans-serif;font-size:9px;text-align:center;color:#555">AI 批改，供核对订正　·　第 <span class="pageNumber"></span> 页／共 <span class="totalPages"></span> 页</div>'
    return render_html_pdf(content,footer=footer)
