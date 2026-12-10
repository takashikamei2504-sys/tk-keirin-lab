"""Micro Select v0: retrospective, paper-only diagnostic. No production writes.
Run from repository root:
python research/micro_select/audit.py --input data/mrt_odds/A_evaluation/latest.json --out /tmp/micro_select.json
"""
import argparse
import hashlib
import json
from pathlib import Path
from datetime import date

SCHEMA = "tk-micro-A-odds-forward-evaluation/v1"
SPLIT = "2026-12-04"
METHODS = ("A_original", "A_odds")
BANDS = ((0, 5000), (5000, 7000), (7000, 9000), (9000, None))

def ratio(p, s):
    return 100 * p / s if s else None

def validate(rows):
    seen = set()
    for r in rows:
        rid = r["race_id"]
        if not isinstance(rid, str) or len(rid) != 12 or not rid.isascii() or not rid.isdigit() or rid in seen:
            raise ValueError("invalid or duplicate race ID")
        seen.add(rid)
        d = date.fromisoformat(r["date"])
        if d.strftime("%Y%m%d") != rid[:8]:
            raise ValueError("race date mismatch")
        for method in METHODS:
            a = r[method]
            s, p = a["stake_yen"], a["payout_yen"]
            if type(s) is not int or type(p) is not int or s < 0 or p < 0 or (s == 0 and p > 0):
                raise ValueError("invalid settlement")
            if a["net_yen"] != p-s or type(a["hit"]) is not bool or type(a["gami"]) is not bool:
                raise ValueError("invalid settlement flags")
            if a["hit"] != (p > 0) or a["gami"] != (0 < p < s):
                raise ValueError("inconsistent settlement flags")

def stats(rows, method):
    a = [r[method] for r in rows]
    s = sum(x["stake_yen"] for x in a)
    p = sum(x["payout_yen"] for x in a)
    peak = max(a, key=lambda x: x["payout_yen"], default=None)
    purchased = sum(x["stake_yen"] > 0 for x in a)
    hits = sum(x["hit"] for x in a)
    return {"races": len(rows), "purchased": purchased, "hits": hits,
            "hit_rate_purchased": ratio(hits, purchased),
            "stake": s, "payout": p, "net": p-s, "roi": ratio(p,s),
            "gami": sum(x["gami"] for x in a),
            "profitable": sum(x["net_yen"] > 0 for x in a),
            "break_even_purchased": sum(x["stake_yen"] > 0 and x["net_yen"] == 0 for x in a),
            "roi_excluding_largest_payout_race": ratio(p-peak["payout_yen"], s-peak["stake_yen"]) if peak else None}

def compare(rows):
    return {m: stats(rows, m) for m in METHODS}

def report(payload):
    if payload.get("schema") != SCHEMA or payload.get("historical_replay_included") is not False:
        raise ValueError("unexpected source schema or historical backfill")
    output = {}
    for key, trial in sorted(payload["trials"].items()):
        rows = sorted(trial["rows"], key=lambda r: r["race_id"])
        validate(rows)
        cohorts = {"all": rows, "early": [r for r in rows if r["date"] < SPLIT],
                   "later": [r for r in rows if r["date"] >= SPLIT]}
        result = {}
        for name, rs in cohorts.items():
            # This cut was identified on already observed data. It is NOT a validated policy.
            outside_mid = [r for r in rs if not 7000 <= r["A_odds"]["stake_yen"] < 9000]
            result[name] = {"all": compare(rs), "outside_mid_band_exploratory": compare(outside_mid),
                            "bands": [{"lower": lo, "upper_exclusive": hi, "metrics": compare([
                                r for r in rs if r["A_odds"]["stake_yen"] >= lo and
                                (hi is None or r["A_odds"]["stake_yen"] < hi)])} for lo,hi in BANDS]}
        output[key] = result
    return {"schema": "tk-micro-select-diagnostic/v0", "paper_only": True,
            "automatic_promotion": False, "independent_holdout": False,
            "source_checked_at": payload["checked_at"], "split_date": SPLIT, "trials": output}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    raw = args.input.read_bytes()
    result = report(json.loads(raw))
    result["source_sha256"] = hashlib.sha256(raw).hexdigest()
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")

if __name__ == "__main__":
    main()
