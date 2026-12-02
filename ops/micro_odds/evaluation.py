"""Independent read-only evaluation clock; caches only pre-existing frozen plans."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import json,re,threading,time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from mrt import odds,micro_score
from mrt.result_parse import parse_result

FORWARD='data/mrt_research/micro_forward/'

def fetch_result(rid):
    url='https://keirin.netkeiba.com/race/result/?race_id='+rid
    with urlopen(Request(url,headers={'User-Agent':'TK-KEIRIN-LAB/1.0 (public result research)'}),timeout=25) as r:
        raw=r.read(2_000_001)
        if len(raw)>2_000_000:raise ValueError('result_too_large')
        return raw.decode('utf-8')

class Evaluation:
    interval=1800
    def __init__(self,root,fetch,fetch_html=fetch_result):
        self.root=Path(root);self.fetch=fetch;self.fetch_html=fetch_html
        self.lock=threading.Lock();self.stop=threading.Event()
        self.status_path=self.root/'evaluation-status.json'
        self.report_path=self.root/FORWARD/'latest.json'
        self.view_path=self.root/FORWARD/'synchronized-view.json'
        self.heartbeat=time.monotonic()

    def snapshot(self,rid):
        path=self.root/FORWARD/'snapshots'/(rid+'.json')
        if path.exists():return json.loads(path.read_text())
        s=self.fetch(FORWARD+'snapshots/'+rid+'.json')
        if s.get('schema')!='tk-mrt-micro-forward/v1' or s.get('race_id')!=rid or s.get('date')!=rid[:8] or not s.get('frozen') or not s.get('pre_race'):raise ValueError('snapshot_identity')
        times=[odds.stamp(s[k]) for k in ('entry_observed_at','original_generated_at','generated_at','sales_close_at','start_at')]
        if not times[0]<=times[1]<=times[2]<times[3]<times[4]:raise ValueError('snapshot_time')
        roster=s.get('roster',{})
        if len(roster) not in (7,9) or any(not re.fullmatch('[1-9]',k) or not str(v).isdigit() for k,v in roster.items()) or len(set(roster.values()))!=len(roster):raise ValueError('snapshot_roster')
        for method in micro_score.ALL_METHODS:
            ts=s['methods'][method]
            if len({tuple(t['cars']) for t in ts})!=len(ts) or any(len(t['cars'])!=3 or len(set(t['cars']))!=3 or any(str(c) not in roster for c in t['cars']) or type(t['yen']) is not int or t['yen']<100 or t['yen']%100 for t in ts):raise ValueError('snapshot_tickets')
            required=(0 if s['decision']['no_buy'] else 5000) if method=='E_capped_skip' else 10000
            if sum(t['yen'] for t in ts)!=required:raise ValueError('snapshot_budget')
        odds.write(path,s);return s

    def sync(self,at):
        catalog=self.fetch(FORWARD+'view_index.json')
        ids=catalog.get('race_ids',[])
        if catalog.get('schema')!='tk-mrt-micro-view-index/v1' or not isinstance(ids,list) or len(ids)>20000 or any(not isinstance(r,str) or not re.fullmatch(r'\d{12}',r) for r in ids):raise ValueError('catalog_identity')
        ids=sorted(set(ids))
        with ThreadPoolExecutor(max_workers=4) as pool:plans=list(pool.map(self.snapshot,ids))
        results={};by_date={}
        for s in plans:
            day=s['date'];by_date.setdefault(day,[]).append(s)
        for day,items in by_date.items():
            date=day[:4]+'-'+day[4:6]+'-'+day[6:8]
            p=self.root/'data/mrt'/date/'results.json'
            old=odds.read(p) if p.exists() else {'results':[]}
            rows={r['race_id']:r for r in old.get('results',[]) if r.get('status')=='final'}
            carried={r['race_id']:r for r in old.get('results',[]) if r.get('status')!='final'}
            try:remote=self.fetch('data/mrt/'+date+'/results.json')
            except HTTPError as ex:
                if ex.code!=404:raise
                remote={'schema':'tk-mrt-results/v1','date':date,'results':[]}
            if remote.get('schema')!='tk-mrt-results/v1' or remote.get('date')!=date:raise ValueError('result_manifest_identity')
            known={s['race_id']:s for s in items}
            for r in remote.get('results',[]):
                rid=r.get('race_id')
                if rid in known and r.get('status')=='final':
                    if not r.get('payouts') or any(not re.fullmatch(r'[1-9]-[1-9]-[1-9]',k) or len(set(k.split('-')))!=3 or not set(k.split('-'))<=set(known[rid]['roster']) or type(v) is not int or v<=0 for k,v in r['payouts'].items()):raise ValueError('result_payout')
                    micro_score._verified_forward_row(self.root/FORWARD/'snapshots'/(rid+'.json'),r)
                    if rid in rows and (rows[rid]['roster']!=r['roster'] or rows[rid]['payouts']!=r['payouts']):raise ValueError('final_result_conflict')
                    rows[rid]=r
            for s in items:
                rid=s['race_id']
                if rid in rows or at<odds.stamp(s['start_at'])+timedelta(minutes=5):continue
                # Reuse exactly the canonical URL, schedule, rider-ID and payout verifier.
                try:
                    payload={'race_id':rid,'start_at':s['start_at'],'input':{'entry':{'players':{c:{'rider_id':v} for c,v in s['roster'].items()}}}}
                    result=parse_result(self.fetch_html(rid),payload)
                    if result.get('status') in ('final','excluded'):rows[rid]=result
                    else:rows[rid]={'race_id':rid,'status':'pending','checked_at':odds.now().isoformat()}
                except HTTPError as ex:
                    if ex.code in (401,403,429):raise
                    rows[rid]={'race_id':rid,'status':'unverified','reason':'HTTP '+str(ex.code),'checked_at':odds.now().isoformat()}
                except (ValueError,OSError) as ex:rows[rid]={'race_id':rid,'status':'unverified','reason':str(ex)[:180],'checked_at':odds.now().isoformat()}
                time.sleep(1)
            for rid,r in carried.items():
                if rid in known and rid not in rows:rows[rid]=r
            odds.write(p,{'schema':'tk-mrt-results/v1','date':date,'results':list(rows.values())})
        return len(ids)

    def cycle(self):
        if not self.lock.acquire(blocking=False):return None
        at=odds.now();prior=odds.read(self.status_path) if self.status_path.exists() else {}
        status={'state':'error','attempt_started_at':at.isoformat(),'last_success_at':prior.get('last_success_at'),'interval_seconds':self.interval}
        try:
            self.sync(at)
            report=micro_score.evaluate(self.root)
            report['delivery']='independent_live_evaluation'
            # Publish one atomic generation so readers never mix a new report with old results.
            days={p.parent.name:odds.read(p) for p in sorted((self.root/'data/mrt').glob('*/results.json'))}
            odds.write(self.report_path,report)
            odds.write(self.view_path,{'schema':'tk-mrt-micro-synchronized-view/v1','report':report,'days':days})
            status.update(state='ok',last_success_at=report['created_at'],evaluated_races=report['evaluated_races'])
        except Exception as ex:status['reason']=type(ex).__name__+': '+str(ex)[:240]
        finally:self.lock.release()
        delay=self.interval if status['state']=='ok' else 300
        status.update(finished_at=odds.now().isoformat(),next_due_at=max(odds.now(),at+timedelta(seconds=delay)).isoformat())
        odds.write(self.status_path,status);print('evaluation '+json.dumps(status),flush=True)
        return status

    def loop(self):
        while not self.stop.is_set():
            started=time.monotonic();self.heartbeat=started
            status=self.cycle();self.heartbeat=time.monotonic()
            delay=max(1,(self.interval if status and status['state']=='ok' else 300)-(time.monotonic()-started))
            if self.stop.wait(delay):break
