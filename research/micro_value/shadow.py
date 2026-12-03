"""Prospective, paper-only Micro Value prediction builder.

No network, wagering, production writes, or historical generation.
A separate immutable store is required for independent forward evaluation.
"""
import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path
from audit import BINS, collect, read, roster, summarize, timestamp

JST=timezone(timedelta(hours=9))
VERSION="micro-value-shadow-v1"
HOLDOUT="20261204"
MIN_TRAIN=100
MIN_DAYS=3
CAPTURE_LEAD=timedelta(minutes=10)
PERSISTENCE_BUFFER=timedelta(seconds=90)
CAPTURE_PROTOCOL="micro-value-capture-v2"

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def protocol(s):
    return [s.get("protocol_id"),s.get("model_sha256"),s.get("engine_sha256")]

def checked_quote(q,s,now):
    if (q.get("schema"),q.get("state"),q.get("market"),q.get("pool")) != ("tk-mrt-trifecta-quote/v1","live","trifecta","all"):
        raise ValueError("quote_schema_state")
    if q["race_id"]!=s["race_id"] or q["identity_sha256"]!=s["identity_sha256"] or roster(q["roster"])!=roster(s["roster"]):
        raise ValueError("quote_identity")
    close=timestamp(s["sales_close_at"])
    if timestamp(q["sales_close_at"])!=close:
        raise ValueError("quote_close")
    if not timestamp(s["original_generated_at"])<=timestamp(s["generated_at"])<=timestamp(q["captured_at"])<=now:
        raise ValueError("quote_chronology")
    if not timestamp(q["published_at"])<=timestamp(q["captured_at"]) or now-timestamp(q["published_at"])>timedelta(minutes=20):
        raise ValueError("quote_stale")
    expected={"-".join(t) for t in permutations(s["roster"],3)}
    if set(q["odds"])!=expected or any(type(v) not in (int,float) or not math.isfinite(v) or not 1<=v<=1e8 for v in q["odds"].values()):
        raise ValueError("quote_incomplete")

def bucket(v):
    return 0 if v<.35 else 1 if v<.50 else 2 if v<.65 else 3

def predict(s,q,history,now):
    rid=s["race_id"]
    day=rid[:8]
    if day<HOLDOUT or day!=now.astimezone(JST).strftime("%Y%m%d"):
        raise ValueError("not_current_holdout_day")
    if not s.get("frozen") or not s.get("pre_race") or not all(protocol(s)):
        raise ValueError("unfrozen_or_unversioned")
    cutoff=timestamp(s["sales_close_at"])-timedelta(minutes=10)
    # Early bounded window to leave time for durable artifact persistence.
    if not cutoff-CAPTURE_LEAD<=now<=cutoff-PERSISTENCE_BUFFER:
        raise ValueError("outside_capture_window")
    checked_quote(q,s,now)
    if cutoff-timestamp(q["published_at"])>timedelta(minutes=20):
        raise ValueError("quote_stale_at_cutoff")
    start=datetime.strptime(day,"%Y%m%d").replace(tzinfo=JST)
    train=[r for r in history if r["date"]<day and r["protocol"]==protocol(s) and timestamp(r["result_observed_at"])<start]
    if len(train)<MIN_TRAIN or len({r["date"] for r in train})<MIN_DAYS:
        raise ValueError("insufficient_training")
    probs=[(b["hits"]+1)/(b["tickets"]+2) for b in summarize(train)["bins"]]
    tickets=s["methods"]["A_original"]
    seen=set()
    records=[]
    norm=sum(1/v for v in q["odds"].values())
    for x in tickets:
        key="-".join(map(str,x["cars"]))
        score=float(x["allocation_score"])
        if key in seen or key not in q["odds"] or not math.isfinite(score) or score<0:
            raise ValueError("invalid_candidate")
        seen.add(key)
        i=next(i for i,(lo,hi) in enumerate(zip(BINS,BINS[1:])) if lo<=score<hi)
        records.append({"cars":key,"market":1/q["odds"][key]/norm,"calibrated":probs[i],"raw_score":score,"quoted_odds":q["odds"][key]})
    if not records:
        raise ValueError("empty_candidates")
    p_mass=sum(x["calibrated"] for x in records)
    scale=max(1,p_mass/(1-1e-6))
    coverage_train=[r for r in train if r["field_size"]==s["field_size"]] or train
    group=[r for r in coverage_train if bucket(sum(t["score"] for t in r["tickets"]))==bucket(sum(t["raw_score"] for t in records))]
    def hits(rs):
        return sum(any(t["hit"] for t in r["tickets"]) for r in rs)
    prior=(hits(coverage_train)+1)/(len(coverage_train)+2)
    coverage=(hits(group)+20*prior)/(len(group)+20)
    for x in records:
        x["value_fusion"]=(x["market"]+x["calibrated"]/scale)/2
        x["two_stage_fusion"]=(x["market"]+coverage*x["calibrated"]/p_mass)/2
    outside={k:1-sum(x[k] for x in records) for k in ("market","value_fusion","two_stage_fusion")}
    if any(not 0<=p<=1 for p in outside.values()):
        raise ValueError("invalid_distribution")
    return {"schema":VERSION,"paper_only":True,"race_id":rid,"generated_at":now.isoformat(),
            "decision_cutoff":cutoff.isoformat(),"capture_protocol":CAPTURE_PROTOCOL,"quote_captured_at":q["captured_at"],"quote_published_at":q["published_at"],"paper_protocol":"micro-value-paper-v1","quote_sha256":digest(q),"snapshot_sha256":digest(s),
            "identity_sha256":s["identity_sha256"],"roster":s["roster"],"protocol":protocol(s),
            "training_races":len(train),"training_days":len({r["date"] for r in train}),
            "training_sha256":digest(train),"bin_probabilities":probs,"candidates":records,
            "outside":outside,"automatic_promotion":False}

def run(root,output):
    history,exc=collect(root)
    status=Counter()
    output.mkdir(parents=True,exist_ok=True)
    day=datetime.now(JST).strftime("%Y%m%d")
    day_iso=datetime.now(JST).date().isoformat()
    for path in sorted((root/"data/mrt_research/micro_forward/snapshots").glob(day+"*.json")):
        try:
            s=read(path)
            now=datetime.now(timezone.utc)
            cutoff=timestamp(s["sales_close_at"])-timedelta(minutes=10)
            if not cutoff-CAPTURE_LEAD<=now<=cutoff-PERSISTENCE_BUFFER:
                status["capture_window_elapsed" if now>cutoff-PERSISTENCE_BUFFER else "capture_window_upcoming"]+=1
                continue
            if (output/path.name).exists():
                status["already_frozen"]+=1
                continue
            quotes=[]
            for qp in (root/"data/mrt_odds/snapshots"/day_iso/path.stem).glob("*.json"):
                try:
                    q=read(qp)
                    checked_quote(q,s,now)
                    if cutoff-timestamp(q["published_at"])>timedelta(minutes=20):
                        continue
                    quotes.append(q)
                except (ValueError,KeyError,TypeError,OSError):
                    continue
            if not quotes:
                raise ValueError("no_valid_quote")
            q=max(quotes,key=lambda q:timestamp(q["captured_at"]))
            plan=predict(s,q,history,datetime.now(timezone.utc))
            plan["payload_sha256"]=digest(plan)
            if datetime.now(timezone.utc)>cutoff-PERSISTENCE_BUFFER:
                raise ValueError("persistence_buffer_elapsed")
            with (output/path.name).open("x",encoding="utf-8") as f:
                json.dump(plan,f,ensure_ascii=False,indent=2,allow_nan=False)
            status["locally_frozen"]+=1
        except (ValueError,KeyError,TypeError,OSError) as e:
            status[str(e) if isinstance(e,ValueError) else type(e).__name__]+=1
    print(json.dumps({"schema":VERSION,"paper_only":True,"date":day_iso,"status":dict(status),
                      "history_races":len(history),"history_exclusions":dict(exc),
                      "durable_publication_required":True},ensure_ascii=False))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    run(a.root,a.output)

if __name__=="__main__":
    main()
