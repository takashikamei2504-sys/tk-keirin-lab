"""LAB CROSS 213 v1. Frozen paper forecasts only. All times JST."""
import datetime as dt
import json
from pathlib import Path
from urllib.request import urlopen

JST = dt.timezone(dt.timedelta(hours=9))
FILE = Path('data/cross213.json')
A = {'213','214','231','312','314','413'}
MODES = ('A','B','AB','ABC')


def groups(r):
    lines = {}
    scores = {}
    for e in r['entries']:
        car = int(e['car_number'])
        rank = float(e.get('competition_score') or 0)
        pos = e.get('line_position')
        if not pos or not 0 < rank < 200 or e.get('is_absent'):
            return
        try:
            line, place = map(int,pos.split('-'))
        except (ValueError, AttributeError):
            return
        lines.setdefault(line,{})[place] = car
        scores[car] = rank
    if set(scores)!=set(range(1,8)) or sum(map(len,lines.values()))!=7:
        return
    if any(set(g)!=set(range(1,len(g)+1)) for g in lines.values()):
        return
    order = sorted(scores,key=lambda i:(-scores[i],i))
    return order, [list(map(g.get,sorted(g))) for g in lines.values()]


def picks(order, lines):
    main = next(g for g in lines if order[0] in g)
    if len(main)<2:
        return []
    out = []
    for g in lines:
        if len(g)<2 or g==main:
            continue
        cars = [g[0],main[1],main[0]]
        pat = ''.join(str(order.index(i)+1) for i in cars)
        a = pat in A
        b = pat[1]=='1' and pat[0] in '23'
        if a or b:
            out.append(dict(cars=cars,pat=pat,modes=list(('A','B','AB') if a and b else ('A',) if a else ('B',))))
    return out


def law(prev):
    return [(k-sum(prev[:2])-1)%7+1 for k in (6,7)]


def seven(r):
    return (r and not r.get('is_girls') and r.get('n_cars')==7 and len(r['entries'])==7
            and not any(e.get('is_absent') for e in r['entries']))


def result(r):
    if not seven(r) or len(r.get('result_combos') or [])>1 or any(len(a)>1 for a in r.get('result_places') or []):
        return
    top = r.get('result_top3') or []
    amount = r.get('payout_trifecta')
    if len(top)==len(set(top))==3 and set(top)<=set(range(1,8)) and isinstance(amount,int) and amount>0:
        return top,amount


def update(db, feed, now):
    date = feed['date']
    day = db['days'].setdefault(date,dict(rows={}))
    day['source'] = feed.get('generated_at')
    races = {(r['venue'],int(r['race_number'])):r for r in feed['races']}
    stamp = now.isoformat(timespec='seconds')
    for (venue,n),r in races.items():
        key = f'{venue}-{n}'
        row = day['rows'].get(key)
        if not row:
            if not seven(r) or any(e.get('class_rank') not in ('A1','A2') for e in r['entries']):
                continue
            row = day['rows'][key] = dict(venue=venue,n=n,status='waiting',tickets=[])
        if row['status'] in ('missed','excluded'):
            continue
        times = [r.get('close_time'),r.get('start_time')]
        valid = all(times)
        if valid:
            cutoff = min(times)
            row['close'] = min(row.get('close',cutoff),cutoff)
            valid = now < dt.datetime.fromisoformat(date+'T'+row['close']).replace(tzinfo=JST)
        settled = result(r)
        if not seven(r) or r.get('cancelled') or r.get('canceled'):
            row['status']='excluded'
            continue
        if r.get('result_top3') or r.get('result_combos') or r.get('payout_trifecta') or not valid:
            if not row.get('at'):
                if all(times) or settled:
                    row['status']='missed'
            elif settled:
                row.update(status='done',result=settled[0],pay=settled[1])
            elif len(r.get('result_combos') or [])>1 or any(len(a)>1 for a in r.get('result_places') or []):
                row['status']='excluded'
            elif row['status']!='done':
                row['status']='pending'
            continue
        if row['status']!='open' and row['status']!='waiting':
            continue
        card = groups(r)
        if not card:
            continue
        order,lines = card
        if 'at' not in row:
            row.update(at=stamp,order=order,lines=lines,tickets=picks(order,lines),status='open')
        if order!=row['order'] or lines!=row['lines']:
            row['changed']=True
            continue
        if 'prev' not in row and n>1:
            last = result(races.get((venue,n-1)))
            if last:
                nums = law(last[0])
                row.update(prev=last[0],law=nums,checked=stamp)
                for ticket in row['tickets']:
                    if 'AB' in ticket['modes'] and ticket['cars'][0] in nums:
                        ticket['modes'].append('ABC')
    db['updated']=stamp


def stats(db):
    rows = [r for day in db['days'].values() for r in day['rows'].values() if r['status']=='done']
    out = {}
    for mode in (*MODES,'ALL'):
        bets=hits=races=0
        pays=[]
        for r in rows:
            tickets=[t for t in r['tickets'] if mode=='ALL' or mode in t['modes']]
            races+=bool(tickets)
            bets+=len(tickets)
            if any(t['cars']==r['result'] for t in tickets):
                hits+=1
                pays.append(r['pay'])
        out[mode]=dict(races=races,bets=bets,hits=hits,total=sum(pays),maximum=max(pays,default=0))
    return out


def main():
    db=json.loads(FILE.read_text()) if FILE.exists() else dict(version=1,days={})
    today=dt.datetime.now(JST).date()
    dates=[today.isoformat()]+[d for d in db['days'] if d<today.isoformat() and any(
        r['status'] in ('open','pending','waiting') for r in db['days'][d]['rows'].values())
        and (today-dt.date.fromisoformat(d)).days<=7]
    ok=False
    for date in dates:
        try:
            with urlopen('https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'+date+'.json',timeout=20) as f:
                feed=json.load(f)
            if feed.get('date')!=date or not feed.get('races'):
                continue
            update(db,feed,dt.datetime.now(JST))
            ok=True
        except (OSError,ValueError) as err:
            print(date,err)
    if ok:
        db['stats']=stats(db)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_text(json.dumps(db,ensure_ascii=False,indent=1)+'\n')
        print(db['updated'],db['stats'])

if __name__=='__main__':
    main()
