"""LAB CROSS 213 v1. Frozen paper forecasts only. All times JST."""
import datetime as dt
import json
import re
import os
from urllib.request import Request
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
        if row["status"] in ("missed","excluded"):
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
                row.update(status="done",result=settled[0],pay=settled[1],via=r.get("via","日別配信"))
                row.setdefault("evaluated",stamp)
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


def payouts(html, date):
    """Read only dated, single-combination trifectas. Reject other tables."""
    expected=dt.date.fromisoformat(date).strftime('%Y年%m月%d日')
    if not re.search(expected+r'\s*払戻金一覧',html):
        raise ValueError('Unexpected payout date')
    section=re.search(r'<h3[^>]*>\s*3連単\s*</h3>(.*?)(?:<h3|$)',html,re.S)
    if not section:
        raise ValueError('No trifecta section')
    out={}
    for venue,body in re.findall(r'<span class="velodrome">([^<]+)競輪</span>.*?<table[^>]*>(.*?)</table>',section[1],re.S):
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>',body,re.S):
            cells={k:re.sub(r'\s+','',re.sub('<[^>]*>','',v)) for k,v in
                   re.findall(r'<td class="(race|order|refund)"[^>]*>(.*?)</td>',tr,re.S)}
            if not re.fullmatch(r'\d{1,2}R',cells.get('race','')):
                continue
            code=cells.get('order','')
            pay=cells.get('refund','').replace(',','').rstrip('円')
            if re.fullmatch('[1-7]-[1-7]-[1-7]',code) and pay.isdigit() and int(pay)>0:
                cars=list(map(int,code.split('-')))
                if len(set(cars))==3:
                    out[venue.strip(),int(cells['race'][:-1])]=(cars,int(pay))
    return out


def supplement(feed,confirmed,now):
    for r in feed['races']:
        key=(r['venue'],int(r['race_number']))
        if key not in confirmed or not seven(r) or result(r):
            continue
        if r.get('result_combos') or r.get('cancelled') or r.get('canceled'):
            continue
        if not r.get('start_time') or now.strftime('%Y-%m-%dT%H:%M')<=feed['date']+'T'+r['start_time']:
            continue
        top,pay=confirmed[key]
        if r.get('result_top3') and r['result_top3']!=top:
            continue
        r.update(result_top3=top,payout_trifecta=pay,via='Kドリームス')


def recalc(db):
    for day in db['days'].values():
        day['stats']=stats({'days':{'day':day}})
    db['stats']=stats(db)


def fetch(url):
    req=Request(url,headers={'User-Agent':'TK-Keirin-Lab-Cross213/1.1','Cache-Control':'no-cache'})
    with urlopen(req,timeout=15) as f:
        return f.read().decode('utf-8-sig')


def main():
    db=json.loads(FILE.read_text()) if FILE.exists() else dict(version=1,days={})
    now=dt.datetime.now(JST)
    today=now.date()
    # Fallback events can arrive in bursts. Only the scheduled job runs overnight.
    if os.getenv('GITHUB_EVENT_NAME')=='workflow_run':
        if now.hour<6 or (db.get('updated') and (now-dt.datetime.fromisoformat(db['updated'])).total_seconds()<240):
            return
    dates=[today.isoformat()]+[d for d in db['days'] if d<today.isoformat() and (
        (today-dt.date.fromisoformat(d)).days==1 and now.hour in (0,6) or
        (today-dt.date.fromisoformat(d)).days<=7 and any(
            r['status'] in ('pending','open') and r['tickets'] for r in db['days'][d]['rows'].values()))]
    for date in dates:
        day=db['days'].setdefault(date,dict(rows={}))
        if date==today.isoformat():
            db['attempt']=now.isoformat(timespec='seconds')
        try:
            feed=json.loads(fetch('https://raw.githubusercontent.com/kurinaka12-afk/keirin-app-data/main/'+date+'.json'))
            if feed.get('date')!=date or not feed.get('races'):
                raise ValueError('Card unavailable')
        except (OSError,ValueError) as err:
            print('::warning::',date,err)
            day['notice']='出走表の配信待ち・再取得予定'
            continue
        day.pop('notice',None)
        if any(seven(r) and not result(r) and r.get('start_time') and
               date+'T'+r['start_time']<now.strftime('%Y-%m-%dT%H:%M') for r in feed['races']):
            try:
                url='https://keirin.kdreams.jp/harailist/'+date.replace('-','/')+'/'
                confirmed=payouts(fetch(url),date)
                supplement(feed,confirmed,dt.datetime.now(JST))
                day['payoutCheck']=now.isoformat(timespec='seconds')
            except (OSError,ValueError) as err:
                print('::warning::',date,err)
                day['notice']='補助払戻の取得待ち。日別配信で照合中'
        update(db,feed,dt.datetime.now(JST))
    recalc(db)
    db.setdefault('updated',db['attempt'])
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(db,ensure_ascii=False,indent=1)+'\n')
    print(db['updated'],db['stats'])

if __name__=='__main__':
    main()
