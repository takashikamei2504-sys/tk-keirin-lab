"""Read-only viewer feed for pinned Micro Select paper records.
Output to a disposable directory, never update prediction data.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json, re, subprocess, time
from hashlib import sha256
from datetime import timedelta
from pathlib import Path
import sys
from urllib.request import urlopen

RELEASE="63ade11fecd4f392c0b02de53ae9e13ff31cbe6d"
SCHEMA="tk-micro-select-view/v1"
LIVE="https://micro-odds-production.up.railway.app"
REPO="takashikamei2504-sys/tk-keirin-lab"
RUNS="actions/workflows/micro-select-forward.yml/runs?status=success&per_page=100"
REPO_ID=1440780076
# The cohort starts on 2026-12-11 JST (2026-12-10 UTC).
RUN_START=date(2026,12,10)
WORKFLOW_SEARCH_LIMIT=1000

class CoverageHold(RuntimeError):
    """A previously published authenticated cohort must not shrink."""

def run_day_path(day):
    return RUNS+"&head_sha="+RELEASE+"&created="+day.isoformat()

def stamp(value):
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.utcoffset() is None:raise ValueError("naive_timestamp")
    return t

def github_read(path,binary=False):
    """Retry transient reads only; never convert an incomplete read into a report."""
    cmd=["gh","api","repos/"+REPO+"/"+path]
    if not binary:cmd+=["--paginate","--slurp"]
    for attempt in range(3):
        try:
            raw=subprocess.run(cmd,check=True,capture_output=True,timeout=45).stdout
            return raw if binary else json.loads(raw)
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            err=getattr(exc,"stderr",b"") or b""
            match=re.search(rb"HTTP (\d{3})",err)
            status=int(match[1]) if match else None
            limited=status==429 or (status==403 and (b"rate limit" in err.lower() or b"secondary rate" in err.lower()))
            retry=limited or status in (None,408,500,502,503,504)
            print("github_read_error",status,"attempt",attempt+1,"rate_limited",limited,flush=True)
            if attempt==2 or not retry:
                # RuntimeError is deliberately not swallowed by pinned publications().
                raise RuntimeError("github_read_failed_preserve_previous_view") from exc
            time.sleep((30 if limited else 3)*(2**attempt))

def atomic_cache(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp");tmp.write_bytes(raw);tmp.replace(path)

class EvidenceAPI:
    """Cache completed run artifact metadata and digest-verified immutable ZIPs.
    Run listing is always live; retry/attempt changes invalidate metadata.
    The pinned verifier still checks every record and publication cutoff.
    """
    def __init__(self,root,request=github_read,now=None):
        self.root=Path(root);self.request=request;self.now=now or datetime.now(timezone.utc)
        self.runs={};self.artifacts={};self.hits=0;self.calls=0
    def live(self,path,binary=False):
        self.calls+=1
        return self.request(path,binary=binary)
    def list_runs(self):
        """Complete, bounded searches: GitHub caps filtered searches at 1,000.
        Verify each UTC day independently before passing records to the pinned
        verifier. An incomplete day is never treated as an empty day.
        """
        day=RUN_START
        end=self.now.astimezone(timezone.utc).date()
        all_runs=[]
        seen=set()
        while day<=end:
            pages=self.live(run_day_path(day))
            if not isinstance(pages,list) or not pages:
                raise RuntimeError("workflow_run_list_incomplete:"+day.isoformat())
            try:
                rows=[r for p in pages for r in p["workflow_runs"]]
                totals={p["total_count"] for p in pages}
                ids={r["id"] for r in rows}
                valid=(totals=={len(rows)} and len(rows)<WORKFLOW_SEARCH_LIMIT
                       and len(ids)==len(rows) and not seen.intersection(ids)
                       and all(stamp(r["created_at"]).astimezone(timezone.utc).date()==day
                               and r["head_sha"]==RELEASE and r["status"]=="completed"
                               and r["conclusion"]=="success" for r in rows))
            except (KeyError,TypeError,ValueError,AttributeError):
                valid=False
            if not valid:
                raise RuntimeError("workflow_run_list_incomplete_or_capped:"+day.isoformat())
            seen.update(ids)
            all_runs.extend(rows)
            day+=timedelta(days=1)
        print(json.dumps({"workflow_runs_verified":len(all_runs),"utc_start":RUN_START.isoformat(),
                          "utc_end":end.isoformat()}),flush=True)
        return [{"total_count":len(all_runs),"workflow_runs":all_runs}]
    def collect_meta(self,pages,rid):
        if not isinstance(pages,list) or not pages:raise RuntimeError("artifact_list_incomplete")
        items=[m for page in pages for m in page["artifacts"]]
        if len({m["id"] for m in items})!=len(items) or any(p["total_count"]!=len(items) for p in pages):
            raise RuntimeError("artifact_list_incomplete")
        matching=[m for m in items if m["name"]=="micro-select-paper-"+rid]
        for m in matching:
            if m.get("expired") is False and m.get("workflow_run",{}).get("id")==int(rid) and m["workflow_run"].get("head_sha")==RELEASE:
                self.artifacts[str(m["id"])]=m
        return matching
    def cache_valid(self,pages,rid,fetched):
        matching=self.collect_meta(pages,rid)
        if not matching:
            # A completed run's empty listing can be reused briefly, never
            # for an in-progress or very recently completed run.
            return self.now-stamp(fetched)<timedelta(days=7)
        return all(m.get("expired") is False and m.get("expires_at") and stamp(m["expires_at"])>self.now for m in matching)
    def __call__(self,path,binary=False):
        if not binary and path==RUNS:
            pages=self.list_runs()
            self.runs={str(r["id"]):r for p in pages for r in p["workflow_runs"] if r.get("head_sha")==RELEASE and r.get("conclusion")=="success" and r.get("status")=="completed" and r.get("repository",{}).get("id")==REPO_ID and r.get("head_repository",{}).get("id")==REPO_ID}
            return pages
        m=re.fullmatch(r"actions/runs/(\d+)/artifacts\?per_page=100",path)
        if not binary and m:
            rid=m[1];run=self.runs.get(rid)
            stable=run and stamp(run["updated_at"])<=self.now-timedelta(minutes=15)
            if stable:
                key=sha256((rid+":"+str(run.get("run_attempt",1))+":"+run["updated_at"]).encode()).hexdigest()
                p=self.root/"runs"/(key+".json")
                try:
                    saved=json.loads(p.read_bytes())
                    if self.cache_valid(saved["pages"],rid,saved["fetched_at"]):
                        self.hits+=1;return saved["pages"]
                except (OSError,ValueError,KeyError,TypeError,RuntimeError):pass
            pages=self.live(path)
            self.collect_meta(pages,rid)
            if stable and self.cache_valid(pages,rid,self.now.isoformat()):
                atomic_cache(p,json.dumps({"pages":pages,"fetched_at":self.now.isoformat()}).encode())
            return pages
        m=re.fullmatch(r"actions/artifacts/(\d+)/zip",path)
        if binary and m:
            meta=self.artifacts.get(m[1],{});digest=meta.get("digest","")
            # Only content addressed, previously authenticated archive bytes
            # can be reused. Rehash every read before the pinned verifier.
            if re.fullmatch(r"sha256:[0-9a-f]{64}",digest):
                p=self.root/"zips"/(digest[7:]+".zip")
                def valid(raw):return 0<len(raw)<=20_000_000 and sha256(raw).hexdigest()==digest[7:]
                try:
                    if p.stat().st_size<=20_000_000:
                        raw=p.read_bytes()
                        if valid(raw):self.hits+=1;return raw
                except OSError:pass
                raw=self.live(path,binary=True)
                if not valid(raw):raise RuntimeError("archive_digest_mismatch_preserve_previous_view")
                atomic_cache(p,raw);return raw
        return self.live(path,binary=binary)

def guard_existing(out,previous):
    """Never replace the public view with a smaller authenticated cohort."""
    old=previous/"summary.json"
    if not old.exists():return
    prior=json.loads(old.read_text());new=json.loads((out/"summary.json").read_text())
    if prior["schema"]!=SCHEMA or new["schema"]!=SCHEMA or prior["release"]!=RELEASE or new["release"]!=RELEASE:
        raise ValueError("published_view_schema")
    if new["authenticated_publications"]<prior["authenticated_publications"]:
        raise CoverageHold("authenticated_coverage_regression_preserve_previous_view: "+str(prior["authenticated_publications"])+" -> "+str(new["authenticated_publications"]))
    for day in prior["days"]:
        prev_ids={x["race_id"] for x in json.loads((previous/"days"/(day+".json")).read_text())["races"]}
        next_day=out/"days"/(day+".json")
        new_ids={x["race_id"] for x in json.loads(next_day.read_text())["races"]} if next_day.exists() else set()
        if not prev_ids<=new_ids:raise CoverageHold("authenticated_race_missing_preserve_previous_view: "+day+" missing="+str(len(prev_ids-new_ids)))

def load_results(root,day):
    p=root/"data/mrt"/day/"results.json"
    candidates=[]
    if p.is_file():candidates.append(json.loads(p.read_text(encoding="utf-8")))
    def index(d):
        if d["schema"]!="tk-mrt-results/v1" or d["date"]!=day:raise ValueError("result_schema")
        rows=d["results"]; m={r["race_id"]:r for r in rows}
        if len(m)!=len(rows):raise ValueError("duplicate_results")
        return m
    merged={}
    for d in candidates:merged.update(index(d))
    try:
        with urlopen(LIVE+"/api/evaluation/micro_forward/day/"+day+".json",timeout=15) as response:raw=response.read(8_000_001)
        if len(raw)>8_000_000:raise ValueError("result_size")
        wrapper=json.loads(raw)
        if wrapper.get("schema")!="tk-mrt-micro-synchronized-view/v1":raise ValueError("live_schema")
        for rid,r in index(wrapper["results"]).items():
            if rid not in merged or merged[rid].get("status")!="final":merged[rid]=r
    except (OSError,ValueError,KeyError,TypeError):pass
    return merged

def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n",encoding="utf-8")

def build(root,out,forward):
    found,fail=forward.publications(RELEASE,RELEASE)
    days=defaultdict(list); settled=defaultdict(list); daily=defaultdict(list); cache={}
    for rid,(receipt,r) in sorted(found.items()):
        d=rid[:8];day=d[:4]+"-"+d[4:6]+"-"+d[6:]
        item={k:r[k] for k in ("race_id","generated_at","decision_cutoff","features","methods","cohort")}
        item.update(published_at=receipt[0].isoformat(),status="pending")
        try:
            if day not in cache:cache[day]=load_results(root,day)
            result=cache[day].get(rid)
            if result and result.get("status")=="final":
                row=forward.settle(r,result)
                item.update(status="settled",winning=next(iter(result["payouts"])),payout100=next(iter(result["payouts"].values())),results={k:row[k] for k in forward.METHODS})
                group=":".join(r["cohort"])
                settled[group].append(row);daily[(group,d)].append(row)
        except (ValueError,KeyError,TypeError,OSError) as exc:
            item.update(status="excluded",reason=str(exc) if type(exc) is ValueError else type(exc).__name__)
            fail[item["reason"]]+=1
        days[d].append(item)
    index={}
    for d,rows in sorted(days.items()):
        write(out/"days"/(d+".json"),{"schema":SCHEMA,"paper_only":True,"automatic_promotion":False,"date":d,"races":rows})
        index[d]={"saved":len(rows),"settled":sum(r["status"]=="settled" for r in rows)}
    groups={k:{"settled":len(rs),"days":len({r["date"] for r in rs}),"metrics":forward.summarize(rs),
        "by_date":{d:forward.summarize(dr) for (g,d),dr in sorted(daily.items()) if g==k}} for k,rs in sorted(settled.items())}
    summary={"schema":SCHEMA,"paper_only":True,"automatic_promotion":False,"release":RELEASE,
        "generated_at":datetime.now(timezone.utc).isoformat(),"start_date":"20261211","authenticated_publications":len(found),
        "settled":sum(len(x) for x in settled.values()),"days":index,"trials":groups,"exclusions":dict(fail),
        "coverage_note":"認証保存済みレースのみ。全開催レースの取得率は未検証。"}
    write(out/"summary.json",summary)
    print(json.dumps({k:summary[k] for k in ("authenticated_publications","settled","exclusions")},ensure_ascii=False))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    for x in ("root","research-code"):p.add_argument("--"+x,type=Path)

    p.add_argument("--cache",type=Path)
    p.add_argument("--check-existing",type=Path)
    a=p.parse_args()
    if a.check_existing:
        try:
            guard_existing(a.out,a.check_existing)
        except CoverageHold as exc:
            print("HOLD: "+str(exc),file=sys.stderr)
            return 78
        return 0
    if not a.root or not a.research_code:raise ValueError("root_and_research_code_required")
    sys.path.insert(0,str(a.research_code/"research/micro_select"))
    import forward
    if not a.cache:raise ValueError("cache_directory_required")
    evidence=EvidenceAPI(a.cache)
    forward.api=evidence
    try:build(a.root,a.out,forward)
    finally:print(json.dumps({"evidence_cache_hits":evidence.hits,"github_api_calls":evidence.calls}),flush=True)
if __name__=="__main__":sys.exit(main())
