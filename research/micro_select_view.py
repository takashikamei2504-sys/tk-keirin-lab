"""Read-only viewer feed for pinned Micro Select paper records.
Output to a disposable directory, never update prediction data.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.request import urlopen

RELEASE="1f4503b18aad64a801993307522f92efd707db92"
SCHEMA="tk-micro-select-view/v1"
LIVE="https://micro-odds-production.up.railway.app"

def load_results(root,day):
    p=root/"data/mrt"/day/"results.json"
    candidates=[]
    if p.is_file():candidates.append(json.loads(p.read_text(encoding="utf-8")))
    def index(d):
        if d["schema"]!="tk-mrt-results/v1" or d["date"]!=day:raise ValueError("result_schema")
        rows=d["results"]; m={r["race_id"]:r for r in rows}
        if len(m)!=len(rows):raise ValueError("duplicate_results")
        return m
    merged={}
    for d in candidates:merged.update(index(d))
    try:
        with urlopen(LIVE+"/api/evaluation/micro_forward/day/"+day+".json",timeout=15) as response:raw=response.read(8_000_001)
        if len(raw)>8_000_000:raise ValueError("result_size")
        wrapper=json.loads(raw)
        if wrapper.get("schema")!="tk-mrt-micro-synchronized-view/v1":raise ValueError("live_schema")
        for rid,r in index(wrapper["results"]).items():
            if rid not in merged or merged[rid].get("status")!="final":merged[rid]=r
    except (OSError,ValueError,KeyError,TypeError):pass
    return merged

def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n",encoding="utf-8")

def build(root,out,forward):
    found,fail=forward.publications(RELEASE,RELEASE)
    days=defaultdict(list); settled=defaultdict(list); daily=defaultdict(list); cache={}
    for rid,(receipt,r) in sorted(found.items()):
        d=rid[:8];day=d[:4]+"-"+d[4:6]+"-"+d[6:]
        item={k:r[k] for k in ("race_id","generated_at","decision_cutoff","features","methods","cohort")}
        item.update(published_at=receipt[0].isoformat(),status="pending")
        try:
            if day not in cache:cache[day]=load_results(root,day)
            result=cache[day].get(rid)
            if result and result.get("status")=="final":
                row=forward.settle(r,result)
                item.update(status="settled",winning=next(iter(result["payouts"])),payout100=next(iter(result["payouts"].values())),results={k:row[k] for k in forward.METHODS})
                group=":".join(r["cohort"])
                settled[group].append(row);daily[(group,d)].append(row)
        except (ValueError,KeyError,TypeError,OSError) as exc:
            item.update(status="excluded",reason=str(exc) if type(exc) is ValueError else type(exc).__name__)
            fail[item["reason"]]+=1
        days[d].append(item)
    index={}
    for d,rows in sorted(days.items()):
        write(out/"days"/(d+".json"),{"schema":SCHEMA,"paper_only":True,"automatic_promotion":False,"date":d,"races":rows})
        index[d]={"saved":len(rows),"settled":sum(r["status"]=="settled" for r in rows)}
    groups={k:{"settled":len(rs),"days":len({r["date"] for r in rs}),"metrics":forward.summarize(rs),
        "by_date":{d:forward.summarize(dr) for (g,d),dr in sorted(daily.items()) if g==k}} for k,rs in sorted(settled.items())}
    summary={"schema":SCHEMA,"paper_only":True,"automatic_promotion":False,"release":RELEASE,
        "generated_at":datetime.now(timezone.utc).isoformat(),"start_date":"20261212","authenticated_publications":len(found),
        "settled":sum(len(x) for x in settled.values()),"days":index,"trials":groups,"exclusions":dict(fail),
        "coverage_note":"認証保存済みレースのみ。全開催レースの取得率は未検証。"}
    write(out/"summary.json",summary)
    print(json.dumps({k:summary[k] for k in ("authenticated_publications","settled","exclusions")},ensure_ascii=False))

def main():
    p=argparse.ArgumentParser()
    for x in ("root","out","research-code"):p.add_argument("--"+x,type=Path,required=True)
    a=p.parse_args()
    sys.path.insert(0,str(a.research_code/"research/micro_select"))
    import forward
    build(a.root,a.out,forward)
if __name__=="__main__":main()
