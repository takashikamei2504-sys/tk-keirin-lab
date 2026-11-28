"""Evaluate registered, pre-close saved A-odds plans on a common frozen cohort.

Historical counterfactual replays are never admitted to this forward report.
No fitting, betting, automatic adoption or outcome-based rule selection.
"""
import argparse
import re
from collections import defaultdict, Counter
from datetime import timedelta
from pathlib import Path

from . import odds

METHODS=('A_original','A_odds','D_hybrid','D_odds')


def score(tickets,payouts):
    stake=sum(t['yen'] for t in tickets)
    paid=sum(payouts.get('-'.join(map(str,t['cars'])),0)*t['yen']//100 for t in tickets)
    return {'stake_yen':stake,'payout_yen':paid,'net_yen':paid-stake,
            'hit':paid>0,'gami':0<paid<stake,'profit':paid>stake}


def summary(rows):
    out={}
    for method in METHODS:
        values=[r[method] for r in rows]
        stake=sum(r['stake_yen'] for r in values);paid=sum(r['payout_yen'] for r in values)
        bought=sum(r['stake_yen']>0 for r in values);hits=sum(r['hit'] for r in values)
        out[method]={'eligible_races':len(rows),'purchased_races':bought,'skipped_races':len(rows)-bought,
            'stake_yen':stake,'payout_yen':paid,'net_yen':paid-stake,'hit_races':hits,
            'hit_rate_percent':round(100*hits/bought,3) if bought else None,
            'roi_percent':round(100*paid/stake,3) if stake else None,
            'gami_races':sum(r['gami'] for r in values),'profit_races':sum(r['profit'] for r in values)}
    return out


def evaluate(root=odds.ROOT):
    root=Path(root);folder=root/'data/mrt_odds';results={}
    for file in sorted((root/'data/mrt').glob('*/results.json')):
        for r in odds.read(file).get('results',[]):
            if r.get('status')=='final':results[r['race_id']]=r
    quotes={};saved_d={}
    for file in (folder/'snapshots').glob('*/*/*.json'):
        q=odds.read(file);quotes[odds.digest(q)]=q
    for file in (folder/'plans').glob('*/*/*.json'):
        p=odds.read(file);saved_d[(p['quote_sha256'],p['generated_at'])]=p
    eligible_final=set()
    for file in (root/'data/mrt_research/micro_forward/snapshots').glob('*.json'):
        s=odds.read(file);rid=s.get('race_id','');r=results.get(rid)
        if not odds.RID.fullmatch(rid) or r is None:continue
        day=rid[:4]+'-'+rid[4:6]+'-'+rid[6:8]
        if day>=odds.A_EVALUATION['first_date'] and s.get('schema')=='tk-mrt-micro-forward/v1' and s.get('frozen') and s.get('pre_race') and r.get('roster')==s.get('roster') and r.get('payouts'):
            if odds.stamp(s['original_generated_at'])<odds.stamp(s['sales_close_at']) and odds.stamp(s['generated_at'])<odds.stamp(s['sales_close_at']):eligible_final.add(rid)
    candidates=defaultdict(list);excluded=[];seen=set()
    for file in sorted((folder/'plans_A').glob('*/*/*.json')):
        p=odds.read(file);sha=odds.digest(p)
        if sha in seen:continue
        seen.add(sha);rid=p.get('race_id','')
        try:
            if not odds.RID.fullmatch(rid):raise ValueError('invalid_race_id')
            day=rid[:4]+'-'+rid[4:6]+'-'+rid[6:8]
            if day<odds.A_EVALUATION['first_date'] or odds.stamp(p['generated_at']).astimezone(odds.JST).date().isoformat()<odds.A_EVALUATION['first_date']:
                raise ValueError('before_registered_start')
            micro=root/'data/mrt_research/micro_forward/snapshots'/(rid+'.json')
            if not micro.exists():raise ValueError('micro_missing')
            s=odds.read(micro);q=quotes.get(p['quote_sha256'])
            if q is None:raise ValueError('quote_missing')
            at=odds.stamp(p['generated_at'])
            if s.get('schema')!='tk-mrt-micro-forward/v1':raise ValueError('micro_schema')
            if not re.fullmatch('[0-9a-f]{20}',p.get('comparison_protocol_id','')) or p.get('evaluation_policy')!=odds.A_EVALUATION:raise ValueError('evaluation_policy_changed')
            reproduced=odds.plan(q,s,at,method='A_original')
            # Retain a prior source-version identifier when the recorded rule still reproduces.
            # It remains a separate cohort, never silently pooled with the current version.
            reproduced['comparison_protocol_id']=p['comparison_protocol_id']
            if odds.digest(reproduced)!=sha:raise ValueError('A_plan_not_reproducible')
            d=saved_d.get((p['quote_sha256'],p['generated_at']))
            if d is None or odds.digest(odds.plan(q,s,at))!=odds.digest(d):raise ValueError('D_pair_missing_or_changed')
            # Freeze the decision instant on the MICRO closing clock, never on the result.
            cut=odds.stamp(s['sales_close_at'])-timedelta(minutes=odds.A_EVALUATION['decision_minutes_before_close'])
            if at>cut:raise ValueError('after_fixed_decision_time')
            odds.quote_ready(q,s,cut)
            r=results.get(rid)
            if r is None:raise ValueError('result_not_final')
            if r['roster']!=s['roster'] or not r.get('payouts'):raise ValueError('result_identity')
            for key,value in r['payouts'].items():
                cars=key.split('-')
                if len(cars)!=3 or len(set(cars))!=3 or not set(cars)<=set(s['roster']) or type(value) is not int or value<=0:
                    raise ValueError('result_payout')
            # A rule or model change starts a separate trial instead of mixing cohorts.
            cohort=':'.join([p['comparison_protocol_id'],s['protocol_id'],s.get('model_sha256','unknown')])
            row={'race_id':rid,'date':day,'A_plan_sha256':sha,'D_plan_sha256':odds.digest(d),
                'quote_sha256':p['quote_sha256'],'plan_generated_at':p['generated_at'],
                'decision_at':cut.isoformat(),'winning_pay100_max':max(r['payouts'].values()),
                'A_original':score(s['methods']['A_original'],r['payouts']),
                'A_odds':score(p['tickets'],r['payouts']),
                'D_hybrid':score(s['methods']['D_hybrid'],r['payouts']),
                'D_odds':score(d['tickets'],r['payouts'])}
            candidates[(cohort,rid)].append(row)
        except (ValueError,KeyError,TypeError,OSError) as ex:
            excluded.append({'race_id':rid,'reason':str(ex),'A_plan_sha256':sha})
    groups=defaultdict(list)
    for (cohort,rid),items in candidates.items():groups[cohort].append(max(items,key=lambda r:r['plan_generated_at']))
    trials={}
    for cohort,rows in sorted(groups.items()):
        rows.sort(key=lambda r:r['race_id']);days=sorted({r['date'] for r in rows})
        order=sorted(rows,key=lambda r:(-r['winning_pay100_max'],r['race_id']))
        trials[cohort]={'distinct_evaluated_days':len(days),'evaluated_races':len(rows),'dates':days,
            'eligible_for_human_review':len(days)>=odds.A_EVALUATION['minimum_days'] and len(rows)>=odds.A_EVALUATION['minimum_races'],
            'automatic_promotion':False,'summary':summary(rows),'by_date':{d:summary([r for r in rows if r['date']==d]) for d in days},
            'high_payout_exclusions':{str(n):summary(order[n:]) for n in (1,3,5)},'rows':rows}
    return {'schema':'tk-micro-A-odds-forward-evaluation/v1','checked_at':odds.now().isoformat(),
        'evidence_type':'pre_close_saved_A_plans_only','historical_replay_included':False,
        'policy':odds.A_EVALUATION,'state':'ok' if trials else 'awaiting_eligible_final_results',
        'registered_A_plans':len(seen),'trials':trials,
        'eligible_final_MICRO_races':len(eligible_final),
        'uncovered_final_races':sorted(eligible_final-{rid for _,rid in candidates}),'excluded_counts':dict(Counter(r['reason'] for r in excluded)),
        'excluded':excluded,'automatic_promotion':False}


def markdown(report):
    lines=['# A＋オッズ：事前保存案の前向き比較','',
        '判定：締切10分前の最新有効案。A・Dと同じレースで比較。仮想購入。',
        '登録開始：'+report['policy']['first_date']+'。過去の再計算は混ぜません。',
        '目安：異なる評価日28日・200R以上。自動採用は行いません。','',
        '更新時刻：'+report['checked_at'],
        '対応する確定MICRO：'+str(report['eligible_final_MICRO_races'])+'R／共通比較できないR：'+str(len(report['uncovered_final_races']))+'R','']
    if not report['trials']:lines+=['事前記録と確定結果の蓄積待ちです。']
    names={'A_original':'Aそのまま','A_odds':'A＋オッズ','D_hybrid':'Dそのまま','D_odds':'D＋オッズ'}
    for cohort,t in report['trials'].items():
        lines+=['## 比較条件 '+cohort[:20],'',f"評価日数：{t['distinct_evaluated_days']}日／{t['evaluated_races']}R",'',
            '| 案 | 投資額 | 払戻額 | 収支 | 回収率 | 的中率 | ガミ |',
            '|---|---:|---:|---:|---:|---:|---:|']
        for k,s in t['summary'].items():
            roi='—' if s['roi_percent'] is None else str(s['roi_percent'])+'%'
            hit='—' if s['hit_rate_percent'] is None else str(s['hit_rate_percent'])+'%'
            lines.append(f"| {names[k]} | {s['stake_yen']:,}円 | {s['payout_yen']:,}円 | {s['net_yen']:+,}円 | {roi} | {hit} | {s['gami_races']} |")
        lines+=['','### 日別回収率','', '| 日付 | R数 | A | A＋オッズ | D | D＋オッズ |','|---|---:|---:|---:|---:|---:|']
        for day,stats in t['by_date'].items():
            values=['—' if stats[k]['roi_percent'] is None else str(stats[k]['roi_percent'])+'%' for k in METHODS]
            lines.append('| '+day+' | '+str(stats['A_original']['eligible_races'])+' | '+' | '.join(values)+' |')
        lines+=['','※条件・モデルが変わった場合は別集計。目安到達は採用や統計的優位性を意味しません。','']
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=odds.ROOT)
    args=parser.parse_args();report=evaluate(args.root);dest=args.root/'data/mrt_odds/A_evaluation'
    odds.write(dest/'latest.json',report);(dest/'REPORT.md').write_text(markdown(report))
    print({'state':report['state'],'trials':len(report['trials']),'saved_A_plans':report['registered_A_plans']})


if __name__=='__main__':main()
