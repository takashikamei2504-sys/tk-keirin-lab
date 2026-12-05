"""Read-only, independently verified shadow evaluation using GitHub Actions.

Uses gh with the caller's read-only Actions token. No betting or deployment.
Only approved producer commits are admitted; local receipt files are not used.
"""
import argparse
import io
import json
import re
import subprocess
import time
import sys
import zipfile
from urllib.request import urlopen
from urllib.error import HTTPError
from collections import Counter
from pathlib import Path
from audit import read, timestamp
from publication import verify_archive, BRANCH, ALLOWED_BRANCHES, REPO_ID
from settle import settle, MODELS

REPO="takashikamei2504-sys/tk-keirin-lab"
PRODUCER=".github/workflows/micro-value-shadow-probe.yml"

def api(path, paginate=False, binary=False):
    if path.startswith("actions/runs?"):
        path="actions/workflows/micro-value-shadow-probe.yml/runs?"+path.split("?",1)[1]
    args=["gh","api","repos/"+REPO+"/"+path]
    if paginate:
        args.extend(["--paginate","--slurp"])
    # Reads are safe to retry; never print raw response, headers, or credentials.
    for attempt in range(3):
        try:
            response=subprocess.run(args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45)
            break
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            err=getattr(exc,"stderr",b"") or b""
            m=re.search(rb"HTTP (\d{3})",err)
            status=int(m.group(1)) if m else None
            retry=status is None or status in (403,408,429,500,502,503,504)
            print("github_read_error",path.split("?")[0].split("/")[1],type(exc).__name__,"http",status,"attempt",attempt+1,file=sys.stderr)
            if attempt==2 or not retry:
                raise
            time.sleep(3*(2**attempt) if status not in (403,429) else 15*(attempt+1))
    if binary:
        if len(response.stdout)>20_000_000:
            raise ValueError("artifact_too_large")
        return response.stdout
    return json.loads(response.stdout)

def authenticated_plans(allowed,request=api,branches=ALLOWED_BRANCHES):
    if not allowed or any(not re.fullmatch(r"[0-9a-f]{40}",x) for x in allowed):
        raise ValueError("invalid_commit_allowlist")
    if not branches or not set(branches).issubset(ALLOWED_BRANCHES):
        raise ValueError("invalid_producer_branches")
    failures=Counter()
    found={}
    from urllib.parse import quote
    pages=[page for b in branches for page in request("actions/runs?branch="+quote(b,safe="")+"&status=success&per_page=100",paginate=True)]
    seen_runs=set()
    for page in pages:
        for run in page["workflow_runs"]:
            if run["id"] in seen_runs:
                continue
            seen_runs.add(run["id"])
            if run.get("path","").split("@",1)[0]!=PRODUCER or run.get("head_sha") not in allowed:
                continue
            if run.get("conclusion")!="success" or run.get("head_branch") not in branches or run.get("repository",{}).get("id")!=REPO_ID or run.get("head_repository",{}).get("id")!=REPO_ID:
                failures["untrusted_run"]+=1
                continue
            for ap in request("actions/runs/"+str(run["id"])+"/artifacts?per_page=100",paginate=True):
                for meta in ap["artifacts"]:
                    if meta.get("name")!="micro-value-shadow-"+str(run["id"]):
                        continue
                    try:
                        if meta["workflow_run"]["id"]!=run["id"] or meta["workflow_run"]["head_sha"]!=run["head_sha"]:
                            raise ValueError("run_identity")
                        if meta.get("expired") is not False or meta.get("size_in_bytes",0)>20_000_000:
                            raise ValueError("artifact_unavailable")
                        archive=request("actions/artifacts/"+str(meta["id"])+"/zip",binary=True)
                        with zipfile.ZipFile(io.BytesIO(archive)) as z:
                            names=z.infolist()
                            if len(names)>100 or any(not re.fullmatch(r"\d{12}\.json",x.filename) or x.file_size>1_000_000 for x in names):
                                raise ValueError("artifact_entries")
                            batch=[]
                            for entry in names:
                                plan=json.loads(z.read(entry))
                                if entry.filename!=plan["race_id"]+".json":
                                    raise ValueError("artifact_filename")
                                receipt=verify_archive(meta,archive,plan,allowed)
                                batch.append((plan,receipt))
                        for plan,receipt in batch:
                            rid=plan["race_id"]
                            # Earliest authenticated pre-cutoff publication wins;
                            # later duplicate records cannot change the cohort.
                            old=found.get(rid)
                            if old is not None:
                                failures["duplicate_publication"]+=1
                                if (timestamp(old[1]["published_at"]),old[1]["artifact_id"])<=(timestamp(receipt["published_at"]),receipt["artifact_id"]):
                                    continue
                            found[rid]=(plan,receipt)
                    except (ValueError,KeyError,TypeError,OSError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
                        failures[str(e) if type(e) is ValueError else type(e).__name__]+=1
    return found,failures

LIVE_BASE="https://micro-odds-production.up.railway.app"

def live_day(day):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day):
        raise ValueError("result_date")
    try:
        with urlopen(LIVE_BASE+"/api/evaluation/micro_forward/day/"+day+".json",timeout=20) as response:
            raw=response.read(8_000_001)
    except HTTPError as e:
        if e.code==404:
            return None
        raise
    if len(raw)>8_000_000:
        raise ValueError("live_result_size")
    wrapper=json.loads(raw)
    if wrapper.get("schema")!="tk-mrt-micro-synchronized-view/v1":
        raise ValueError("live_result_schema")
    return wrapper["results"]

def result_index(payload,day):
    if payload.get("schema")!="tk-mrt-results/v1" or payload.get("date")!=day:
        raise ValueError("result_schema")
    index={x["race_id"]:x for x in payload["results"]}
    if len(index)!=len(payload["results"]):
        raise ValueError("duplicate_result")
    if any(not re.fullmatch(day.replace("-","")+r"\d{4}",rid) for rid in index):
        raise ValueError("result_date_mismatch")
    return index

def canonical_result(root,plan):
    """Read-only last resort, using the existing canonical result verifier."""
    import sys
    from datetime import datetime, timedelta, timezone
    rid=plan["race_id"]
    if not re.fullmatch(r"\d{12}",rid):
        raise ValueError("race_id")
    snapshot=root/"data/mrt_research/micro_forward/snapshots"/(rid+".json")
    if not snapshot.exists():
        return None
    from shadow import digest
    s=read(snapshot)
    if digest(s)!=plan["snapshot_sha256"] or s["race_id"]!=rid:
        raise ValueError("snapshot_identity")
    if datetime.now(timezone.utc)<timestamp(s["start_at"])+timedelta(minutes=5):
        return None
    sys.path.insert(0,str(root.resolve()))
    from mrt.result_parse import parse_result
    from urllib.request import Request
    url="https://keirin.netkeiba.com/race/result/?race_id="+rid
    with urlopen(Request(url,headers={"User-Agent":"TK-KEIRIN-LAB/1.0 (public result research)"}),timeout=20) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError("result_too_large")
    payload={"race_id":rid,"start_at":s["start_at"],"input":{"entry":{"players":{c:{"rider_id":v} for c,v in s["roster"].items()}}}}
    return parse_result(raw.decode("utf-8"),payload)

def public_race(plan,receipt):
    """Allowlisted race-level research view of independently authenticated data."""
    candidates=[]
    for c in plan["candidates"]:
        candidates.append({"cars":c["cars"],"quoted_odds":c["quoted_odds"],
                           "market":c["market"],"value_fusion":c["value_fusion"],
                           "two_stage_fusion":c["two_stage_fusion"]})
    return {"race_id":plan["race_id"],"generated_at":plan["generated_at"],
            "published_at":receipt["published_at"],"decision_cutoff":plan["decision_cutoff"],
            "quote_published_at":plan.get("quote_published_at"),"paper_protocol":plan.get("paper_protocol"),
            "training_races":plan["training_races"],"candidates":candidates,
            "outside":{m:plan["outside"][m] for m in MODELS},"status":"pending"}

def baseline(root,plan,result):
    """Original Micro on the identical authenticated snapshot, not another cohort."""
    from shadow import digest
    p=root/"data/mrt_research/micro_forward/snapshots"/(plan["race_id"]+".json")
    if not p.exists():
        return None
    s=read(p)
    if digest(s)!=plan["snapshot_sha256"] or s.get("race_id")!=plan["race_id"]:
        return None
    tickets=s["methods"]["A_original"]
    if not tickets or any(type(t.get("yen")) is not int or t["yen"]<=0 or t["yen"]%100 for t in tickets):
        return None
    stake=sum(t["yen"] for t in tickets)
    pay=sum(t["yen"]//100*result["payouts"].get("-".join(map(str,t["cars"])),0) for t in tickets)
    return {"stake_yen":stake,"payout_yen":pay,"net_yen":pay-stake,"hit":pay>0}

def evaluate(root,plans,failures,fetch_live=None,fetch_canonical=None):
    rows=[]
    race_details=[]
    cache={}
    live_cache={}
    for rid,(plan,receipt) in sorted(plans.items()):
        detail=public_race(plan,receipt)
        race_details.append(detail)
        try:
            day=rid[:4]+"-"+rid[4:6]+"-"+rid[6:8]
            if day not in cache:
                p=root/"data/mrt"/day/"results.json"
                cache[day]=result_index(read(p),day) if p.exists() else {}
            result=cache[day].get(rid)
            source="github"
            if not result or result.get("status")!="final":
                if fetch_live is not None:
                    if day not in live_cache:
                        try:
                            payload=fetch_live(day)
                            live_cache[day]=result_index(payload,day) if payload is not None else {}
                        except (ValueError,KeyError,TypeError,OSError) as e:
                            live_cache[day]=None
                            failures["live_result_source_"+(str(e) if type(e) is ValueError else type(e).__name__)]+=1
                    live=(live_cache[day] or {}).get(rid)
                    if live and live.get("status")=="final":
                        result=live
                        source="railway"
            if (not result or result.get("status") not in ("final","excluded")) and fetch_canonical is not None:
                try:
                    direct=fetch_canonical(root,plan)
                    if direct and direct.get("status") in ("final","excluded"):
                        result=direct
                        source="canonical"
                    elif direct and result is None:
                        result=direct
                except (ValueError,KeyError,TypeError,OSError) as e:
                    failures["canonical_result_"+(str(e) if type(e) is ValueError else type(e).__name__)]+=1
            if result is None:
                raise ValueError("result_missing")
            row=settle(plan,result,receipt)
            row["result_source"]=source
            rows.append(row)
            detail.update(status="settled",result_source=source,winning=next(iter(result["payouts"])),payout_yen=next(iter(result["payouts"].values())),paper=row.get("paper",{}))
            try:
                original=baseline(root,plan,result)
                if original is not None:detail["original_micro"]=original
            except (ValueError,KeyError,TypeError,OSError):
                pass
        except (ValueError,KeyError,TypeError,OSError) as e:
            reason=str(e) if type(e) is ValueError else type(e).__name__
            failures[reason]+=1
            detail.update(status="pending" if reason in ("result_missing","result_not_final") else "excluded",reason=reason)
    def paper_summary(rs):
        output={}
        for model in ("value_fusion","two_stage_fusion"):
            vals=[r["paper"][model] for r in rs if model in r.get("paper",{})]
            if not vals:
                continue
            stake=sum(x["stake_yen"] for x in vals)
            pay=sum(x["payout_yen"] for x in vals)
            peak=max(vals,key=lambda x:x["payout_yen"])
            reduced_stake=stake-peak["stake_yen"]
            output[model]={"eligible_races":len(vals),"purchased_races":sum(x["stake_yen"]>0 for x in vals),
                           "hit_races":sum(x["hit"] for x in vals),"stake_yen":stake,"payout_yen":pay,
                           "net_yen":pay-stake,"roi_percent":100*pay/stake if stake else None,
                           "roi_excluding_largest_payout_race_percent":100*(pay-peak["payout_yen"])/reduced_stake if reduced_stake>0 else None}
        return output
    def summary(rs):
        n=len(rs)
        return {"races":n,"outside_hits":sum(r["outside_hit"] for r in rs),"paper":paper_summary(rs),
                "metrics":{m:{k:sum(r["metrics"][m][k] for r in rs)/n for k in ("log_loss","brier")} for m in MODELS} if n else {}}
    return {"paper_only":True,"automatic_promotion":False,"authenticated_publications":len(plans),
            "total":summary(rows),"result_sources":dict(Counter(r["result_source"] for r in rows)),"exclusions":dict(failures),
            "by_date":{d:summary([r for r in rows if r["date"]==d]) for d in sorted({r["date"] for r in rows})},"rows":rows,"race_details":race_details}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--allowed-commit",action="append",required=True)
    p.add_argument("--producer-branch",action="append",choices=ALLOWED_BRANCHES)
    p.add_argument("--live-results",action="store_true")
    p.add_argument("--canonical-results",action="store_true")
    a=p.parse_args()
    plans,failures=authenticated_plans(set(a.allowed_commit),branches=tuple(a.producer_branch or ALLOWED_BRANCHES))
    # Do not replace a verified aggregate with partial results from transport errors.
    if any(failures.get(k) for k in ("CalledProcessError","TimeoutExpired")):
        raise RuntimeError("incomplete_artifact_retrieval")
    report=evaluate(a.root,plans,failures,live_day if a.live_results else None,canonical_result if a.canonical_results else None)
    from coverage_report import today
    report["coverage"]=today(a.root,plans,report["race_details"],api)
    a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("rows","race_details","coverage")},ensure_ascii=False))

if __name__=="__main__":
    main()
