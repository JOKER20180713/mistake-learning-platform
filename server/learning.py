"""Learning API and durable local jobs; wraps reused components with current resource permissions."""
import hashlib, io, json, math, re, threading, time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from flask import Blueprint, current_app, g, request, send_from_directory
from PIL import Image, ImageOps, UnidentifiedImageError
from .db import get_db
from .learning_store import initialize_learning, uid, dumps, history, item_payload
from . import learning_model
from .legacy.selection import _take_unique, _question_tags

bp=Blueprint('learning',__name__)
RESULTS={'correct','incorrect','partial','unanswered','pending_review'}
CONTENT_KEYS={'number','stem','student_answer','reference_answer','annotations','answer_state','knowledge_points','regions','has_diagram','diagram_source'}

class Problem(Exception):
    def __init__(self,message,status=400,code=None,data=None):self.message,self.status,self.code,self.data=message,status,code,data

def fail(message,status=400):raise Problem(message,status)
def actor():return f"{g.user['role']}:{g.user['subject_id']}"
def body(keys):
    value=request.get_json(silent=True)
    if not isinstance(value,dict) or set(value)-set(keys):fail('请求字段不符合要求')
    return value
def integer(value,minimum=1,maximum=100000):
    if isinstance(value,bool) or not isinstance(value,int) or not minimum<=value<=maximum:fail('数字字段超出范围')
    return value
def text(value,limit=16000,required=False):
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):fail('文字为空或超过长度限制')
    return value.strip()
def role(role_name):
    if current_app.config.get('STUDENT_WORKSPACE') and role_name=='student' and g.user['role']=='teacher':return
    if g.user['role']!=role_name:fail('当前身份无此操作权限',403)

def upload(upload_id):
    from .application import can_student
    row=get_db().execute('SELECT * FROM learning_uploads WHERE id=?',(upload_id,)).fetchone()
    if not row or not can_student(row['student_id']):fail('资源不存在',404)
    if current_app.config.get('STUDENT_WORKSPACE'):
        from .student_workspace import can_upload
        if not can_upload(row):fail('资源不存在',404)
    return row

def item(item_id):
    row=get_db().execute('SELECT * FROM learning_items WHERE id=? AND active=1',(item_id,)).fetchone()
    if not row:fail('资源不存在',404)
    upload(row['upload_id']);return row

def mutate(payload,operation,status=200):
    # SQLite permits one writer. FIFO admission avoids busy-timeout starvation
    # between short transactions in this single-process Waitress deployment.
    with write_turn():
        return _mutate(payload,operation,status)

@contextmanager
def write_turn():
    condition,waiting=current_app.extensions['learning_writer']
    ticket=object()
    with condition:
        waiting.append(ticket)
        if not condition.wait_for(lambda:waiting[0] is ticket,timeout=8):
            waiting.remove(ticket);condition.notify_all();fail('写入繁忙，请稍后重试',503)
    try:yield
    finally:
        with condition:
            waiting.popleft();condition.notify_all()

def _mutate(payload,operation,status=200):
    from .application import reply
    key=request.headers.get('Idempotency-Key','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',key):fail('请提供有效的操作编号后重试')
    digest=hashlib.sha256(dumps(payload).encode()).hexdigest();db=get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        prior=db.execute('SELECT * FROM learning_requests WHERE actor=? AND key=?',(actor(),key)).fetchone()
        if prior:
            if prior['path']!=request.path or prior['digest']!=digest:raise Problem('同一操作编号对应的内容已改变，请重新提交',409,'IDEMPOTENCY_CONFLICT')
            db.rollback();return reply(json.loads(prior['response']),prior['status'])
        result=operation()
        db.execute('INSERT INTO learning_requests VALUES(?,?,?,?,?,?)',(actor(),key,request.path,digest,dumps(result),status));db.commit()
        return reply(result,status)
    except Exception as error:
        db.rollback()
        if isinstance(error,Problem) and error.status in {403,404}:
            monitor=current_app.extensions.get('monitor')
            if monitor:monitor.log({'event':'write_denied','request_id':g.request_id,'endpoint':request.endpoint,'role':g.user['role'],'result':error.status,'duration_ms':0})
        raise

def validate_content(data,upload_id,allow_empty=False):
    if not isinstance(data,dict) or set(data)-CONTENT_KEYS:fail('题目字段不符合要求')
    out={key:text(data.get(key,''),16000 if key!='number' else 40,required=key=='stem' and not allow_empty) for key in ['number','stem','student_answer','reference_answer','annotations']}
    state=data.get('answer_state','missing')
    if state not in {'present','blank','unclear','missing'}:fail('作答识别状态无效')
    if state=='present' and not out['student_answer']:fail('标记有作答时需填写学生作答')
    if state in {'blank','missing'} and out['student_answer']:fail('已有学生作答，请修改作答识别状态')
    out['answer_state']=state
    if 'has_diagram' in data:
        if not isinstance(data['has_diagram'],bool):fail('题图状态无效')
        out['has_diagram']=data['has_diagram']
    if 'diagram_source' in data:
        if data['diagram_source'] not in {'original','svg'}:fail('题图依据无效')
        out['diagram_source']=data['diagram_source']
    kp=data.get('knowledge_points',[])
    if not isinstance(kp,list) or len(kp)>8:fail('每题知识点最多8个')
    out['knowledge_points']=list(dict.fromkeys(text(k,80,True) for k in kp))
    regions=data.get('regions',[])
    if not isinstance(regions,list) or len(regions)>10:fail('题目区域数量无效')
    valid={r['id'] for r in get_db().execute('SELECT id FROM learning_files WHERE upload_id=?',(upload_id,))}
    out['regions']=[]
    for region in regions:
        if not isinstance(region,dict) or set(region)!={'file_id','box'} or region['file_id'] not in valid:fail('题目图片归属不正确')
        box=region['box']
        if not isinstance(box,list) or len(box)!=4 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or not 0<=x<=1 for x in box) or box[0]>=box[2] or box[1]>=box[3]:fail('图片区域坐标无效')
        out['regions'].append({'file_id':region['file_id'],'box':box})
    return out

def current_version(row,version):
    integer(version)
    if row['version']!=version:fail('内容已更新，请刷新并核对后再保存',412)

def insert_item(upload_id,content,ordinal,who):
    iid=uid();db=get_db()
    db.execute('INSERT INTO learning_items(id,upload_id,ordinal,content) VALUES(?,?,?,?)',(iid,upload_id,ordinal,dumps(content)))
    history(iid,'created',{'content':content,'version':1},who)
    return iid

def detail(upload_id):
    up=upload(upload_id);db=get_db()
    return {**dict(up),'files':[{'id':r['id'],'role':r['role'],'ordinal':r['ordinal'],'url':f"/api/v1/uploads/{upload_id}/files/{r['id']}"} for r in db.execute('SELECT * FROM learning_files WHERE upload_id=? ORDER BY ordinal',(upload_id,))],
        'items':[item_payload(r) for r in db.execute('SELECT * FROM learning_items WHERE upload_id=? AND active=1 ORDER BY ordinal,id',(upload_id,))],
        'jobs':[dict(r) for r in db.execute('SELECT id,kind,state,error,summary,created_at FROM learning_jobs WHERE upload_id=? ORDER BY created_at DESC,id DESC LIMIT 20',(upload_id,))]}

@bp.get('/api/v1/learning/config')
def config():
    from .application import reply
    return reply({'ai_available':learning_model.model_ready(),'model':'本机百炼视觉模型','max_files':5,'max_mib':30})

@bp.get('/api/v1/uploads')
def uploads():
    from .application import reply,scope_sql,can_student
    if current_app.config.get('STUDENT_WORKSPACE'):
        from .student_workspace import list_uploads
        return list_uploads()
    if set(request.args)-{'student_id','q','page','page_size'}:fail('未知筛选项')
    try:page=int(request.args.get('page',1));size=int(request.args.get('page_size',20));sid=int(request.args['student_id']) if request.args.get('student_id') else None
    except ValueError:fail('分页或学生编号无效')
    integer(page);integer(size,1,100);query=text(request.args.get('q',''),100)
    if sid and not can_student(sid):fail('资源不存在',404)
    scope,args=scope_sql();sql=' FROM learning_uploads u JOIN student_profiles p ON p.id=u.student_id JOIN school_org_classes c ON c.id=p.class_id WHERE '+scope
    if sid:sql+=' AND p.id=?';args.append(sid)
    if query:sql+=' AND instr(u.title,?)>0';args.append(query)
    count=get_db().execute('SELECT COUNT(*)'+sql,args).fetchone()[0]
    rows=get_db().execute('SELECT u.*,p.name AS student_name'+sql+' ORDER BY u.created_at DESC,u.id DESC LIMIT ? OFFSET ?',args+[size,(page-1)*size]).fetchall()
    return reply({'items':[dict(r) for r in rows],'total':count,'page':page,'page_size':size})

@bp.post('/api/v1/uploads')
def create_upload():
    role('student')
    workspace=current_app.config.get('STUDENT_WORKSPACE')
    if set(request.form)-({'title','student_id','class_id','book_id'} if workspace else {'title'}) or set(request.files)-{'work','reference'}:fail('上传字段不正确')
    context=None
    if workspace:
        from .student_workspace import upload_context
        context=upload_context(request.form)
    title=text(request.form.get('title','我的作答图片'),120,True)
    incoming=[(kind,f) for kind in ['work','reference'] for f in request.files.getlist(kind) if f.filename]
    if not 1<=len(incoming)<=5 or not any(kind=='work' for kind,_ in incoming):fail('请选择1至5张图片，其中至少一张作答图')
    prepared=[];total=0
    for kind,f in incoming:
        raw=f.read(10*1024*1024+1);total+=len(raw)
        if len(raw)>10*1024*1024 or total>30*1024*1024:fail('单图最多10MiB，合计最多30MiB',413)
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in {'JPEG','PNG'}:fail('只支持实际格式为 JPG/PNG 的图片',415)
                if im.width*im.height>20_000_000:fail('单张图片最多2000万像素',413)
                im.verify()
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError):fail('图片损坏或无法读取',415)
        prepared.append((kind,raw,'image/png' if raw.startswith(b'\x89PNG') else 'image/jpeg'))
    signature={'title':title,'files':[(k,hashlib.sha256(b).hexdigest()) for k,b,m in prepared]}
    if context:signature['context']=context
    root=Path(current_app.config['PRIVATE_ROOT']);root.mkdir(parents=True,exist_ok=True)
    files=[]
    saved=False
    def operation():
        nonlocal saved
        upid=uid();get_db().execute('INSERT INTO learning_uploads(id,student_id,title) VALUES(?,?,?)',(upid,context[0] if context else g.user['student_id'],title))
        if context:get_db().execute('UPDATE learning_uploads SET class_id=?,book_id=?,uploaded_by=? WHERE id=?',(context[1],context[2],actor(),upid))
        for fid,kind,index,name,mime in files:get_db().execute('INSERT INTO learning_files VALUES(?,?,?,?,?,?)',(fid,upid,kind,index,name,mime))
        saved=True;return {'id':upid}
    try:
        for index,(kind,raw,mime) in enumerate(prepared):
            fid=uid();name=fid+('.png' if mime=='image/png' else '.jpg')
            # Register the path before writing: even a partial failed write must
            # be removed along with earlier files from this same request.
            files.append((fid,kind,index,name,mime))
            (root/name).write_bytes(raw)
        response=mutate(signature,operation,201)
    except Exception:
        saved=False;raise
    finally:
        if not saved:
            for f in files:(root/f[3]).unlink(missing_ok=True)
    return response

@bp.get('/api/v1/uploads/<upload_id>')
def get_upload(upload_id):
    from .application import reply
    return reply(detail(upload_id))

@bp.get('/api/v1/uploads/<upload_id>/files/<file_id>')
def private_file(upload_id,file_id):
    upload(upload_id);r=get_db().execute('SELECT * FROM learning_files WHERE id=? AND upload_id=?',(file_id,upload_id)).fetchone()
    if not r:fail('资源不存在',404)
    return send_from_directory(current_app.config['PRIVATE_ROOT'],r['name'],mimetype=r['mime'],conditional=False,max_age=0)

@bp.post('/api/v1/uploads/<upload_id>/items')
def add_item(upload_id):
    role('student');upload(upload_id);p=body({'content'});content=validate_content(p.get('content'),upload_id)
    def operation():
        ordinal=get_db().execute('SELECT COALESCE(MAX(ordinal),0)+1 FROM learning_items WHERE upload_id=?',(upload_id,)).fetchone()[0]
        if ordinal>200:fail('单份材料题项过多')
        return {'id':insert_item(upload_id,content,ordinal,actor())}
    return mutate(p,operation,201)

@bp.get('/api/v1/items/<item_id>')
def get_item(item_id):
    from .application import reply
    return reply(item_payload(item(item_id),True))

@bp.patch('/api/v1/items/<item_id>')
def edit_item(item_id):
    role('student');row=item(item_id);p=body({'version','content','confirmed'})
    content=validate_content(p.get('content'),row['upload_id'])
    if not isinstance(p.get('confirmed'),bool):fail('确认状态无效')
    def operation():
        row=item(item_id);current_version(row,p.get('version'))
        if current_app.config.get('STUDENT_WORKSPACE') and p['confirmed'] and content.get('has_diagram'):
            from .knowledge_graph import has_confirmed_figures
            if content.get('diagram_source')=='original':
                if not content['regions']:fail('请先框选并核对原图中的完整题目和配图',409)
            else:
                if content!=json.loads(row['content']):fail('请先暂存修改并重新核对题图，再确认题目',409)
                if not has_confirmed_figures(item_id,row['version']):fail('请核对SVG，或选择使用原图配图继续审核',409)
        v=row['version']+1
        get_db().execute('UPDATE learning_items SET content=?,version=?,confirmed=? WHERE id=?',(dumps(content),v,int(p['confirmed']),item_id))
        history(item_id,'content_confirmed' if p['confirmed'] else 'content_saved',{'content':content,'version':v},actor())
        if current_app.config.get('STUDENT_WORKSPACE'):
            from .knowledge_graph import advance_figures
            advance_figures(item_id,row['version'],v,content==json.loads(row['content']))
        return {'id':item_id,'version':v}
    return mutate(p,operation)

@bp.post('/api/v1/items/<item_id>/restructure')
def restructure(item_id):
    role('student');original=item(item_id);p=body({'version','other_id','other_version','contents'})
    contents=p.get('contents')
    if not isinstance(contents,list) or not 1<=len(contents)<=8:fail('拆分为1至8个题项')
    values=[validate_content(c,original['upload_id']) for c in contents]
    def operation():
        old=item(item_id);current_version(old,p.get('version'));olds=[old]
        if p.get('other_id'):
            other=item(p['other_id']);current_version(other,p.get('other_version'))
            if other['upload_id']!=old['upload_id'] or other['id']==old['id']:fail('只可合并同份材料的不同题')
            olds.append(other)
        ids=[]
        ordinal=get_db().execute('SELECT COALESCE(MAX(ordinal),0)+1 FROM learning_items WHERE upload_id=?',(old['upload_id'],)).fetchone()[0]
        if ordinal+len(values)>201:fail('本份材料拆并次数过多，请分成新材料处理')
        for i,c in enumerate(values):ids.append(insert_item(old['upload_id'],c,ordinal+i,actor()))
        for iid in ids:history(iid,'restructured_from',{'parents':[{'id':r['id'],'content':json.loads(r['content']),'result':json.loads(r['result']) if r['result'] else None,'version':r['version']} for r in olds]},actor())
        for r in olds:
            get_db().execute('UPDATE learning_items SET active=0 WHERE id=?',(r['id'],))
            history(r['id'],'restructured',{'new_ids':ids,'old_content':json.loads(r['content']),'old_result':json.loads(r['result']) if r['result'] else None},actor())
        return {'ids':ids}
    return mutate(p,operation)

@bp.post('/api/v1/items/<item_id>/reviews')
def manual_review(item_id):
    row=item(item_id);p=body({'version','result','reason','knowledge_points','wrong_step','evidence','suggestion','related_node_ids','error_nodes','graph_version'})
    result=p.get('result');reason=text(p.get('reason',''),2000,True)
    if result not in RESULTS:fail('请选择明确的审核结果')
    kps=p.get('knowledge_points',[])
    if not isinstance(kps,list) or len(kps)>8:fail('知识点列表无效')
    kps=[text(k,80,True) for k in kps]
    def operation():
        row=item(item_id);current_version(row,p.get('version'))
        if not row['confirmed']:fail('请先由学生确认识别内容',409)
        if row['judge_source']=='teacher' and g.user['role']=='student':fail('教师评阅结果请联系教师复核',403)
        c=json.loads(row['content'])
        if (not c['student_answer'] or c['answer_state']=='unclear') and result not in {'unanswered','pending_review'}:fail('缺少可核对的学生作答，应标记未作答或待确认')
        if result=='unanswered' and c['answer_state']!='blank':fail('只有明确空白可标记未作答，缺页或模糊应待确认')
        value={'result':result,'reason':reason,'knowledge_points':kps,'wrong_step':text(p.get('wrong_step',''),3000),'evidence':text(p.get('evidence',''),3000),'suggestion':text(p.get('suggestion',''),3000)}
        if not c['student_answer']:value['wrong_step']=value['evidence']=''
        source='teacher' if g.user['role']=='teacher' else 'student_self'
        if current_app.config.get('STUDENT_WORKSPACE'):
            from .knowledge_graph import enrich_result
            value=enrich_result({**p,**value},c,upload(row['upload_id'])['book_id'],manual=True)
        # Review changes increment the same optimistic version as content changes.
        version=row['version']+1
        get_db().execute('UPDATE learning_items SET result=?,judge_source=?,version=?,result_version=? WHERE id=?',(dumps(value),source,version,version,item_id))
        history(item_id,'manual_review',{'result':value,'source':source,'version':version},actor())
        if current_app.config.get('STUDENT_WORKSPACE'):
            from .knowledge_graph import save_links,advance_figures
            save_links(item_id,version,value,source)
            advance_figures(item_id,row['version'],version,True)
        return {'id':item_id,'version':version}
    return mutate(p,operation)

@bp.post('/api/v1/uploads/<upload_id>/jobs')
def create_job(upload_id):
    upload(upload_id);p=body({'kind','item_ids','figure_notes'});kind=p.get('kind')
    figure_notes=text(p.get('figure_notes',''),3000)
    if figure_notes and (kind!='figures' or not current_app.config.get('STUDENT_WORKSPACE')):fail('核对意见仅用于题图生成')
    if kind not in ({'recognize','review','figures'} if current_app.config.get('STUDENT_WORKSPACE') else {'recognize','review'}):fail('任务类型无效')
    if kind=='recognize':role('student')
    ids=p.get('item_ids',[])
    if not isinstance(ids,list) or len(ids)>60 or any(not isinstance(x,str) for x in ids):fail('题目列表无效')
    if not learning_model.model_ready() and not current_app.config.get('MODEL_PROVIDER'):fail('本机百炼凭据不可用，可继续人工处理',503)
    def operation():
        db=get_db()
        if db.execute("SELECT 1 FROM learning_jobs WHERE upload_id=? AND state IN ('queued','running')",(upload_id,)).fetchone():fail('这份材料已有任务运行，请等待完成',409)
        rows=db.execute('SELECT * FROM learning_items WHERE upload_id=? AND active=1 ORDER BY ordinal',(upload_id,)).fetchall()
        if kind=='recognize' and rows:fail('已有题目时请直接修正或补题，重新识别不会覆盖已保存的内容',409)
        if kind in {'review','figures'}:
            selected=[r for r in rows if not ids or r['id'] in ids]
            if ids and len(selected)!=len(set(ids)):fail('资源不存在',404)
            selected=[r for r in selected if r['confirmed'] or kind=='figures']
            if kind=='figures':selected=[r for r in selected if json.loads(r['content']).get('has_diagram')]
            if not selected:fail('没有符合条件的题目；请先确认识别，题图生成需标记含配图',409)
            snapshot=[{'id':r['id'],'version':r['version'],**json.loads(r['content'])} for r in selected]
            if current_app.config.get('STUDENT_WORKSPACE'):
                from .knowledge_graph import catalog
                up=upload(upload_id)
                for s in snapshot:s.update(_book_id=up['book_id'],_graph_version=catalog()['graph_version'])
                if kind=='figures':
                    for s in snapshot:s['_figure_notes']=figure_notes
        else:snapshot=[]
        jid=uid();db.execute('INSERT INTO learning_jobs(id,upload_id,kind,input,actor_role,actor_id) VALUES(?,?,?,?,?,?)',(jid,upload_id,kind,dumps(snapshot),g.user['role'],g.user['subject_id']))
        return {'id':jid,'state':'queued'}
    return mutate(p,operation,202)

@bp.get('/api/v1/jobs/<job_id>')
def job_status(job_id):
    from .application import reply
    r=get_db().execute('SELECT id,upload_id,kind,state,error,summary,created_at FROM learning_jobs WHERE id=?',(job_id,)).fetchone()
    if not r:fail('资源不存在',404)
    upload(r['upload_id']);return reply(dict(r))

def normalize_result(raw,content):
    if not isinstance(raw,dict) or raw.get('result') not in RESULTS:raise ValueError('该题审核结果格式不正确')
    result={k:text(raw.get(k,''),6000) for k in ['reference_answer','wrong_step','evidence','suggestion']}
    result.update(result=raw['result'],reference_source='provided' if content['reference_answer'] else 'ai_derived',conflict=raw.get('conflict') is True,prompt_version=learning_model.PROMPT_VERSION)
    kp=raw.get('knowledge_points',[])
    if not isinstance(kp,list) or len(kp)>8:raise ValueError('知识点格式不正确')
    result['knowledge_points']=[text(k,80,True) for k in kp]
    if not content['student_answer'] or content['answer_state'] in {'blank','missing','unclear'}:
        result['result']='unanswered' if content['answer_state']=='blank' else 'pending_review'
        result['wrong_step']=result['evidence']=''
        result['suggestion']='当前没有可核对的学生作答，仅提供考点和参考答案；补充清晰作答后再判断具体错因。'
    elif result['result'] in {'incorrect','partial'} and (not result['evidence'] or result['evidence'] not in content['student_answer']):
        result.update(result='pending_review',wrong_step='',evidence='',conflict=True)
        result['suggestion']='AI 未提供可对应原作答的证据，请人工核对。'
    if result['conflict']:result['result']='pending_review'
    return result

def run_job(app,job_id):
    started=time.perf_counter()
    from .application import identity
    with app.app_context():
        db=get_db();j=db.execute('SELECT * FROM learning_jobs WHERE id=?',(job_id,)).fetchone()
        if not j or j['state']!='queued':return
        changed=db.execute("UPDATE learning_jobs SET state='running' WHERE id=? AND state='queued'",(job_id,)).rowcount;db.commit()
        if not changed:return
        try:
            g.user=identity(j['actor_role'],j['actor_id'])
            if not g.user:fail('任务发起人的权限已失效',403)
            upload(j['upload_id'])
            provider=app.config.get('MODEL_PROVIDER')
            who=f"{j['actor_role']}:{j['actor_id']}";summary={'saved':0,'stale':0,'failed':0}
            if j['kind']=='feedback':
                from .feedback import process_report
                process_report(j,provider)
                summary['saved']=1
            elif j['kind']=='recognize':
                files=[{**dict(f),'path':str(Path(app.config['PRIVATE_ROOT'])/f['name'])} for f in db.execute('SELECT * FROM learning_files WHERE upload_id=? ORDER BY ordinal',(j['upload_id'],))]
                if app.config.get('STUDENT_WORKSPACE') and not provider:
                    from .knowledge_graph import recognize_latex
                    rows=recognize_latex(job_id,files)
                else:rows=provider('recognize',files) if provider else learning_model.recognize(job_id,files)
                values=[validate_content(r,j['upload_id']) for r in rows]
                if not 1<=len(values)<=60:fail('识别结果题数不符合限制')
                db.execute('BEGIN IMMEDIATE');g.user=identity(j['actor_role'],j['actor_id'])
                if not g.user:fail('权限已失效',403)
                upload(j['upload_id'])
                if db.execute('SELECT 1 FROM learning_items WHERE upload_id=?',(j['upload_id'],)).fetchone():fail('处理期间已人工添加题目，识别结果未覆盖现有内容',409)
                for i,c in enumerate(values):insert_item(j['upload_id'],c,i+1,who)
                summary['saved']=len(values)
            elif j['kind']=='figures':
                from .knowledge_graph import run_figure_batch
                summary=run_figure_batch(j,provider,who)
            else:
                snapshots=json.loads(j['input'])
                # Small batches limit response size. Each batch commits independently.
                for start in range(0,len(snapshots),5):
                    batch=snapshots[start:start+5]
                    try:
                        if app.config.get('STUDENT_WORKSPACE') and not provider:
                            from .knowledge_graph import graph_review
                            results=graph_review(job_id,batch)
                        else:results=provider('review',batch) if provider else learning_model.review(job_id,batch)
                    except Exception:
                        summary['failed']+=len(batch);continue
                    db.execute('BEGIN IMMEDIATE');g.user=identity(j['actor_role'],j['actor_id'])
                    if not g.user:fail('权限已失效',403)
                    upload(j['upload_id'])
                    for c in batch:
                        r=db.execute('SELECT * FROM learning_items WHERE id=? AND active=1',(c['id'],)).fetchone()
                        try:
                            raw=results.get(c['id']);value=normalize_result(raw,c)
                            if app.config.get('STUDENT_WORKSPACE'):
                                from .knowledge_graph import enrich_result
                                value=enrich_result({**raw,**value},c,c['_book_id'])
                        except Exception:summary['failed']+=1;continue
                        if not r:summary['stale']+=1;continue
                        if r['version']!=c['version'] or (r['judge_source'] in {'teacher','student_self'} and r['result_version']==r['version']):
                            history(r['id'],'ai_suggestion_superseded',{'result':value,'input_version':c['version']},who);summary['stale']+=1;continue
                        db.execute('UPDATE learning_items SET result=?,judge_source=?,result_version=? WHERE id=?',(dumps(value),'model_suggestion',r['version'],r['id']))
                        history(r['id'],'ai_review',{'result':value,'input_version':r['version']},who);summary['saved']+=1
                        if app.config.get('STUDENT_WORKSPACE'):
                            from .knowledge_graph import save_links
                            save_links(r['id'],r['version'],value,'model_suggestion')
                    db.commit()
            state='succeeded' if summary['saved'] or summary['stale'] else 'failed'
            err='部分题目未能完成，请重试相应题目或转人工。' if summary['failed'] else None
            db.execute('UPDATE learning_jobs SET state=?,summary=?,error=?,finished_at=CURRENT_TIMESTAMP WHERE id=?',(state,dumps(summary),err,job_id));db.commit()
        except Exception as error:
            db.rollback()
            app.logger.warning('Learning task failed kind=%s type=%s',j['kind'],type(error).__name__)
            message=error.message if isinstance(error,Problem) else str(error) if isinstance(error,ValueError) else '模型服务暂不可用，任务未完成；请重试或转人工。'
            db.execute("UPDATE learning_jobs SET state='failed',error=?,finished_at=CURRENT_TIMESTAMP WHERE id=?",(message[:300],job_id));db.commit()
            if j['kind']=='feedback':
                db.execute("UPDATE feedback_reports SET state=CASE WHEN content IS NULL THEN 'failed' ELSE 'pdf_failed' END,error=?,finished_at=CURRENT_TIMESTAMP WHERE job_id=?",(message[:300],job_id));db.commit()

        finally:
            monitor=app.extensions.get('monitor')
            if monitor:
                state=db.execute('SELECT state FROM learning_jobs WHERE id=?',(job_id,)).fetchone()
                monitor.skill(j['kind'],state[0] if state else 'failed',round((time.perf_counter()-started)*1000,2),job_id)

def start_worker(app):
    if app.testing:return
    def loop():
        with app.app_context():
            get_db().execute("UPDATE learning_jobs SET state='failed',error='服务重启导致任务中断，请重试。' WHERE state='running'");get_db().commit()
        while True:
            try:
                with app.app_context():row=get_db().execute("SELECT id FROM learning_jobs WHERE state='queued' ORDER BY created_at,id LIMIT 1").fetchone()
                if row:run_job(app,row['id'])
                else:time.sleep(1)
            except Exception:time.sleep(2)
    threading.Thread(target=loop,daemon=True,name='learning-worker').start()

def register_learning(app):
    from .application import reply
    from . import practice
    app.extensions['learning_writer']=(threading.Condition(),deque())
    with app.app_context():initialize_learning()
    app.register_blueprint(bp)
    @app.errorhandler(Problem)
    def problem(error):
        codes={403:'ACCESS_DENIED',404:'RESOURCE_NOT_FOUND',409:'STATE_CONFLICT',412:'VERSION_CONFLICT',413:'PAYLOAD_TOO_LARGE',415:'UNSUPPORTED_MEDIA_TYPE',400:'VALIDATION_FAILED',429:'RATE_LIMITED',503:'DEPENDENCY_UNAVAILABLE'}
        return reply(data=error.data,status=error.status,code=error.code or codes.get(error.status,'VALIDATION_FAILED'),message=error.message)
