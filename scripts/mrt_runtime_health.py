"""Read-only runtime gate plus explicit health report; no forecast/model changes."""
import argparse, datetime as dt, json, os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
JST=dt.timezone(dt.timedelta(hours=9))
STAGES=("publish","micro","fusion","results","shadow","micro_eval","compare")
LINEUP_ALERT_MINUTES=60
WAITING_REASONS={"Lineup not yet published","Lineup not yet published; fallback: Fallback lineup not yet published"}
HEALTHY_STATES={"ok","waiting_lineup"}
def read(path):
    try:return json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError):return {}
def timestamp(value):
    try:
        t=dt.datetime.fromisoformat(value)
        return t if t.utcoffset() is not None else None
    except (ValueError,TypeError):return None
def inspect(root=ROOT,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    day=now.astimezone(JST).date().isoformat()
    folder=root/"data/mrt"/day
    base=root/"data/mrt_research"
    index=read(folder/"index.json")
    micro=read(base/"micro_forward/freeze_status.json")
    fusion=read(base/"mirror_fusion/freeze_status.json")
    pin=read(base/"mirror_fusion/active_model.json")
    rows=index.get("races",[])
    saved=[r for r in rows if r.get("file") and Path(r["file"]).name==r["file"] and (folder/r["file"]).is_file()]
    open_rows=[r for r in saved if timestamp(r.get("sales_close_at")) and timestamp(r["sales_close_at"])>now]
    pending=[r for r in rows if r.get("retryable") is True and timestamp(r.get("sales_close_at")) and timestamp(r["sales_close_at"])>now]
    # Only explicit, validated lineup absence is normal waiting. A failed
    # fallback, unknown deadline, roster mismatch or other error stays visible.
    waiting=[]
    urgent=[]
    entry_failures=[]
    active_entry_failures=[]
    active_lineup_urgent=[]
    closed_issues=[]
    unsupported=[]
    for r in rows:
        if r.get("file"):continue
        rid=r.get("race_id")
        reason=r.get("reason","")
        close=timestamp(r.get("sales_close_at"))
        if reason=="Unsupported race class" or (r.get("availability_reason")=="unsupported_field_size" and r.get("field_size") in (5,6,8) and r.get("field_confirmation_source")=="public_day_feed" and timestamp(r.get("field_confirmation_at"))):
            unsupported.append(rid)
        elif r.get("availability_reason") in ("lineup_pending","lineup_missing_at_close") and reason in WAITING_REASONS:
            if close is not None and close>now+dt.timedelta(minutes=LINEUP_ALERT_MINUTES) and r.get("retryable") is True:
                waiting.append(rid)
            else:
                urgent.append(rid)
                if close is not None and close<=now and rid:
                    closed_issues.append({"race_id":rid,"kind":"lineup_missing_at_close","reason":reason})
                else:
                    active_lineup_urgent.append(rid)
        elif r.get("status")=="unavailable" or r.get("status")=="closed_without_prediction":
            detail={"race_id":rid,"reason":reason or r.get("status")}
            entry_failures.append(detail)
            # Do not turn an unverified roster into a confirmed exclusion.
            # A trusted, elapsed sales cutoff makes it a historical incident,
            # not a recoverable forecast failure. Missing cutoffs stay urgent.
            if close is not None and close<=now and rid:
                closed_issues.append({**detail,"kind":r.get("availability_reason") or r.get("status")})
            else:
                active_entry_failures.append(detail)
    def count(directory,items):
        return sum((directory/(r["race_id"]+".json")).is_file() for r in items)
    md=base/"micro_forward/snapshots"
    # A saved prediction is not proof that today's entry still agrees.
    # When the source canonical mismatches, its schedule is untrusted; use
    # the frozen cutoff only to determine whether recovery is still timely.
    integrity=[]
    for r in rows:
        rid=r.get("race_id","")
        if not isinstance(rid,str) or len(rid)!=12 or not rid.isdigit() or not rid.startswith(day.replace("-","")):continue
        snapshot=read(md/(rid+".json"))
        close=timestamp(r.get("sales_close_at")) or timestamp(snapshot.get("sales_close_at"))
        if close is not None and close<=now:continue
        if r.get("reason")=="Entry identity mismatch":
            integrity.append({"race_id":rid,"reason":"entry_identity_unverified"})
        elif r.get("identity_sha256") and snapshot.get("identity_sha256") and r["identity_sha256"]!=snapshot["identity_sha256"]:
            integrity.append({"race_id":rid,"reason":"frozen_identity_changed"})
    model=pin.get("model_sha256","")
    fd=base/"mirror_fusion"/model if len(model)==64 and all(c in "0123456789abcdef" for c in model) else base/"mirror_fusion"/"_no_active_model"
    return {"date":day,"checked_at":now.isoformat(),"index_updated_at":index.get("checked_at"),
            "listed":len(rows),"mrt_saved":len(saved),"mrt_open":len(open_rows),
            "entry_open_pending":len(pending),"entry_open_pending_ids":[r["race_id"] for r in pending],
            "lineup_waiting":len(waiting),"lineup_waiting_ids":waiting,
            "lineup_urgent":len(urgent),"lineup_urgent_ids":urgent,
            "lineup_alert_minutes":LINEUP_ALERT_MINUTES,
            "entry_failure_count":len(entry_failures),"entry_failure_details":entry_failures,
            "active_entry_failure_count":len(active_entry_failures),"active_entry_failure_details":active_entry_failures,
            "active_lineup_urgent":len(active_lineup_urgent),"active_lineup_urgent_ids":active_lineup_urgent,
            "closed_issue_count":len(closed_issues),"closed_issue_details":closed_issues,
            "unsupported_count":len(unsupported),"unsupported_ids":unsupported,
            "entry_integrity_issues":len(integrity),"entry_integrity_details":integrity,
            "micro_saved":count(md,saved),"fusion_saved":count(fd,saved),
            "micro_open_missing":len(open_rows)-count(md,open_rows),
            "fusion_open_missing":len(open_rows)-count(fd,open_rows),
            "micro_updated_at":micro.get("at"),"micro_date":micro.get("date"),
            "fusion_updated_at":fusion.get("updated_at"),"fusion_date":fusion.get("date"),
            "collection_errors":sum(e.get("scope")=="collection" for e in index.get("errors",[])),
            "entry_errors":sum(e.get("scope")!="collection" for e in index.get("errors",[])),
            "micro_rejected":len(micro.get("rejected",[])),"fusion_rejected":len(fusion.get("rejected",[]))}
def closed_issue_key(issue):
    # Stable category rather than transient provider error text.
    return str(issue["race_id"])+":"+str(issue["kind"])
def reported_closed_keys(previous,day):
    if previous.get("date")!=day:return set()
    return {key for key in previous.get("reported_closed_issue_keys",[]) if isinstance(key,str)}
def fallback_needed(root=ROOT,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    report=read(root/"data/mrt_research/runtime_status.json")
    h=inspect(root,now)
    t=timestamp(report.get("checked_at"))
    if report.get("date")!=h["date"] or not t:return True
    age=(now-t).total_seconds()/60
    if age<0 or age>=45:return True
    # Give a failed/partial attempt a short cooldown rather than triggering a storm.
    unreported_closed=any(closed_issue_key(x) not in reported_closed_keys(report,h["date"]) for x in h["closed_issue_details"])
    if age>=15 and (report.get("status") not in HEALTHY_STATES or h["entry_open_pending"] or h["active_lineup_urgent"] or h["active_entry_failure_count"] or h["entry_integrity_issues"] or h["micro_open_missing"] or h["fusion_open_missing"] or unreported_closed):return True
    return False
def should_run(trigger,watchdog_push=False,root=ROOT,now=None):
    return (trigger!="workflow_run" and not watchdog_push) or fallback_needed(root,now)
def report(root=ROOT,now=None):
    h=inspect(root,now)
    outcomes={k:os.environ.get("MRT_"+k.upper(),"missing") for k in STAGES}
    h["schema"]="tk-mrt-runtime/v1"
    h["trigger"]=os.environ.get("MRT_TRIGGER","unknown")
    h["stages"]=outcomes
    p=root/"data/mrt_research/runtime_status.json"
    already_reported=reported_closed_keys(read(p),h["date"])
    new_closed=[x for x in h["closed_issue_details"] if closed_issue_key(x) not in already_reported]
    h["new_closed_issue_count"]=len(new_closed)
    h["new_closed_issue_details"]=new_closed
    h["reported_closed_issue_keys"]=sorted(already_reported|{closed_issue_key(x) for x in h["closed_issue_details"]})
    # The first missed race still fails the check. Repeated reports of the
    # same closed incident remain visible but no longer fail the whole job.
    healthy=all(v=="success" for k,v in outcomes.items() if k!="shadow") and not h["collection_errors"] and not h["active_lineup_urgent"] and not h["active_entry_failure_count"] and not new_closed and not h["entry_integrity_issues"] and not h["micro_open_missing"] and not h["fusion_open_missing"] and h["micro_date"]==h["date"]==h["fusion_date"]
    h["status"]=("waiting_lineup" if h["lineup_waiting"] else "ok") if healthy else "degraded"
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(h,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(p)
    return h
if __name__=="__main__":
    ap=argparse.ArgumentParser();g=ap.add_mutually_exclusive_group(required=True)
    for mode in ("gate","report","check"):g.add_argument("--"+mode,action="store_true")
    a=ap.parse_args()
    if a.gate:
        run=should_run(os.environ.get("MRT_TRIGGER"),os.environ.get("MRT_WATCHDOG_PUSH","false").lower()=="true")
        print("Fallback gate: "+str(run).lower())
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("run="+str(run).lower()+"\n")
    elif a.report:print(json.dumps(report(),ensure_ascii=False))
    else:
        h=read(ROOT/"data/mrt_research/runtime_status.json")
        print(json.dumps(h,ensure_ascii=False))
        if h.get("status") not in HEALTHY_STATES:raise SystemExit("Runtime degraded; completed outputs were preserved.")
        if h.get("closed_issue_count"):
            print("::warning::Previously reported closed-race incidents remain in runtime_status.json; no repeated failure notification.")
