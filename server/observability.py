"""Bounded process metrics and private JSON logs. No payload, cookies or query strings."""
import json,logging,math,threading,time,queue
from collections import deque,Counter
from datetime import datetime,timezone
from logging.handlers import RotatingFileHandler,QueueHandler,QueueListener
from pathlib import Path
from flask import g,request,send_from_directory
from .application import reply,denied

class Monitor:
    def __init__(self,folder):
        folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
        self.events=deque(maxlen=20000);self.recent=deque();self.errors=0;self.skills=deque(maxlen=2000);self.alerts=deque(maxlen=100);self.lock=threading.Lock();self.last_alert=0
        self.logger=logging.Logger('runtime')
        handler=RotatingFileHandler(folder/'runtime.jsonl',maxBytes=5_000_000,backupCount=3,encoding='utf8');handler.setFormatter(logging.Formatter('%(message)s'))
        self.queue=queue.Queue(maxsize=20000);self.logger.addHandler(QueueHandler(self.queue));self.handler=handler;self.listener=QueueListener(self.queue,handler);self.listener.start();self.closed=False
    def close(self):
        if not self.closed:self.listener.stop();self.handler.close();self.closed=True
    def log(self,event):
        event={'time':datetime.now(timezone.utc).isoformat(),'level':'INFO','module':'runtime',**event}
        self.logger.info(json.dumps(event,ensure_ascii=False))
    def record(self,status,ms,endpoint,request_id):
        now=time.time()
        with self.lock:
            self.events.append((now,status,ms,endpoint))
            self.recent.append((now,status));self.errors+=status>=500
            while self.recent and (now-self.recent[0][0]>300 or len(self.recent)>20000):self.errors-=self.recent.popleft()[1]>=500
            if len(self.recent)>=20 and self.errors/len(self.recent)>.05 and now-self.last_alert>=60:
                alert={'event':'alert','level':'ERROR','rule':'http_5xx_5m','requests':len(self.recent),'errors':self.errors,'owner':'backend','action':'检查ready、依赖和request_id日志','request_id':request_id}
                self.alerts.append(alert);self.last_alert=now;self.log(alert)
        self.log({'event':'http','request_id':request_id,'endpoint':endpoint,'result':status,'duration_ms':round(ms,3)})
    def skill(self,kind,state,ms,job_id):
        with self.lock:self.skills.append({'kind':kind,'state':state,'duration_ms':ms})
        self.log({'event':'skill','request_id':job_id,'job_id':job_id,'kind':kind,'result':state,'duration_ms':ms})
    def snapshot(self):
        with self.lock:
            events=list(self.events);skills=list(self.skills);alerts=list(self.alerts)
        def metrics(rows):
            values=sorted(r['duration_ms'] for r in rows)
            return {'requests':len(rows),'errors':sum(r['state']=='failed' for r in rows),'p95_ms':round(values[max(0,math.ceil(len(values)*.95)-1)],2) if values else 0}
        return {'window':'当前进程最近至多20000次请求；重启后重置，历史见JSON日志',
            'http':metrics([{'duration_ms':r[2],'state':'failed' if r[1]>=500 else 'ok'} for r in events]),
            'skills':{kind:metrics([r for r in skills if r['kind']==kind]) for kind in ('recognize','review','feedback')},'alerts':alerts}

def install(app):
    monitor=Monitor(Path(app.config['DATABASE']).parent/'logs');app.extensions['monitor']=monitor
    @app.before_request
    def start():g.metric_start=time.perf_counter()
    @app.after_request
    def finish(response):
        if hasattr(g,'metric_start'):monitor.record(response.status_code,(time.perf_counter()-g.metric_start)*1000,request.endpoint or 'unmatched',getattr(g,'request_id','none'))
        return response
    @app.get('/api/v1/ops')
    def ops():
        if g.user['role']!='teacher':return denied(403)
        return reply(monitor.snapshot())
    @app.get('/ops')
    def ops_page():return send_from_directory(Path(__file__).parents[1]/'web','ops.html')
    @app.get('/ops.js')
    def ops_script():return send_from_directory(Path(__file__).parents[1]/'web','ops.js')
