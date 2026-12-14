"""Single collector with persistent split files and a read-only public API."""
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import tempfile
import tarfile
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mrt import odds,type_g
from ops.micro_odds.evaluation import Evaluation

UPSTREAM='https://raw.githubusercontent.com/takashikamei2504-sys/tk-keirin-lab/main/'
ORIGIN='https://takashikamei2504-sys.github.io'


def fetch_json(path):
    with urlopen(Request(UPSTREAM+path,headers={'User-Agent':'TK-MICRO-Odds/1.0'}),timeout=20) as r:
        data=r.read(4_000_001)
        if len(data)>4_000_000:raise ValueError('upstream_too_large')
        return json.loads(data)


class Runtime:
    def __init__(self, root, fetch=fetch_json, collect=odds.run):
        self.root=Path(root);self.fetch=fetch;self.collect=collect
        self.lock=threading.Lock();self.stop=threading.Event();self.heartbeat=time.monotonic()
        self.evaluation=Evaluation(self.root/'evaluation',fetch)
        self.status_path=self.root/'runtime-status.json'
        self.root.mkdir(parents=True,exist_ok=True)

    def sync(self,at):
        day=at.astimezone(odds.JST).date().isoformat()
        base='data/mrt/'+day+'/'
        manifest=self.fetch(base+'index.json')
        if manifest.get('date')!=day or manifest.get('schema')!='tk-mrt-day/v1':raise ValueError('manifest_identity')
        active=[]
        for e in manifest.get('races',[]):
            rid=e.get('race_id','');file=e.get('file','')
            if e.get('status')!='ready':continue
            if not odds.RID.fullmatch(rid) or not rid.startswith(day.replace('-','')) or not re.fullmatch(rid+r'-[a-f0-9]+\.json',file):raise ValueError('manifest_path')
            delta=odds.stamp(e['sales_close_at'])-at
            if not timedelta(seconds=120)<delta<=timedelta(minutes=180):continue
            target=self.root/base/file
            if not target.exists():
                p=self.fetch(base+file);odds.validate_original(p)
                if p['race_id']!=rid or p['identity_sha256']!=e['identity_sha256']:raise ValueError('manifest_original_identity')
                odds.write(target,p)
            micro='data/mrt_research/micro_forward/snapshots/'+rid+'.json'
            # A pending snapshot can become frozen later: refresh every cycle.
            try:odds.write(self.root/micro,self.fetch(micro))
            except HTTPError as ex:
                if ex.code!=404:raise
                (self.root/micro).unlink(missing_ok=True)
            # Missing cross-line data disables only G; D/A collection continues.
            try:
                original=odds.read(target)
                cross=type_g.cross_path(day,original['venue_name'],int(rid[-2:]))
                odds.write(self.root/cross,self.fetch(str(cross)))
            except (OSError,ValueError,KeyError,TypeError):
                pass
            active.append(e)
        odds.write(self.root/base/'index.json',{**manifest,'races':active})

    def cycle(self, cycle_started_at=None):
        if not self.lock.acquire(blocking=False):return None
        started=odds.now();anchor=cycle_started_at or started
        try:
            self.sync(started)
            status=self.collect(root=self.root,max_races=80,budget_seconds=360,cycle_started_at=anchor)
        except HTTPError as ex:
            status={'state':'source_access_blocked' if ex.code in (401,403,429) else 'error','stop_reason':'upstream_http_'+str(ex.code)}
        except Exception as ex:
            status={'state':'error','stop_reason':type(ex).__name__+': '+str(ex)[:240]}
        finally:
            self.lock.release()
        status={**status,'runtime':'railway','cycle_started_at':anchor.isoformat(),'attempt_started_at':started.isoformat(),
                'cycle_finished_at':odds.now().isoformat(),'interval_seconds':600}
        odds.write(self.status_path,status)
        print(json.dumps(status,ensure_ascii=False),flush=True)
        return status

    def loop(self):
        # Resume stored per-race capture clocks after restart; collector skips fresh quotes.
        while not self.stop.is_set():
            begin=time.monotonic();self.heartbeat=begin
            result=self.cycle();self.heartbeat=time.monotonic()
            # One retry for transient failures. Never retry access denials early.
            if result and result['state'] in ('error','partial'):
                if not self.stop.wait(60):self.cycle(cycle_started_at=odds.stamp(result['cycle_started_at']))
            delay=max(1,600-(time.monotonic()-begin))
            # Heartbeat also advances while waiting, distinguishing idle from stuck.
            end=time.monotonic()+delay
            while not self.stop.wait(min(15,max(0,end-time.monotonic()))):
                self.heartbeat=time.monotonic()
                if time.monotonic()>=end:break


def storage_status(root):
    stat=os.statvfs(root)
    return {'free_bytes':stat.f_bavail*stat.f_frsize,
            'total_bytes':stat.f_blocks*stat.f_frsize,
            'free_inodes':stat.f_favail,'total_inodes':stat.f_files}


def supervise(name,owner,loop):
    # A status-file write can fail outside the cycle's exception handler.
    # Keep the worker recoverable without discarding any immutable evidence.
    while not owner.stop.is_set():
        try:
            loop()
            if owner.stop.is_set():return
            raise RuntimeError('worker_exited')
        except Exception as ex:
            import traceback
            traceback.print_exc()
            status={'event':'worker_failure','worker':name,
                    'error':type(ex).__name__,'errno':getattr(ex,'errno',None)}
            try:status.update(storage_status(owner.root))
            except OSError:pass
            print(json.dumps(status),flush=True)
            if owner.stop.wait(60):return


def handler(runtime):
    class API(BaseHTTPRequestHandler):
        def do_GET(self):
            path=self.path.split('?',1)[0]
            if path=='/api/storage-status':
                try:return self.send(200,storage_status(runtime.root))
                except OSError:return self.send(503,{'error':'storage_unavailable'})
            if path=='/health':
                alive=time.monotonic()-runtime.heartbeat<480
                return self.send(200 if alive else 503,{'ok':alive})
            if re.fullmatch(r'/api/archive/\d{4}-\d{2}-\d{2}',path):
                day=path.rsplit('/',1)[1];root=runtime.root/'data/mrt_odds'
                buffer=tempfile.TemporaryFile()
                with tarfile.open(fileobj=buffer,mode='w:gz') as archive:
                    for kind in ('snapshots','plans','plans_A','plans_G'):
                        folder=root/kind/day
                        for file in sorted(folder.glob('*/*.json')):
                            archive.add(file,arcname=str(file.relative_to(runtime.root)),recursive=False)
                    for file in sorted((root/'latest').glob(day.replace('-','')+'*.json')):
                        archive.add(file,arcname=str(file.relative_to(runtime.root)),recursive=False)
                size=buffer.tell();buffer.seek(0)
                self.send_response(200);self.send_header('Content-Type','application/gzip')
                self.send_header('Content-Length',str(size));self.send_header('Cache-Control','no-store');self.end_headers()
                try:
                    while chunk:=buffer.read(65536):self.wfile.write(chunk)
                finally:buffer.close()
                return
            if re.fullmatch(r'/api/evaluation/micro_forward/day/\d{4}-\d{2}-\d{2}\.json',path):
                day=path.rsplit('/',1)[1][:-5]
                try:view=odds.read(runtime.evaluation.view_path)
                except FileNotFoundError:return self.send(404,{'error':'not_collected'})
                results=view['days'].get(day)
                if results is None:return self.send(404,{'error':'day_not_collected'})
                return self.send(200,{'schema':view['schema'],'report':view['report'],'results':results})
            if path=='/api/evaluation/micro_forward/latest.json':
                p=runtime.evaluation.report_path
            elif path=='/api/evaluation/status':
                p=runtime.evaluation.status_path
            elif path=='/api/status':
                p=runtime.status_path
            elif re.fullmatch(r'/api/latest/\d{12}\.json',path):
                p=runtime.root/'data/mrt_odds/latest'/path.rsplit('/',1)[1]
            else:return self.send(404,{'error':'not_found'})
            try:return self.send(200,odds.read(p))
            except FileNotFoundError:return self.send(404,{'error':'not_collected'})
        def send(self,code,payload):
            data=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()
            self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
            self.send_header('Access-Control-Allow-Origin',ORIGIN)
            self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
            self.wfile.write(data)
        def log_message(self,fmt,*args):
            if not self.path.startswith('/health'):print(fmt%args,flush=True)
    return API


if __name__=='__main__':
    app=Runtime(os.environ.get('MICRO_DATA_ROOT','/data/micro'))
    try:print(json.dumps({'event':'storage_startup',**storage_status(app.root)}),flush=True)
    except OSError as ex:print(json.dumps({'event':'storage_startup_error','errno':ex.errno}),flush=True)
    worker=threading.Thread(target=supervise,args=('collector',app,app.loop),daemon=True);worker.start()
    scorer=threading.Thread(target=supervise,args=('evaluation',app.evaluation,app.evaluation.loop),daemon=True);scorer.start()
    ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),handler(app)).serve_forever()
