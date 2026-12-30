"""Freeze public pre-close inputs for private CONDOR v1. All times JST."""
import datetime as dt
import re
import json
from pathlib import Path
from cross213 import JST, fetch

FILE = Path('data/condor-v1.json')


def lineup(r):
    size = r['n_cars']
    lines = {}
    for e in r['entries']:
        pos = e.get('line_position') or ''
        if e.get('seri_with') or not re.fullmatch('[1-9]-[1-9]', pos):
            return
        group, place = map(int, pos.split('-'))
        lines.setdefault(group, {})[place] = e['car_number']
    if any(sorted(g) != list(range(1,len(g)+1)) for g in lines.values()):
        return
    if sorted(v for g in lines.values() for v in g.values()) != list(range(1,size+1)):
        return
    return [list(map(g.get,sorted(g))) for _,g in sorted(lines.items())]


def capture_features(entries):
    # Public pre-close numeric inputs only. Do not backfill after the first freeze.
    out = {}
    for e in entries:
        score, style, rate, back = (e.get(k) for k in
            ('competition_score','running_style','win_rate','b_count'))
        if not (type(score) in (int,float) and 0 < score < 200 and
                type(rate) in (int,float) and 0 <= rate <= 100 and style in ('逃','両','追')):
            return None
        out[e['car_number']] = [score,style,rate,back if type(back)==int and back>=0 else None]
    return out


def record(db,feed,now):
    day = feed['date']
    rows = db['days'].setdefault(day,{})
    for r in feed['races']:
        key = f"{r['venue']}-{r['race_number']}"
        x = rows.get(key)
        if not x:
            if r.get('is_girls') or r.get('n_cars') not in (7,9):
                continue
            x = rows[key] = dict(v=r['venue'],n=r['race_number'],size=r['n_cars'],status='waiting')
        if x['status'] in ('done','excluded','missed'):
            continue
        combos = r.get('result_combos') or []
        places = r.get('result_places') or []
        if (r.get('cancelled') or r.get('canceled') or len(combos)>1 or
            any(len(a)>1 for a in places) or any(e.get('is_absent') for e in r['entries'])
            or r['n_cars']!=x['size'] or len(r['entries'])!=x['size']):
            x.update(status='excluded')
            continue
        top = r.get('result_top3') or []
        pay = r.get('payout_trifecta')
        if 'at' in x:
            if lineup(r) and x['lines'] != lineup(r):
                x['changed']=True
            if now.isoformat()[:16] < day+'T'+x['close']:
                continue
            x['status']='pending'
            if (len(top)==len(set(top))==3 and set(top)<=set(range(1,x['size']+1))
                and type(pay)==int and pay>0 and (not combos or
                (combos[0].get('combo')==top and combos[0].get('payout')==pay))
                and (not places or places[:3]==[[i] for i in top])):
                x.update(status='done',result=top,pay=pay)
            continue
        if top or pay or combos or places or day<now.date().isoformat():
            x.update(status='missed')
            continue
        times=[r.get(k) or '' for k in ('close_time','start_time')]
        if not all(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',t) for t in times):
            continue
        x['close']=min(times+[x.get('close','23:59')])
        if day!=now.date().isoformat() or now.strftime('%H:%M')>=x['close']:
            x.update(status='missed')
            continue
        lines=lineup(r)
        if lines:
            x.update(status='open',policy='v2.0',players=capture_features(r['entries']),lines=lines,label=r.get('race_name') or r.get('round_name') or '',at=now.isoformat(timespec='seconds'))


def main():
    db=json.loads(FILE.read_text()) if FILE.exists() else dict(version=1,days={})
    today=dt.datetime.now(JST).date()
    dates=[today.isoformat()]+[d for d,rows in db['days'].items()
        if 0<(today-dt.date.fromisoformat(d)).days<=7 and any(x['status'] in ('open','pending') for x in rows.values())]
    for date in dates:
        try:
            feed=json.loads(fetch('https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'+date+'.json'))
            if feed.get('date')!=date or not feed.get('races'):
                raise ValueError('No card')
        except (OSError,ValueError) as err:
            print('::warning::',date,err)
            continue
        record(db,feed,dt.datetime.now(JST))
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(db,ensure_ascii=False,separators=(',',':'))+'\n')


if __name__=='__main__':
    main()
