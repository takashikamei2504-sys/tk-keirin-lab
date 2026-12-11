"""Exact fixed-number formation search, and next-period evaluation."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import subprocess
import sys
from cards import historical, recent
from formation_1379 import metrics


def main(monthly,aux,feed,typed,ticket_count=12):
    audit=defaultdict(Counter)
    rows=historical(monthly,aux,audit)+historical(monthly,aux,audit,True)+recent(feed,audit,typed)
    records=[(r['day'],tuple(r['payouts']['3連単'][0]),r['payouts']['3連単'][1])
             for r in sorted(rows,key=lambda r:(r['day'],r['id'])) if r['size']==9 and '3連単' in r['payouts']]
    src=Path(__file__).resolve().parent
    with TemporaryDirectory() as tmp:
        exe=Path(tmp)/'all12'
        subprocess.run(['g++','-O3','-std=c++17',str(src/'all12.cpp'),'-o',str(exe)],check=True)
        data=''.join(f"{day[:4]} {a} {b} {c} {yen}\n" for day,(a,b,c),yen in records)
        result=subprocess.check_output([exe,str(ticket_count)],input=data,text=True).splitlines()
    out=[f'# 男子9車・三連単{ticket_count}点 全車番フォーメーション比較','',
         f'同着・未精算等を除くLABの{len(records):,}R。1着・2着・3着の各車番集合から重複車番を取り除くと{ticket_count}通りになる単一フォーメーションを全列挙。実際に券に使われない車番を取り除いた一意の候補は{int(result[0]):,}種類。各100円。','',
         '|選択期間|買い目|評価期間|R|的中|的中率|回収率|損益（円）|最高除外|上位1%除外|平均的中払戻|','|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for i,line in enumerate(result[1:]):
        a,b,c,total,ties=map(int,line.split())
        sets=[[j+1 for j in range(9) if mask&(1<<j)] for mask in (a,b,c)]
        tickets={p for p in product(*sets) if len(set(p))==3}
        label='-'.join(''.join(map(str,s)) for s in sets)
        cutoff=2024+i
        train=[r for r in records if int(r[0][:4])<=cutoff]
        assert len(tickets)==ticket_count and sum(yen for _,pick,yen in train if pick in tickets)==total
        for period,group in [('選択期間計',train)]+[(str(y),[r for r in records if r[0].startswith(str(y))]) for y in range(2024,2027)]:
            m=metrics(group,tickets)
            out.append('|'+ '|'.join(map(str,[f'2024〜{cutoff}（同率{ties}）',label,period]+m[:7]+[m[8]]))+'|')
        if i==2:
            out.extend(['',f'全期間首位の{ticket_count}点：'+ '、'.join('-'.join(map(str,p)) for p in sorted(tickets))+'。'])
    out+=['','期間ごとに同じ金額を全レースに投入。年をまたぐ追試も購入ルールを固定。上位払戻の除外後も費用は全額算入。首位の回収率は探索に使った実績であり、多数比較後の将来期待値には相当しない。2026年は12月10日までの照合可能分。']
    (src/f'ALL{ticket_count}.md').write_text('\n'.join(out)+'\n')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('monthly','aux','feed','typed'):
        parser.add_argument(name,type=Path)
    parser.add_argument('--tickets',type=int,choices=(6,12),default=12,dest='ticket_count')
    main(**vars(parser.parse_args()))
