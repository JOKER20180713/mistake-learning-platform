"""Local practice workflow, sharing the learning API authorization and transactions."""
import json
from collections import defaultdict
from flask import g, request, send_file
from .db import get_db
from .learning import bp, fail, body, role, text, integer, mutate
from .learning_store import uid, dumps, item_payload
from .legacy.selection import _take_unique, _question_tags, _module_candidate_similarity


def permitted_student(sid):
    from .application import can_student
    integer(sid)
    if not can_student(sid):fail('资源不存在',404)


def record_data(sid):
    permitted_student(sid);db=get_db();groups={};items=[]
    def add(tags,result,source):
        for tag in set(tags or ['未分类']):
            k=groups.setdefault(tag,{'name':tag,'total':0,'correct':0,'incorrect':0,'partial':0,'ai':0,'pending':0,'unanswered':0,'accuracy':None})
            if result in {'pending_review','unanswered'}:k['pending' if result=='pending_review' else 'unanswered']+=1
            elif source=='model_suggestion':k['ai']+=1
            elif result in {'correct','incorrect','partial'}:k['total']+=1;k[result]+=1
    for r in db.execute('SELECT i.*,u.title FROM learning_items i JOIN learning_uploads u ON u.id=i.upload_id WHERE u.student_id=? AND i.active=1 ORDER BY u.created_at DESC,i.ordinal',(sid,)):
        v=item_payload(r);c=v['content'];result=v['result'] if v['current_result'] else None
        if result:add(result.get('knowledge_points') or c['knowledge_points'],result['result'],v['judge_source'])
        items.append({'id':v['id'],'upload_id':v['upload_id'],'title':r['title'],'number':c['number'],'content':c,'result':result['result'] if result else 'pending_review','source':v['judge_source'] if result else None})
    for a in db.execute('SELECT a.*,p.items,p.title FROM learning_answers a JOIN learning_practices p ON p.id=a.practice_id WHERE a.student_id=?',(sid,)):
        q=next((q for q in json.loads(a['items']) if q['id']==a['item_id']),None)
        if q:
            add(q.get('knowledge_tags',[]),a['result'],a['source'])
            items.append({'id':f"practice:{a['practice_id']}:{a['item_id']}:{a['round']}",
                          'practice_id':a['practice_id'],'title':a['title'],'number':q.get('number') or next(i+1 for i,v in enumerate(json.loads(a['items'])) if v['id']==a['item_id']),
                          'result':a['result'],'source':a['source'],'round':a['round'],
                          'content':{'stem':q['stem'],'student_answer':a['answer']},'history':json.loads(a['history'])})
    for k in groups.values():k['accuracy']=k['correct']/k['total'] if k['total'] else None
    return {'knowledge':sorted(groups.values(),key=lambda k:k['name']),'items':items}


@bp.get('/api/v1/learning-records')
def records():
    from .application import reply
    if set(request.args)-{'student_id'}:fail('未知筛选项')
    try:sid=int(request.args.get('student_id',g.user.get('student_id',0)))
    except ValueError:fail('学生编号无效')
    return reply(record_data(sid))


@bp.get('/api/v1/questions')
def questions():
    from .application import reply
    role('teacher')
    if set(request.args)-{'q','student_id','page','page_size'}:fail('未知筛选项')
    query=text(request.args.get('q',''),100)
    try:page=int(request.args.get('page',1));size=int(request.args.get('page_size',20));sid=int(request.args['student_id']) if request.args.get('student_id') else None
    except ValueError:fail('编号或分页无效')
    integer(page);integer(size,1,100)
    candidates=[json.loads(r['payload']) for r in get_db().execute('SELECT payload FROM learning_bank WHERE school_id=? ORDER BY id',(g.user['school_id'],))]
    if query:candidates=[q for q in candidates if query.casefold() in (q['stem']+' '.join(q['knowledge_tags'])).casefold()]
    target=set()
    if sid:
        data=record_data(sid)
        target={k['name'] for k in data['knowledge'] if k['incorrect'] or k['partial'] or k['ai']}
        for q in candidates:q['hit_kp_ids']=[tag for tag in target if any(tag==bank_tag or (min(len(tag),len(bank_tag))>=2 and (tag in bank_tag or bank_tag in tag)) for bank_tag in _question_tags(q))]
        candidates.sort(key=lambda q:_module_candidate_similarity({'hit_kp_ids':list(target)},q),reverse=True)
        if target:candidates=[q for q in candidates if q['hit_kp_ids']]
    unique=[];_take_unique(unique,candidates,set(),len(candidates) or 1)
    return reply({'items':unique[(page-1)*size:page*size],'total':len(unique),'page':page,'page_size':size,'method':'知识点交集与原题库结构匹配','target_tags':sorted(target)})


def practice(pid):
    from .application import can_student
    db=get_db();p=db.execute('SELECT * FROM learning_practices WHERE id=? AND school_id=?',(pid,g.user['school_id'])).fetchone()
    if not p:fail('资源不存在',404)
    assigned=[r['student_id'] for r in db.execute('SELECT student_id FROM learning_assignments WHERE practice_id=?',(pid,))]
    if g.user['role']=='student':
        if g.user['student_id'] not in assigned:fail('资源不存在',404)
    elif p['teacher_id']!=g.user['teacher_id'] or (p['state']!='draft' and not any(can_student(s) for s in assigned)):fail('资源不存在',404)
    return p,[s for s in assigned if can_student(s)]


def practice_detail(pid):
    p,sids=practice(pid);db=get_db();answers=[]
    for sid in sids:
        name=db.execute('SELECT name FROM student_profiles WHERE id=?',(sid,)).fetchone()['name']
        answers.extend({**dict(a),'student_name':name,'history':json.loads(a['history'])} for a in db.execute('SELECT * FROM learning_answers WHERE practice_id=? AND student_id=? ORDER BY round,item_id',(pid,sid)))
    from .practice_lifecycle import enabled
    v=enabled(pid)
    items=json.loads(p['items'])
    if g.user['role']=='student':items=[{k:q[k] for k in ('id','stem','options','knowledge_tags','version') if k in q} for q in items]
    submissions=[dict(r) for sid in sids for r in db.execute('SELECT id,student_id,round,version FROM practice_submissions WHERE practice_id=? AND student_id=?',(pid,sid))]
    return {**dict(p),'items':items,'student_ids':sids,'answers':answers,'submissions':submissions,'lifecycle':bool(v),'version':v['version'] if v else None,'current_round':max((a['round'] for a in answers),default=1)}


@bp.get('/api/v1/practice-sets')
def practice_list():
    from .application import reply,can_student
    if request.args:fail('未知筛选项')
    db=get_db()
    if g.user['role']=='teacher':
        rows=db.execute('SELECT id,title,created_at FROM learning_practices WHERE teacher_id=? AND school_id=? ORDER BY created_at DESC,id',(g.user['teacher_id'],g.user['school_id'])).fetchall()
        rows=[p for p in rows if db.execute("SELECT 1 FROM learning_practices WHERE id=? AND state='draft'",(p['id'],)).fetchone() or any(can_student(a['student_id']) for a in db.execute('SELECT student_id FROM learning_assignments WHERE practice_id=?',(p['id'],)))]
    else:rows=db.execute('SELECT p.id,p.title,p.created_at FROM learning_practices p JOIN learning_assignments a ON a.practice_id=p.id WHERE a.student_id=? AND p.school_id=? ORDER BY p.created_at DESC,p.id',(g.user['student_id'],g.user['school_id'])).fetchall()
    return reply({'items':[dict(r) for r in rows]})


@bp.post('/api/v1/practice-sets')
def publish():
    role('teacher');p=body({'title','question_ids','student_ids'});title=text(p.get('title',''),120,True)
    ids=p.get('question_ids');sids=p.get('student_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=30 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):fail('请选择1至30道不同题目')
    if not isinstance(sids,list) or not 1<=len(sids)<=100:fail('请选择接收学生')
    for sid in sids:permitted_student(sid)
    def operation():
        for sid in sids:permitted_student(sid)
        db=get_db();items=[]
        for qid in ids:
            q=db.execute('SELECT payload FROM learning_bank WHERE id=? AND school_id=?',(qid,g.user['school_id'])).fetchone()
            if not q:fail('题目不存在',404)
            items.append(json.loads(q['payload']))
        pid=uid();db.execute('INSERT INTO learning_practices(id,teacher_id,school_id,title,items) VALUES(?,?,?,?,?)',(pid,g.user['teacher_id'],g.user['school_id'],title,dumps(items)))
        db.executemany('INSERT INTO learning_assignments VALUES(?,?)',[(pid,s) for s in set(sids)])
        return practice_detail(pid)
    return mutate(p,operation,201)


@bp.get('/api/v1/practice-sets/<pid>')
def get_practice(pid):
    from .application import reply
    return reply(practice_detail(pid))


@bp.get('/api/v1/practice-sets/<pid>/file')
def download(pid):
    p,_=practice(pid)
    from .practice_pdf import render_pdf
    from io import BytesIO
    pdf=render_pdf(p['title'],json.loads(p['items']),practice_id=pid)
    practice(pid)  # Re-check after potentially slow rendering.
    return send_file(BytesIO(pdf),mimetype='application/pdf',as_attachment=True,download_name=p['title']+'.pdf',max_age=0)


def valid_answer(answer,result):
    if result not in {'correct','incorrect','partial','unanswered','pending_review'}:fail('反馈结果无效')
    if not answer and result in {'correct','incorrect','partial'}:fail('没有作答不能标记对错')
    if answer and result=='unanswered':fail('已有作答不能标记未作答')


@bp.post('/api/v1/practice-sets/<pid>/submissions')
def submit(pid):
    from .practice_lifecycle import enabled,submit_round
    if enabled(pid):return submit_round(pid)
    role('student');practice(pid);p=body({'items','reason','round'});reason=text(p.get('reason',''),2000,True);round_no=integer(p.get('round',1),1,100)
    submitted=p.get('items')
    if not isinstance(submitted,list) or not 1<=len(submitted)<=30:fail('反馈题目数量无效')
    def operation():
        pr,_=practice(pid);db=get_db();qs={q['id']:q for q in json.loads(pr['items'])};sid=g.user['student_id'];seen=set()
        max_round=db.execute('SELECT COALESCE(MAX(round),0) FROM learning_answers WHERE practice_id=? AND student_id=?',(pid,sid)).fetchone()[0]
        if round_no>max_round+1:fail('请按顺序完成练习轮次',409)
        if round_no>max_round and max_round and db.execute('SELECT COUNT(*) FROM learning_answers WHERE practice_id=? AND student_id=? AND round=?',(pid,sid,max_round)).fetchone()[0]!=len(qs):fail('请先完成上一轮所有题目',409)
        for a in submitted:
            if not isinstance(a,dict) or set(a)!={'item_id','answer','result','revision'}:fail('反馈字段不正确')
            qid=a['item_id']
            if not isinstance(qid,str) or qid not in qs or qid in seen:fail('题目不属于本练习或重复')
            seen.add(qid);answer=text(a['answer']);valid_answer(answer,a['result']);revision=integer(a['revision'],0)
            old=db.execute('SELECT * FROM learning_answers WHERE practice_id=? AND student_id=? AND item_id=? AND round=?',(pid,sid,qid,round_no)).fetchone()
            if (old['revision'] if old else 0)!=revision:fail('反馈已更新，请刷新后再提交',412)
            if old and old['source']=='teacher' and old['answer']==answer:continue  # Student cannot regrade a teacher-reviewed unchanged answer.
            result='pending_review' if old and old['source']=='teacher' else a['result']
            hist=json.loads(old['history']) if old else []
            entry={'answer':answer,'result':result,'source':'student_self','reason':reason,'revision':revision+1,'at':db.execute('SELECT CURRENT_TIMESTAMP').fetchone()[0]};hist.append(entry)
            db.execute('INSERT INTO learning_answers VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(practice_id,student_id,item_id,round) DO UPDATE SET revision=excluded.revision,answer=excluded.answer,result=excluded.result,source=excluded.source,reason=excluded.reason,history=excluded.history',(pid,sid,qid,round_no,revision+1,answer,result,'student_self',reason,dumps(hist)))
        return {'id':pid,'round':round_no}
    return mutate(p,operation)


@bp.post('/api/v1/practice-sets/<pid>/reviews')
def review_feedback(pid):
    role('teacher');practice(pid);p=body({'student_id','item_id','round','revision','result','reason'});sid=integer(p.get('student_id'));permitted_student(sid);round_no=integer(p.get('round',1),1,100);reason=text(p.get('reason',''),2000,True)
    qid=text(p.get('item_id',''),100,True)
    def operation():
        pr,sids=practice(pid)
        if sid not in sids:fail('资源不存在',404)
        db=get_db();old=db.execute('SELECT * FROM learning_answers WHERE practice_id=? AND student_id=? AND item_id=? AND round=?',(pid,sid,qid,round_no)).fetchone()
        if not old:fail('学生尚未提交该题',409)
        if old['revision']!=integer(p.get('revision')):fail('作答已更新，请刷新后复核',412)
        valid_answer(old['answer'],p.get('result'));hist=json.loads(old['history']);version=old['revision']+1
        hist.append({'answer':old['answer'],'result':p['result'],'source':'teacher','reason':reason,'revision':version,'at':db.execute('SELECT CURRENT_TIMESTAMP').fetchone()[0]})
        db.execute('UPDATE learning_answers SET revision=?,result=?,source=?,reason=?,history=? WHERE practice_id=? AND student_id=? AND item_id=? AND round=?',(version,p['result'],'teacher',reason,dumps(hist),pid,sid,qid,round_no))
        return {'revision':version}
    return mutate(p,operation)
