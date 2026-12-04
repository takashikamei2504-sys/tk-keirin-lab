"""Micro Value: offline calibration audit, no betting or deployment.

Run from repository root:
    python research/micro_value/audit.py --out micro_value_audit.json
Only frozen pre-decision predictions and matching final result files are used.
"""
import argparse
import json
import math
import re
import random
from hashlib import sha256
from itertools import permutations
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
                selected.append({"score": score, "hit": int(cars in wins), "cars": "-".join(map(str,cars))})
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

def market_audit(root, races):
    # Diagnostic comparison only, no ticket selection or staking.
    base = root / "data/mrt_odds"
    evaluation = read(base / "A_evaluation/latest.json")
    index = {r["race_id"]: r for r in races}
    records, exclusions, excluded_races, seen_races = [], Counter(), [], set()
    paper_rows = []
    settlement_cache = {}
    for trial in evaluation["trials"].values():
        for row in trial["rows"]:
            rid = row["race_id"]
            try:
                if rid in seen_races:
                    raise ValueError("duplicate_evaluation_race")
                seen_races.add(rid)
                if rid not in index:
                    raise ValueError("race_excluded_from_calibration")
                race = index[rid]
                day = row["date"]
                snapshot = read(root / "data/mrt_research/micro_forward/snapshots" / (rid+".json"))
                digest = row["quote_sha256"]
                files = list((base/"snapshots"/day/rid).glob("*-"+digest[:12]+".json"))
                if len(files) != 1:
                    raise ValueError("quote_missing_or_duplicate")
                q = read(files[0])
                if sha256(json.dumps(q,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest() != digest:
                    raise ValueError("quote_digest")
                if q["race_id"] != rid or q["identity_sha256"] != snapshot["identity_sha256"] or roster(q["roster"]) != roster(snapshot["roster"]):
                    raise ValueError("quote_identity")
                if (q["state"],q["market"],q["pool"]) != ("live","trifecta","all"):
                    raise ValueError("quote_state")
                decision = timestamp(row["decision_at"])
                close = timestamp(snapshot["sales_close_at"])
                if decision != close-timedelta(minutes=10):
                    raise ValueError("decision_time")
                if not timestamp(snapshot["generated_at"]) <= timestamp(q["captured_at"]) <= decision or not timestamp(q["published_at"]) <= timestamp(q["captured_at"]):
                    raise ValueError("quote_chronology")
                if decision-timestamp(q["published_at"]) > timedelta(minutes=20):
                    raise ValueError("stale_quote")
                expected = {"-".join(t) for t in permutations(snapshot["roster"],3)}
                if set(q["odds"]) != expected or any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<1 for v in q["odds"].values()):
                    raise ValueError("market_incomplete")
                inv = {k:1/v for k,v in q["odds"].items()}
                norm = sum(inv.values())
                cutoff = datetime.strptime(race["date"],"%Y%m%d").replace(tzinfo=timezone(timedelta(hours=9)))
                train = [r for r in races if r["protocol"]==race["protocol"] and r["date"]<race["date"] and timestamp(r["result_observed_at"])<cutoff]
                if len(train)<100 or len({r["date"] for r in train})<3:
                    raise ValueError("insufficient_training")
                bins = summarize(train)["bins"]
                probs = [(b["hits"]+1)/(b["tickets"]+2) for b in bins]
                # Compare full-race probability distributions, including the
                # residual "outside original candidates" class. No bets.
                candidate_records = []
                for x in race["tickets"]:
                    i = next(i for i,(lo,hi) in enumerate(zip(BINS,BINS[1:])) if lo<=x["score"]<hi)
                    m = inv[x["cars"]]/norm
                    p = probs[i]
                    candidate_records.append({"race_id":rid,"date":day,"y":x["hit"],"market":m,"calibrated":p,"blend_50":(p+m)/2,"raw_score":min(1-1e-9,max(1e-9,x["score"]))})
                # Two-stage alternative: estimate coverage separately using
                # prior observed races; allocate conditional mass within candidates.
                # Fixed buckets and shrinkage are exploratory, not tuned on outcomes.
                mass = sum(x["score"] for x in race["tickets"])
                def mass_bucket(v):
                    return 0 if v < .35 else 1 if v < .50 else 2 if v < .65 else 3
                coverage_train = [r for r in train if r["field_size"]==race["field_size"]]
                if not coverage_train:
                    coverage_train=train
                group = [r for r in coverage_train if mass_bucket(sum(x["score"] for x in r["tickets"]))==mass_bucket(mass)]
                def hit_count(rs):
                    return sum(any(x["hit"] for x in r["tickets"]) for r in rs)
                prior = (hit_count(coverage_train)+1)/(len(coverage_train)+2)
                coverage = (hit_count(group)+20*prior)/(len(group)+20)
                m_mass = sum(x["market"] for x in candidate_records)
                p_mass = sum(x["calibrated"] for x in candidate_records)
                raw_mass = sum(x["raw_score"] for x in candidate_records)
                p_scale = max(1.0,p_mass/(1-1e-6))
                raw_scale = max(1.0,raw_mass/(1-1e-6))
                for x in candidate_records:
                    x["coherent_value"] = x["calibrated"]/p_scale
                    x["coherent_raw"] = x["raw_score"]/raw_scale
                    x["coherent_fusion"] = (x["market"]+x["coherent_value"])/2
                    x["raw_fusion"] = (x["market"]+x["coherent_raw"])/2
                    x["two_stage"] = coverage*x["calibrated"]/p_mass
                    x["two_stage_fusion"] = (x["market"]+x["two_stage"])/2
                residual = {"race_id":rid,"date":day,"y":1-sum(x["y"] for x in candidate_records),
                            "market":1-m_mass,"coherent_value":1-p_mass/p_scale,"coherent_raw":1-raw_mass/raw_scale}
                residual["coherent_fusion"]=(residual["market"]+residual["coherent_value"])/2
                residual["raw_fusion"]=(residual["market"]+residual["coherent_raw"])/2
                residual["two_stage"] = 1-coverage
                residual["two_stage_fusion"] = (residual["market"]+residual["two_stage"])/2
                for x in candidate_records:
                    x["outside"] = False
                residual["outside"] = True
                records.extend(candidate_records+[residual])
                # Fixed retrospective paper policies, not prospectively frozen.
                # Outcome fields are used solely for settlement after selection.
                if day not in settlement_cache:
                    settlement_cache[day] = {z["race_id"]:z for z in read(root/"data/mrt"/day/"results.json")["results"]}
                result = settlement_cache[day][rid]
                payouts = result["payouts"]
                if result["status"] != "final" or roster(result["roster"]) != roster(snapshot["roster"]):
                    raise ValueError("paper_settlement_identity")
                if len(payouts)!=1 or max(payouts.values())!=row["winning_pay100_max"]:
                    raise ValueError("paper_settlement_payout")
                if any(x["hit"] != int(x["cars"] in payouts) for x in race["tickets"]):
                    raise ValueError("paper_settlement_label")
                policies = {"flat_all":list(range(len(candidate_records)))}
                for model in ("coherent_fusion","two_stage_fusion","market"):
                    for threshold in (1.0,1.2):
                        key=f"{model}_ev{threshold:.1f}"
                        policies[key]=[i for i,x in enumerate(candidate_records)
                                       if x[model]*q["odds"][race["tickets"][i]["cars"]] >= threshold]
                paper = {"race_id":rid,"date":day,"policies":{}}
                for name, ids in policies.items():
                    pay=sum(payouts.get(race["tickets"][i]["cars"],0) for i in ids)
                    paper["policies"][name]={"stake":100*len(ids),"payout":pay}
                for name in ("A_original","A_odds"):
                    paper["policies"][name]={"stake":row[name]["stake_yen"],"payout":row[name]["payout_yen"]}
                paper_rows.append(paper)
            except (KeyError,ValueError,TypeError,OSError) as e:
                reason = str(e) if isinstance(e,ValueError) else type(e).__name__
                exclusions[reason] += 1
                excluded_races.append({"race_id":rid,"reason":reason})
    def report(rs):
        rs=[r for r in rs if not r["outside"]]
        n=len(rs)
        return {"races":len({r["race_id"] for r in rs}),"tickets":n,"metrics":{k:{"brier":sum((r["y"]-r[k])**2 for r in rs)/n,"log_loss":-sum(r["y"]*math.log(r[k])+(1-r["y"])*math.log1p(-r[k]) for r in rs)/n} for k in ("market","calibrated","blend_50","raw_score")} if n else {}}
    def race_report(rs):
        n = len({r["race_id"] for r in rs})
        metrics = {}
        if n:
            for k in ("market","coherent_value","coherent_raw","coherent_fusion","raw_fusion","two_stage","two_stage_fusion"):
                metrics[k] = {"multiclass_brier":sum((r["y"]-r[k])**2 for r in rs)/n,
                              "race_log_loss":-sum(math.log(max(1e-15,r[k])) for r in rs if r["y"])/n}
        return {"races":n,"metrics":metrics}
    def uncertainty(rs):
        # Paired race-level differences. Day blocks preserve within-day
        # dependence; with few days the intervals are descriptive only.
        by_race = defaultdict(list)
        for x in rs:
            by_race[x["race_id"]].append(x)
        blocks = defaultdict(list)
        for group in by_race.values():
            winner = next(x for x in group if x["y"])
            blocks[winner["date"]].append({
                k:math.log(max(1e-15,winner["market"]))-math.log(max(1e-15,winner[k]))
                for k in ("coherent_fusion","raw_fusion","two_stage","two_stage_fusion")})
        if not blocks:
            return {}
        days = sorted(blocks)
        rng=random.Random(20261204)
        output={}
        for k in ("coherent_fusion","raw_fusion","two_stage","two_stage_fusion"):
            values=[x[k] for d in days for x in blocks[d]]
            draws=[]
            for _ in range(2000):
                sample=[x[k] for d in rng.choices(days,k=len(days)) for x in blocks[d]]
                draws.append(sum(sample)/len(sample))
            draws.sort()
            output[k]={"mean_difference_vs_market":sum(values)/len(values),
                       "day_block_interval_95":[draws[50],draws[1949]],
                       "days":len(days),"races":len(values),
                       "exploratory_only":True}
        return output
    def paper_report(rows):
        if not rows:
            return {}
        out={}
        for k in rows[0]["policies"]:
            entries=[r["policies"][k] for r in rows]
            stake=sum(x["stake"] for x in entries)
            paid=sum(x["payout"] for x in entries)
            bought=sum(x["stake"]>0 for x in entries)
            hits=sum(x["payout"]>0 for x in entries)
            # Remove the largest actual single-race return for each policy.
            peak=max(entries,key=lambda x:x["payout"])
            reduced_stake=stake-peak["stake"]
            out[k]={"eligible_races":len(rows),"purchased_races":bought,
                    "hit_races":hits,"stake_yen":stake,"payout_yen":paid,
                    "roi_percent":100*paid/stake if stake else None,
                    "profit_yen":paid-stake,
                    "roi_excluding_own_largest_payout_race_percent":100*(paid-peak["payout"])/reduced_stake if reduced_stake>0 else None}
        return out
    dates=sorted({r["date"] for r in records})
    return {"candidate_only":True,"exclusions":dict(exclusions),"excluded_races":excluded_races,"total":report(records),"by_date":{d:report([r for r in records if r["date"]==d]) for d in dates},
            "paper_replay":{"retrospective_exploratory_only":True,"prospectively_frozen":False,"unit_yen":100,"total":paper_report(paper_rows),"by_date":{d:paper_report([r for r in paper_rows if r["date"]==d]) for d in dates}},
            "race_distribution_audit":{"outside_candidates_class":True,"paired_day_block_uncertainty":uncertainty(records),"total":race_report(records),"by_date":{d:race_report([r for r in records if r["date"]==d]) for d in dates}}}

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
            "market_audit":market_audit(args.root,rows),
            "protocols":[{"identity":list(k),"summary":summarize(v),
                          "walk_forward":walk_forward(v)} for k,v in groups.items()]}
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
