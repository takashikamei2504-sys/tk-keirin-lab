"""Incremental publication of authenticated paper research records only."""
import base64, json, os, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen, Request

RELEASE="63ade11fecd4f392c0b02de53ae9e13ff31cbe6d"
BRANCH="research/micro-select-public"
PRODUCER="research/micro-select-v0-20261211"
REPO="takashikamei2504-sys/tk-keirin-lab"
PATH="contents/micro-select-view/fast.json"
SCHEMA="tk-micro-select-fast/v1"
JST=timezone(timedelta(hours=9))

def stamp(x):return datetime.fromisoformat(x.replace("Z","+00:00"))
def api(path, binary=False, paginate=False, body=None):
    args=["gh","api","repos/"+REPO+"/"+path]
    if paginate:args+=["--paginate","--slurp"]
    if body is not None:args+=["--method","PUT","--input","-"]
    try:
        raw=subprocess.run(args,input=json.dumps(body).encode() if body is not None else None,check=True,capture_output=True,timeout=45).stdout
    except subprocess.SubprocessError as e:
        raise RuntimeError("github_api_failure_preserve_feed") from e
    return raw if binary else json.loads(raw)

def merge(prior, found, now):
    days={now.astimezone(JST).strftime("%Y%m%d"),(now.astimezone(JST)-timedelta(days=1)).strftime("%Y%m%d")}
    rows={}
    for r in prior:
        rid=r["race_id"]
        if rid in rows or not re.fullmatch(r"\d{12}",rid) or r["status"]!="pending" or not stamp(r["generated_at"])<=stamp(r["published_at"])<=stamp(r["decision_cutoff"]):
            raise ValueError("invalid_prior_record")
        if rid[:8] in days:rows[rid]=r
    new=[]
    for rid,(receipt,r) in sorted(found.items()):
        if rid[:8] not in days:continue
        item={k:r[k] for k in ("race_id","generated_at","decision_cutoff","features","methods","cohort")}
        item.update(published_at=receipt[0].isoformat(),status="pending",feed_prepared_at=now.isoformat(),artifact_id=receipt[1])
        if rid not in rows or (stamp(item["published_at"]),item["artifact_id"])<(stamp(rows[rid]["published_at"]),rows[rid]["artifact_id"]):
            rows[rid]=item;new.append(rid)
    return [rows[k] for k in sorted(rows)],new

def main():
    sys.path.insert(0,"pinned/research/micro_select")
    import forward
    now=datetime.now(timezone.utc)
    old=api(PATH+"?ref="+quote(BRANCH,safe=""))
    prior=json.loads(base64.b64decode(old["content"]))
    if prior["schema"]!=SCHEMA or prior["release"]!=RELEASE or prior["paper_only"] is not True or prior["automatic_promotion"] is not False:raise ValueError("baseline")
    since=now-timedelta(days=2)
    processed={k:v for k,v in prior.get("processed",{}).items() if stamp(v)>=since}
    path="actions/workflows/micro-select-forward.yml/runs?branch="+quote(PRODUCER,safe="")+"&status=success&per_page=100&created="+quote(">="+since.isoformat(timespec="seconds"),safe="")
    runs={str(r["id"])+":"+str(r.get("run_attempt",1)):r for page in api(path,paginate=True) for r in page["workflow_runs"] if r.get("head_sha")==RELEASE and r.get("head_branch")==PRODUCER and r.get("conclusion")=="success"}
    event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    trigger=event.get("workflow_run")
    if trigger and trigger.get("head_sha")==RELEASE and trigger.get("head_branch")==PRODUCER and trigger.get("conclusion")=="success":
        runs[str(trigger["id"])+":"+str(trigger.get("run_attempt",1))]=trigger
    # Explicit recovery of the first independently saved run, even if listing is delayed.
    recovery="48678794574:1"
    if recovery not in processed and recovery not in runs and now<datetime(2026,12,13,tzinfo=timezone.utc):
        rr=api("actions/runs/48678794574")
        if rr.get("head_sha")==RELEASE and rr.get("head_branch")==PRODUCER and rr.get("conclusion")=="success":runs[recovery]=rr
    pending=[(k,r) for k,r in runs.items() if k not in processed]
    print(json.dumps({"eligible_runs":len(runs),"pending_runs":len(pending)},ensure_ascii=False))
    pending.sort(key=lambda z:(z[1]["created_at"],z[1]["id"]),reverse=True)
    # Triggering run first; bounded fallback catches missed events.
    if trigger:pending.sort(key=lambda z:z[1]["id"]!=trigger["id"])
    found={};failures={}
    for key,run in pending[:16]:
        def scoped(path,binary=False):
            if path.startswith("actions/workflows/"):return [{"workflow_runs":[run]}]
            return api(path,binary=binary,paginate=not binary)
        forward.api=scoped
        records,fail=forward.publications(RELEASE,RELEASE)
        if any(k!="late_publication" for k in fail):
            failures[key]=dict(fail);continue
        if not records and not fail and now-stamp(run["updated_at"])<timedelta(minutes=2):continue
        if fail:failures[key]=dict(fail)
        for rid,v in records.items():
            if rid not in found or v[0]<found[rid][0]:found[rid]=v
        processed[key]=run["created_at"]
    rows,new=merge(prior["races"],found,datetime.now(timezone.utc))
    # No new publication is not an error and must not erase prior records.
    if not new and processed==prior.get("processed") and rows==prior["races"]:
        print(json.dumps({"new":0,"retained":len(rows),"failures":failures}));return
    data={"schema":SCHEMA,"paper_only":True,"automatic_promotion":False,"release":RELEASE,"generated_at":datetime.now(timezone.utc).isoformat(),"races":rows,"processed":processed}
    raw=(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n").encode()
    if len(raw)>850000:raise ValueError("feed_too_large")
    result=api(PATH,body={"branch":BRANCH,"message":"Publish authenticated Micro Select fast records","sha":old["sha"],"content":base64.b64encode(raw).decode()})
    print(json.dumps({"new":len(new),"retained":len(rows),"commit":result["commit"]["sha"],"failures":failures},ensure_ascii=False))
    # Verify the same public branch URL the mobile screen reads, not merely the commit.
    if new:
        target="https://raw.githubusercontent.com/"+REPO+"/refs/heads/"+BRANCH+"/micro-select-view/fast.json"
        for attempt in range(3):
            try:
                with urlopen(Request(target+"?probe="+str(time.time_ns()),headers={"Cache-Control":"no-cache"}),timeout=10) as response:public=json.loads(response.read(850001))
                indexed={r["race_id"]:r for r in public["races"]}
                if all(rid in indexed and indexed[rid]["artifact_id"]==next(r["artifact_id"] for r in rows if r["race_id"]==rid) for rid in new):
                    observed=datetime.now(timezone.utc)
                    for rid in new:
                        cutoff=stamp(indexed[rid]["decision_cutoff"])
                        print(json.dumps({"race_id":rid,"public_observed_at":observed.isoformat(),"cutoff":cutoff.isoformat(),"before_10m_cutoff":observed<=cutoff,"before_sales_close":observed<cutoff+timedelta(minutes=10)}))
                    return
            except (OSError,ValueError,KeyError,TypeError):pass
            time.sleep(2)
        raise RuntimeError("public_feed_visibility_not_confirmed")
if __name__=="__main__":main()
