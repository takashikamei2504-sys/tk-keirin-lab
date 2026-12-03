"""Micro Value: offline calibration audit, no betting or deployment.

Run from repository root:
    python research/micro_value/audit.py --out micro_value_audit.json
Only frozen pre-decision predictions and matching final result files are used.
"""
import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

BINS = (0.0, 0.025, 0.05, 0.10, float("inf"))

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def timestamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("naive timestamp")
    return t

def roster(value):
    return {str(k): str(v) for k, v in value.items()}

def collect(root):
    base = root / "data"
    predictions = base / "mrt_research/micro_forward/snapshots"
    results = base / "mrt_teacher/results"
    exclusions, rows = Counter(), []
    daily_cache = {}
    for path in sorted(predictions.glob("*.json")):
        try:
            s = read(path)
            rid = str(s["race_id"])
            if rid != path.stem or not re.fullmatch(r"\d{12}", rid):
                raise ValueError("race_id")
            if s.get("frozen") is not True or s.get("pre_race") is not True:
                raise ValueError("not_frozen")
            if timestamp(s["generated_at"]) > timestamp(s["sales_close_at"]) - timedelta(minutes=10):
                raise ValueError("after_decision")
            day = rid[:4] + "-" + rid[4:6] + "-" + rid[6:8]
            if day not in daily_cache:
                dp = base / "mrt" / day / "results.json"
                daily_cache[day] = {}
                if dp.is_file():
                    payload = read(dp)
                    if payload.get("schema") != "tk-mrt-results/v1" or payload.get("date") != day:
                        raise ValueError("invalid_daily_schema")
                    for item in payload["results"]:
                        key = str(item["race_id"])
                        if key in daily_cache[day]:
                            raise ValueError("duplicate_daily_result")
                        daily_cache[day][key] = item
            f = daily_cache[day].get(rid)
            source = "daily"
            if f is None:
                rp = results / path.name
                if not rp.is_file():
                    raise ValueError("missing_result")
                f = read(rp)
                source = "teacher"
            if str(f["race_id"]) != rid or f.get("status") != "final":
                raise ValueError("not_final_or_id")
            if roster(s["roster"]) != roster(f["roster"]):
                raise ValueError("roster_mismatch")
            wins = set()
            combos = list(f["payouts"]) if source == "daily" else [p[1] for p in f["payment_rows"] if p[0] == "３連単"]
            for combo in combos:
                if not re.fullmatch(r"[1-9][>\\-][1-9][>\\-][1-9]", str(combo)):
                    raise ValueError("invalid_result")
                cars = tuple(map(int, re.findall(r"\d+", str(combo))))
                if len(set(cars)) != 3 or not all(str(c) in s["roster"] for c in cars):
                    raise ValueError("invalid_result")
                if source == "daily" and [f["ranks"].get(str(c)) for c in cars] != [1, 2, 3]:
                    raise ValueError("rank_payout_mismatch")
                wins.add(cars)
            if len(wins) != 1:
                raise ValueError("missing_or_multiple_trifecta")
            tickets = s["methods"]["A_original"]
            seen, selected = set(), []
            for x in tickets:
                cars = tuple(map(int, x["cars"]))
                score = float(x["allocation_score"])
                if (len(cars) != 3 or len(set(cars)) != 3
                    or not all(str(c) in s["roster"] for c in cars)
                    or cars in seen or not math.isfinite(score) or score < 0):
                    raise ValueError("invalid_candidate")
                seen.add(cars)
                selected.append({"score": score, "hit": int(cars in wins)})
            if not selected:
                raise ValueError("empty_candidates")
            selected.sort(key=lambda x: -x["score"])
            rows.append({"race_id": rid, "date": rid[:8],
                         "result_source": source,
                         "result_observed_at": max(timestamp(f.get("first_observed_at", f["checked_at"])), timestamp(f["checked_at"])).isoformat(),
                         "field_size": s.get("field_size"),
                         "race_class": s.get("race_class"),
                         "protocol": [s.get("protocol_id"), s.get("model_sha256"), s.get("engine_sha256")],
                         "tickets": selected})
        except (ValueError, TypeError, KeyError, IndexError, OSError) as e:
            exclusions[str(e) if isinstance(e, ValueError) else type(e).__name__] += 1
    return rows, exclusions

def summarize(races):
    tickets = [x for r in races for x in r["tickets"]]
    bins = []
    for lo, hi in zip(BINS, BINS[1:]):
        group = [x for x in tickets if lo <= x["score"] < hi]
        n, h = len(group), sum(x["hit"] for x in group)
        bins.append({"lower": lo, "upper": hi if math.isfinite(hi) else None,
                     "tickets": n, "hits": h,
                     "mean_score": sum(x["score"] for x in group)/n if n else None,
                     "observed_rate": h/n if n else None})
    return {"races": len(races), "tickets": len(tickets),
            "hit_races": sum(any(x["hit"] for x in r["tickets"]) for r in races),
            "result_sources": dict(Counter(r["result_source"] for r in races)),
            "bins": bins}

def walk_forward(races):
    # One model/engine/protocol version at a time. Expanding history; no same-day leakage.
    days = sorted({r["date"] for r in races})
    reports = []
    for day in days:
        cutoff = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone(timedelta(hours=9)))
        train = [r for r in races if r["date"] < day and timestamp(r["result_observed_at"]) < cutoff]
        test = [r for r in races if r["date"] == day]
        if len(train) < 100 or len({r["date"] for r in train}) < 3:
            reports.append({"date": day, "state": "insufficient_training", "train_races": len(train)})
            continue
        tb = summarize(train)["bins"]
        # Beta(1,1) smoothing for diagnostic candidate-wise calibration only.
        # Not a joint distribution over all possible outcomes.
        probs = [(b["hits"]+1)/(b["tickets"]+2) for b in tb]
        y, p = [], []
        for race in test:
            for x in race["tickets"]:
                i = next(i for i,(lo,hi) in enumerate(zip(BINS,BINS[1:])) if lo <= x["score"] < hi)
                y.append(x["hit"])
                p.append(probs[i])
        base_rate = (sum(x["hit"] for r in train for x in r["tickets"])+1)/(sum(len(r["tickets"]) for r in train)+2)
        def metrics(pred):
            return {"brier": sum((a-b)**2 for a,b in zip(y,pred))/len(y),
                    "log_loss": -sum(a*math.log(b)+(1-a)*math.log1p(-b) for a,b in zip(y,pred))/len(y)}
        reports.append({"date": day, "state":"evaluated", "train_races":len(train),
                        "test_races":len(test), "test_tickets":len(y),
                        "bin_probabilities":probs, "calibrated":metrics(p),
                        "constant_baseline":metrics([base_rate]*len(y))})
    return reports

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    rows, exc=collect(args.root)
    groups=defaultdict(list)
    for row in rows:
        groups[tuple(row["protocol"])].append(row)
    report={"paper_only":True,"automatic_promotion":False,"bets_placed":False,
            "candidate_only":True,"exclusions":dict(exc),"total":summarize(rows),
            "protocols":[{"identity":list(k),"summary":summarize(v),
                          "walk_forward":walk_forward(v)} for k,v in groups.items()]}
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
