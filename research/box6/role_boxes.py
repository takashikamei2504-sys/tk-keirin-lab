"""Compare three pre-specified lineup selectors with score boxes on paired races."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys

import numpy as np
from cards import MARKETS, historical, recent
from study import detail

RULES = ("本線前二人＋別線先頭", "先頭横断", "番手横断")
PERIODS = ("2024年", "2025上期", "2025下期", "2026追試")


def select(riders, rule, k):
    groups = defaultdict(list)
    for rider in riders:
        if "line" not in rider or "pos" not in rider:
            return
        groups[rider["line"]].append(rider)
    lines = [sorted(line, key=lambda p:p["pos"]) for line in groups.values()]
    if any([p["pos"] for p in line] != list(range(1,len(line)+1)) for line in lines):
        return
    key = lambda p: (-p["score"], p["car"])
    lines.sort(key=lambda line:key(line[0]))
    if rule == RULES[0]:
        if len(lines)<2 or len(lines[0])<2:return
        picks = lines[0][:2]+[line[0] for line in lines[1:]]
    else:
        pos = 0 if rule == RULES[1] else 1
        picks = sorted((line[pos] for line in lines if len(line)>pos),key=key)
    if len(picks)>=k:return {p["car"] for p in picks[:k]}


def run(data):
    logs = defaultdict(list)
    for row in sorted(data,key=lambda r:(r['day'],r['id'])):
        day = int(row['day'].replace('-',''))
        period = PERIODS[0 if day<20250101 else 1 if day<20250701 else 2 if day<20260101 else 3]
        for market,(winning,yen) in row['payouts'].items():
            k = 4 if market=='2車複' else 3
            top = {p['car'] for p in row['riders'][:k]}
            for rule in RULES:
                box=select(row['riders'],rule,k)
                if box:
                    logs[row['size'],market,rule,period].append((day,yen if set(winning)<=box else 0,yen if set(winning)<=top else 0))
    result=[]
    for (size,market,rule,period),entries in sorted(logs.items()):
        a=np.asarray(entries)
        s=detail(np.arange(len(a)),1,a[:,0],a,18)
        s.update({'同一対象の得点BOX':round(float(a[:,2].mean()/6),2),'車立':size,'券種':market,'ルール':rule,'期間':period})
        result.append(s)
    return result

if __name__=='__main__':
    monthly,aux,feed,typed=map(Path,sys.argv[1:])
    data=historical(monthly,aux,defaultdict(Counter))+recent(feed,defaultdict(Counter),typed)
    result=run(data)
    Path(__file__).with_name('role-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=1))
    for r in result:
        if r['期間'] in PERIODS[2:] and r['件数']>=500:print(*(r[k] for k in ('期間','車立','券種','ルール','件数','回収率','最高払戻除外','同一対象の得点BOX')))
