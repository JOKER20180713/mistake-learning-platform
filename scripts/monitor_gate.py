"""Bounded HTTP probe with GitHub failure annotations; no credentials in output."""
import argparse,json,urllib.request,urllib.error,sys,time
from pathlib import Path

def probe(base,timeout=5):
    checks=[]
    for path in ('/health/live','/health/ready'):
        start=time.perf_counter()
        try:
            with urllib.request.urlopen(base.rstrip('/')+path,timeout=timeout) as r:
                payload=json.load(r);ok=r.status==200 and payload.get('ok') is True
                result={'path':path,'ok':ok,'http_status':r.status}
        except Exception as error:result={'path':path,'ok':False,'error_type':type(error).__name__}
        checks.append({**result,'duration_ms':round((time.perf_counter()-start)*1000,2)})
    return {'passed':all(c['ok'] for c in checks),'checks':checks,'channel':'GitHub Actions workflow status; recipient notification settings required'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--output',default='reports/evidence/monitor-probe.json');a=p.parse_args()
    result=probe(a.base);out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2),encoding='utf8')
    if not result['passed']:print('::error title=Portal health check failed::See monitor-probe artifact for endpoint and error category')
    print(json.dumps(result));return 0 if result['passed'] else 1

if __name__=='__main__':sys.exit(main())
