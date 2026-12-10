"""Paired retrospective robustness diagnostics. No prediction, betting or deployment."""
import argparse
from collections import defaultdict, Counter
from hashlib import sha256
import json
from pathlib import Path
import random
import audit
import feature_audit as fa

MIN_CELL = 30
CROSSES = (
    ("field_size", "line_count"),
    ("field_size", "singleton_count"),
    ("line_count", "market_top5_mass_band"),
    ("line_shape", "market_top5_mass_band"),
    ("singleton_count", "market_top5_mass_band"),
    ("race_class", "market_top5_mass_band"),
    ("line_count", "candidate_market_mass_band"),
)
def roi(rows, method):
    return audit.ratio(sum(r[method]["payout_yen"] for r in rows),
                       sum(r[method]["stake_yen"] for r in rows))

def same_race_trim(rows, n):
    # Common removal for both methods, by largest actual payout of either method.
    ordered=sorted(rows,key=lambda r:(-max(r[m]["payout_yen"] for m in audit.METHODS),r["race_id"]))
    return ordered[n:]

def day_ci(rows, seed=20261211, draws=1000):
    # Paired day-block bootstrap; descriptive, not multiple-comparison adjusted.
    by=defaultdict(list)
    for r in rows: by[r["date"]].append(r)
    days=sorted(by)
    if len(days)<5: return None
    blocks=[tuple(sum(r[m][k] for r in by[d]) for m in audit.METHODS for k in ("stake_yen","payout_yen")) for d in days]
    rng=random.Random(seed)
    values=[]
    for _ in range(draws):
        sample=rng.choices(blocks,k=len(blocks))
        a,b,c,d=map(sum,zip(*sample))
        if a and c: values.append((100*b/a,100*d/c,100*d/c-100*b/a))
    if not values: return None
    def bounds(xs):
        xs=sorted(xs); n=len(xs)
        return [xs[int(.025*(n-1))],xs[int(.975*(n-1))]]
    return dict(zip(("original_roi","odds_roi","paired_delta_pp"),[bounds(x) for x in zip(*values)]))

def summarize(rows, total, bootstrap=False):
    n=len(rows)
    base=audit.compare(rows)
    early=[r for r in rows if r["date"]<audit.SPLIT]
    later=[r for r in rows if r["date"]>=audit.SPLIT]
    common={}
    for k in (1,3,5):
        reduced=same_race_trim(rows,k)
        common[str(k)]={"remaining":len(reduced),**{m:roi(reduced,m) for m in audit.METHODS}}
    days=len({r["date"] for r in rows})
    return {"n":n,"coverage_percent":100*n/total if total else None,
            "days":days,"small_sample":n<MIN_CELL,"all":base,
            "early":{"n":len(early),**{m:roi(early,m) for m in audit.METHODS}},
            "later":{"n":len(later),**{m:roi(later,m) for m in audit.METHODS}},
            "same_race_trim":common,"day_block_95_interval":day_ci(rows) if bootstrap and n>=MIN_CELL else None}

def report(root):
    source=root/"data/mrt_odds/A_evaluation/latest.json"
    raw=source.read_bytes(); payload=json.loads(raw)
    fa.require(payload["schema"]==audit.SCHEMA and payload["historical_replay_included"] is False,"source_schema")
    trials={}
    for cohort,t in sorted(payload["trials"].items()):
        audit.validate(t["rows"])
        rows=[]; excluded=[]; cache={}
        for r in t["rows"]:
            try: rows.append(fa.load_row(root,r,cohort,cache))
            except (ValueError,KeyError,TypeError,IndexError,OSError) as e:
                excluded.append({"race_id":r["race_id"],"reason":str(e) if type(e) is ValueError else type(e).__name__})
        n=len(t["rows"])
        g=defaultdict(lambda:defaultdict(list))
        for r in rows:
            f=fa.bands(r["features"])
            for k,v in f.items():g[k][v].append(r)
            for a,b in CROSSES:g[a+" x "+b][f[a]+" | "+f[b]].append(r)
        groups={}
        for k, cells in sorted(g.items()):
            fa.require(sum(map(len,cells.values()))==len(rows),"group_total")
            groups[k]={v:summarize(rs,n,True) for v,rs in sorted(cells.items())}
        trials[cohort]={"source_races":n,"matched":len(rows),"excluded":excluded,
                        "exclusion_counts":dict(Counter(x["reason"] for x in excluded)),
                        "baseline":summarize(rows,n,True),"groups":groups}
    return {"schema":"tk-micro-select-cross-diagnostic/v1","paper_only":True,
            "automatic_promotion":False,"independent_holdout":False,
            "source_sha256":sha256(raw).hexdigest(),"source_checked_at":payload["checked_at"],
            "notes":"Both periods already observed. Common largest actual payout race removal, not per-method removal. Intervals descriptive, no multiple-test adjustment. No policy selection.",
            "min_cell_for_bootstrap":MIN_CELL,"trials":trials}

def print_summary(data):
    for cohort,t in data["trials"].items():
        print("COVERAGE",cohort,t["matched"],t["source_races"],t["exclusion_counts"])
        def compact(k,s):
            def rnd(v): return round(v,2) if v is not None else None
            return [k,s["n"],s["early"]["n"],s["later"]["n"],
                rnd(s["all"]["A_original"]["roi"]),rnd(s["all"]["A_odds"]["roi"]),
                rnd(s["early"]["A_odds"]),rnd(s["later"]["A_odds"]),
                *[rnd(s["same_race_trim"][str(i)]["A_odds"]) for i in (1,3,5)],
                s["day_block_95_interval"]]
        print("COLUMNS: label,n,early_n,later_n,original_roi,odds_roi,early_odds,later_odds,trim1,trim3,trim5,day_ci")
        print("BASE",json.dumps(compact("all",t["baseline"]),ensure_ascii=False))
        for name,cells in t["groups"].items():
            # Preserve all cells in artifact. Print cells of >=20 for inspectability.
            print("GROUP",name,json.dumps([compact(k,v) for k,v in cells.items() if v["n"]>=20],ensure_ascii=False))
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    args=p.parse_args(); data=report(args.root)
    with args.out.open("x",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
    print_summary(data)
if __name__=="__main__":main()
