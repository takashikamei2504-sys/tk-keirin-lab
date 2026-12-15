"""ABYSS B-COLLAPSE: read-only descriptive research, not a prediction engine.

Run from repository root:
  python scripts/abyss_collapse_audit.py --start 2026-11-24 --end 2026-12-14
No model promotion, odds prediction, betting, or production writes.
"""
import argparse
import collections
import datetime as dt
import json
import math
from pathlib import Path


def time(s):
    t = dt.datetime.fromisoformat(s)
    if t.utcoffset() is None:
        raise ValueError("naive timestamp")
    return t


def num(x):
    if x is None or isinstance(x, bool):
        raise ValueError("missing number")
    y = float(x)
    if not math.isfinite(y) or y < 0:
        raise ValueError("invalid number")
    return y


def join(snapshot, result, manifest):
    a = snapshot["input"]
    rid = snapshot["race_id"]
    if not (rid == a["race_id"] == result["race_id"] == manifest["race_id"]):
        raise ValueError("race identity")
    if a["date"] != rid[:8]:
        raise ValueError("date identity")
    if not snapshot.get("identity_sha256") or snapshot["identity_sha256"] != manifest.get("identity_sha256"):
        raise ValueError("manifest identity")
    if snapshot.get("pre_race") is not True or not (
        time(snapshot["entry_observed_at"]) <= time(snapshot["generated_at"])
        < time(snapshot["sales_close_at"]) < time(snapshot["start_at"])
    ):
        raise ValueError("not verified pre-close")
    cars = list(map(int, a["roster"]))
    if len(cars) not in (7, 9) or len(set(cars)) != len(cars):
        raise ValueError("field size")
    players = a["entry"]["players"]
    ids = {str(c): str(players[str(c)]["rider_id"]) for c in cars}
    if len(set(ids.values())) != len(cars) or ids != {str(c): str(v) for c, v in result["roster"].items()}:
        raise ValueError("roster mismatch")
    if result["status"] != "final" or result.get("statuses") or len(result["payouts"]) != 1:
        raise ValueError("nonstandard result")
    lines = [list(map(int, q)) for q in a["lines"]]
    if any(not q for q in lines) or sorted(c for q in lines for c in q) != sorted(cars) or a.get("unknown_cars"):
        raise ValueError("line partition")
    win, pay = next(iter(result["payouts"].items()))
    win = tuple(map(int, win.split("-")))
    if len(win) != 3 or len(set(win)) != 3 or not set(win) <= set(cars) or num(pay) <= 0:
        raise ValueError("payout identity")
    back = result.get("back")
    if not isinstance(back, list) or len(back) != 1 or int(back[0]) not in cars:
        raise ValueError("B missing")
    back = int(back[0])
    p = {c: players[str(c)] for c in cars}
    scores = {c: num(p[c]["score"]) for c in cars}
    ranked = sorted(cars, key=lambda c: (-scores[c], c))
    top = ranked[0]
    top_line = next(q for q in lines if top in q)
    rates = {}
    for c in (q[0] for q in lines):
        denom = sum(num(p[c][k]) for k in ("wins", "seconds", "thirds", "out"))
        if denom <= 0:
            raise ValueError("B proxy denominator")
        rates[c] = num(p[c]["B"]) / denom
        if rates[c] > 1:
            raise ValueError("B proxy range")
    leaders = sorted(rates, key=lambda c: (-rates[c], c))
    first = leaders[0]
    runner = rates[leaders[1]] if len(leaders) > 1 else 0.0
    gap = rates[first] - runner
    line_id = {c: i for i, q in enumerate(lines) for c in q}
    return {
        "race_id": rid, "date": a["date"], "field": len(cars),
        "race_class": a["entry"].get("race_class") or "unknown",
        "venue": str(a.get("venue", "unknown")),
        "features": {
            "line_count": str(len(lines)),
            "max_line_length": str(max(map(len, lines))),
            "top_line_length": str(len(top_line)),
            "top_score_is_leader": str(top == top_line[0]),
            "score_gap": "lt1" if scores[top]-scores[ranked[1]] < 1 else
                         "1to3" if scores[top]-scores[ranked[1]] < 3 else "ge3",
            "leader_B_proxy_gap": "lt0.10" if gap < .10 else "0.10to0.25" if gap < .25 else "ge0.25",
            "rival_B_proxy": "lt0.30" if runner < .30 else "ge0.30",
            "top_line_leader_B_proxy": "lt0.30" if rates[top_line[0]] < .30 else "ge0.30",
            "top_line_second_minus_leader": "singleton" if len(top_line)<2 else
                  "second_higher" if scores[top_line[1]] > scores[top_line[0]] else "second_not_higher",
            "top_line_leader_has_rival": str(any(c != top_line[0] and v >= .30 for c,v in rates.items())),
        },
        "oracle": {
            "top_score_car": str(top),
            "top_line_leader_car": str(top_line[0]),
            "car1_line_position": str(next((q.index(1) for q in lines if 1 in q), -1)),
            "odd_leaders": str(sum(c % 2 for c in leaders)),
            "top_two_same_parity": str(ranked[0] % 2 == ranked[1] % 2),
        },
        "outcomes": {
            "B_out": int(back not in win),
            "B_proxy_top_correct": int(first == back),
            "top_score_out": int(top not in win),
            "top_score_line_no_podium": int(not set(top_line).intersection(win)),
            "different_line_12": int(line_id[win[0]] != line_id[win[1]]),
            "three_distinct_lines": int(len({line_id[c] for c in win}) == 3),
            "payout_ge_10000": int(pay >= 10000),
            "payout_ge_30000": int(pay >= 30000),
        },
    }


def summarize(rows):
    keys = ("B_out","B_proxy_top_correct","top_score_out","top_score_line_no_podium",
            "different_line_12","three_distinct_lines","payout_ge_10000","payout_ge_30000")
    n = len(rows)
    return {"n": n, "counts": {k: sum(r["outcomes"][k] for r in rows) for k in keys},
            "rates": {k: round(sum(r["outcomes"][k] for r in rows)/n, 6) if n else None for k in keys}}


def groups(rows):
    out = {"all": summarize(rows)}
    if not rows:
        return out
    for key in rows[0]["features"]:
        g = collections.defaultdict(list)
        for r in rows:
            g[r["features"][key]].append(r)
        out[key] = {k: summarize(v) for k,v in sorted(g.items())}
    return out


def compound(rows):
    """Fixed, exhaustive 2x2x2 cells. No fitting or threshold search.

    A: top two scores differ by less than 1 point.
    B: top-score rider's line leader B proxy below 0.30.
    C: at least four lines, including singletons.
    Previously inspected dates are descriptive, not a holdout.
    """
    def flags(row):
        f = row["features"]
        return (f["score_gap"] == "lt1",
                f["top_line_leader_B_proxy"] == "lt0.30",
                int(f["line_count"]) >= 4)

    def describe(rs):
        s = summarize(rs)
        n = len(rs)
        s["coverage"] = round(n / len(rows), 6) if rows else None
        # Uniform ordered finish null, conditional on actual line length.
        # This is a combinatorial reference, NOT an ability-adjusted null.
        expected = sum(
            math.comb(r["field"] - int(r["features"]["top_line_length"]), 3)
            / math.comb(r["field"], 3)
            if r["field"] - int(r["features"]["top_line_length"]) >= 3 else 0
            for r in rs
        )
        s["uniform_line_out_expected_count"] = round(expected, 6)
        s["uniform_line_out_expected_rate"] = round(expected / n, 6) if n else None
        s["line_out_observed_expected_ratio"] = round(
            s["counts"]["top_score_line_no_podium"] / expected, 6
        ) if expected else None
        return s

    cells = {format(k, "03b"): [] for k in range(8)}
    by_count = {str(k): [] for k in range(4)}
    for r in rows:
        f = flags(r)
        cells["".join(str(int(x)) for x in f)].append(r)
        by_count[str(sum(f))].append(r)
    return {
        "flags": ["score_gap_lt1", "top_line_leader_B_proxy_lt0.30", "line_count_ge4"],
        "all": describe(rows),
        "cells": {k: describe(v) for k, v in cells.items()},
        "by_count": {k: describe(v) for k, v in by_count.items()},
        "line_length_strata": {
            str(k): {
                "B_proxy_low": describe([r for r in rows if int(r["features"]["top_line_length"]) == k and flags(r)[1]]),
                "B_proxy_other": describe([r for r in rows if int(r["features"]["top_line_length"]) == k and not flags(r)[1]])
            } for k in sorted({int(r["features"]["top_line_length"]) for r in rows})
        }
    }


def forecast_diagnostics(train, test):
    """Retrospective, fixed-split probability audit for high-payout events.
    No final odds, future inputs, ticket selection, or threshold tuning.
    All previously inspected dates are exploratory, not an untouched holdout.
    """
    def categories(r, oracle):
        x = dict(r["features"])
        x["race_class"] = r["race_class"]
        if oracle:
            x.update({"oracle_" + k: v for k, v in r["oracle"].items()})
        return sorted(x.items())

    def sigmoid(x):
        x = max(-35.0, min(35.0, x))
        return 1.0 / (1.0 + math.exp(-x))

    def metrics(y, p):
        n = len(y)
        if not n:
            return None
        p = [min(1-1e-12, max(1e-12, x)) for x in p]
        return {"n": n, "events": sum(y), "mean_probability": round(sum(p)/n, 8),
                "brier": round(sum((a-b)**2 for a,b in zip(y,p))/n, 8),
                "logloss": round(-sum(a*math.log(b)+(1-a)*math.log1p(-b)
                                      for a,b in zip(y,p))/n, 8)}

    result = {}
    for target in ("payout_ge_10000", "payout_ge_30000"):
        y = [r["outcomes"][target] for r in train]
        t = [r["outcomes"][target] for r in test]
        if len(train) < 100 or len(test) < 30 or len(set(y)) < 2:
            result[target] = {"status": "insufficient_sample", "train": len(train), "test": len(test)}
            continue
        prevalence = sum(y)/len(y)
        scores = {"constant": metrics(t, [prevalence]*len(t))}
        for use_oracle in (False, True):
            levels = sorted({pair for r in train for pair in categories(r,use_oracle)})
            lookup = {k:i+1 for i,k in enumerate(levels)}
            def vector(r):
                return [0]+[lookup[k] for k in categories(r,use_oracle) if k in lookup]
            xx = [vector(r) for r in train]
            zz = [vector(r) for r in test]
            w = [0.0]*(len(levels)+1)
            w[0] = math.log(prevalence/(1-prevalence))
            # Fixed L2 penalty, fixed iterations and learning rate; no test tuning.
            for _ in range(500):
                grad = [0.0]*len(w)
                for x, label in zip(xx,y):
                    err = sigmoid(sum(w[i] for i in x))-label
                    for i in x:
                        grad[i] += err
                for i in range(len(w)):
                    w[i] -= .15*(grad[i]/len(y)+(.02*w[i] if i else 0))
            name = "stat_plus_oracle" if use_oracle else "stat_only"
            scores[name] = metrics(t,[sigmoid(sum(w[i] for i in z)) for z in zz])
        result[target] = {"status": "exploratory", "train": len(train), "train_events": sum(y),
                          "test": len(test), "scores": scores}
    return result


def audit(root, start, end, split):
    rows, rejected, seen = [], collections.Counter(), set()
    for folder in sorted((root/"data/mrt").glob("*")):
        if not folder.is_dir() or not start <= folder.name <= end:
            continue
        try:
            idx = json.loads((folder/"index.json").read_text())["races"]
            results = json.loads((folder/"results.json").read_text())["results"]
        except (OSError, ValueError, KeyError):
            rejected["missing_or_invalid_daily_files"] += 1
            continue
        result_ids = collections.Counter(r["race_id"] for r in results)
        lookup = {r["race_id"]:r for r in results}
        for m in idx:
            rid = m["race_id"]
            try:
                if rid[:8] != folder.name.replace("-", ""):
                    raise ValueError("folder date mismatch")
                if rid in seen or result_ids[rid] > 1:
                    raise ValueError("duplicate")
                name = m.get("file")
                if not name or Path(name).name != name or not name.startswith(rid+"-"):
                    raise ValueError("missing valid snapshot")
                if rid not in lookup:
                    raise ValueError("no result")
                p = json.loads((folder/name).read_text())
                row = join(p, lookup[rid], m)
                seen.add(rid)
                rows.append(row)
            except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
                rejected[str(e) if isinstance(e, ValueError) else type(e).__name__] += 1
    report = {"schema":"abyss-collapse-audit/v1", "start":start, "end":end, "split":split,
              "accepted":len(rows), "excluded":dict(rejected),
              "note":"Descriptive retrospective research; score leader is not market favorite. B/count is a proxy, not calibrated probability. No causal or profitability inference.",
              "fields":{}}
    for f in (7,9):
        rs = [r for r in rows if r["field"]==f]
        report["fields"][str(f)] = {
            "discovery":groups([r for r in rs if r["date"]<split.replace("-","")]),
            "later_descriptive":groups([r for r in rs if r["date"]>=split.replace("-","")]),
            "by_class":{c:summarize([r for r in rs if r["race_class"]==c]) for c in sorted({r["race_class"] for r in rs})},
            "all":groups(rs),
            "forecast_diagnostics": forecast_diagnostics(
                [r for r in rs if r["date"]<split.replace("-","")],
                [r for r in rs if r["date"]>=split.replace("-","")]),
            "compound": {
                "all": compound(rs),
                "discovery": compound([r for r in rs if r["date"]<split.replace("-","")]),
                "later_descriptive": compound([r for r in rs if r["date"]>=split.replace("-","")])
            }}
    return report


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument("--start",default="2026-11-24")
    p.add_argument("--end",default="2026-12-14")
    p.add_argument("--split",default="2026-12-08")
    args=p.parse_args()
    start,end,split=(dt.date.fromisoformat(x) for x in (args.start,args.end,args.split))
    if not start < split <= end:
        p.error("require start < split <= end")
    print(json.dumps(audit(args.root,args.start,args.end,args.split),ensure_ascii=False,indent=2,allow_nan=False))
