"""Bounded, read-only pilot of archived market data. No betting or promotion."""
import collections
import datetime as dt
import itertools
import json
import math
from pathlib import Path
import re
import tarfile
import tempfile
import time as monotonic_time
from urllib.request import Request, urlopen

from abyss_collapse_audit import join, time

ROOT = Path(__file__).resolve().parents[1]
# Fixed archive window; do not choose dates by payout results.
DAYS = tuple((dt.date(2026,11,29)+dt.timedelta(days=i)).isoformat() for i in range(16))
SPLIT = "2026-12-08"
MAX_ARCHIVE_SECONDS = 45
BASE = "https://micro-odds-production.up.railway.app/api/archive/"
LIMIT = 24 * 1024 * 1024
MEMBER_LIMIT = 1024 * 1024


def matched_quote(q, p):
    a = p["input"]
    cars = sorted(map(int, a["roster"]))
    roster = {str(c): str(a["entry"]["players"][str(c)]["rider_id"]) for c in cars}
    if (q.get("schema"), q.get("market"), q.get("state"), q.get("pool")) != (
        "tk-mrt-trifecta-quote/v1", "trifecta", "live", "all"):
        raise ValueError("not live full pool")
    if q["race_id"] != p["race_id"] or q["identity_sha256"] != p["identity_sha256"] or q["roster"] != roster:
        raise ValueError("quote identity")
    cutoff = min(time(p["sales_close_at"]), time(q["sales_close_at"])) - dt.timedelta(minutes=10)
    pub, cap = time(q["published_at"]), time(q["captured_at"])
    if not time(p["generated_at"]) <= cap <= cutoff or not pub <= cap or cutoff-pub > dt.timedelta(minutes=20):
        raise ValueError("quote timing")
    if time(q["sales_close_at"]) > time(p["sales_close_at"]):
        raise ValueError("quote close mismatch")
    odds = q["odds"]
    expected = {"-".join(map(str,t)) for t in itertools.permutations(cars,3)}
    if set(odds) != expected or any(type(v) not in (int,float) or not math.isfinite(v) or not 1<=v<=1e8 for v in odds.values()):
        raise ValueError("incomplete market")
    return cap, odds


def archive_quotes(day, originals):
    selected, rejected = {}, collections.Counter()
    started = monotonic_time.monotonic()
    with tempfile.TemporaryFile() as buf:
        with urlopen(Request(BASE+day, headers={"User-Agent":"ABYSS-read-only-research/1.0"}), timeout=30) as resp:
            while chunk := resp.read(65536):
                if monotonic_time.monotonic()-started > MAX_ARCHIVE_SECONDS:
                    raise ValueError("archive total time limit")
                if buf.tell()+len(chunk)>LIMIT:
                    raise ValueError("archive exceeds limit")
                buf.write(chunk)
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r|gz") as archive:
            for i, member in enumerate(archive):
                if i>=30000:
                    raise ValueError("archive member limit")
                m = re.fullmatch(r"data/mrt_odds/snapshots/"+day+r"/(\d{12})/[^/]+\.json", member.name)
                if not m or not member.isfile():
                    continue
                rid = m[1]
                if rid not in originals or member.size>MEMBER_LIMIT:
                    continue
                try:
                    q = json.load(archive.extractfile(member))
                    cap, odds = matched_quote(q, originals[rid][0])
                    prior = selected.get(rid)
                    if prior is None or cap>prior[0]:
                        selected[rid]=(cap,odds)
                except (ValueError,KeyError,TypeError,OverflowError) as ex:
                    rejected[str(ex) if isinstance(ex,ValueError) else type(ex).__name__]+=1
    return selected,dict(rejected)


def diagnostic(rows):
    if not rows:
        return {"n":0}
    n = len(rows)
    return {"n":n,
            "mean_normalized_entropy":sum(r["entropy"] for r in rows)/n,
            "mean_top10_market_mass":sum(r["top10"] for r in rows)/n,
            "mean_market_mass_quote_odds_ge100":sum(r["mass100"] for r in rows)/n,
            "mean_market_mass_quote_odds_ge300":sum(r["mass300"] for r in rows)/n,
            "actual_payout_ge10000":sum(r["high100"] for r in rows)/n,
            "actual_payout_ge30000":sum(r["high300"] for r in rows)/n,
            "actual_winner_quote_odds_ge100":sum(r["win100"] for r in rows)/n,
            "actual_winner_quote_odds_ge300":sum(r["win300"] for r in rows)/n,
            "winner_in_quote_top10":sum(r["winner_top10"] for r in rows)/n}


def market_forecast(rows):
    """Compare full ordered-outcome probability distributions, not wagering returns.

    Temperature fit uses only early rows and a fixed small grid.
    Later dates are retrospective, not a fresh prospective test.
    """
    def distribution(odds, alpha):
        values=[v ** (-alpha) for v in odds]
        total=sum(values)
        return [v/total for v in values]

    def score(rs, alpha):
        if not rs:
            return None
        n=len(rs)
        logloss=brier=0.0
        buckets={k:[0.0,0,0] for k in ("top10","odds_ge100","odds_ge300")}
        for r in rs:
            p=distribution(r["odds_values"],alpha)
            winner=r["winner_index"]
            logloss-=math.log(p[winner])
            brier+=sum(v*v for v in p)-2*p[winner]+1
            for key,indices in (("top10",range(10)),
                ("odds_ge100",[i for i,v in enumerate(r["odds_values"]) if v>=100]),
                ("odds_ge300",[i for i,v in enumerate(r["odds_values"]) if v>=300])):
                buckets[key][0]+=sum(p[i] for i in indices)
                buckets[key][1]+=int(winner in indices)
                buckets[key][2]+=1
        return {"n":n,"logloss":logloss/n,"multiclass_brier":brier/n,
            "bands":{k:{"predicted":v[0]/n,"actual":v[1]/n} for k,v in buckets.items()}}
    train=[r for r in rows if r["date"]<SPLIT]
    test=[r for r in rows if r["date"]>=SPLIT]
    if len(train)<100 or len(test)<100:
        return {"status":"insufficient_sample","train":len(train),"test":len(test)}
    grid=(0.8,0.9,1.0,1.1,1.2,1.3,1.4)
    fit={str(a):score(train,a)["logloss"] for a in grid}
    alpha=min(grid,key=lambda a:(fit[str(a)],abs(a-1),a))
    return {"status":"retrospective","split":SPLIT,"train":len(train),"test":len(test),
            "fixed_grid_training_logloss":fit,"fitted_exponent":alpha,
            "train_market":score(train,1.0),"train_calibrated":score(train,alpha),
            "test_market":score(test,1.0),"test_calibrated":score(test,alpha)}


def conditional_diagnostic(rows):
    def label(r):
        f=r["features"]
        return "".join(str(int(x)) for x in (
            f["score_gap"]=="lt1",
            f["top_line_leader_B_proxy"]=="lt0.30",
            int(f["line_count"])>=4))
    return {k:diagnostic([r for r in rows if label(r)==k]) for k in
            (format(i,"03b") for i in range(8))}


def run():
    report = {"schema":"abyss-market-pilot/v1","days":{}, "note":"Normalized inverse odds are market proxies, not calibrated true probabilities. Quote bands and actual payout bands are distinct. Descriptive only."}
    all_rows=[]
    for day in DAYS:
        try:
            folder=ROOT/"data/mrt"/day
            idx=json.loads((folder/"index.json").read_text())["races"]
            results={r["race_id"]:r for r in json.loads((folder/"results.json").read_text())["results"]}
            originals={}
            for m in idx:
                rid=m["race_id"]
                name=m.get("file")
                if not name or Path(name).name!=name or not name.startswith(rid+"-") or rid not in results:
                    continue
                try:
                    p=json.loads((folder/name).read_text())
                    row=join(p,results[rid],m)
                    originals[rid]=(p,row)
                except (ValueError,KeyError,TypeError,OSError,IndexError):
                    continue
            selected,rejected=archive_quotes(day,originals)
            rows=[]
            for rid,(_,odds) in selected.items():
                _,row=originals[rid]
                z=sum(1/v for v in odds.values())
                weights={k:1/v/z for k,v in odds.items()}
                ranked=sorted(weights,key=lambda k:(-weights[k],k))
                win,pay=next(iter(results[rid]["payouts"].items()))
                rows.append({"field":row["field"],"date":day,"features":row["features"],
                    "odds_values":[odds[k] for k in ranked],"winner_index":ranked.index(win),
                    "entropy":-sum(v*math.log(v) for v in weights.values())/math.log(len(weights)),
                    "top10":sum(weights[k] for k in ranked[:10]),
                    "mass100":sum(v for k,v in weights.items() if odds[k]>=100),
                    "mass300":sum(v for k,v in weights.items() if odds[k]>=300),
                    "high100":int(pay>=10000),"high300":int(pay>=30000),
                    "win100":int(odds[win]>=100),"win300":int(odds[win]>=300),"winner_top10":int(win in ranked[:10])})
            all_rows.extend(rows)
            report["days"][day]={"eligible":len(originals),"matched":len(rows),"rejected_quotes":rejected,
                                  "fields":{str(f):diagnostic([r for r in rows if r["field"]==f]) for f in (7,9)}}
        except (OSError,ValueError,KeyError,TypeError,tarfile.TarError) as ex:
            report["days"][day]={"status":"unavailable","error_type":type(ex).__name__}
    report["fields"]={str(f):diagnostic([r for r in all_rows if r["field"]==f]) for f in (7,9)}
    report["market_forecast"]={str(f):market_forecast([r for r in all_rows if r["field"]==f]) for f in (7,9)}
    report["conditional"]={str(f):{
        "all":conditional_diagnostic([r for r in all_rows if r["field"]==f]),
        "early":conditional_diagnostic([r for r in all_rows if r["field"]==f and r["date"]<SPLIT]),
        "later":conditional_diagnostic([r for r in all_rows if r["field"]==f and r["date"]>=SPLIT])
    } for f in (7,9)}
    return report


if __name__=="__main__":
    print(json.dumps(run(),ensure_ascii=False,allow_nan=False))
