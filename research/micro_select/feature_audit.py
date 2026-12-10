"""Retrospective pre-race feature diagnostic only. No decisions, betting or deployment."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import permutations
import json
import math
from pathlib import Path
import audit

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def digest(v):
    return sha256(json.dumps(v, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()

def stamp(v):
    t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("naive_time")
    return t

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def matched_file(folder, expected):
    matches = [read(p) for p in folder.glob("*-"+expected[:12]+".json")]
    good = [v for v in matches if digest(v) == expected]
    require(len(good)==1, "missing_or_ambiguous_digest")
    return good[0]

def features(s, q, src):
    roster = set(s["roster"])
    require(len(roster) == s["field_size"], "field_size")
    lines = src["lines"]
    require(isinstance(lines,list) and all(isinstance(x,list) and x for x in lines), "invalid_lines")
    cars = [str(c) for line in lines for c in line]
    require(len(cars)==len(set(cars)) and set(cars)==roster, "incomplete_lines")
    keys = {"-".join(x) for x in permutations(roster,3)}
    odds = q["odds"]
    require(set(odds)==keys and all(type(v) in (float,int) and math.isfinite(v) and v>=1 for v in odds.values()), "incomplete_odds")
    tickets = s["methods"]["A_original"]
    combos = ["-".join(map(str,t["cars"])) for t in tickets]
    require(combos and len(set(combos))==len(combos) and set(combos)<=keys, "invalid_candidates")
    inv = {k:1/v for k,v in odds.items()}
    total = sum(inv.values())
    mass = sum(inv[k] for k in combos)/total
    top = max(inv.values())/total
    ordered = sorted(inv.values(),reverse=True)
    return {"field_size":str(len(roster)), "race_class":s["race_class"],
            "line_count":str(len(lines)), "line_shape":"+".join(map(str,sorted(map(len,lines),reverse=True))),
            "singleton_count":str(sum(len(x)==1 for x in lines)),
            "candidate_count":str(len(combos)), "market_top1_mass":top,
            "market_top5_mass":sum(ordered[:5])/total, "candidate_market_mass":mass}

def settle(tickets, payouts):
    stake = sum(t["yen"] for t in tickets)
    pay = sum(payouts.get("-".join(map(str,t["cars"])),0)*t["yen"]//100 for t in tickets)
    return stake,pay

def load_row(root,r,cohort,daily_cache):
    rid,day = r["race_id"],r["date"]
    base = root/"data"
    s = read(base/"mrt_research/micro_forward/snapshots"/(rid+".json"))
    q = matched_file(base/"mrt_odds/snapshots"/day/rid,r["quote_sha256"])
    # Plan filenames carry quote digests, not plan digests.
    candidates = [read(x) for x in (base/"mrt_odds/plans_A"/day/rid).glob("*-"+r["quote_sha256"][:12]+".json")]
    candidates = [x for x in candidates if digest(x)==r["A_plan_sha256"]]
    require(len(candidates)==1,"plan_digest")
    p = candidates[0]
    require(s["schema"]=="tk-mrt-micro-forward/v1" and s["frozen"] is True and s["pre_race"] is True,"snapshot_state")
    require(q["schema"]=="tk-mrt-trifecta-quote/v1" and q["state"]=="live" and q["market"]=="trifecta" and q["pool"]=="all","quote_state")
    require(p["schema"]=="tk-mrt-odds-plan/v1" and p["safety"]["paper_only"] is True,"plan_state")
    require(all(x["race_id"]==rid and x["identity_sha256"]==s["identity_sha256"] for x in (s,q,p)) and q["roster"]==s["roster"],"identity")
    require(p["quote_sha256"]==r["quote_sha256"] and p["micro_generated_at"]==s["generated_at"] and p["micro_protocol_id"]==s["protocol_id"],"plan_link")
    require(cohort==":".join([p["comparison_protocol_id"],s["protocol_id"],s["model_sha256"]]),"protocol")
    close=stamp(s["sales_close_at"]); cutoff=close-timedelta(minutes=10)
    require(stamp(r["decision_at"])==cutoff and all(stamp(x["sales_close_at"])==close for x in (q,p)),"close_time")
    require(stamp(s["original_generated_at"])<=stamp(s["generated_at"])<=stamp(q["captured_at"])<=stamp(p["generated_at"])<=cutoff,"chronology")
    require(stamp(r["plan_generated_at"])==stamp(p["generated_at"]) and stamp(q["published_at"])<=stamp(q["captured_at"]) and cutoff-stamp(q["published_at"])<=timedelta(minutes=20),"quote_age")
    sources = [read(x) for x in (base/"mrt"/day).glob(rid+"-*.json")]
    sources = [x for x in sources if x.get("generated_at")==s["original_generated_at"] and x.get("identity_sha256")==s["identity_sha256"] and x.get("race_id")==rid and x.get("pre_race") is True and x.get("model_sha256")==s["model_sha256"] and x.get("engine_sha256")==s["engine_sha256"]]
    require(len(sources)==1,"original_source_missing_or_ambiguous")
    src=sources[0]
    require(src["lines"]==src["input"]["lines"] and set(map(str,src["input"]["roster"]))==set(s["roster"]),"original_roster_lines")
    def ticket_map(ts):
        return {tuple(t["cars"]):(t["yen"],t["allocation_score"]) for t in ts}
    require(ticket_map(src["automatic"]["tickets"])==ticket_map(s["methods"]["A_original"]),"original_tickets")
    f=features(s,q,src)
    if day not in daily_cache:
        d=read(base/"mrt"/day/"results.json")
        require(d["schema"]=="tk-mrt-results/v1" and d["date"]==day,"result_schema")
        idx={x["race_id"]:x for x in d["results"]}
        require(len(idx)==len(d["results"]),"duplicate_results")
        daily_cache[day]=idx
    result=daily_cache[day][rid]
    require(result["status"]=="final" and result["roster"]==s["roster"],"result_identity")
    payouts=result["payouts"]
    require(payouts and all(type(v) is int and v>0 and len(k.split("-"))==3 and len(set(k.split("-")))==3 and set(k.split("-"))<=set(s["roster"]) for k,v in payouts.items()),"payouts")
    for method,ts in (("A_original",s["methods"]["A_original"]),("A_odds",p["tickets"])):
        require(settle(ts,payouts)==(r[method]["stake_yen"],r[method]["payout_yen"]),"settlement_mismatch")
    return {**r,"features":f}

def bands(f):
    def band(v, cuts):
        return str(sum(v>=x for x in cuts))
    return {k:f[k] for k in ("field_size","race_class","line_count","line_shape","singleton_count")} | {
        "candidate_count_band":band(int(f["candidate_count"]),[10,15,20,25]),
        "market_top1_mass_band":band(f["market_top1_mass"],[.05,.10,.15,.20]),
        "market_top5_mass_band":band(f["market_top5_mass"],[.20,.35,.50,.65]),
        "candidate_market_mass_band":band(f["candidate_market_mass"],[.25,.40,.55,.70])}

def report(root):
    source=root/"data/mrt_odds/A_evaluation/latest.json"
    raw=source.read_bytes(); payload=json.loads(raw)
    require(payload["schema"]==audit.SCHEMA and payload["historical_replay_included"] is False,"source_schema")
    output={}
    for cohort,t in payload["trials"].items():
        audit.validate(t["rows"])
        rows=[]; excluded=[]; cache={}
        for r in t["rows"]:
            try:
                rows.append(load_row(root,r,cohort,cache))
            except (ValueError,KeyError,TypeError,IndexError,OSError) as e:
                excluded.append({"race_id":r["race_id"],"reason":str(e) if type(e) is ValueError else type(e).__name__})
        groups={}
        for period,rs in (("all",rows),("early",[r for r in rows if r["date"]<audit.SPLIT]),("later",[r for r in rows if r["date"]>=audit.SPLIT])):
            g=defaultdict(lambda:defaultdict(list))
            for r in rs:
                for k,v in bands(r["features"]).items():g[k][v].append(r)
            groups[period]={"matched":len(rs),"metrics":audit.compare(rs),"groups":{k:{v:audit.compare(xs) for v,xs in sorted(z.items())} for k,z in sorted(g.items())}}
        output[cohort]={"source_races":len(t["rows"]),"matched":len(rows),"excluded":excluded,
                        "exclusion_counts":dict(Counter(x["reason"] for x in excluded)),"periods":groups}
    return {"schema":"tk-micro-select-feature-diagnostic/v1","paper_only":True,"independent_holdout":False,
            "automatic_promotion":False,"source_sha256":sha256(raw).hexdigest(),"source_checked_at":payload["checked_at"],
            "band_cuts":{"candidate_count":[10,15,20,25],"market_top1_mass":[.05,.10,.15,.20],"market_top5_mass":[.20,.35,.50,.65],"candidate_market_mass":[.25,.40,.55,.70]},"trials":output}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    args=p.parse_args();result=report(args.root)
    with args.out.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({k:{"source":t["source_races"],"matched":t["matched"],"exclusions":t["exclusion_counts"]} for k,t in result["trials"].items()},ensure_ascii=False))
if __name__=="__main__": main()
