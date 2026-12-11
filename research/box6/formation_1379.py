"""Settle the fixed 1/3-first formation against its component tickets."""
from collections import Counter, defaultdict
from datetime import date
from itertools import permutations, groupby
from pathlib import Path
import sys

import numpy as np
from cards import historical, recent


def metrics(records, tickets):
    returns = np.array([pay if order in tickets else 0 for day, order, pay in records])
    stake = 100 * len(tickets)
    n = len(returns)
    hits = returns[returns > 0]
    profit = int(returns.sum() - n * stake)
    curve = np.r_[0, np.cumsum(returns - stake)]
    dd = int((np.maximum.accumulate(curve) - curve).max())
    streak = max((sum(1 for _ in g) for zero,g in groupby(returns==0) if zero),default=0)
    week = [date.fromisoformat(d).toordinal()//7 for d,_,_ in records]
    _, groups = np.unique(week,return_inverse=True)
    counts = np.bincount(groups)
    sums = np.bincount(groups,weights=returns)
    draw = np.random.default_rng(1379).integers(len(counts),size=(6000,len(counts)))
    ci = np.quantile(100*sums[draw].sum(1)/(stake*counts[draw].sum(1)),[.025,.975])
    scale = 100/(n*stake)
    cut = max(1,int(np.ceil(len(hits)*.01)))
    return [n,len(hits),f'{100*len(hits)/n:.2f}%',f'{returns.sum()*scale:.2f}%',f'{profit:+,}',f'{(returns.sum()-returns.max())*scale:.2f}%',f'{(returns.sum()-np.sort(hits)[-cut:].sum())*scale:.2f}%',f'{ci[0]:.1f}〜{ci[1]:.1f}%',f'{hits.mean():,.0f}' if len(hits) else '—',streak,f'{dd:,}']


def main(monthly,aux,feed,typed):
    audit=defaultdict(Counter)
    rows=historical(monthly,aux,audit)+historical(monthly,aux,audit,True)+recent(feed,audit,typed)
    rows=sorted((r for r in rows if r['size']==9 and '3連単' in r['payouts']),key=lambda r:(r['day'],r['id']))
    assert len({r['id'] for r in rows})==len(rows)
    records=[(r['day'],tuple(r['payouts']['3連単'][0]),r['payouts']['3連単'][1]) for r in rows]
    box=set(permutations([1,3,7,9],3))
    first={p for p in box if p[0] in (1,3)}
    tickets={'1・3頭':first,'1頭':{p for p in box if p[0]==1},'3頭':{p for p in box if p[0]==3},'7・9頭':box-first,'4車BOX':box}
    assert [len(v) for v in tickets.values()]==[12,6,6,12,24]
    report=['# 固定車番 13-1379-1379','',f'男子9車、各点100円。LABの三連単を照合できた {records[0][0]}〜{records[-1][0]} の {len(records):,}R。欠測・同着等を除く。期間は収録上の範囲。払戻除外時も購入額は全額残す。95%区間は暦週単位のブートストラップ6,000回。連敗とDDは同日内レースID順。平均払戻、損益、DDの単位は円。','']
    for title, windows, strategies in [('全期間と年別',['全期間','2024','2025','2026'],tickets),('月別',sorted({d[:7] for d,_,_ in records}),{'1・3頭':first})]:
        report.extend(['## '+title,'','|期間|買い方|R|的中|的中率|回収率|損益|最高除外|上位1%除外|95%区間|平均的中払戻|最大連敗|最大DD|','|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|'])
        for period in windows:
            group=[row for row in records if period=='全期間' or row[0].startswith(period)]
            for name, picks in strategies.items():
                report.append('|'+ '|'.join(map(str,[period,name]+metrics(group,picks)))+'|')
        report.append('')
    Path(__file__).with_name('FORMATION_1379.md').write_text('\n'.join(report)+'\n')


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
