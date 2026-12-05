"""Read-only daily capture coverage. No retroactive predictions or invented causes."""
import re
from collections import Counter
from datetime import datetime,timedelta,timezone
from audit import read,timestamp
from shadow import CAPTURE_LEAD,PERSISTENCE_BUFFER,HOLDOUT
from urllib.parse import quote
JST=timezone(timedelta(hours=9))
PRODUCER="micro-value-shadow-probe.yml"
REF="research/micro-value-shadow-v2"
SHA="99c0ac8230e3fb2a111abb2d6ca786a559093e97"
MODELS=("value_fusion","two_stage_fusion")

def run_evidence(api,day):
    iso=day[:4]+"-"+day[4:6]+"-"+day[6:]
    pages=api("actions/workflows/"+PRODUCER+"/runs?branch="+quote(REF,safe="")+"&created="+quote(iso,safe="")+"&per_page=100",paginate=True)
    if not isinstance(pages,list) or not pages:
        raise ValueError("run_listing_invalid")
    runs={r["id"]:r for p in pages for r in p["workflow_runs"]}
    if max(p.get("total_count",0) for p in pages)>len(runs):
        raise ValueError("run_listing_truncated")
    # UTC date queries alone omit the first nine JST hours. Caller requests both.
    return [r for r in runs.values() if r.get("head_sha")==SHA]

def evidence_for_day(api,day):
    at=datetime.strptime(day,"%Y%m%d").replace(tzinfo=JST)
    dates={at.astimezone(timezone.utc).strftime("%Y%m%d"),(at+timedelta(hours=23,minutes=59)).astimezone(timezone.utc).strftime("%Y%m%d")}
    runs={r["id"]:r for d in dates for r in run_evidence(api,d)}
    records=[]
    for r in sorted(runs.values(),key=lambda r:r["created_at"]):
        jobs=api("actions/runs/"+str(r["id"])+"/jobs?per_page=100")
        for job in jobs["jobs"]:
            for step in job.get("steps",[]):
                if step.get("name")=="Generate only within pre-close capture window" and step.get("started_at") and step.get("conclusion")!="skipped":
                    records.append({"run_id":r["id"],"started_at":step["started_at"],"completed_at":step.get("completed_at"),"conclusion":step.get("conclusion"),"trigger":"github_backup" if r.get("actor",{}).get("login")=="github-actions[bot]" else "external_or_manual"})
    return records

def build(root,plans,details,at,records=None):
    day=at.astimezone(JST).strftime("%Y%m%d")
    index=root/"data/mrt_research/micro_forward/view_index.json"
    folder=index.parent/"snapshots"
    source="catalog_and_local_snapshots"
    try:
        data=read(index)
        if data.get("schema")!="tk-mrt-micro-view-index/v1" or not isinstance(data["race_ids"],list):raise ValueError("catalog_schema")
        ids={r for r in data["race_ids"] if isinstance(r,str) and re.fullmatch(day+r"\d{4}",r)}
    except (ValueError,KeyError,TypeError,OSError):
        ids=set()
        source="catalog_unavailable_local_only"
    ids.update(p.stem for p in folder.glob(day+"*.json") if re.fullmatch(day+r"\d{4}",p.stem))
    ids.update(r for r in plans if r.startswith(day))
    detail={d["race_id"]:d for d in details}
    rows=[]
    for rid in sorted(ids):
        r={"race_id":rid,"state":"snapshot_missing"}
        rows.append(r)
        try:
            s=read(folder/(rid+".json"))
            if s.get("race_id")!=rid or s.get("frozen") is not True or s.get("pre_race") is not True or not all(s.get(k) for k in ("protocol_id","model_sha256","engine_sha256")):
                raise ValueError("snapshot_invalid")
            cutoff=timestamp(s["sales_close_at"])-timedelta(minutes=10)
            start=cutoff-CAPTURE_LEAD
            end=cutoff-PERSISTENCE_BUFFER
            r.update(window_start=start.isoformat(),window_end=end.isoformat(),cutoff=cutoff.isoformat())
            if rid in plans:
                p=plans[rid][0]
                d=detail.get(rid,{})
                r["state"]="saved"
                r["settlement"]=d.get("status","pending")
                if p.get("paper_protocol")=="micro-value-paper-v1":
                    r["paper_no_selection"]={m:not any(c[m]*c["quoted_odds"]>=1.2 for c in p["candidates"]) for m in MODELS}
                continue
            if day<HOLDOUT:r["state"]="outside_holdout"
            elif at<start:r["state"]="upcoming"
            elif at<=end:r["state"]="window_open"
            elif at<=cutoff:r["state"]="publication_buffer"
            elif records is None:r["state"]="expired_run_evidence_unavailable"
            else:
                overlaps=[x for x in records if timestamp(x["started_at"])<=end and timestamp(x["completed_at"] or at)>=start]
                r["state"]="expired_attempt_unverified" if overlaps else "expired_no_generation_step"
                r["run_ids"]=[x["run_id"] for x in overlaps]
        except FileNotFoundError:
            pass
        except (ValueError,KeyError,TypeError,OSError):
            r["state"]="snapshot_invalid"
        if rid in plans and r["state"]!="saved":
            r.update(state="saved",settlement=detail.get(rid,{}).get("status","pending"),snapshot_available=False)
    counts=Counter(r["state"] for r in rows)
    # Only races whose independent publication deadline has passed are in denominator.
    due=[r for r in rows if r.get("cutoff") and timestamp(r["cutoff"])<at and r["state"]!="outside_holdout"]
    saved=sum(r["state"]=="saved" for r in due)
    settled=sum(r.get("settlement")=="settled" for r in rows)
    saved_all=counts["saved"]
    skip={m:sum(r.get("paper_no_selection",{}).get(m) is True for r in rows) for m in MODELS}
    return {"schema":"micro-value-coverage-v1","date":day,"checked_at":at.isoformat(),"scope":source,
            "known_races":len(rows),"closed_windows":len(due),"saved_closed":saved,
            "authenticated_saved":saved_all,"settled":settled,"counts":dict(counts),
            "verified_save_rate":100*saved/len(due) if due else None,
            "settled_per_saved":100*settled/saved_all if saved_all else None,
            "generation_lower_bound":saved_all,"paper_no_selection":skip,
            "run_evidence_available":records is not None,"generation_steps":records or [],"races":rows,
            "limitations":["Catalog is known frozen Micro snapshots, not all scheduled races.","A generation step is not proof of per-race generation. Unauthenticated generation count and exact missing-odds cause are unknown.","External/manual actor does not alone prove Railway origin."]}

def clock_status():
    """Read-only sanitized operational telemetry. Never contacts an action endpoint."""
    import json
    from urllib.request import urlopen
    try:
        with urlopen("https://micro-value-clock-production.up.railway.app/status",timeout=8) as response:
            raw=response.read(16385)
        if len(raw)>16384:raise ValueError("status_size")
        data=json.loads(raw)
        if data.get("schema")!="micro-value-clock-status-v1":raise ValueError("status_schema")
        allowed=("live","ready","enabled","evaluation_accepted","last_tick","error_stage","http_status","auth_state","last_auth_ok","last_evaluation_dispatch","last_producer_dispatch","catalog_state","known","due")
        return {"available":True,**{k:data[k] for k in allowed if k in data}}
    except (ValueError,KeyError,TypeError,OSError):
        return {"available":False}

def today(root,plans,details,api):
    at=datetime.now(timezone.utc)
    try:records=evidence_for_day(api,at.astimezone(JST).strftime("%Y%m%d"))
    except Exception:records=None
    report=build(root,plans,details,at,records)
    report["clock"]=clock_status()
    return report
