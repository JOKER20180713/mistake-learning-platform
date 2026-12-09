"""Three real HTTP operations, isolated synthetic data, same production WSGI server."""
import sys,json,time,threading,tempfile,concurrent.futures,http.client,uuid,math,platform,os,argparse,logging
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from waitress import create_server
from server.application import create_app
from server.db import get_db

def main():
 p=argparse.ArgumentParser();p.add_argument('--quick',action='store_true');a=p.parse_args();results=[]
 with tempfile.TemporaryDirectory(prefix='xinmiao-capacity-') as directory:
  app=create_app(directory,True)
  logging.getLogger('waitress.queue').setLevel(logging.ERROR)
  with app.app_context():
   db=get_db();db.execute("INSERT INTO learning_uploads(id,student_id,title) VALUES('target',101,'synthetic')")
   db.executemany('INSERT INTO learning_uploads(id,student_id,title) VALUES(?,101,?)',[(f'write-{i}','synthetic') for i in range(1000)])
   db.executemany('INSERT INTO demo_materials(id,student_id,title,body,image_name,file_name) VALUES(?,101,?,?,?,?)',[(i,'synthetic '+str(i),'search calibration','101.png','101.txt') for i in range(1000,2000)]);db.commit()
  server=create_server(app,host='127.0.0.1',port=0,threads=24,connection_limit=200,channel_timeout=10)
  thread=threading.Thread(target=server.run,daemon=True);thread.start();port=int(server.effective_port)
  c=http.client.HTTPConnection('127.0.0.1',port,timeout=10);c.request('POST','/api/v1/auth/login',json.dumps({'role':'student','username':'student_a1','password':'StudentDemo123!'}),{'Origin':f'http://127.0.0.1:{port}','Content-Type':'application/json'});r=c.getresponse();assert r.status==200;cookie=r.getheader('Set-Cookie').split(';')[0];csrf=json.loads(r.read())['data']['csrf_token'];c.close()
  try:
   for op in ['query','search','submit']:
    for workers in ([1,20] if a.quick else [1,20,80]):
     seconds=3 if a.quick else 60 if workers==20 else 10
     barrier=threading.Barrier(workers+1);deadline=[0.]
     def worker(_):
      conn=http.client.HTTPConnection('127.0.0.1',port,timeout=10);samples=[];errors=Counter();barrier.wait()
      while time.perf_counter()<deadline[0]:
       start=time.perf_counter()
       try:
        headers={'Cookie':cookie,'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}','X-CSRF-Token':csrf}
        if op=='submit':
         headers['Idempotency-Key']=uuid.uuid4().hex
         payload={'content':{'number':'1','stem':'1+1=?','student_answer':'2','answer_state':'present','reference_answer':'','annotations':'','knowledge_points':['合成测试'],'regions':[]}}
         conn.request('POST','/api/v1/uploads/write-'+str(uuid.uuid4().int%1000)+'/items',json.dumps(payload),headers);expected=201
        else:conn.request('GET','/api/v1/uploads' if op=='query' else '/api/v1/materials?q=calibration&page=1&page_size=20',headers=headers);expected=200
        response=conn.getresponse();data=json.loads(response.read())
        if response.status!=expected:errors['http_'+str(response.status)]+=1
        elif data.get('code')!='OK':errors['response_contract']+=1
       except Exception as e:
        errors[type(e).__name__+':'+str(getattr(e,'winerror',None) or getattr(e,'errno',None))]+=1;conn.close();conn=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
       samples.append((time.perf_counter()-start)*1000)
      conn.close();return samples,errors
     started=time.perf_counter()
     with concurrent.futures.ThreadPoolExecutor(workers) as pool:
      futures=[pool.submit(worker,i) for i in range(workers)];deadline[0]=time.perf_counter()+seconds;barrier.wait();parts=[f.result() for f in futures]
     elapsed=time.perf_counter()-started;values=sorted(x for rows,_ in parts for x in rows);counts=Counter()
     for _,e in parts:counts.update(e)
     result={'operation':op,'workers':workers,'seconds':seconds,'requests':len(values),'errors':sum(counts.values()),'error_categories':dict(counts),'p95_ms':round(values[max(0,math.ceil(len(values)*.95)-1)],3),'qps':round(len(values)/elapsed,2)}
     result['threshold_ms']=1000 if op=='submit' else 500;result['passed']=not result['errors'] and result['p95_ms']<=result['threshold_ms'] and len(values)>= (20 if a.quick else 200)
     results.append(result);print(json.dumps(result),flush=True)
  finally:server.close();thread.join(5);app.extensions['monitor'].close()
 out={'server':'Waitress 3.0.2 / 24 threads / HTTP keep-alive','python':sys.version.split()[0],'platform':platform.platform(),'cpu_count':os.cpu_count(),'synthetic':True,'quick':a.quick,'results':results,'saturation':'first level failing latency/zero-error target, if any; not an infinite capacity claim','passed':all(r['passed'] for r in results if r['workers']==20)}
 target=Path(__file__).resolve().parents[1]/'reports/evidence/bench-matrix.json'
 target.parent.mkdir(parents=True,exist_ok=True)
 target.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
 return 0 if out['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
