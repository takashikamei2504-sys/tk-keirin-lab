"""Type G independent paper plan; stdlib only, no purchases or promotion."""
from collections import Counter,defaultdict
from datetime import timedelta
from decimal import Decimal,ROUND_CEILING
from hashlib import sha256
from pathlib import Path
import argparse
import inspect
from . import odds
from .allocation_audit import allocate

POLICY={'id':'micro-type-G-v1','first_date':'2026-11-29','base_cap_yen':3000,
        'max_additions':4,'addition_yen':100,'odds_haircut':'0.80','minimum_return_ratio':'1.10',
        'decision_minutes_before_close':10,'minimum_days':28,'minimum_races':200,
        'automatic_promotion':False,'paper_only':True,'cross_selected_filter':False}
METHODS=('A_odds','G_base','G')

def key(t):return '-'.join(map(str,t['cars']))
def protected(t,q):return int(Decimal(int(Decimal(str(q['odds'][key(t)]))*t['yen']))*Decimal(POLICY['odds_haircut']))
def target(stake):return int((Decimal(stake)*Decimal(POLICY['minimum_return_ratio'])).to_integral_value(rounding=ROUND_CEILING))
def safe(ts,q):return all(protected(t,q)>=target(sum(z['yen'] for z in ts)) for t in ts)
def prune(ts,q):
    ts=ts[:]
    while ts and not safe(ts,q):ts.pop(min(range(len(ts)),key=lambda i:(protected(ts[i],q),-i)))
    return ts

def protocol():
    return odds.digest({'policy':POLICY,'module':sha256(Path(__file__).read_bytes()).hexdigest(),
        'allocation':inspect.getsource(allocate),'A_plan':inspect.getsource(odds.plan),'quote_guard':inspect.getsource(odds.quote_ready)})[:20]

def cross_path(day,venue,race_no):
    identity=f'{day}:{venue}:{int(race_no)}'
    return Path('data/crossline_expanded')/day/(sha256(identity.encode()).hexdigest()+'.json')

def verify_cross(c,s,at):
    if c.get('schema')!='tk-crossline-expanded-shadow/v1' or c.get('version')!='crossline-expanded-shadow-v1-20261119':raise ValueError('G_cross_version')
    if len(s['roster'])!=7 or c['date'].replace('-','')!=s['race_id'][:8] or int(c['race_no'])!=int(s['race_id'][-2:]):raise ValueError('G_cross_race')
    if c['race_id']!=f"{c['date']}:{c['venue']}:{c['race_no']}":raise ValueError('G_cross_identity')
    identity={str(t[0]):str(t[1]) for t in c['identity']}
    if len(c['identity'])!=7 or identity!=s['roster']:raise ValueError('G_cross_roster')
    saved=odds.stamp(c['saved_at']);close=odds.stamp(s['sales_close_at'])
    if not odds.stamp(c['source_generated_at'])<=saved<=at<close:raise ValueError('G_cross_time')
    if odds.stamp(c['cutoff'])!=odds.stamp(s['start_at']):raise ValueError('G_cross_start')
    b=c['baseline']
    if b['race_id']!=c['race_id'] or b['identity']!=c['identity'] or b['lineup']!=c['lineup'] or b['forecast']['candidate4']!=c['variants']['4']:raise ValueError('G_cross_baseline')
    if not odds.stamp(b['source_generated_at'])<=odds.stamp(b['saved_at'])<=saved:raise ValueError('G_cross_baseline_time')
    for n in (4,6,8,10):
        ts=c['variants'][str(n)]
        if len(ts)!=n or len(set(ts))!=n or ts!=c['variants']['10'][:n]:raise ValueError('G_cross_candidates')
        for t in ts:
            cars=t.split('-')
            if len(cars)!=3 or len(set(cars))!=3 or not set(cars)<=set(s['roster']):raise ValueError('G_cross_ticket')

def plan(q,s,c,at):
    odds.quote_ready(q,s,at)
    day=s['race_id'][:4]+'-'+s['race_id'][4:6]+'-'+s['race_id'][6:8]
    if day<POLICY['first_date']:raise ValueError('G_before_registration')
    verify_cross(c,s,at)
    a=odds.plan(q,s,at,method='A_original')['tickets']
    simple=lambda ts:[{'cars':t['cars'],'yen':t['yen']} for t in ts]
    a=simple(a);budget=min(POLICY['base_cap_yen'],sum(t['yen'] for t in a))
    base=prune(allocate(a,budget,[t['yen'] for t in a]),q) if a else []
    bought={key(t) for t in s['methods']['A_original']}
    candidates=[{'cars':list(map(int,k.split('-'))),'yen':100} for k in c['variants']['10'] if k not in bought]
    kept=base[:];selected=[];decisions=[]
    for t in candidates:
        reason='base_skip' if not base else 'addition_cap' if len(selected)>=4 else None
        if reason is None:
            if safe(kept+[t],q):kept.append(t);selected.append(t);reason='selected'
            else:reason='portfolio_coverage'
        decisions.append({'ticket':key(t),'odds':q['odds'][key(t)],'protected_return_yen':protected(t,q),'decision':reason})
    assert safe(kept,q) and sum(t['yen'] for t in kept)<=3400
    return {'schema':'tk-micro-type-G-plan/v1','policy':POLICY,'protocol_id':protocol(),
        'race_id':s['race_id'],'identity_sha256':s['identity_sha256'],'micro_protocol_id':s['protocol_id'],
        'model_sha256':s['model_sha256'],'quote_sha256':odds.digest(q),'micro_sha256':odds.digest(s),
        'cross_sha256':odds.digest(c),'cross_snapshot':c,'cross_eligible':c['baseline']['forecast']['eligible'],
        'generated_at':at.isoformat(),'sales_close_at':s['sales_close_at'],
        'methods':{'A_odds':a,'G_base':base,'G':kept},'tickets':kept,'added_tickets':selected,
        'candidate_decisions':decisions,'stake_yen':sum(t['yen'] for t in kept),
        'safety':{'paper_only':True,'automatic_promotion':False,'bets_placed':False,'expected_value_estimated':False}}

def score(ts,pay):
    s=sum(t['yen'] for t in ts);p=sum(pay.get(key(t),0)*t['yen']//100 for t in ts)
    return {'stake':s,'payout':p,'net':p-s,'hit':int(p>0),'gami':int(0<p<s),'bought':int(s>0)}
def summary(rows):
    out={}
    for m in METHODS:
        d={k:sum(r[m][k] for r in rows) for k in ('stake','payout','net','hit','gami','bought')}
        d['roi']=100*d['payout']/d['stake'] if d['stake'] else None;out[m]=d
    return out

def evaluate(root):
    root=Path(root);folder=root/'data/mrt_odds';results={};qmap={}
    for f in (root/'data/mrt').glob('*/results.json'):
        for r in odds.read(f).get('results',[]):
            if r.get('status')=='final':results[r['race_id']]=r
    for f in (folder/'snapshots').glob('*/*/*.json'):
        q=odds.read(f);qmap[odds.digest(q)]=q
    candidates=defaultdict(list);excluded=[];registered=0
    for f in sorted((folder/'plans_G').glob('*/*/*.json')):
        try:
            p=odds.read(f);registered+=1;rid=p['race_id'];at=odds.stamp(p['generated_at'])
            s=odds.read(root/'data/mrt_research/micro_forward/snapshots'/(rid+'.json'));q=qmap[p['quote_sha256']]
            cut=odds.stamp(s['sales_close_at'])-timedelta(minutes=10)
            if at>cut:raise ValueError('after_fixed_decision_time')
            odds.quote_ready(q,s,cut)
            reproduced=plan(q,s,p['cross_snapshot'],at)
            # Each registered source version is kept in a separate trial.
            a={k:v for k,v in p.items() if k!='protocol_id'};b={k:v for k,v in reproduced.items() if k!='protocol_id'}
            if a!=b:raise ValueError('G_plan_not_reproducible')
            if len(p['protocol_id'])!=20 or any(c not in '0123456789abcdef' for c in p['protocol_id']):raise ValueError('G_protocol')
            candidates[rid].append((p,s))
        except (ValueError,KeyError,TypeError,OSError) as e:excluded.append({'file':str(f.relative_to(root)),'reason':str(e)})
    groups=defaultdict(list)
    for rid,items in candidates.items():
        p,s=max(items,key=lambda v:v[0]['generated_at']);r=results.get(rid)
        if r is None:excluded.append({'race_id':rid,'reason':'result_not_final'});continue
        if r.get('roster')!=s['roster'] or not r.get('payouts'):excluded.append({'race_id':rid,'reason':'result_identity'});continue
        row={'race_id':rid,'date':rid[:8],'saved_plan_sha256':odds.digest(p),'cross_eligible':p['cross_eligible'],
             'max_pay100':max(r['payouts'].values()),'added':score(p['added_tickets'],r['payouts']),
             **{m:score(p['methods'][m],r['payouts']) for m in METHODS}}
        groups[(p['protocol_id'],p['micro_protocol_id'],p['model_sha256'])].append(row)
    trials={}
    for group,rs in groups.items():
        days=sorted({r['date'] for r in rs});ordered=sorted(rs,key=lambda r:(-r['max_pay100'],r['race_id']))
        trials['/'.join(group)]={'evaluated_races':len(rs),'distinct_evaluated_days':len(days),
            'eligible_for_human_review':len(rs)>=200 and len(days)>=28,'summary':summary(rs),
            'by_date':{d:summary([r for r in rs if r['date']==d]) for d in days},
            'cross_selection':{str(v):summary([r for r in rs if r['cross_eligible']==v]) for v in (True,False)},
            'high_payout_exclusions':{str(n):summary(ordered[n:]) for n in (1,3,5)},'rows':rs}
    eligible=set()
    for f in (root/'data/mrt_research/micro_forward/snapshots').glob('*.json'):
        s=odds.read(f);rid=s.get('race_id','');day=rid[:4]+'-'+rid[4:6]+'-'+rid[6:8]
        if day>=POLICY['first_date'] and len(s.get('roster',{}))==7 and rid in results and results[rid].get('roster')==s['roster']:eligible.add(rid)
    evaluated={r['race_id'] for rs in groups.values() for r in rs}
    return {'schema':'tk-micro-type-G-evaluation/v1','checked_at':odds.now().isoformat(),'policy':POLICY,
            'state':'evaluated' if trials else 'awaiting_eligible_final_results','registered_plans':registered,
            'historical_replay_included':False,'automatic_promotion':False,'trials':trials,
            'uncovered_final_7car_MICRO':sorted(eligible-evaluated),'excluded':excluded}

def markdown(report):
    lines=['# タイプG：MICRO減額＋別線補完（検証専用）','',
           'A＋オッズを3千円以下へ減額し再選別。別線10点の未購入目を各100円・最大4点追加。最大3,400円。',
           'オッズ20%下落・総投資110%回収条件を全保有目で確認。別線の見送り候補も対象。確定払戻の保証・期待値推定ではありません。',
           '2026-11-29から事前保存。締切10分前の最新有効案だけ評価。28評価日・200Rはレビューの目安、自動採用なし。',
           '',f"更新：{report['checked_at']}",f"事前保存：{report['registered_plans']}件",'']
    if not report['trials']:lines+=['事前保存と確定結果の蓄積待ちです。']
    for cohort,t in report['trials'].items():
        lines += ['## '+cohort[:20],f"{t['distinct_evaluated_days']}日・{t['evaluated_races']}R",'', '| 案 | 投資 | 払戻 | 収支 | 回収率 | 的中 | ガミ |','|---|---:|---:|---:|---:|---:|---:|']
        for m,v in t['summary'].items():
            roi='—' if v['roi'] is None else f"{v['roi']:.1f}%"
            lines+=[f"| {m} | {v['stake']:,} | {v['payout']:,} | {v['net']:+,} | {roi} | {v['hit']} | {v['gami']} |"]
    lines+=['',f"未確定・除外記録：{len(report['excluded'])}件。確定済み7車MICROでG比較未収録：{len(report['uncovered_final_7car_MICRO'])}R。対象外級班も含む監査用上限。",'日別・別線選抜別・高配当除外・追加点単独の明細はlatest.json。']
    return '\n'.join(lines)+'\n'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=odds.ROOT);args=parser.parse_args()
    r=evaluate(args.root);folder=args.root/'data/mrt_odds/G_evaluation';odds.write(folder/'latest.json',r);(folder/'REPORT.md').write_text(markdown(r));print({'G_state':r['state'],'plans':r['registered_plans']})
if __name__=='__main__':main()
