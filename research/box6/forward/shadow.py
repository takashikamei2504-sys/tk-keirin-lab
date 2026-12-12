"""Prospective, paper-only LAB BOX6 paired ledger. All timestamps use JST."""
import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

JST = timezone(timedelta(hours=9))
SOURCE = 'https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'
MODELS = ('2-459-17', '1478-47-5')
MEN = {'SS', 'S1', 'S2', 'A1', 'A2', 'A3'}


def tickets(model):
    result = sorted({p for p in product(*(map(int, s) for s in model.split('-'))) if len(set(p)) == 3})
    assert len(result) == 6
    return [list(p) for p in result]


def roster(r):
    entries = r.get('entries') or []
    if r.get('is_girls') is not False or r.get('n_cars') != 9 or len(entries) != 9:
        return None
    if any(e.get('class_rank') not in MEN or e.get('is_absent') is not False for e in entries):
        return None
    members = sorted((e['car_number'], str(e.get('rider_id') or '')) for e in entries)
    if [n for n, _ in members] != list(range(1, 10)) or any(not v.isdigit() for _, v in members) or len({v for _,v in members}) != 9:
        return None
    return [list(pair) for pair in members]


def capture(r, day, observed, generated, digest):
    rid = str(r.get('race_id', ''))
    if not re.fullmatch(day.replace('-', '') + r'\d{4}', rid) or int(rid[-2:]) != r.get('race_number'):
        return None
    members = roster(r)
    if not members or any(r.get(k) for k in ('result_top3','result_places','result_combos','payout_trifecta','payouts')):
        return None
    if not all(re.fullmatch(r'\d{2}:\d{2}', str(r.get(k,''))) for k in ('start_time','close_time')):
        return None
    start, close = [datetime.fromisoformat(f"{day}T{r[k]}:00+09:00") for k in ('start_time','close_time')]
    if not generated <= observed < close <= start:
        return None
    return dict(id=rid, day=day, venue=r['venue'], race=r['race_number'], roster=members,
                observed=observed.isoformat(), generated=generated.isoformat(), cutoff=close.isoformat(),
                start=start.isoformat(), feed_sha256=digest, version=1, yen_per_ticket=100,
                picks={m:tickets(m) for m in MODELS})


def settle(r, fixed, observed, generated):
    if observed < datetime.fromisoformat(fixed['start']) or generated < datetime.fromisoformat(fixed['start']):
        return None, '発走・結果更新待ち'
    if roster(r) != fixed['roster']:
        return None, '要確認（出走変更・返還）'
    payouts = (r.get('payouts') or {}).get('trifecta') or []
    if not payouts:
        return None, '確定払戻待ち'
    places = r.get('result_places') or []
    if len(payouts)!=1 or len(places)<3 or any(len(p)!=1 for p in places[:3]):
        return None, '要確認（同着・特殊払戻・着順不足）'
    combo = [p[0] for p in places[:3]]
    yen = payouts[0].get('payout')
    if (len(set(combo))!=3 or not set(combo)<=set(range(1,10)) or combo!=payouts[0].get('combo')
        or combo!=r.get('result_top3') or type(yen) is not int or yen<100 or yen%10 or yen!=r.get('payout_trifecta')):
        return None, '要確認（着順・払戻不一致）'
    return dict(combo=combo, yen=yen, returns={m:yen if combo in picks else 0 for m,picks in fixed['picks'].items()}), '確定'


def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(data)
    tmp.replace(path)


def apply(ledger, feed, observed, digest):
    day=ledger['day']
    if feed.get('date')!=day:
        raise ValueError('feed date mismatch')
    generated=datetime.fromisoformat(feed['generated_at'])
    if generated.tzinfo is None or generated>observed:
        raise ValueError('invalid source timestamp')
    rows=feed['races']
    ids=[str(r['race_id']) for r in rows]
    if len(set(ids))!=len(ids):
        raise ValueError('duplicate race IDs')
    for rid,r in zip(ids,rows):
        record=ledger['races'].get(rid)
        if record is None:
            if day!=observed.date().isoformat():continue
            fixed=capture(r,day,observed,generated,digest)
            if not fixed:continue
            record=ledger['races'][rid]={'fixed':fixed,'status':'発走・結果更新待ち','history':[]}
        result,status=settle(r,record['fixed'],observed,generated)
        history=record['history']
        if generated < datetime.fromisoformat(record.get('status_generated',record['fixed']['generated'])):
            continue
        if result and (not history or result!=history[-1]['result']):
            history.append(dict(observed=observed.isoformat(),generated=generated.isoformat(),
                                feed_sha256=digest,result=result))
        if record['status'] != status or (result and history[-1]['generated']==generated.isoformat()):
            record['status_generated']=generated.isoformat()
        record['status']=status
    return ledger


def render(ledgers):
    records=sorted((r for d in ledgers for r in d['races'].values()),key=lambda r:(r['fixed']['start'],r['fixed']['id']))
    closed=[r for r in records if r['status']=='確定' and r['history']]
    out=['# LAB BOX6｜男子9車 シャドウ成績','','実購入なし。全対象で2候補を同時に締切前固定。各候補6点×100円。', '',
         f'固定 {len(records):,}R ／ 確定 {len(closed):,}R ／ 未精算 {len(records)-len(closed):,}R',
         f'中間確認 500R・評価 1,000R（確定件数基準）。本番採用は手動承認。','',
         '|候補|的中|的中率|仮想購入額|払戻|収支|回収率|最高除外|最大DD|','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for model in MODELS:
        pays=[r['history'][-1]['result']['returns'][model] for r in closed]
        cost=len(pays)*600
        balance=peak=dd=0
        for pay in pays:
            balance+=pay-600;peak=max(peak,balance);dd=max(dd,peak-balance)
        hit=sum(p>0 for p in pays)
        def percent(a,b):return f'{100*a/b:.2f}%' if b else '—'
        out.append(f'|{model}|{hit}|{percent(hit,len(pays))}|{cost:,}円|{sum(pays):,}円|{balance:+,}円|{percent(sum(pays),cost)}|{percent(sum(pays)-max(pays,default=0),cost)}|{dd:,}円|')
    out+=['','購入額は精算可能なレースのみ集計。最大DDは発走時刻順。未精算には要確認の特殊払戻・返還を含む。','','## 最新の固定記録','','|開催日・場|R|固定時刻 JST|状態|本命払戻|比較払戻|','|---|---:|---|---|---:|---:|']
    for rec in records[::-1][:100]:
        f=rec['fixed']; result=rec['history'][-1]['result'] if rec['history'] and rec['status']=='確定' else None
        pay=[str(result['returns'][m])+'円' if result else '—' for m in MODELS]
        out.append(f"|{f['day']} {f['venue']}|{f['race']}|{f['observed'][11:19]}|{rec['status']}|{pay[0]}|{pay[1]}|")
    out+=['','## 固定する6点','']
    for m in MODELS:
        out.append(f"- **{m}**　"+'、'.join('-'.join(map(str,p)) for p in tickets(m)))
    return '\n'.join(out)+'\n'


def run(root):
    today=datetime.now(JST).date()
    files={p.stem:p for p in (root/'days').glob('*.json')}
    ledgers={d:json.loads(p.read_text()) for d,p in files.items()}
    pending={d for d,ledger in ledgers.items() if any(r['status']!='確定' for r in ledger['races'].values())}
    dates=pending | {d for d in ledgers if (today-date.fromisoformat(d)).days<=3} | {today.isoformat()}
    failures=[]
    for day in sorted(dates,reverse=True):
        try:
            with urlopen(Request(SOURCE+day+'.json',headers={'User-Agent':'TK-LAB-BOX6-shadow/1'}),timeout=25) as response:
                raw=response.read()
            observed=datetime.now(JST)
            ledger=ledgers.get(day,{'day':day,'races':{}})
            apply(ledger,json.loads(raw),observed,sha256(raw).hexdigest())
            if ledger['races']:
                ledgers[day]=ledger
                write(root/'days'/(day+'.json'),json.dumps(ledger,ensure_ascii=False,indent=2)+'\n')
        except (OSError,ValueError,KeyError) as err:
            failures.append(f'{day}: {err}')
    write(root/'README.md',render(ledgers.values()))
    if failures:raise RuntimeError('; '.join(failures))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('ledger',type=Path)
    run(parser.parse_args().ledger)
