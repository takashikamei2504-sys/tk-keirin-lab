"""Micro Select v1: immutable, paper-only prospective research, no wagering."""
import argparse, json, math, re, subprocess, io, zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import audit
import feature_audit as fa

VERSION="micro-select-paper-v1"
START="20261212"
JST=timezone(timedelta(hours=9))
METHODS=("original","odds","select_original","select_odds","band_odds","shape_odds")
REPO="takashikamei2504-sys/tk-keirin-lab"
WORKFLOW=".github/workflows/micro-select-forward.yml"
REPO_ID=1440780076
def need(x,reason):
    if not x: raise ValueError(reason)
def now(): return datetime.now(timezone.utc)
def digest(x): return fa.digest(x)
def tickets(ts,roster):
    out=[]; seen=set()
    for t in ts:
        cars=tuple(map(str,t["cars"])); yen=t["yen"]
        need(len(cars)==3 and len(set(cars))==3 and set(cars)<=set(roster) and cars not in seen and type(yen) is int and yen>0 and yen%100==0,"bad_ticket")
        seen.add(cars);out.append({"cars":list(cars),"yen":yen})
    return out
def make_record(s,q,p,src,at,revision):
    rid=s["race_id"]; cutoff=fa.stamp(s["sales_close_at"])-timedelta(minutes=10)
    need(re.fullmatch(r"\d{12}",rid) and rid[:8]>=START and rid[:8]==at.astimezone(JST).strftime("%Y%m%d"),"outside_registered_dates")
    need(cutoff-timedelta(minutes=10)<=at<=cutoff-timedelta(seconds=90),"outside_capture_window")
    need(s["schema"]=="tk-mrt-micro-forward/v1" and s["frozen"] is True and s["pre_race"] is True,"unfrozen")
    need((q["schema"],q["state"],q["market"],q["pool"])==("tk-mrt-trifecta-quote/v1","live","trifecta","all"),"quote_state")
    need(p["schema"]=="tk-mrt-odds-plan/v1" and p["safety"]["paper_only"] is True and p["policy"]["original_method"]=="A_original","plan_state")
    need(all(x["race_id"]==rid and x["identity_sha256"]==s["identity_sha256"] for x in (q,p,src)) and q["roster"]==s["roster"],"identity")
    need(src["pre_race"] is True and src["generated_at"]==s["original_generated_at"] and src["model_sha256"]==s["model_sha256"] and src["engine_sha256"]==s["engine_sha256"],"source_version")
    need(src["lines"]==src["input"]["lines"] and set(map(str,src["input"]["roster"]))==set(s["roster"]),"source_roster")
    need(p["quote_sha256"]==digest(q) and p["micro_generated_at"]==s["generated_at"] and p["micro_protocol_id"]==s["protocol_id"],"plan_link")
    need(all(fa.stamp(x["sales_close_at"])==fa.stamp(s["sales_close_at"]) for x in (q,p)),"close")
    need(fa.stamp(s["original_generated_at"])<=fa.stamp(s["generated_at"])<=fa.stamp(q["captured_at"])<=fa.stamp(p["generated_at"])<=at,"chronology")
    need(fa.stamp(q["published_at"])<=fa.stamp(q["captured_at"]) and cutoff-fa.stamp(q["published_at"])<=timedelta(minutes=20),"quote_age")
    f=fa.features(s,q,src)
    original=tickets(s["methods"]["A_original"],s["roster"]); adjusted=tickets(p["tickets"],s["roster"])
    need(sorted(original,key=lambda x:x["cars"])==sorted(tickets(src["automatic"]["tickets"],s["roster"]),key=lambda x:x["cars"]),"source_tickets")
    need(set(tuple(t["cars"]) for t in adjusted)<=set(tuple(t["cars"]) for t in original),"plan_candidates")
    stake=sum(t["yen"] for t in adjusted)
    need(stake==p["stake_yen"] and sum(t["yen"] for t in original)==p["original_stake_yen"],"stake_mismatch")
    # Frozen exploratory comparators, NOT validated profitable strategies.
    select=f["line_count"]=="3"
    band=not 7000<=stake<9000
    shape=f["line_shape"]=="3+2+2" and .20<=f["market_top5_mass"]<.35
    methods={"original":original,"odds":adjusted,
             "select_original":original if select else [],"select_odds":adjusted if select else [],
             "band_odds":adjusted if band else [],"shape_odds":adjusted if shape else []}
    r={"schema":VERSION,"paper_only":True,"automatic_promotion":False,"race_id":rid,"generated_at":at.isoformat(),
       "decision_cutoff":cutoff.isoformat(),"roster":s["roster"],"identity_sha256":s["identity_sha256"],"revision":revision,
       "cohort":[s["protocol_id"],s["model_sha256"],s["engine_sha256"],p["comparison_protocol_id"]],
       "source_hashes":{"snapshot":digest(s),"quote":digest(q),"plan":digest(p),"original":digest(src)},
       "features":f,"methods":methods}
    r["payload_sha256"]=digest(r);return r

def capture(root,out,revision):
    day=now().astimezone(JST).date().isoformat(); base=root/"data"
    out.mkdir(parents=True,exist_ok=True);counts=Counter()
    for path in sorted((base/"mrt_research/micro_forward/snapshots").glob(day.replace("-","")+"*.json")):
        try:
            s=fa.read(path);rid=s["race_id"];at=now();cut=fa.stamp(s["sales_close_at"])-timedelta(minutes=10)
            if rid[:8]<START or not cut-timedelta(minutes=10)<=at<=cut-timedelta(seconds=90):continue
            sources=[fa.read(x) for x in (base/"mrt"/day).glob(rid+"-*.json")]
            sources=[x for x in sources if x.get("generated_at")==s["original_generated_at"] and x.get("identity_sha256")==s["identity_sha256"]]
            need(len(sources)==1,"source_missing_or_ambiguous")
            choices=[]
            for path in sorted((base/"mrt_odds/plans_A"/day/rid).glob("*.json")):
                try:
                    p=fa.read(path);q=fa.matched_file(base/"mrt_odds/snapshots"/day/rid,p["quote_sha256"])
                    choices.append((fa.stamp(p["generated_at"]),digest(p),make_record(s,q,p,sources[0],now(),revision)))
                except (ValueError,KeyError,TypeError,OSError) as e: counts["candidate_"+str(e) if type(e) is ValueError else type(e).__name__]+=1
            need(choices,"no_valid_preclose_plan")
            r=max(choices,key=lambda x:(x[0],x[1]))[2]
            need(now()<=cut-timedelta(seconds=90),"persistence_buffer")
            with (out/(rid+".json")).open("x",encoding="utf-8") as f: json.dump(r,f,ensure_ascii=False,allow_nan=False)
            counts["locally_frozen"]+=1
        except (ValueError,KeyError,TypeError,OSError) as e: counts[str(e) if type(e) is ValueError else type(e).__name__]+=1
    print(json.dumps({"date":day,"paper_only":True,"counts":counts},ensure_ascii=False))

def verify_record(r,meta,revision):
    need(r["schema"]==VERSION and r["paper_only"] is True and r["automatic_promotion"] is False and r["revision"]==revision,"record_version")
    need(r["payload_sha256"]==digest({k:v for k,v in r.items() if k!="payload_sha256"}),"record_digest")
    need(re.fullmatch(r"\d{12}",r["race_id"]) and r["race_id"][:8]>=START,"record_date")
    need(fa.stamp(r["generated_at"])<=fa.stamp(meta["created_at"])<=fa.stamp(r["decision_cutoff"]),"late_publication")
    need(set(r["methods"])==set(METHODS),"methods")
    for t in r["methods"].values():tickets(t,r["roster"])
def api(path,binary=False):
    cmd=["gh","api","repos/"+REPO+"/"+path]
    if not binary:cmd+=["--paginate","--slurp"]
    raw=subprocess.run(cmd,check=True,capture_output=True,timeout=90).stdout
    return raw if binary else json.loads(raw)
def publications(revision,workflow_sha):
    found={};fail=Counter()
    for page in api("actions/workflows/micro-select-forward.yml/runs?status=success&per_page=100"):
        for run in page["workflow_runs"]:
            if run.get("head_sha")!=workflow_sha or run.get("head_branch") not in ("main","research/micro-select-v0-20261211") or run.get("path","").split("@")[0]!=WORKFLOW or run.get("repository",{}).get("id")!=REPO_ID or run.get("head_repository",{}).get("id")!=REPO_ID:continue
            for ap in api("actions/runs/"+str(run["id"])+"/artifacts?per_page=100"):
                for m in ap["artifacts"]:
                    if m["name"]!="micro-select-paper-"+str(run["id"]):continue
                    try:
                        need(m["expired"] is False and m["workflow_run"]["id"]==run["id"] and m["workflow_run"]["head_sha"]==workflow_sha,"artifact_identity")
                        need(0<m["size_in_bytes"]<=20_000_000,"artifact_size")
                        raw=api("actions/artifacts/"+str(m["id"])+"/zip",True)
                        need(len(raw)<=20_000_000 and m["digest"]=="sha256:"+sha256(raw).hexdigest(),"archive_digest")
                        batch=[]
                        with zipfile.ZipFile(io.BytesIO(raw)) as z:
                            files=z.infolist();need(len(files)<=100 and len({x.filename for x in files})==len(files),"archive_count")
                            for x in files:
                                need(re.fullmatch(r"\d{12}\.json",x.filename) and x.file_size<=1_000_000,"archive_entry")
                                r=json.loads(z.read(x));need(x.filename==r["race_id"]+".json","archive_name")
                                verify_record(r,m,revision);batch.append(r)
                        for r in batch:
                            rid=r["race_id"];key=(fa.stamp(m["created_at"]),m["id"])
                            if rid not in found or key<found[rid][0]:found[rid]=(key,r)
                    except (ValueError,KeyError,TypeError,OSError,zipfile.BadZipFile,subprocess.SubprocessError) as e:fail[str(e) if type(e) is ValueError else type(e).__name__]+=1
    return found,fail
def settle(r,result):
    need(result["status"]=="final" and result["race_id"]==r["race_id"] and result["roster"]==r["roster"],"result_identity")
    need(fa.stamp(result["checked_at"])>fa.stamp(r["decision_cutoff"]),"result_chronology")
    payouts=result["payouts"];need(len(payouts)==1,"ambiguous_result")
    k,v=next(iter(payouts.items()));cars=k.split("-")
    need(len(cars)==3 and len(set(cars))==3 and set(cars)<=set(r["roster"]) and [result["ranks"].get(c) for c in cars]==[1,2,3] and type(v) is int and v>0,"invalid_result")
    row={"race_id":r["race_id"],"date":r["race_id"][:8],"cutoff":r["decision_cutoff"]}
    for m,ts in r["methods"].items():
        s,p=fa.settle(ts,payouts);row[m]={"stake_yen":s,"payout_yen":p,"net_yen":p-s,"hit":p>0,"gami":0<p<s}
    return row
def summarize(rows):
    out={}
    ordered=sorted(rows,key=lambda r:(fa.stamp(r["cutoff"]),r["race_id"]))
    peaks=sorted(rows,key=lambda r:(-max(r[m]["payout_yen"] for m in METHODS),r["race_id"]))
    for m in METHODS:
        a=audit.stats(rows,m);cum=peak=dd=streak=longest=0
        for r in ordered:
            x=r[m];cum+=x["net_yen"];peak=max(peak,cum);dd=max(dd,peak-cum)
            if x["stake_yen"]:streak=0 if x["hit"] else streak+1;longest=max(longest,streak)
        a["max_drawdown_yen"]=dd;a["max_consecutive_misses"]=longest
        a["common_peak_trim"]={str(n):audit.stats(peaks[n:],m)["roi"] for n in (1,3,5)}
        out[m]=a
    return out
def evaluate(root,revision,workflow_sha):
    found,fail=publications(revision,workflow_sha);cache={};groups=defaultdict(list)
    for rid,(_,r) in sorted(found.items()):
        day=rid[:4]+"-"+rid[4:6]+"-"+rid[6:8]
        try:
            if day not in cache:
                d=fa.read(root/"data/mrt"/day/"results.json");need(d["schema"]=="tk-mrt-results/v1" and d["date"]==day,"result_schema")
                idx={x["race_id"]:x for x in d["results"]};need(len(idx)==len(d["results"]),"duplicate_results");cache[day]=idx
            groups[":".join(r["cohort"])].append(settle(r,cache[day][rid]))
        except (ValueError,KeyError,TypeError,OSError) as e:fail[str(e) if type(e) is ValueError else type(e).__name__]+=1
    trials={k:{"settled":len(rs),"days":len({r["date"] for r in rs}),"sample_target_met":len(rs)>=1000 and len({r["date"] for r in rs})>=28,"metrics":summarize(rs),"by_date":{d:summarize([r for r in rs if r["date"]==d]) for d in sorted({r["date"] for r in rs})}} for k,rs in groups.items()}
    return {"schema":VERSION,"paper_only":True,"automatic_promotion":False,"authenticated_publications":len(found),"exclusions":dict(fail),"trials":trials,"coverage_limitation":"Unpublished races excluded; coverage against full scheduled population not yet established. No adoption decision."}
def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["capture","evaluate"]);p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--revision",required=True);p.add_argument("--workflow-sha")
    a=p.parse_args()
    if a.mode=="capture":capture(a.root,a.out,a.revision)
    else:
        need(a.workflow_sha and re.fullmatch(r"[0-9a-f]{40}",a.workflow_sha),"workflow_sha")
        d=evaluate(a.root,a.revision,a.workflow_sha)
        with a.out.open("x",encoding="utf-8") as f:json.dump(d,f,ensure_ascii=False,indent=2,allow_nan=False)
        print(json.dumps(d,ensure_ascii=False))
if __name__=="__main__":main()
