"""Read-only scheduling diagnostics. No prediction generation or production writes."""
import argparse
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
from audit import read,timestamp
from shadow import CAPTURE_LEAD,PERSISTENCE_BUFFER,CAPTURE_PROTOCOL

JST=timezone(timedelta(hours=9))

def check(root,now):
    day=now.astimezone(JST).strftime("%Y%m%d")
    result={"date":day,"checked_at":now.isoformat(),"paper_only":True,
            "capture_protocol":CAPTURE_PROTOCOL,"capture_window_minutes":(CAPTURE_LEAD-PERSISTENCE_BUFFER).total_seconds()/60,"races":[]}
    for p in sorted((root/"data/mrt_research/micro_forward/snapshots").glob(day+"*.json")):
        s=read(p)
        cutoff=timestamp(s["sales_close_at"])-timedelta(minutes=10)
        start=cutoff-CAPTURE_LEAD
        stop=cutoff-PERSISTENCE_BUFFER
        state="expired" if now>stop else "in_window" if now>=start else "upcoming"
        result["races"].append({"race_id":p.stem,"window_start":start.isoformat(),
                                "window_end":stop.isoformat(),"cutoff":cutoff.isoformat(),"state":state})
    result["counts"]={k:sum(r["state"]==k for r in result["races"]) for k in ("expired","in_window","upcoming")}
    result["next_windows"]=sorted([r for r in result["races"] if r["state"]=="upcoming"],key=lambda r:r["window_start"])[:5]
    return result

def should_dispatch(report,now):
    # Allow the producer a small startup lead, but never dispatch after the
    # generation window is closed. This gate is not a prediction rule.
    lead=timedelta(minutes=3)
    return any(timestamp(r["window_start"])<=now+lead and now<=timestamp(r["window_end"])
               for r in report["races"])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--dispatch",action="store_true")
    a=p.parse_args()
    now=datetime.now(timezone.utc)
    report=check(a.root,now)
    if a.dispatch:
        print("true" if should_dispatch(report,now) else "false")
    else:
        print(json.dumps(report,ensure_ascii=False,indent=2))
