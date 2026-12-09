"""Versioned practice lifecycle. Additive schema keeps legacy practice routes compatible."""
import json
from io import BytesIO
from flask import g, request, send_file
from .db import get_db
from .learning import bp, body, fail, integer, mutate, role, text, actor
from .learning_store import uid, dumps

SCHEMA = '''
CREATE TABLE IF NOT EXISTS practice_versions(practice_id TEXT PRIMARY KEY REFERENCES learning_practices(id), version INTEGER NOT NULL, publication_id TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS practice_events(id TEXT PRIMARY KEY, practice_id TEXT NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS practice_submissions(id TEXT PRIMARY KEY, practice_id TEXT NOT NULL REFERENCES learning_practices(id), student_id INTEGER NOT NULL, round INTEGER NOT NULL, version INTEGER NOT NULL, UNIQUE(practice_id,student_id,round));
CREATE TABLE IF NOT EXISTS practice_revisions(submission_id TEXT NOT NULL REFERENCES practice_submissions(id), version INTEGER NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(submission_id,version));
CREATE TABLE IF NOT EXISTS practice_exports(id TEXT PRIMARY KEY, practice_id TEXT NOT NULL REFERENCES learning_practices(id), version INTEGER NOT NULL, content BLOB NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
INSERT OR IGNORE INTO learning_migrations(version) VALUES(3);
'''

def enabled(pid):
    return get_db().execute('SELECT * FROM practice_versions WHERE practice_id=?',(pid,)).fetchone()

def owned(pid):
    role('teacher')
    p=get_db().execute('SELECT * FROM learning_practices WHERE id=? AND teacher_id=? AND school_id=?',(pid,g.user['teacher_id'],g.user['school_id'])).fetchone()
    if not p or not enabled(pid):fail('资源不存在',404)
    return p

def event(pid,kind,data):
    get_db().execute('INSERT INTO practice_events(id,practice_id,kind,actor,snapshot) VALUES(?,?,?,?,?)',(uid(),pid,kind,actor(),dumps(data)))

def selected(ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=30 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):fail('请选择1至30道不同题目')
    items=[]
    for qid in ids:
        row=get_db().execute('SELECT payload FROM learning_bank WHERE id=? AND school_id=?',(qid,g.user['school_id'])).fetchone()
        if not row:fail('题目不存在',404)
        item=json.loads(row['payload']);item['version']=item.get('version',1);items.append(item)
    return items

@bp.post('/api/v1/practice-sets/drafts')
def create_draft():
    role('teacher');data=body({'title','question_ids'})
    title=text(data.get('title',''),120,True)
    def op():
        pid=uid();items=selected(data.get('question_ids'));db=get_db()
        db.execute("INSERT INTO learning_practices(id,teacher_id,school_id,title,items,state) VALUES(?,?,?,?,?,'draft')",(pid,g.user['teacher_id'],g.user['school_id'],title,dumps(items)))
        db.execute('INSERT INTO practice_versions VALUES(?,1,NULL)',(pid,))
        event(pid,'draft_created',{'version':1})
        return {'id':pid,'state':'draft','version':1}
    return mutate(data,op,201)

@bp.patch('/api/v1/practice-sets/<pid>/draft')
def update_draft(pid):
    owned(pid);data=body({'title','question_ids','expected_version'})
    def op():
        p=owned(pid);v=enabled(pid)
        if v['version']!=integer(data.get('expected_version')):fail('草稿已更新',412)
        if p['state']!='draft':fail('已发布练习不能修改题目',409)
        items=selected(data.get('question_ids'));title=text(data.get('title',''),120,True)
        get_db().execute('UPDATE learning_practices SET title=?,items=? WHERE id=?',(title,dumps(items),pid))
        get_db().execute('UPDATE practice_versions SET version=version+1 WHERE practice_id=?',(pid,))
        return {'id':pid,'version':v['version']+1,'state':'draft'}
    return mutate(data,op)

@bp.post('/api/v1/practice-sets/<pid>/publications')
def publish_draft(pid):
    owned(pid);data=body({'student_ids','expected_version'})
    def op():
        from .practice import permitted_student
        p=owned(pid);v=enabled(pid)
        if v['version']!=integer(data.get('expected_version')):fail('草稿已更新',412)
        if p['state']!='draft':fail('练习已发布',409)
        sids=data.get('student_ids')
        if not isinstance(sids,list) or not 1<=len(sids)<=100:fail('请选择接收学生')
        for sid in sids:permitted_student(sid)
        db=get_db();publication=uid()
        db.executemany('INSERT INTO learning_assignments VALUES(?,?)',[(pid,sid) for sid in set(sids)])
        db.execute("UPDATE learning_practices SET state='published' WHERE id=?",(pid,))
        db.execute('UPDATE practice_versions SET publication_id=?,version=version+1 WHERE practice_id=?',(publication,pid))
        event(pid,'published',{'publication_id':publication,'student_ids':sids,'items':json.loads(p['items'])})
        return {'practice_set_id':pid,'publication_id':publication,'version':v['version']+1,'state':'published'}
    return mutate(data,op,201)

@bp.post('/api/v1/practice-sets/<pid>/close')
def close_practice(pid):
    owned(pid);data=body({'expected_version'})
    def op():
        p=owned(pid);v=enabled(pid)
        if v['version']!=integer(data.get('expected_version')):fail('练习已更新',412)
        if p['state']!='published':fail('当前状态不能关闭',409)
        get_db().execute("UPDATE learning_practices SET state='closed' WHERE id=?",(pid,))
        get_db().execute('UPDATE practice_versions SET version=version+1 WHERE practice_id=?',(pid,))
        event(pid,'closed',{'version':v['version']+1})
        return {'state':'closed','version':v['version']+1}
    return mutate(data,op)

def validate_items(items,p):
    from .practice import valid_answer
    from .learning import Problem,RESULTS
    qs={q['id'] for q in json.loads(p['items'])}
    provided={a.get('item_id') for a in items if isinstance(a,dict) and isinstance(a.get('item_id'),str)} if isinstance(items,list) else set()
    errors=[{'field':f'items.{qid}.result','message':'请填写明确结果'} for qid in sorted(qs-provided)]
    if isinstance(items,list):errors.extend({'field':f'items.{a.get("item_id",i)}.result','message':'结果无效'} for i,a in enumerate(items) if isinstance(a,dict) and a.get('result') not in RESULTS)
    if errors:raise Problem('请为全部题目填写明确结果',400,data={'errors':errors})
    if not isinstance(items,list) or len(items)!=len(qs):fail('请为全部题目填写明确结果')
    out=[];seen=set()
    for a in items:
        if not isinstance(a,dict) or set(a)-{'item_id','answer','result','revision'}:fail('题目反馈字段无效')
        qid=a.get('item_id')
        if not isinstance(qid,str) or qid not in qs or qid in seen:fail('题号缺失或重复')
        seen.add(qid);answer=text(a.get('answer',''));result=a.get('result');valid_answer(answer,result)
        out.append({'item_id':qid,'answer':answer,'result':result})
    return out

def store_items(sub,items,reason):
    db=get_db()
    for a in items:
        keys=(sub['practice_id'],sub['student_id'],a['item_id'],sub['round'])
        old=db.execute('SELECT * FROM learning_answers WHERE practice_id=? AND student_id=? AND item_id=? AND round=?',keys).fetchone()
        same=old and old['answer']==a['answer'] and old['result']==a['result']
        if old and old['source']=='teacher':
            if not same:fail('学生不能修改教师判定',403)
            continue
        history=json.loads(old['history']) if old else [];revision=old['revision']+1 if old else 1
        history.append({**a,'source':'student_self','reason':reason,'revision':revision,'actor':actor()})
        db.execute('INSERT INTO learning_answers VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(practice_id,student_id,item_id,round) DO UPDATE SET revision=excluded.revision,answer=excluded.answer,result=excluded.result,source=excluded.source,reason=excluded.reason,history=excluded.history',(*keys,revision,a['answer'],a['result'],'student_self',reason,dumps(history)))

def submit_round(pid):
    from .practice import practice
    if g.user['role']!='student':fail('仅学生可提交本人练习',403)
    practice(pid);data=body({'items','round','reason'});reason=text(data.get('reason','首次作答'),2000,True)
    def op():
        p,_=practice(pid);db=get_db()
        if p['state']!='published':
            from .learning import Problem
            raise Problem('练习已关闭，允许查看历史和下载题目',409,data={'state':p['state'],'allowed_actions':['view_history','download']})
        round_no=integer(data.get('round',1),1,100);sid=g.user['student_id']
        if db.execute('SELECT 1 FROM practice_submissions WHERE practice_id=? AND student_id=? AND round=?',(pid,sid,round_no)).fetchone():fail('本轮已提交，请使用修订入口',409)
        maximum=db.execute('SELECT COALESCE(MAX(round),0) FROM practice_submissions WHERE practice_id=? AND student_id=?',(pid,sid)).fetchone()[0]
        if round_no!=maximum+1:fail('请按顺序完成轮次',409)
        items=validate_items(data.get('items'),p);sub={'id':uid(),'practice_id':pid,'student_id':sid,'round':round_no,'version':1}
        db.execute('INSERT INTO practice_submissions VALUES(:id,:practice_id,:student_id,:round,:version)',sub)
        store_items(sub,items,reason)
        db.execute('INSERT INTO practice_revisions(submission_id,version,actor,reason,snapshot) VALUES(?,1,?,?,?)',(sub['id'],actor(),reason,dumps(items)))
        return {'submission_id':sub['id'],'version':1,'round':round_no,'statistics_state':'ready'}
    return mutate(data,op,201)

def submission(sid):
    from .practice import practice
    sub=get_db().execute('SELECT * FROM practice_submissions WHERE id=?',(sid,)).fetchone()
    if not sub:fail('资源不存在',404)
    _,allowed=practice(sub['practice_id'])
    if sub['student_id'] not in allowed:fail('资源不存在',404)
    return sub

@bp.get('/api/v1/submissions/<sid>')
def get_submission(sid):
    from .application import reply
    sub=submission(sid)
    revisions=[{**dict(r),'snapshot':json.loads(r['snapshot'])} for r in get_db().execute('SELECT * FROM practice_revisions WHERE submission_id=? ORDER BY version',(sid,))]
    return reply({**dict(sub),'revisions':revisions})

@bp.post('/api/v1/submissions/<sid>/revisions')
def revise(sid):
    if g.user['role']!='student':fail('仅学生可修订本人反馈',403)
    submission(sid);data=body({'items','expected_version','reason'});reason=text(data.get('reason',''),2000,True)
    def op():
        from .practice import practice
        sub=submission(sid);p,_=practice(sub['practice_id']);db=get_db()
        if sub['version']!=integer(data.get('expected_version')):fail('反馈已更新',412)
        items=validate_items(data.get('items'),p);store_items(sub,items,reason);version=sub['version']+1
        db.execute('INSERT INTO practice_revisions(submission_id,version,actor,reason,snapshot) VALUES(?,?,?,?,?)',(sid,version,actor(),reason,dumps(items)))
        db.execute('UPDATE practice_submissions SET version=? WHERE id=?',(version,sid))
        return {'submission_id':sid,'version':version,'statistics_state':'ready'}
    return mutate(data,op,201)

@bp.post('/api/v1/practice-sets/<pid>/exports')
def export(pid):
    from .practice import practice
    from .practice_pdf import render_pdf
    p,_=practice(pid);v=enabled(pid)
    if not v:fail('资源不存在',404)
    data=body(set())
    pdf=render_pdf(p['title'],json.loads(p['items']),practice_id=pid)
    def op():
        practice(pid);eid=uid();get_db().execute('INSERT INTO practice_exports(id,practice_id,version,content) VALUES(?,?,?,?)',(eid,pid,v['version'],pdf))
        return {'id':eid,'state':'succeeded','url':f'/api/v1/practice-sets/{pid}/exports/{eid}/file'}
    return mutate(data,op,201)

@bp.get('/api/v1/practice-sets/<pid>/exports/<eid>/file')
def export_file(pid,eid):
    from .practice import practice
    practice(pid)
    row=get_db().execute('SELECT content FROM practice_exports WHERE id=? AND practice_id=?',(eid,pid)).fetchone()
    if not row:fail('资源不存在',404)
    return send_file(BytesIO(row['content']),mimetype='application/pdf',as_attachment=True,download_name='practice.pdf',max_age=0)
