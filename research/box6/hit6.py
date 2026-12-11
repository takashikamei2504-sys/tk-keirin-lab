"""Hit-rate/return frontier with expanding annual selection and subsequent testing."""
from collections import Counter, defaultdict
from pathlib import Path
from itertools import product
import subprocess
import tempfile
import sys
import numpy as np

from cards import historical, recent
from formation_1379 import metrics

def main(monthly,aux,feed,typed):
    audit=defaultdict(Counter)
    rows=historical(monthly,aux,audit)+historical(monthly,aux,audit,True)+recent(feed,audit,typed)
    rows=sorted((r for r in rows if r['size']==9 and '3連単' in r['payouts']),key=lambda r:(r['day'],r['id']))
    records=[(r['day'],tuple(r['payouts']['3連単'][0]),r['payouts']['3連単'][1]) for r in rows]
    here=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        exe=Path(tmp)/'enumerate'
        subprocess.run(['g++','-O3','-std=c++17',str(here/'all12.cpp'),'-o',str(exe)],check=True)
        masks=np.fromstring(subprocess.check_output([exe,'6','--list'],input=b'').decode(),sep=' ',dtype=int).reshape(-1,3)
    cars=[tuple(i+1 for i in range(9) if m>>i&1) for m in range(512)]
    def code(p):return 100*p[0]+10*p[1]+p[2]
    def picks(m):return [p for p in product(*(cars[n] for n in m)) if len(set(p))==3]
    tickets=np.array([[code(p) for p in picks(m)] for m in masks])
    assert tickets.shape==(105168,6)
    hit=np.zeros((3,1000),dtype=int)
    pay=np.zeros_like(hit)
    for day,p,amount in records:
        y=int(day[:4])-2024
        hit[y,code(p)]+=1
        pay[y,code(p)]+=amount
    out=['# 男子9車・三連単6点の的中率と回収率','',
         '各点100円。固定車番の単一フォーメーション105,168種類を比較。2024年から各締切年までで選び、次の年だけで追試。閾値は丸め前に適用。同率ならもう一方の指標が高いものを優先。','']
    for t in range(3):
        h=hit[:t+1].sum(0)[tickets].sum(1)
        y=pay[:t+1].sum(0)[tickets].sum(1)
        n=int(hit[:t+1].sum())
        train=[r for r in records if int(r[0][:4])<=2024+t]
        future=[r for r in records if int(r[0][:4])==2025+t]
        out += [f'## 選択期間 2024〜{2024+t}年（{n:,}R）','','|基準|買い目|的中数|的中率|回収率|最高払戻除外|上位1%除外|翌年的中率|翌年回収率|','|---|---|---:|---:|---:|---:|---:|---:|---:|']
        def append(label,eligible,primary,secondary):
            ix=np.flatnonzero(eligible)
            if not len(ix):
                out.append('|'+label+'|該当なし||||||||')
                return
            j=ix[np.lexsort((secondary[ix],primary[ix]))[-1]]
            box=set(picks(masks[j]))
            stats=metrics(train,box)
            assert stats[1]==h[j] and stats[3]==f'{100*y[j]/(600*n):.2f}%'
            f=metrics(future,box) if future else None
            name='-'.join(''.join(map(str,cars[m])) for m in masks[j])
            out.append('|'+ '|'.join(map(str,[label,name,*stats[1:4],stats[5],stats[6],f[2] if f else '—',f[3] if f else '—']))+'|')
        for floor in (0,2,3,4,5,6,8,10):
            append(f'的中率{floor}%以上の回収首位',h*100>=floor*n,y,h)
        for floor in (0,100,110):
            append(f'回収率{floor}%以上の的中首位',y*100>=floor*n*600,h,y)
        out.append('')
    (here/'HIT6.md').write_text('\n'.join(out)+'\n')
if __name__=='__main__':main(*map(Path,sys.argv[1:]))
