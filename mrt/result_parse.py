"""Lightweight shared result verification; no model imports or inference."""
import datetime as dt,re
from .entry import plain
def now():return dt.datetime.now(dt.timezone.utc)
# Exact published finish-column strings. Anything else stays fail-closed.
NONFINISH={'失':'disqualified','棄':'did_not_finish'}
REFUND={'欠':'absent','取消':'cancelled'}
REFUND_JA={'欠':'欠場','取消':'取消'}

def parse_result(html,payload):
 rid=payload['race_id'];url='https://keirin.netkeiba.com/race/result/?race_id='+rid
 canonical=re.search(r'<link rel="canonical" href="([^"]+)"',html)
 if not canonical or canonical[1]!=url:raise ValueError('Result identity mismatch')
 if not re.search(r'<p>\s*レースが確定しました\s*</p>',html):return {'race_id':rid,'status':'pending'}
 schedule=re.search(r'<div class="Race_Data"[^>]*>(.*?)</div>',html,re.S)
 expected=dt.datetime.fromisoformat(payload['start_at']).strftime('%H:%M')
 if not schedule or not re.search('発走\\s*'+re.escape(expected)+r'(?!\d)',plain(schedule[1])):raise ValueError('Schedule changed')
 table=re.search(r'<table\b[^>]*id="All_Result_Table"[^>]*>(.*?)</table>',html,re.S)
 if not table:raise ValueError('Result table unavailable')
 roster={};backs=[];ranks={};statuses={};refunds={}
 for row in re.findall(r'<tr\b[^>]*class="PlayerList"[^>]*>(.*?)</tr>',table[1],re.S):
  cells=re.findall(r'<td\b[^>]*>(.*?)</td>',row,re.S)
  if len(cells)!=8:raise ValueError('Invalid result row')
  raw=plain(cells[0]);car=plain(cells[2]);rider=re.search(r'/db/profile/\?id=(\d+)',cells[3]);rank=re.fullmatch(r'([1-9])着',raw)
  if not car.isdigit() or not rider or car in roster:raise ValueError('Invalid result identity')
  roster[car]=rider[1]
  if rank:ranks[car]=int(rank[1])
  elif raw in NONFINISH:statuses[car]=raw
  elif raw in REFUND:refunds[car]=raw
  else:raise ValueError('Unknown finish status '+repr(raw[:12]))
  if 'B' in plain(cells[7]):backs.append(int(car))
 expected_roster={c:p['rider_id'] for c,p in payload['input']['entry']['players'].items()}
 if roster!=expected_roster:raise ValueError('Rider roster changed')
 if refunds:
  detail='、'.join('車番'+c+REFUND_JA[v] for c,v in sorted(refunds.items()))
  return {'race_id':rid,'status':'excluded','reason_code':'refund_race_not_accounted','reason':detail+'のため返還車券が発生。1枚ごとの返還精算は未実装のため集計対象外',
          'roster':roster,'ranks':ranks,'statuses':{**statuses,**refunds},'source_url':url,'checked_at':now().isoformat()}
 payouts={}
 for row in re.findall(r'<tr\b[^>]*class="Tan3"[^>]*>(.*?)</tr>',html,re.S):
  combo=re.search(r'<td class="Result">(.*?)</td>',row,re.S);amount=re.search(r'<td class="Payout">(.*?)</td>',row,re.S)
  if not combo or not amount:raise ValueError('Invalid triple payout')
  key=re.sub(r'\s*', '',plain(combo[1])).replace('>','-');cash=plain(amount[1])
  if not re.fullmatch(r'[1-9]-[1-9]-[1-9]',key) or not re.fullmatch(r'[\d,]+円',cash) or len(set(key.split('-')))!=3:raise ValueError('Invalid triple payment')
  cars=key.split('-');rs=[ranks.get(c) for c in cars]  # DQ/DNF/refund cars have no numeric rank and can never be paid
  # Equal-rank permutations are legitimate for dead heats.
  if any(v is None for v in rs) or rs!=sorted(rs) or max(rs)>3:raise ValueError('Finish and payout disagree')
  payouts[key]=int(cash[:-1].replace(',',''))
 if not payouts:raise ValueError('Payout pending')
 return {'race_id':rid,'status':'final','roster':roster,'ranks':ranks,'statuses':statuses,'back':backs,'payouts':payouts,'source_url':url,'checked_at':now().isoformat()}

