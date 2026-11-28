"""Independent paper comparison: all existing pairs compete with new pairs.

Teacher imitation scores are not win probabilities. No odds/EV claim or promotion.
"""
import argparse
import collections
import hashlib
import itertools
import json
from pathlib import Path
import numpy as np
from . import micro_forward as mf
from .teacher_pair_research import pair_features

POLICY={'id':'micro-competitive-v1','first_date':'2026-11-29',
        'max_additions':15,'max_per_pair':3,'yen_per_addition':100,
        'budget_yen':10000,'new_pair_pool':10,'minimum_score':0.0,
        'score':'teacher_pair_signal * teacher_third_signal; NOT win probability or EV',
        'minimum_days':28,'minimum_races':200,'automatic_promotion':False}
METHODS=('A_original','D_hybrid','F_competitive')
FOLDER=Path('data/mrt_research/micro_competitive')

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def protocol(root):
    return digest({'policy':POLICY,'source':mf.sha_bytes(Path(__file__)),
                   'baseline':mf.current_protocol(Path(root))})[:20]

def candidates(entry,model,original):
    cars=sorted(map(int,entry['roster']));bought={tuple(t['cars']) for t in original}
    existing={t[:2] for t in bought};pairs=list(itertools.permutations(cars,2))
    values=model['pair'].predict_proba(np.asarray([pair_features(entry,*p) for p in pairs],dtype=np.float32))[:,1]
    weights=dict(zip(pairs,map(float,values)))
    new=sorted((p for p in pairs if p not in existing),key=lambda p:(-weights[p],p))[:POLICY['new_pair_pool']]
    paths=sorted({(a,b,c) for a,b in existing|set(new) for c in cars if c not in (a,b)}-bought)
    if not paths:return []
    values=model['third'].predict_proba(np.asarray([mf.triple_features(entry,*p) for p in paths],dtype=np.float32))[:,1]
    result=[]
    for t,v in zip(paths,map(float,values)):
        w=weights[t[:2]];score=w*v
        if not np.isfinite(score) or not 0<=w<=1 or not 0<=v<=1:raise ValueError('invalid model signal')
        result.append({'cars':list(t),'yen':100,'origin':'third' if t[:2] in existing else 'pair',
                       'teacher_pair_signal':w,'teacher_third_signal':v,'selection_score':score})
    return sorted(result,key=lambda t:(-t['selection_score'],tuple(t['cars'])))

def select(original,pool):
    bought={tuple(t['cars']) for t in original};count=collections.Counter();selected=[]
    # One shared budget; neither kind has a reserved quota.
    capacity=min(POLICY['max_additions'],POLICY['budget_yen']//100-len(original))
    if capacity<0:raise ValueError('original points exceed capital')
    for t in sorted(pool,key=lambda t:(-t['selection_score'],tuple(t['cars']))):
        if len(selected)>=capacity:break
        key=tuple(t['cars']);pair=key[:2]
        if key in bought or count[pair]>=POLICY['max_per_pair']:continue
        if not np.isfinite(t['selection_score']):raise ValueError('nonfinite ranking')
        if t['selection_score']<=POLICY['minimum_score']:continue
        new=dict(t);new['yen']=100;selected.append(new);bought.add(key);count[pair]+=1
    # No rounding/reallocation when there is no new purchase.
    funded=mf._fund(original,selected,10000) if selected else [dict(t) for t in original]
    if sum(t['yen'] for t in funded)!=10000:raise ValueError('invalid budget')
    return funded,selected

def baseline_D_from_pool(original,pool):
    totals=collections.Counter()
    for t in original:totals[tuple(t['cars'][:2])]+=t['yen']
    primary=set(sorted(totals,key=lambda p:(-totals[p],p))[:3])
    def ranked(kind):
        seq=[t for t in pool if t['origin']==kind and (kind=='pair' or tuple(t['cars'][:2]) in primary)]
        seq.sort(key=lambda t:(-t['teacher_third_signal']*max(t['teacher_pair_signal'],0.001),tuple(t['cars'])))
        return [{'cars':t['cars'],'yen':100,'origin':kind,
                 'teacher_pair_signal':round(t['teacher_pair_signal'],8),
                 'teacher_third_signal':round(t['teacher_third_signal'],8)} for t in seq]
    variants,_=mf.make_variants(original,ranked('third'),ranked('pair'),0.15)
    return variants['D_hybrid']

def freeze_one(p,model,root,at=None,clock=None):
    at=at or mf.utcnow();entry,close=mf.validate_preclose(p,model,at)
    if entry['date']<POLICY['first_date'].replace('-',''):raise ValueError('pre-registration date')
    baseline=mf.freeze_one(p,model,at=at,clock=lambda:at)
    pool=candidates(entry,model,baseline['methods']['A_original'])
    funded,selected=select(baseline['methods']['A_original'],pool)
    finished=clock() if clock else mf.utcnow()
    if not at<=finished<close:raise ValueError('finished after close')
    return {'schema':'tk-micro-competitive/v1','policy':POLICY,'protocol_id':protocol(root),
            'generated_at':finished.isoformat(),'race_id':p['race_id'],'date':entry['date'],
            'sales_close_at':p['sales_close_at'],'roster':baseline['roster'],
            'source_sha256':baseline['source_sha256'],'baseline_protocol_id':baseline['protocol_id'],
            'model_sha256':p['model_sha256'],'training':model['meta'],
            'methods':{**{k:baseline['methods'][k] for k in ('A_original','D_hybrid')},'F_competitive':funded},
            'candidate_pool':pool,'selected':selected,
            'selected_by_origin':dict(collections.Counter(t['origin'] for t in selected)),
            'candidate_pool_sha256':digest(pool),'pre_race':True,'frozen':True,
            'automatic_promotion':False,'bets_placed':False,'real_time_odds':False}

def freeze_day(root,model,date):
    root=Path(root);today=mf.utcnow().astimezone(mf.JST).date().isoformat()
    if date!=today or date<POLICY['first_date']:raise ValueError('current registered day required')
    out={'date':date,'frozen':0,'already':0,'closed':0,'rejected':[]}
    for folder,row in mf._snapshots(root,date):
        rid=row['race_id'];target=root/FOLDER/'snapshots'/(rid+'.json')
        if target.exists():out['already']+=1;continue
        try:
            name=row['file']
            if Path(name).name!=name or not name.startswith(rid+'-') or not name.endswith('.json'):raise ValueError('invalid filename')
            p=json.loads((folder/name).read_text())
            if p['race_id']!=rid or p.get('identity_sha256')!=row.get('identity_sha256'):raise ValueError('manifest identity mismatch')
            if mf.utcnow()>=mf.iso(p['sales_close_at']):out['closed']+=1;continue
            mf._dump_immutable(target,freeze_one(p,model,root));out['frozen']+=1
        except (ValueError,KeyError,TypeError,OSError) as e:out['rejected'].append({'race_id':rid,'reason':str(e)})
    return out

def score(tickets,payouts):
    s=sum(t['yen'] for t in tickets);p=mf.accounting(tickets,payouts)
    return {'stake':s,'payout':p,'net':p-s,'hit':int(p>0),'gami':int(0<p<s),'points':len(tickets)}

def summarize(rows):
    out={}
    for method in METHODS:
        vals=[r[method] for r in rows];v={k:sum(r[k] for r in vals) for k in ('stake','payout','net','hit','gami','points')}
        v['roi']=100*v['payout']/v['stake'] if v['stake'] else None;out[method]=v
    return out

def evaluate(root):
    root=Path(root);results=mf._result_map(root);groups=collections.defaultdict(list);excluded=[]
    for f in sorted((root/FOLDER/'snapshots').glob('*.json')):
        try:
            s=json.loads(f.read_text());rid=s['race_id'];r=results.get(rid)
            if r is None:excluded.append({'race_id':rid,'reason':'result_not_final'});continue
            if s.get('policy')!=POLICY:raise ValueError('policy mismatch')
            if (s.get('schema')!='tk-micro-competitive/v1' or not s.get('frozen') or not s.get('pre_race') or
                s['date']<POLICY['first_date'].replace('-','') or s['date']!=rid[:8] or f.stem!=rid or
                mf.iso(s['generated_at'])>=mf.iso(s['sales_close_at']) or s['roster']!=r['roster'] or not r.get('payouts')):raise ValueError('invalid identity or timing')
            # Verify against the exact MRT source file, never a later revision.
            sources=[]
            for p in (root/'data/mrt'/f"{rid[:4]}-{rid[4:6]}-{rid[6:8]}").glob(rid+'-*.json'):
                q=json.loads(p.read_text())
                if digest(q)==s['source_sha256']:sources.append(q)
            if len(sources)!=1:raise ValueError('exact baseline source unavailable')
            q=sources[0]
            if mf.iso(q['generated_at'])>mf.iso(s['generated_at']):raise ValueError('source from future')
            if q['automatic']['tickets']!=s['methods']['A_original']:raise ValueError('A source mismatch')
            if s['candidate_pool_sha256']!=digest(s['candidate_pool']):raise ValueError('pool hash mismatch')
            if baseline_D_from_pool(s['methods']['A_original'],s['candidate_pool'])!=s['methods']['D_hybrid']:raise ValueError('D baseline mismatch')
            funded,selected=select(s['methods']['A_original'],s['candidate_pool'])
            if funded!=s['methods']['F_competitive'] or selected!=s['selected']:raise ValueError('allocation mismatch')
            for ts in s['methods'].values():
                if sum(t['yen'] for t in ts)!=10000 or len({tuple(t['cars']) for t in ts})!=len(ts) or any(t['yen']<100 or t['yen']%100 for t in ts):raise ValueError('invalid tickets')
            row={'race_id':rid,'date':s['date'],'max_pay100':max(r['payouts'].values()),**{m:score(s['methods'][m],r['payouts']) for m in METHODS},
                 'added':score(s['selected'],r['payouts']),
                 'added_by_origin':{kind:score([t for t in s['selected'] if t['origin']==kind],r['payouts']) for kind in ('third','pair')},'selected_by_origin':s['selected_by_origin']}
            groups[(s['protocol_id'],s['baseline_protocol_id'],s['model_sha256'])].append(row)
        except (ValueError,KeyError,TypeError,OSError) as e:excluded.append({'race_id':f.stem,'reason':str(e)})
    cohorts={}
    for group,rows in groups.items():
        dates=sorted({r['date'] for r in rows});ordered=sorted(rows,key=lambda r:(-r['max_pay100'],r['race_id']))
        cohorts['/'.join(group)]={'races':len(rows),'evaluated_days':len(dates),'summary':summarize(rows),
            'additions':{kind:{k:sum(r['added_by_origin'][kind][k] for r in rows) for k in ('stake','payout','net','hit','points')} for kind in ('third','pair')},
            'daily':{d:summarize([r for r in rows if r['date']==d]) for d in dates},
            'high_payout_exclusions':{str(n):summarize(ordered[n:]) for n in (1,3,5)},
            'eligible_for_human_review':len(rows)>=200 and len(dates)>=28,'rows':rows}
    return {'policy':POLICY,'checked_at':mf.utcnow().isoformat(),'historical_replay_included':False,
            'automatic_promotion':False,'cohorts':cohorts,'excluded':excluded}

def write_report(root,result):
    dest=Path(root)/FOLDER;dest.mkdir(parents=True,exist_ok=True)
    (dest/'latest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    lines=['# MICRO F：全既存ペアと新規ペアの競争選択','',
           '各100円・追加最大15点・同一ペア最大3点。既存/新規の予約枠なし。1R合計1万円。',
           '順位は教師模倣スコア。勝率・期待値ではありません。オッズは未使用。',
           '2026-11-29以降に事前保存した案だけ評価。28評価日・200Rは人による確認の目安。自動採用なし。',
           '',f"更新：{result['checked_at']}",'']
    if not result['cohorts']:lines+=['事前記録と確定結果の蓄積待ちです。']
    for name,c in result['cohorts'].items():
        lines += [f"## {name}",f"{c['evaluated_days']}日・{c['races']}R",'', '| 案 | 投資 | 払戻 | 回収率 | 的中 | ガミ |','|---|---:|---:|---:|---:|---:|']
        for m,v in c['summary'].items():lines+=[f"| {m} | {v['stake']} | {v['payout']} | {v['roi']:.1f}% | {v['hit']} | {v['gami']} |"]
    lines+=['',f"未確定・除外：{len(result['excluded'])}件。詳細はlatest.json。"]
    (dest/'REPORT.md').write_text('\n'.join(lines)+'\n')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',default=str(Path(__file__).resolve().parents[1]));parser.add_argument('--mode',choices=['freeze','evaluate'],required=True);args=parser.parse_args();root=Path(args.root)
    if args.mode=='freeze':
        date=mf.utcnow().astimezone(mf.JST).date().isoformat();out=freeze_day(root,mf.train(root),date)
        dest=root/FOLDER;dest.mkdir(parents=True,exist_ok=True);(dest/'freeze_status.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps(out,ensure_ascii=False))
    else:write_report(root,evaluate(root))

if __name__=='__main__':main()
