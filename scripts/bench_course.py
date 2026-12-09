"""Repeatable, private synthetic HTTP read benchmark; never uses a student database."""
import argparse, concurrent.futures, hashlib, http.client, json, math, os, platform
from pathlib import Path
import sqlite3, sys, tempfile, threading, time
from collections import Counter

def diagnostic(error,phase,request_id=None):
    return {'phase':phase,'error_type':type(error).__name__,
            'os_code':getattr(error,'winerror',None) or getattr(error,'errno',None),
            'request_id':request_id}
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from server.application import create_app
from server.db import get_db
from werkzeug.serving import make_server, WSGIRequestHandler

INDEXES=['learning_files_upload_order','learning_history_item_order','learning_jobs_upload_order','learning_jobs_queue_order']

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--variant',choices=['before','after'],required=True)
    p.add_argument('--seconds',type=int,default=60)
    p.add_argument('--workers',type=int,default=20)
    p.add_argument('--rows',type=int,default=50000)
    p.add_argument('--output',default=None)
    args=p.parse_args()
    if min(args.seconds,args.workers,args.rows)<1:p.error('positive values required')
    with tempfile.TemporaryDirectory(prefix='xinmiao-bench-') as directory:
        app=create_app(directory,testing=True)
        with app.app_context():
            db=get_db()
            db.executemany('INSERT INTO learning_uploads(id,student_id,title) VALUES(?,101,?)', [('target','synthetic'),('other','synthetic')])
            db.executemany('INSERT INTO learning_files(id,upload_id,role,ordinal,name,mime) VALUES(?,?,?,?,?,?)',
                ((str(i),'target' if i==0 else 'other','work',i,'synthetic.png','image/png') for i in range(args.rows)))
            if args.variant=='before':
                for index in INDEXES:db.execute('DROP INDEX IF EXISTS '+index)
            db.commit()
            query="SELECT * FROM learning_files WHERE upload_id='target' ORDER BY ordinal"
            plan=[row[3] for row in db.execute('EXPLAIN QUERY PLAN '+query)]
        class Quiet(WSGIRequestHandler):
            def log_request(self,*args,**kwargs):pass
        server=make_server('127.0.0.1',0,app,threaded=True,request_handler=Quiet)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
        conn.request('POST','/api/v1/auth/login',json.dumps({'role':'student','username':'student_a1','password':'StudentDemo123!'}),
                     {'Content-Type':'application/json','Origin':f'http://127.0.0.1:{server.server_port}'})
        response=conn.getresponse();assert response.status==200
        cookie=response.getheader('Set-Cookie').split(';',1)[0];response.read();conn.close()
        barrier=threading.Barrier(args.workers);deadline=[0.0]
        failure_details=[];failure_lock=threading.Lock()
        def worker(_):
            samples=[];errors=Counter()
            barrier.wait()
            while time.perf_counter()<deadline[0]:
                start=time.perf_counter();connection=None;phase='connect_send';request_id=None
                try:
                    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
                    connection.request('GET','/api/v1/uploads/target',headers={'Cookie':cookie})
                    phase='response_headers';r=connection.getresponse();request_id=r.getheader('X-Request-Id')
                    phase='response_body';raw=r.read();phase='json_decode';body=json.loads(raw)
                    if r.status!=200:errors['http_'+str(r.status)]+=1
                    elif body.get('data',{}).get('id')!='target' or len(body['data']['files'])!=1:errors['response_contract']+=1
                except Exception as error:
                    errors[type(error).__name__+':'+str(getattr(error,'winerror',None) or getattr(error,'errno',None))]+=1
                    with failure_lock:
                        if len(failure_details)<25:failure_details.append(diagnostic(error,phase,request_id))
                finally:
                    if connection:connection.close()
                samples.append((time.perf_counter()-start)*1000)
            return samples,errors
        start=time.perf_counter();deadline[0]=start+args.seconds
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:parts=list(pool.map(worker,range(args.workers)))
        finally:server.shutdown();server.server_close();thread.join(timeout=5);app.extensions['monitor'].close()
        elapsed=time.perf_counter()-start
        values=sorted(v for samples,_ in parts for v in samples);categories=Counter()
        for _,counts in parts:categories.update(counts)
        errors=sum(categories.values())
        result={'variant':args.variant,'endpoint':'GET /api/v1/uploads/target','transport':'real loopback HTTP, threaded Werkzeug; not production server',
                'workers':args.workers,'duration_seconds':args.seconds,'elapsed_seconds':round(elapsed,3),'seed_file_rows':args.rows,
                'requests':len(values),'errors':errors,'error_categories':dict(categories),'failure_details':failure_details,'p95_ms':round(values[max(0,math.ceil(len(values)*.95)-1)],3),
                'qps':round(len(values)/elapsed,3),'query_plan':plan,'python':sys.version.split()[0],'platform':platform.platform(),'cpu_count':os.cpu_count(),
                'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'thresholds':{'p95_ms_max':500,'requests_min':200,'errors_max':0,'qps_min':10},
                'scope':'Synthetic local main-app material detail only; no real LLM, no migrated PostgreSQL portal, no saturation claim.'}
        result['passed']=result['p95_ms']<=500 and result['requests']>=200 and not errors and result['qps']>=10
        target=ROOT/'reports/evidence'/(args.output or f'bench-{args.variant}.json');target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
        if args.variant=='after' and not result['passed']:return 1
    return 0

if __name__=='__main__':raise SystemExit(main())
