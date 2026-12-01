"""Dependency-free serving counterpart of the fixed MICRO forward evaluator.
Parity with micro_forward.evaluate is tested. This never trains or freezes.
The training source remains byte-for-byte unchanged to preserve protocol IDs.
"""
import collections,datetime as dt,json
from pathlib import Path
from .allocation_audit import accounting
START_DATE="2026-11-24"
ALL_METHODS=("A_original","B_third","C_pair","D_hybrid","E_capped_skip")
POLICY={"forward_review_min_races":200,"forward_review_min_calendar_days":28}
def iso(s):
    x=dt.datetime.fromisoformat(s)
    if x.utcoffset() is None:raise ValueError("naive timestamp")
    return x
def utcnow():return dt.datetime.now(dt.timezone.utc)

def _result_map(root):
    items={}
    for p in sorted((root/"data/mrt").glob("*/results.json")):
        x=json.loads(p.read_text())
        for r in x.get("results",[]):
            if r.get("status")=="final":
                items[r["race_id"]]=r
    return items

def _nonfinal_map(root):
    items={}
    for p in sorted((root/"data/mrt").glob("*/results.json")):
        for r in json.loads(p.read_text()).get("results",[]):
            if r.get("status")!="final":items[r["race_id"]]=r
    return items

def _verified_forward_row(path,result):
    s=json.loads(path.read_text())
    if s.get("schema")!="tk-mrt-micro-forward/v1" or not s.get("pre_race") or not s.get("frozen"):
        raise ValueError("not a frozen forward prediction")
    close=iso(s["sales_close_at"])
    if iso(s["generated_at"])>=close or iso(s["original_generated_at"])>=close:
        raise ValueError("late prediction")
    if s["race_id"][:8]<START_DATE.replace("-",""):
        raise ValueError("historical backfilled shadow")
    if result["race_id"]!=s["race_id"] or result["roster"]!=s["roster"] or not result.get("payouts"):
        raise ValueError("final result identity or payouts mismatch")
    if result.get("status")!="final":
        raise ValueError("incomplete result")
    for n in ALL_METHODS:
        if n not in s["methods"]:
            raise ValueError("missing shadow method "+n)
    methods=s["methods"]
    row={"race_id":s["race_id"],"date":s["date"],
         "protocol_id":s["protocol_id"],"field_size":s["field_size"],"race_class":s["race_class"],
         "win_pay100_max":max(int(p) for p in result["payouts"].values()),
         "no_buy":s["decision"]["no_buy"]}
    winning_pairs={tuple(int(c) for c in key.split("-")[:2]) for key in result["payouts"]}
    original_set={tuple(t["cars"]) for t in methods["A_original"]}
    for method,t in methods.items():
        stake=sum(x["yen"] for x in t)
        paid=accounting(t,result["payouts"])
        pair_hit=any(tuple(x["cars"][:2]) in winning_pairs for x in t)
        bought=len(t)>0
        additions=sum(tuple(x["cars"]) not in original_set for x in t)
        row[method]={"stake":stake,"payout":paid,"net":paid-stake,
                     "hit":int(paid>0),"points":len(t),
                     "winning_pair_covered":int(pair_hit),
                     "third_miss":int(pair_hit and paid==0 and bought),
                     "new_ticket_points":additions}
    return row

def _summary(rows):
    out={}
    for name in ALL_METHODS:
        stake=sum(x[name]["stake"] for x in rows)
        payout=sum(x[name]["payout"] for x in rows)
        purchased=sum(x[name]["stake"]>0 for x in rows)
        out[name]={"eligible_races":len(rows),"purchased_races":purchased,
                   "skipped_races":len(rows)-purchased,
                   "stake_yen":stake,"payout_yen":payout,
                   "net_yen":payout-stake,"hit_races":sum(x[name]["hit"] for x in rows),
                   "winning_pair_covered_races":sum(x[name]["winning_pair_covered"] for x in rows),
                   "third_miss_races":sum(x[name]["third_miss"] for x in rows),
                   "new_ticket_points":sum(x[name]["new_ticket_points"] for x in rows),
                   "roi_percent":round(100*payout/stake,3) if stake else None}
    return out

def evaluate(root):
    root=Path(root)
    folder=root/"data/mrt_research/micro_forward"
    all_paths=sorted((folder/"snapshots").glob("*.json"))
    results=_result_map(root);nonfinal=_nonfinal_map(root)
    rows=[];excluded=[]
    for path in all_paths:
        rid=path.stem
        result=results.get(rid)
        if result is None:
            n=nonfinal.get(rid)
            e={"race_id":rid,"status":"result_not_final"}
            if n:
                e["result_status"]=n.get("status")
                for k in ("reason","reason_code","statuses","checked_at"):
                    if n.get(k) is not None:e[k]=n[k]
                if n.get("status")=="excluded":e["status"]="excluded"
            excluded.append(e)
            continue
        try:
            rows.append(_verified_forward_row(path,result))
        except (OSError,ValueError,KeyError,TypeError) as e:
            excluded.append({"race_id":rid,"status":"excluded","reason":str(e)})
    by_protocol=collections.defaultdict(list)
    for x in rows:by_protocol[x["protocol_id"]].append(x)
    comparisons={}
    for protocol,rs in sorted(by_protocol.items()):
        rs.sort(key=lambda x:x["race_id"])
        span=(dt.datetime.strptime(rs[-1]["date"],"%Y%m%d")-
              dt.datetime.strptime(rs[0]["date"],"%Y%m%d")).days+1
        breakdown={}
        for field in ("field_size","race_class","date"):
            breakdown[field]={str(v):_summary([r for r in rs if str(r[field])==str(v)])
                              for v in sorted({str(r[field]) for r in rs})}
        # Exclude the same *race* across every budget method, ranked on max actual payout.
        ordered=sorted(rs,key=lambda x:(-x["win_pay100_max"],x["race_id"]))
        outliers={str(i):_summary(ordered[i:]) for i in (1,3,5)}
        comparisons[protocol]={
            "evaluated_races":len(rs),"elapsed_calendar_days":span,
            "eligible_for_human_review":len(rs)>=POLICY["forward_review_min_races"] and
                span>=POLICY["forward_review_min_calendar_days"],
            "human_approval_still_required":True,"summary":_summary(rs),
            "breakdown":breakdown,
            "high_payout_exclusions":outliers,
            "high_payout_misses": [{
                "race_id":r["race_id"],"date":r["date"],"payout100":r["win_pay100_max"],
                "A_hit":bool(r["A_original"]["hit"]),"B_hit":bool(r["B_third"]["hit"]),
                "C_hit":bool(r["C_pair"]["hit"]),"D_hit":bool(r["D_hybrid"]["hit"]),
                "A_pair_covered":bool(r["A_original"]["winning_pair_covered"]),
                "D_pair_covered":bool(r["D_hybrid"]["winning_pair_covered"]),
                "A_third_miss":bool(r["A_original"]["third_miss"]),
                "D_third_miss":bool(r["D_hybrid"]["third_miss"]),
            } for r in rs if r["win_pay100_max"]>=10000],
        }
    return {"schema":"tk-mrt-micro-forward-score/v1",
            "created_at":utcnow().isoformat(),
            "no_backfill":True,"historical_replay":False,
            "first_valid_date":START_DATE,
            "protocols":comparisons,"excluded":excluded,
            "generated_frozen_count":len(all_paths),
            "evaluated_races":len(rows),
            "adoption":"human_decision_required","automatic_promotion":False,
            "no_real_time_odds":True}

