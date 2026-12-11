"""Paired comparison for the previously published trifecta finalists."""
from itertools import product
from pathlib import Path
import sys

from formation_1379 import metrics
from trio6 import cohort

CANDIDATES = (
    '1478-47-5', '2-49-178', '2-459-17', '25-59-17',
    '1259-19-7', '4579-1-57', '12-59-27', '1-79-2579',
)


def main(*paths):
    trio, trifecta, original = cohort(*paths)
    report = ['# 三連単の上位8候補を三連複に置き換えた成績', '',
              f'男子9車の元標本{original:,}Rのうち両券種を照合できた{len(trio):,}Rで比較。1点100円。三連複は重複を1点にまとめる。2026年は12月10日までの収録分。候補は三連単の全期間成績を使って選択済み。']
    for period in ('全期間', '2024', '2025', '2026'):
        report += ['', '## '+period, '', '|元の買い目|三連単的中|三連単的中率|三連単回収率|三連複点数|三連複的中|三連複的中率|三連複回収率|三連複収支|',
                   '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        ordered_rows = [r for r in trifecta if period=='全期間' or r[0].startswith(period)]
        unordered_rows = [r for r in trio if period=='全期間' or r[0].startswith(period)]
        for label in CANDIDATES:
            ordered = {p for p in product(*(map(int,s) for s in label.split('-'))) if len(set(p))==3}
            unordered = {tuple(sorted(p)) for p in ordered}
            assert len(ordered)==6
            a,b = metrics(ordered_rows,ordered),metrics(unordered_rows,unordered)
            assert a[0]==b[0] and b[1]>=a[1]
            report.append('|'+ '|'.join(map(str,[label,*a[1:4],len(unordered),*b[1:5]]))+'|')
    Path(__file__).with_name('CONVERT_CANDIDATES.md').write_text('\n'.join(report)+'\n')


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
