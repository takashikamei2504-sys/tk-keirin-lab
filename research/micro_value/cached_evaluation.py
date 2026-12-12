"""Cache immutable GitHub artifact reads for the trusted evaluator workflow.

Only the evaluator's own GitHub Actions cache is used. Producer files and
public display rows are never treated as authentication evidence.
Fresh run listings still gate every artifact. Failed requests are not cached.
"""
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta
import verified_evaluation as evaluator
from audit import timestamp
from shadow import HOLDOUT
from run_listing import complete_run_pages

ROOT=Path(os.environ["MICRO_VALUE_EVIDENCE_CACHE"])
ROOT.mkdir(parents=True,exist_ok=True)
RUNS={}
ARTIFACTS={}
COUNTS={"network":0,"cache":0}
QUOTA_BLOCKED=False

def raw_api(path,paginate=False,binary=False):
    global QUOTA_BLOCKED
    if QUOTA_BLOCKED:raise RuntimeError("github_api_quota_blocked")
    if path.startswith("actions/runs?"):
        path="actions/workflows/micro-value-shadow-probe.yml/runs?"+path.split("?",1)[1]
    args=["gh","api","repos/"+evaluator.REPO+"/"+path]
    if paginate:args.extend(["--paginate","--slurp"])
    for attempt in range(2):
        COUNTS["network"]+=1
        try:
            response=subprocess.run(args,check=True,capture_output=True,timeout=45)
            if binary:
                if len(response.stdout)>20_000_000:raise ValueError("artifact_too_large")
                return response.stdout
            return json.loads(response.stdout)
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            err=getattr(exc,"stderr",b"") or b""
            m=re.search(rb"HTTP (\d{3})",err)
            status=int(m.group(1)) if m else None
            print("evidence_api_error",status,"attempt",attempt+1,flush=True)
            if status in (403,429):
                QUOTA_BLOCKED=True
                raise RuntimeError("github_api_access_or_rate_limit") from None
            if attempt or status not in (None,408,500,502,503,504):
                raise RuntimeError("github_api_read_failed") from None
            time.sleep(3)

def cache_file(kind,identity):
    return ROOT/(kind+"-"+hashlib.sha256(identity.encode()).hexdigest()+".cache")

def load(file,limit):
    try:
        if file.is_symlink() or file.stat().st_size>limit:return None
        return file.read_bytes()
    except OSError:return None

def save(file,data):
    if file.is_symlink():return
    tmp=file.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(file)

def cached_api(path,paginate=False,binary=False):
    match=re.fullmatch(r"actions/runs/(\d+)/(artifacts|jobs)\?per_page=100",path)
    run=RUNS.get(match.group(1)) if match else None
    file=None
    if run and run.get("status")=="completed" and now()-timestamp(run["updated_at"])>=timedelta(minutes=2):
        identity=":".join(str(run.get(k,"")) for k in ("id","run_attempt","head_sha","updated_at","conclusion"))
        file=cache_file(match.group(2),identity)
    archive=re.fullmatch(r"actions/artifacts/(\d+)/zip",path) if binary else None
    digest=ARTIFACTS.get(archive.group(1),"") if archive else ""
    if archive and re.fullmatch(r"sha256:[a-f0-9]{64}",digest):
        file=cache_file("archive",digest)
    data=None
    if file is not None:
        raw=load(file,20_000_000)
        if raw is not None:
            try:
                if binary:
                    if hashlib.sha256(raw).hexdigest()==digest[7:]:data=raw
                else:data=json.loads(raw)
            except (ValueError,TypeError):pass
            if data is not None:COUNTS["cache"]+=1
    if data is None:
        if path.startswith("actions/runs?") and paginate and not binary:
            data=complete_run_pages(path,raw_api,HOLDOUT,now())
        else:
            data=raw_api(path,paginate,binary)
        if file is not None:
            if binary:
                if hashlib.sha256(data).hexdigest()==digest[7:]:save(file,data)
            elif match.group(2)=="artifacts":
                # Never freeze an empty listing or expired artifact.
                if any(p.get("artifacts") for p in data) and all(
                    a.get("expired") is False for p in data for a in p.get("artifacts",[])):
                    save(file,json.dumps(data,separators=(",",":")).encode())
            elif match.group(2)=="jobs":
                if all(j.get("status")=="completed" for j in data.get("jobs",[])) and data.get("jobs"):
                    save(file,json.dumps(data,separators=(",",":")).encode())
    if not binary:
        pages=data if isinstance(data,list) else [data]
        for page in pages:
            for r in page.get("workflow_runs",[]):
                if r.get("path","").split("@",1)[0]==evaluator.PRODUCER:
                    RUNS[str(r["id"])]=r
            for a in page.get("artifacts",[]):
                # Check the actual digest again when reading the ZIP.
                if a.get("expired") is False:
                    ARTIFACTS[str(a["id"])]=a.get("digest") or ""
    return data

def now():
    return datetime.now(timezone.utc)

def prune():
    files=sorted((f for f in ROOT.glob("*.cache") if f.is_file() and not f.is_symlink()),
                 key=lambda f:f.stat().st_mtime,reverse=True)
    size=0
    for f in files:
        size+=f.stat().st_size
        if size>128_000_000:f.unlink()

def main():
    original=evaluator.authenticated_plans
    def authenticated(allowed,request=cached_api,branches=evaluator.ALLOWED_BRANCHES):
        return original(allowed,request=cached_api,branches=branches)
    evaluator.authenticated_plans=authenticated
    evaluator.api=cached_api
    try:
        evaluator.main()
    finally:
        prune()
        print("evidence_cache_statistics",json.dumps(COUNTS),flush=True)

if __name__=="__main__":
    main()
