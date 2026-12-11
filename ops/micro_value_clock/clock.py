"""Independent paper-research clock. Never places bets or changes the model."""
import json, os, re, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.error import HTTPError

REPO = "takashikamei2504-sys/tk-keirin-lab"
RAW = "https://raw.githubusercontent.com/"+REPO+"/main/"
API = "https://api.github.com/repos/"+REPO+"/"
FOLDER = "data/mrt_research/micro_forward/"
RELEASE = "research/micro-value-shadow-v2"
SHA = "99c0ac8230e3fb2a111abb2d6ca786a559093e97"
EVAL = "research/micro-value-calibration"
PROBE = "micro-value-shadow-probe.yml"
PROBE_ID = "440210074"
EVALUATOR = "micro-value-verified-evaluation.yml"
EVALUATOR_ID = "440212619"
JST = timezone(timedelta(hours=9))

def now():
    return datetime.now(timezone.utc)

def stamp(s):
    t = datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None:
        raise ValueError("naive_timestamp")
    return t

def request(url, token=None, payload=None):
    headers = {"User-Agent":"TK-KEIRIN-LAB-paper-research-clock"}
    if token:
        headers.update(Authorization="Bearer "+token, Accept="application/vnd.github+json", **{"X-GitHub-Api-Version":"2022-11-28"})
    data = None
    if payload is not None:
        headers["Content-Type"]="application/json"
        data=json.dumps(payload).encode()
    with urlopen(Request(url,headers=headers,data=data),timeout=12) as r:
        raw=r.read(5_000_001)
        if len(raw)>5_000_000:
            raise ValueError("response_too_large")
        return json.loads(raw) if raw else None

def window(rid, snapshot):
    if snapshot.get("race_id")!=rid or snapshot.get("frozen") is not True or snapshot.get("pre_race") is not True:
        raise ValueError("snapshot_identity")
    cutoff=stamp(snapshot["sales_close_at"])-timedelta(minutes=10)
    return cutoff-timedelta(minutes=10),cutoff-timedelta(seconds=90)

def due(windows, at, attempts):
    return [rid for rid,(start,end) in windows.items()
            if start<=at+timedelta(minutes=1) and at<=end
            and (rid not in attempts or (attempts[rid][0]<2 and at-attempts[rid][1]>=timedelta(minutes=3)))]

def refresh(day, windows, fetch=request):
    idx=fetch(RAW+FOLDER+"view_index.json")
    ids=idx.get("race_ids")
    if idx.get("schema")!="tk-mrt-micro-view-index/v1" or not isinstance(ids,list) or len(ids)>20000:
        raise ValueError("catalog_identity")
    wanted={r for r in ids if isinstance(r,str) and re.fullmatch(r"\d{12}",r) and r.startswith(day)}
    missing=sorted(wanted-set(windows))
    def load(rid):
        try:
            return rid,window(rid,fetch(RAW+FOLDER+"snapshots/"+rid+".json"))
        except (ValueError,KeyError,TypeError,OSError) as exc:
            print(json.dumps({"event":"snapshot_unavailable","race_id":rid,"error":type(exc).__name__}),flush=True)
            return rid,None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rid,item in pool.map(load,missing):
            if item is not None:windows[rid]=item
    return len(wanted)

def busy(workflow, ref, token, fetch=request):
    from urllib.parse import quote
    d=fetch(API+"actions/workflows/"+workflow+"/runs?branch="+quote(ref,safe="")+"&per_page=10",token)
    return any(r.get("status") in ("queued","in_progress","pending","waiting","requested") for r in d["workflow_runs"])

def dispatch(workflow, ref, token, fetch=request):
    if workflow==PROBE:
        actual=fetch(API+"git/ref/heads/"+RELEASE,token)["object"]["sha"]
        if actual!=SHA:raise ValueError("release_pin_changed")
    if busy(workflow,ref,token,fetch):return False
    fetch(API+"actions/workflows/"+workflow+"/dispatches",token,{"ref":ref})
    return True

STATE={"enabled":False,"evaluation_accepted":False,"last_tick":None,"error_stage":None,"http_status":None,"auth_state":"unchecked","last_auth_ok":None,"last_evaluation_dispatch":None,"last_producer_dispatch":None,"catalog_state":"unchecked","known":0,"due":0}
LOCK=threading.Lock()
def update(**values):
    with LOCK:
        STATE.update(values)
def view():
    with LOCK:
        return dict(STATE)
def fresh(value,at,seconds):
    return bool(value and 0<=(at-stamp(value)).total_seconds()<seconds)
def readiness(state,at):
    return bool(state.get("enabled") and state.get("evaluation_accepted") and fresh(state.get("last_tick"),at,180))
def classify(exc):
    status=getattr(exc,"code",None)
    return {401:"invalid_token",403:"permission_or_rate_limit",404:"resource_or_permission",422:"invalid_dispatch",429:"rate_limited"}.get(status,"network_or_api_error")
def probe_auth(token,fetch=request):
    # Verify the credential itself, not merely anonymous access to a public repo.
    user=fetch("https://api.github.com/user",token)
    if not isinstance(user,dict) or not user.get("id"):raise ValueError("identity_unverified")
    workflows=fetch(API+"actions/workflows/"+EVALUATOR,token)
    if workflows.get("state")!="active":raise ValueError("workflow_inactive")
    return True
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/health","/status"):
            self.send_error(404);return
        s=view()
        at=now()
        live=fresh(s.get("last_tick"),at,180)
        # Platform startup health is local liveness, not an external dependency.
        # The independent status endpoint never returns token, identity or URLs.
        if self.path=="/health":
            body={"live":live}
            code=200 if live else 503
        else:
            body={"schema":"micro-value-clock-status-v1","live":live,"ready":readiness(s,at),**s}
            code=200
        raw=json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(raw)
    def log_message(self,*args):pass
def error(stage,exc):
    update(error_stage=stage,http_status=getattr(exc,"code",None))
    print(json.dumps({"event":"clock_error","stage":stage,"type":type(exc).__name__,"http_status":getattr(exc,"code",None)}),flush=True)

def verified_saved(day,fetch=request):
    # Use the independently published day manifest; never equate dispatch with save.
    public="https://raw.githubusercontent.com/"+REPO+"/refs/heads/research/micro-value-public/micro-value-summary.json"
    d=fetch(public)
    if d.get("schema")!="micro-value-public-v1" or d.get("paper_only") is not True:raise ValueError("manifest")
    entry=d.get("race_days",{}).get(day)
    if not entry:return set()
    revision=entry["revision"]
    if not re.fullmatch("[a-f0-9]{40}",revision):raise ValueError("revision")
    data=fetch("https://raw.githubusercontent.com/"+REPO+"/"+revision+"/micro-value-races/"+day+".json")
    if data.get("schema")!="micro-value-races-v1" or data.get("date")!=day or data.get("paper_only") is not True or len(data["races"])!=entry["count"]:raise ValueError("day_manifest")
    return {r["race_id"] for r in data["races"] if re.fullmatch(day+r"\d{4}",r["race_id"])}

# Separate Select clock: reuse the existing authenticated connection and race
# catalogue; do not change Value's rules, attempts or publication.
SELECT_REF="research/micro-select-v0-20261211"
SELECT_SHA="63ade11fecd4f392c0b02de53ae9e13ff31cbe6d"
SELECT_WORKER="micro-select-forward.yml"
SELECT_FAST="micro-select-fast.yml"
SELECT_VIEW="micro-select-view.yml"
def select_runs(workflow,ref,token):
    from urllib.parse import quote
    return request(API+"actions/workflows/"+workflow+"/runs?branch="+quote(ref,safe="")+"&per_page=20",token)["workflow_runs"]
def select_dispatch(workflow,ref,token,inputs=None):
    if busy(workflow,ref,token):return False
    payload={"ref":ref}
    if inputs is not None:payload["inputs"]=inputs
    request(API+"actions/workflows/"+workflow+"/dispatches",token,payload)
    return True
def select_clock(token):
    day="";windows={};attempts={};last_refresh=None;last_fast=None;last_view=None;last_feed=None;saved=set();handled=set()
    while True:
        start=time.monotonic();at=now();today=at.astimezone(JST).strftime("%Y%m%d")
        if today!=day:
            day=today;windows={};attempts={};last_refresh=None;last_feed=None;saved=set();handled=set()
        active=day>="20261211" and 8<=at.astimezone(JST).hour<=23
        try:
            if active and (last_refresh is None or at-last_refresh>=timedelta(minutes=3)):
                last_refresh=at;refresh(day,windows)
            if active and (last_feed is None or at-last_feed>=timedelta(minutes=2)):
                last_feed=at
                d=request("https://raw.githubusercontent.com/"+REPO+"/refs/heads/research/micro-select-public/micro-select-view/fast.json")
                if d.get("schema")!="tk-micro-select-fast/v1" or d.get("paper_only") is not True or d.get("release")!=SELECT_SHA:raise ValueError("select_feed_schema")
                saved|={r["race_id"] for r in d["races"] if r["race_id"].startswith(day)}
        except Exception as exc:
            print(json.dumps({"event":"select_catalog_error","type":type(exc).__name__}),flush=True)
        try:
            at=now();candidates=[rid for rid in due(windows,at,attempts) if rid not in saved] if active else []
            if candidates:
                actual=request(API+"git/ref/heads/"+SELECT_REF,token)["object"]["sha"]
                if actual!=SELECT_SHA:raise ValueError("select_pin_changed")
                if select_dispatch(SELECT_WORKER,SELECT_REF,token,{"mode":"capture"}):
                    for rid in candidates:attempts[rid]=(attempts.get(rid,(0,None))[0]+1,at)
                    print(json.dumps({"event":"select_capture_dispatched","races":len(candidates)}),flush=True)
        except Exception as exc:
            print(json.dumps({"event":"select_capture_error","type":type(exc).__name__,"http_status":getattr(exc,"code",None)}),flush=True)
        try:
            # Independent token dispatch after completed worker; also recover missed events.
            if active:
                completed={r["id"] for r in select_runs(SELECT_WORKER,SELECT_REF,token) if r.get("conclusion")=="success" and r.get("head_sha")==SELECT_SHA and r.get("event")=="workflow_dispatch" and now()-stamp(r["updated_at"])<timedelta(hours=36)}
                if completed-handled or last_fast is None or at-last_fast>=timedelta(minutes=5):
                    if select_dispatch(SELECT_FAST,"main",token):
                        handled|=completed;last_fast=at
                        print(json.dumps({"event":"select_fast_dispatched","completed_runs":len(completed)}),flush=True)
            if last_view is None or at-last_view>=timedelta(minutes=30):
                if select_dispatch(SELECT_VIEW,"main",token):
                    last_view=at;print(json.dumps({"event":"select_view_dispatched"}),flush=True)
        except Exception as exc:
            print(json.dumps({"event":"select_publication_error","type":type(exc).__name__,"http_status":getattr(exc,"code",None)}),flush=True)
        time.sleep(max(1,60-(time.monotonic()-start)))


def loop():
    token=os.environ.get("MICRO_VALUE_GITHUB_TOKEN","").strip()
    enabled=os.environ.get("MICRO_VALUE_CLOCK_ENABLED","").strip()=="1" and bool(token)
    update(enabled=enabled,auth_state="unchecked" if enabled else "disabled_or_missing",last_tick=now().isoformat())
    server=ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Health)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    if enabled:
        threading.Thread(target=select_clock,args=(token,),daemon=True,name="select-clock").start()
    windows={};attempts={};day="";last_refresh=None;last_eval=None;last_auth=None;last_saved=None;saved=set()
    while True:
        started=time.monotonic()
        at=now();today=at.astimezone(JST).strftime("%Y%m%d")
        update(last_tick=at.isoformat())
        if today!=day:
            day=today;windows={};attempts={};last_refresh=None;last_saved=None;saved=set()
        if enabled and (last_auth is None or at-last_auth>=timedelta(minutes=5)):
            last_auth=at
            try:
                probe_auth(token);update(auth_state="read_authenticated",last_auth_ok=now().isoformat())
            except Exception as exc:
                update(auth_state=classify(exc),evaluation_accepted=False);error("auth",exc)
        # Keep independent result verification moving even if race data is unavailable.
        if enabled and (last_eval is None or at-last_eval>=timedelta(minutes=30)):
            try:
                if dispatch(EVALUATOR,EVAL,token):
                    last_eval=at
                    update(evaluation_accepted=True,last_evaluation_dispatch=now().isoformat(),auth_state="dispatch_accepted",error_stage=None,http_status=None)
                    print(json.dumps({"event":"evaluation_dispatched"}),flush=True)
            except Exception as exc:
                update(auth_state=classify(exc),evaluation_accepted=False);error("evaluation_dispatch",exc)
        active=8<=at.astimezone(JST).hour<=23
        if active and (last_refresh is None or at-last_refresh>=timedelta(minutes=3)):
            last_refresh=at
            try:
                count=refresh(day,windows)
                update(catalog_state="ok" if len(windows)==count else "partial",known=count)
            except Exception as exc:
                update(catalog_state="unavailable");error("catalog",exc)
        if active and (last_saved is None or at-last_saved>=timedelta(minutes=3)):
            last_saved=at
            try:saved|=verified_saved(day)
            except Exception as exc:error("saved_manifest",exc)
        at=now()
        candidates=[rid for rid in due(windows,at,attempts) if rid not in saved] if active else []
        update(due=len(candidates),last_tick=at.isoformat())
        if enabled and candidates:
            try:
                if dispatch(PROBE,RELEASE,token):
                    for rid in candidates:attempts[rid]=(attempts.get(rid,(0,None))[0]+1,at)
                    update(last_producer_dispatch=now().isoformat(),auth_state="dispatch_accepted")
                    print(json.dumps({"event":"producer_dispatched","races":len(candidates)}),flush=True)
            except Exception as exc:
                update(auth_state=classify(exc));error("producer_dispatch",exc)
        update(last_tick=now().isoformat())
        print(json.dumps({"event":"heartbeat","at":at.isoformat(),"enabled":enabled,"catalog":len(windows),"due":len(candidates)}),flush=True)
        time.sleep(max(1,60-(time.monotonic()-started)))

if __name__=="__main__":
    loop()
