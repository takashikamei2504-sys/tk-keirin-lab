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
EVALUATOR = "micro-value-verified-evaluation.yml"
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

STATE={"enabled":False,"evaluation_accepted":False,"last_tick":None,"error_stage":None,"http_status":None}
def readiness(state,at):
    tick=state.get("last_tick")
    return bool(state.get("enabled") and state.get("evaluation_accepted") and tick and (at-stamp(tick)).total_seconds()<180)

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!="/health":
            self.send_error(404)
            return
        snapshot=dict(STATE)
        good=readiness(snapshot,now())
        body=json.dumps({"ready":good,"enabled":snapshot["enabled"],"evaluation_accepted":snapshot["evaluation_accepted"],"last_tick":snapshot["last_tick"],"error_stage":snapshot["error_stage"],"http_status":snapshot["http_status"]}).encode()
        self.send_response(200 if good else 503)
        self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args):
        pass

def error(stage,exc):
    STATE.update(error_stage=stage,http_status=getattr(exc,"code",None))
    print(json.dumps({"event":"clock_error","stage":stage,"type":type(exc).__name__,"http_status":getattr(exc,"code",None)}),flush=True)

def loop():
    token=os.environ.get("MICRO_VALUE_GITHUB_TOKEN","").strip()
    enabled=os.environ.get("MICRO_VALUE_CLOCK_ENABLED","").strip()=="1" and bool(token)
    STATE["enabled"]=enabled
    server=ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT","8080"))),Health)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    windows={};attempts={};day="";last_refresh=None;last_eval=None
    while True:
        started=time.monotonic()
        at=now();today=at.astimezone(JST).strftime("%Y%m%d")
        STATE.update(last_tick=at.isoformat(),error_stage=None,http_status=None)
        # Evaluation and write-authentication proof are independent of catalog availability.
        if enabled and (last_eval is None or at-last_eval>=timedelta(minutes=30)):
            try:
                if dispatch(EVALUATOR,EVAL,token):
                    last_eval=at
                    STATE["evaluation_accepted"]=True
                    print(json.dumps({"event":"evaluation_dispatched"}),flush=True)
            except Exception as exc:
                error("evaluation_dispatch",exc)
        try:
            if today!=day:
                day=today;windows={};attempts={};last_refresh=None
            active=8<=at.astimezone(JST).hour<=23
            if active and (last_refresh is None or at-last_refresh>=timedelta(minutes=5)):
                count=refresh(day,windows)
                last_refresh=now()
                print(json.dumps({"event":"catalog","day":day,"available":len(windows),"expected":count}),flush=True)
        except Exception as exc:
            error("catalog",exc)
        at=now()
        candidates=due(windows,at,attempts) if 8<=at.astimezone(JST).hour<=23 else []
        if enabled and candidates:
            try:
                if dispatch(PROBE,RELEASE,token):
                    for rid in candidates:
                        attempts[rid]=(attempts.get(rid,(0,None))[0]+1,at)
                    print(json.dumps({"event":"producer_dispatched","races":len(candidates)}),flush=True)
            except Exception as exc:
                error("producer_dispatch",exc)
        STATE["last_tick"]=now().isoformat()
        print(json.dumps({"event":"heartbeat","at":at.isoformat(),"enabled":enabled,"catalog":len(windows),"due":len(candidates)}),flush=True)
        time.sleep(max(1,60-(time.monotonic()-started)))

if __name__=="__main__":
    loop()
