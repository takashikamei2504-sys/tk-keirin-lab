"""Result-only collection, independently joined to frozen per-car rider IDs.
Irregular finishes/refunds are excluded rather than counted as losing bets.
"""
import argparse,datetime as dt,json,pathlib,re
from .entry import Tables,plain
from .publish import Fetcher,ROOT,now,dump

from .result_parse import parse_result

def run(root=None):
 root=pathlib.Path(root or ROOT/'data/mrt');fetch=Fetcher()
 # Only dates that already have real pre-race snapshots. No forecast generation here.
 for index in sorted(root.glob('*/index.json')):
  date=index.parent.name
  if date<(now().date()-dt.timedelta(days=7)).isoformat():continue
  manifest=json.loads(index.read_text());dest=index.parent/'results.json';prior={r['race_id']:r for r in json.loads(dest.read_text()).get('results',[])} if dest.exists() else {};rows=[]
  snapshots={}
  for f in sorted(index.parent.glob('????????????-????????????????.json')):
   payload=json.loads(f.read_text())
   if payload.get('pre_race') and payload.get('input'):
    rid=payload['race_id'];previous=snapshots.get(rid)
    if previous is None or payload['generated_at']>previous['generated_at']:
     snapshots[rid]={'race_id':rid,'file':f.name,'start_at':payload['start_at'],'generated_at':payload['generated_at']}
  for row in snapshots.values():
   if now()<dt.datetime.fromisoformat(row['start_at'])+dt.timedelta(minutes=5):continue
   if prior.get(row['race_id'],{}).get('status')=='final':rows.append(prior[row['race_id']]);continue
   try:
    payload=json.loads((index.parent/row['file']).read_text());h=fetch.get('https://keirin.netkeiba.com/race/result/?race_id='+row['race_id']);rows.append(parse_result(h,payload))
   except PermissionError:raise
   except Exception as e:rows.append({'race_id':row['race_id'],'status':'unverified','reason':str(e),'checked_at':now().isoformat()})
  dump(dest,{'schema':'tk-mrt-results/v1','date':date,'checked_at':now().isoformat(),'results':rows})
if __name__=='__main__':run()
