"""Unpack an artifact elsewhere and smoke it with an explicitly supplied clean interpreter."""
import argparse,hashlib,http.cookiejar,json,os,socket,subprocess,tempfile,time,urllib.request,zipfile
from pathlib import Path

def verify(archive,python):
    archive=Path(archive).resolve();python=Path(python).resolve()
    with tempfile.TemporaryDirectory(prefix='xinmiao-release-') as directory:
        root=Path(directory)
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                if not (root/name).resolve().is_relative_to(root):raise ValueError('Unsafe archive path')
            z.extractall(root)
        meta=json.loads((root/'release.json').read_text(encoding='utf8'))
        assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==digest for name,digest in meta['files'].items())
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        env={k:v for k,v in os.environ.items() if k not in {'PYTHONPATH','PYTHONHOME','DASHSCOPE_API_KEY'}}
        env.update(PORT=str(port),DATA_DIR=str(root/'data'),ALLOW_LOCAL_MODEL_CONFIG='0',PYTHONUTF8='1')
        log=(root/'boot.log').open('w',encoding='utf8');p=subprocess.Popen([str(python),'run_portable.py'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT)
        base=f'http://127.0.0.1:{port}';client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()));checks=[]
        try:
            for _ in range(60):
                try:
                    with client.open(base+'/health/ready',timeout=2) as r:assert r.status==200
                    break
                except Exception:
                    if p.poll() is not None:raise RuntimeError((root/'boot.log').read_text(encoding='utf8'))
                    time.sleep(.5)
            else:raise TimeoutError('Artifact startup failed')
            checks.append('fresh_directory_startup')
            request=urllib.request.Request(base+'/api/v1/auth/login',json.dumps({'role':'student','username':'student_a1','password':'StudentDemo123!'}).encode(),{'Content-Type':'application/json','Origin':base})
            with client.open(request) as r:assert r.status==200
            checks.append('login')
            for path in ['/learning','/assets/learning.js','/api/v1/uploads','/api/v1/learning-records']:
                with client.open(base+path) as r:assert r.status==200
            checks.append('bundled_ui_and_data_api')
            with client.open(base+'/api/v1/learning/config') as r:assert json.load(r)['data']['ai_available'] is False
            checks.append('no_source_disk_credentials')
            code="from server.practice_pdf import render_pdf; from pathlib import Path; p=render_pdf('Release smoke',[{'stem':'1+1=?','version':1}],practice_id='release'); assert p.startswith(b'%PDF'); Path('smoke.pdf').write_bytes(p)"
            subprocess.run([str(python),'-c',code],cwd=root,env=env,check=True,timeout=60,stdout=subprocess.DEVNULL)
            checks.append('pdf_without_source_checkout')
            result={'passed':True,'artifact':archive.name,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'checks':checks,'runtime':'fresh venv + host Python 3.12 / Node / Chrome','scope':meta['scope']}
            Path('reports/evidence/boot-reproduce.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result));return result
        finally:
            if p.poll() is None:
                if os.name=='nt':
                    subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
                else:p.terminate()
                p.wait(timeout=15)
            log.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archive');p.add_argument('--python',required=True);a=p.parse_args();verify(a.archive,a.python)
