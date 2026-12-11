"""Compare fixed six-ticket trio formations with verified, market-specific refunds."""
from collections import Counter, defaultdict
from itertools import combinations, product
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import re
import subprocess
import sys
import numpy as np
from cards import historical, recent
from formation_1379 import metrics

def cohort(monthly,aux,feed,typed):
    audit=defaultdict(Counter)
    rows=historical(monthly,aux,audit)+historical(monthly,aux,audit,True)+recent(feed,audit,typed)
    races={r['id']:r for r in rows if r['size']==9 and '3連単' in r['payouts']}
    observed={}
    def settle(rid,combo,pay):
        r=races[rid]
        pick=tuple(sorted(combo))
        if pick==tuple(sorted(r['payouts']['3連単'][0])) and type(pay) is int and pay>=100 and pay%10==0:
            observed[rid]=(r['day'],pick,pay)
    for path in sorted(monthly.glob('*.csv')):
        if not re.fullmatch(r'202[456]_\d\d_keirin.csv',path.name):continue
        groups=defaultdict(set)
        for row in csv.DictReader(path.open(encoding='utf-8-sig')):
            if row['race_id'] in races:groups[row['race_id']].add(row['san_ren_fuku'].strip())
        for rid,values in groups.items():
            m=re.fullmatch(r'([1-9]=[1-9]=[1-9])\s+([\d,]+)円(?:\(\d+\))?',values.pop()) if len(values)==1 else None
            if m:settle(rid,map(int,m[1].split('=')),int(m[2].replace(',','')))
    for path in sorted(feed.glob('2026-*.json')):
        other=typed/('results_'+path.stem.replace('-','')+'.json')
        archive={str(r['race_id']):r for r in json.loads(other.read_text()).get('results',[])} if other.exists() else {}
        for r in json.loads(path.read_text())['races']:
            rid=r['race_id']
            if rid not in races:continue
            if r.get('result_places'):
                items=(r.get('payouts') or {}).get('trio') or []
                if len(items)==1:settle(rid,items[0]['combo'],items[0]['payout'])
            else:
                # recent() independently verifies names, ranks and race ID for this older schema.
                items=[v for v in archive.get(str(rid),{}).get('paybacks',[]) if v['type']=='3連複']
                if len(items)==1 and re.fullmatch(r'[1-9][=-][1-9][=-][1-9]',items[0]['combination']):
                    settle(rid,map(int,re.split('[=-]',items[0]['combination'])),items[0]['payout'])
    ids=sorted(observed,key=lambda rid:(observed[rid][0],rid))
    exact=[(races[rid]['day'],*races[rid]['payouts']['3連単']) for rid in ids]
    return [observed[rid] for rid in ids],exact,len(races)

def main(*paths):
    records,exact,original=cohort(*paths)
    root=Path(__file__).resolve().parent
    with TemporaryDirectory() as tmp:
        exe=Path(tmp)/'masks'
        subprocess.run(['g++','-std=c++17','-O3',str(root/'trio_masks.cpp'),'-o',str(exe)],check=True)
        masks=np.fromstring(subprocess.check_output([exe]).decode(),sep=' ',dtype=int).reshape(-1,3)
    cars=[tuple(i+1 for i in range(9) if m>>i&1) for m in range(512)]
    triples=list(combinations(range(1,10),3))
    index={p:i for i,p in enumerate(triples)}
    def expand(mask):return sorted({tuple(sorted(p)) for p in product(*(cars[m] for m in mask)) if len(set(p))==3})
    tickets=np.asarray([[index[p] for p in expand(mask)] for mask in masks])
    assert tickets.shape[1]==6 and len(np.unique(tickets,axis=0))==len(masks)
    counts=np.zeros((3,84),dtype=int); payouts=np.zeros_like(counts)
    for day,p,yen in records:
        y=int(day[:4])-2024;counts[y,index[p]]+=1;payouts[y,index[p]]+=yen
    out=['# 三連複・男子9車の固定6点', '',f'三連単の元標本{original:,}Rのうち、同じレースで三連複の的中組と100円払戻を照合した{len(records):,}R。2026年は12月10日まで。全84組から、単一フォーメーションでちょうど6点になる{len(masks):,}種類を比較。列の入れ替え・同じ券の集合は1種類。','']
    for t in range(3):
        train=[r for r in records if int(r[0][:4])<=2024+t];future=[r for r in records if int(r[0][:4])==2025+t]
        n=len(train);h=counts[:t+1].sum(0)[tickets].sum(1);y=payouts[:t+1].sum(0)[tickets].sum(1)
        out += [f'## 2024〜{2024+t}年で選択（{n:,}R、翌年{len(future):,}R）','','|選択基準|組み方|的中数|的中率|回収率|最高除外|上位1%除外|翌年的中率|翌年回収率|','|---|---|---:|---:|---:|---:|---:|---:|---:|']
        rules=[(f'的中{k}%以上・回収首位',100*h>=k*n,y,h) for k in (0,8,10,12,15,20)]+[(f'回収{k}%以上・的中首位',100*y>=k*600*n,h,y) for k in (0,100,110)]
        for label,valid,primary,secondary in rules:
            ix=np.flatnonzero(valid)
            if not len(ix):
                out.append('|'+label+'|該当なし||||||||');continue
            j=ix[np.lexsort((secondary[ix],primary[ix]))[-1]]
            name='-'.join(''.join(map(str,cars[m])) for m in masks[j])
            box=set(expand(masks[j]));v=metrics(train,box);f=metrics(future,box) if future else None
            assert v[1]==h[j] and v[3]==f'{100*y[j]/(600*n):.2f}%'
            out.append('|'+ '|'.join(map(str,[label,name,*v[1:4],v[5],v[6],f[2] if f else '—',f[3] if f else '—']))+'|')
        out.append('')
    box={tuple(sorted(p)) for p in product((2,),(4,5,9),(1,7))}
    out+=['## 前回の2-459-17をそのまま三連複にした場合','','|期間|R|的中|的中率|回収率|','|---|---:|---:|---:|---:|']
    for period in ('全体','2024','2025','2026'):
        sample=[r for r in records if period=='全体' or r[0].startswith(period)]
        out.append('|'+ '|'.join(map(str,[period]+metrics(sample,box)[:4]))+'|')
    ordered=set(product((2,),(4,5,9),(1,7)))
    v=metrics(exact,ordered)
    out+=['',f'同じ{len(exact):,}Rで2-459-17を三連単にした場合：{v[1]}的中、的中率{v[2]}、回収率{v[3]}。']
    (root/'TRIO6.md').write_text('\n'.join(out)+'\n')

if __name__=='__main__':main(*map(Path,sys.argv[1:]))
