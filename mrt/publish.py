"""Publish all B-line options from a verified, pre-close entry snapshot.
No retrospective predictions are written. Existing prediction snapshots are immutable.
Current entries are rechecked every run; lineup/schedule/roster changes invalidate old options.
"""
import argparse,datetime as dt,hashlib,json,pathlib,re,sys,time
import httpx,joblib
from .entry import serving_card,PendingLineup,PendingFieldSize,UnsupportedFieldSize
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'mrt/engine'))
import mrt_manual_B_tool as tool
JST=dt.timezone(dt.timedelta(hours=9))
MODEL=ROOT/'mrt/models/v3.joblib'
ENGINE_FILES=['mrt_logic_engine.py','mrt_logic_v2.py','mrt_logic_v3.py']
ENGINE_HASH=hashlib.sha256(b''.join((ROOT/'mrt/engine'/p).read_bytes() for p in ENGINE_FILES)).hexdigest()
def now():return dt.datetime.now(dt.timezone.utc)
def dump(path,value):
 path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')));temp.replace(path)
def identity(r,meta):
 return hashlib.sha256(json.dumps({'race_id':r['race_id'],'roster':{c:p['rider_id'] for c,p in r['entry']['players'].items()},'lines':r['lines'],'start':meta['start_at'],'close':meta['sales_close_at']},sort_keys=True).encode()).hexdigest()
def freeze(r,meta,model,observed_at):
 cutoff=dt.datetime.fromisoformat(meta['sales_close_at'])
 if observed_at>=cutoff:raise ValueError('Sales already closed; no retrospective freeze')
 if r['date']<=model['history_through']:raise ValueError('Input overlaps training history')
 result=tool.options(model,r,budget=10000)
 completed=now()
 if completed>=cutoff:raise ValueError('Calculation finished after sales close')
 result.update(meta,input=r,generated_at=completed.isoformat(),entry_observed_at=observed_at.isoformat(),identity_sha256=identity(r,meta),model_id='MRT_V3_7126',model_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),engine_sha256=ENGINE_HASH,history_through=model['history_through'],pre_race=True)
 return result
class Fetcher:
 def __init__(self):self.client=httpx.Client(timeout=25,follow_redirects=True,headers={'User-Agent':'TK-KEIRIN-LAB/1.0 (public entry research)'});self.last=0
 def get(self,url,refresh=False):
  time.sleep(max(0,1.-(time.monotonic()-self.last)));self.last=time.monotonic()
  r=self.client.get(url,headers={'Cache-Control':'no-cache, max-age=0','Pragma':'no-cache'} if refresh else None)
  if r.status_code in (401,403,429):raise PermissionError('Acquisition paused: HTTP '+str(r.status_code))
  r.raise_for_status();r.encoding='utf-8';return r.text

def run(date,root=None):
 root=pathlib.Path(root or ROOT/'data/mrt');folder=root/date;folder.mkdir(parents=True,exist_ok=True);manifest_path=folder/'index.json'
 manifest={'schema':'tk-mrt-day/v1','date':date,'checked_at':now().isoformat(),'races':[],'errors':[]}
 model=joblib.load(MODEL);fetch=Fetcher();last=manifest_path.exists() and json.loads(manifest_path.read_text()) or {};old={r['race_id']:r for r in last.get('races',[])}
 try:
  url='https://keirin.netkeiba.com/race/api_race_list.html?pid=api_race_list&input=UTF-8&output=html&kaisai_date='+date.replace('-','')+'&jyocd=&link_mode='
  html=fetch.get(url)
  codes=sorted(set(re.findall(r'btn_jyoname_(\d{2})',html)))
  all_html=[html]+[fetch.get(url.replace('&jyocd=','&jyocd='+code)) for code in codes]
  ids=sorted(set(re.findall(r'race_id=('+date.replace('-','')+r'\d{4})',''.join(all_html))))
  if not ids:raise ValueError('No publicly listed race links')
  fallback_loaded=False;fallback=None;fallback_error=None;fallback_refreshed=False
  for rid in ids:
   try:
    entry_url='https://keirin.netkeiba.com/race/entry/?race_id='+rid
    raw=fetch.get(entry_url)
    try:
     try:r,meta=serving_card(raw,rid)
     except ValueError as exc:
      # A transient mismatched canonical is retryable once, never accepted.
      # Permission/rate-limit errors still stop collection immediately.
      if str(exc) not in ('Entry identity mismatch','Invalid rider roster','Missing or duplicate entry rows') and not isinstance(exc,PendingFieldSize):raise
      time.sleep(2)
      raw=fetch.get(entry_url,refresh=True)
      r,meta=serving_card(raw,rid)
    except (PendingLineup,PendingFieldSize) as pending:
     # A closed lineup cannot be used to generate a prediction, but a
     # short field may still be independently confirmed for classification.
     # The freeze cutoff below remains unchanged.
     if isinstance(pending,PendingLineup) and now()>=dt.datetime.fromisoformat(pending.meta['sales_close_at']):raise
     if not fallback_loaded:
      fallback_loaded=True
      try:
       body=fetch.get('https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'+date+'.json')
       if len(body.encode('utf-8'))>8_000_000:raise ValueError('Fallback feed too large')
       fallback=json.loads(body)
      except Exception as exc:fallback_error=str(exc)
     if fallback is None:
      reason='fallback unavailable'+(': '+fallback_error if fallback_error else '')
      if isinstance(pending,PendingFieldSize):raise PendingFieldSize(pending.meta,'Invalid rider roster: '+reason)
      raise PendingLineup(pending.meta,'Lineup not yet published; '+reason)
     try:r,meta=serving_card(raw,rid,lineup_feed=fallback,observed_at=now())
     except (PendingLineup,PendingFieldSize) as mismatch:
      # A feed and primary roster may have been refreshed at different times.
      # Re-fetch both once; never relax identity or roster validation.
      if fallback_refreshed or not any(t in str(mismatch) for t in ('Fallback roster mismatch','Fallback race identity mismatch','Fallback rider identity mismatch','Fallback field mismatch','Fallback schedule or class mismatch')):raise
      time.sleep(2)
      raw=fetch.get(entry_url,refresh=True)
      try:r,meta=serving_card(raw,rid)
      except (PendingLineup,PendingFieldSize):
       fallback_refreshed=True
       newest=fetch.get('https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'+date+'.json',refresh=True)
       if len(newest.encode('utf-8'))>8_000_000:raise ValueError('Fallback feed too large')
       fallback=json.loads(newest)
       r,meta=serving_card(raw,rid,lineup_feed=fallback,observed_at=now())
    observed=now();fp=identity(r,meta);row={'race_id':rid,**meta,'identity_sha256':fp,'checked_at':observed.isoformat()}
    prior=old.get(rid,{});cutoff=dt.datetime.fromisoformat(meta['sales_close_at'])
    # Reuse only an identical, fully computed pre-race snapshot with matching engine.
    file=prior.get('file');previous_path=folder/pathlib.Path(file).name if file else None
    if file and previous_path.is_file() and prior.get('identity_sha256')==fp:
     saved=json.loads(previous_path.read_text())
     if saved.get('engine_sha256')==ENGINE_HASH and saved.get('pre_race') is True and 'input' in saved:row.update(file=file,status='ready' if observed<cutoff else 'closed')
    if not row.get('file') and observed<cutoff:
     payload=freeze(r,meta,model,observed);name=rid+'-'+hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()[:16]+'.json'
     dump(folder/name,payload);row.update(file=name,status='ready')
    elif not row.get('file'):row['status']='closed_without_prediction'
    manifest['races'].append(row);print(rid,row['status'],flush=True)
   except UnsupportedFieldSize as e:
    observed=now()
    manifest['races'].append({'race_id':rid,**e.meta,'status':'unavailable','availability_reason':'unsupported_field_size','retryable':False,'reason':str(e),'checked_at':observed.isoformat()});print(rid,str(e),flush=True)
   except PendingFieldSize as e:
    observed=now()
    manifest['errors'].append({'race_id':rid,'reason':str(e)})
    manifest['races'].append({'race_id':rid,**e.meta,'status':'unavailable','availability_reason':'field_size_unverified','retryable':observed<dt.datetime.fromisoformat(e.meta['sales_close_at']),'reason':str(e),'checked_at':observed.isoformat()});print(rid,str(e),flush=True)
   except PendingLineup as e:
    observed=now();retry=observed<dt.datetime.fromisoformat(e.meta['sales_close_at'])
    manifest['errors'].append({'race_id':rid,'reason':str(e)})
    manifest['races'].append({'race_id':rid,**e.meta,'status':'unavailable','availability_reason':'lineup_pending' if retry else 'lineup_missing_at_close','retryable':retry,'reason':str(e),'checked_at':observed.isoformat()});print(rid,str(e),flush=True)
   except PermissionError:raise
   except Exception as e:
    manifest['errors'].append({'race_id':rid,'reason':str(e)});manifest['races'].append({'race_id':rid,'status':'unavailable','reason':str(e),'checked_at':now().isoformat()});print(rid,str(e),flush=True)
 except Exception as e:
  manifest['errors'].append({'scope':'collection','reason':str(e)})
 manifest['checked_at']=now().isoformat();dump(manifest_path,manifest)
 # Latest points at the requested day; unavailable days are never replaced with an old day.
 dump(root/'latest.json',{'date':date,'checked_at':manifest['checked_at'],'path':date+'/index.json'})
 return manifest
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--date',default=now().astimezone(JST).date().isoformat());a=p.parse_args();dt.date.fromisoformat(a.date);run(a.date)
