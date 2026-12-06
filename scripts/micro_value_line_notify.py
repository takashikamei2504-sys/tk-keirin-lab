"""Opt-in personal notification of authenticated research publication (not wagers).
Credentials are supplied exclusively as Actions secrets; no message or recipient is logged.
"""
import base64
import datetime as dt
import json
import os
import re
import subprocess
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

JST = dt.timezone(dt.timedelta(hours=9))
REPO = "takashikamei2504-sys/tk-keirin-lab"
BRANCH = "research/micro-value-public"
FEED = "micro-value-fast.json"
STATE = "micro-value-line-notified.json"
VENUES = {"11":"函館","12":"青森","13":"いわき平","21":"弥彦","22":"前橋","23":"取手","24":"宇都宮","25":"大宮","26":"西武園","27":"京王閣","28":"立川","31":"松戸","32":"千葉","34":"川崎","35":"平塚","36":"小田原","37":"伊東温泉","38":"静岡","41":"一宮","42":"名古屋","43":"岐阜","44":"大垣","45":"豊橋","46":"富山","47":"松阪","48":"四日市","51":"福井","52":"大津びわこ","53":"奈良","54":"京都向日町","55":"和歌山","56":"岸和田","61":"玉野","62":"広島","63":"防府","71":"高松","72":"観音寺","73":"小松島","74":"高知","75":"松山","81":"小倉","83":"久留米","84":"武雄","85":"佐世保","86":"別府","87":"熊本"}

def now():
    return dt.datetime.now(dt.timezone.utc)

def stamp(value):
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("naive_timestamp")
    return t

def month(at):
    return at.astimezone(JST).strftime("%Y%m")

def candidates(feed, sent, at):
    if feed.get("schema") != "micro-value-fast-v1" or feed.get("paper_only") is not True or feed.get("automatic_promotion") is not False:
        raise ValueError("invalid_feed")
    published = stamp(feed["generated_at"])
    if published > at or at-published > dt.timedelta(minutes=15):
        return []
    rows=feed["races"]
    if not isinstance(rows,list) or len(rows)>500:
        raise ValueError("invalid_records")
    if len({r["race_id"] for r in rows}) != len(rows):
        raise ValueError("duplicate_feed_race")
    result=[]
    for r in rows:
        rid=r["race_id"]
        if not re.fullmatch(r"[0-9]{12}",rid) or r.get("status")!="pending":
            raise ValueError("invalid_race")
        created, saved, cutoff = (stamp(r[k]) for k in ("generated_at","published_at","decision_cutoff"))
        if not created<=saved<=cutoff:
            raise ValueError("invalid_publication")
        # Do not replay stale records; send only fresh research publications before sales close.
        if rid not in sent and rid.startswith(at.astimezone(JST).strftime("%Y%m%d")) and saved<=at<cutoff+dt.timedelta(minutes=10) and at-saved<=dt.timedelta(minutes=15):
            result.append(r)
    return sorted(result,key=lambda r:(stamp(r["published_at"]),r["race_id"]))

def text_for(r):
    rid=r["race_id"]
    venue=VENUES.get(rid[8:10],"場コード "+rid[8:10])
    saved=stamp(r["published_at"]).astimezone(JST).strftime("%H:%M:%S")
    return f"Micro Value｜研究記録更新\n{venue} {int(rid[-2:])}R\n認証保存 {saved}\n閲覧専用・仮想研究\nhttps://takashikamei2504-sys.github.io/tk-keirin-lab/micro-value.html"

def key_for(rid):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,"tk-keirin-lab/micro-value-line-v1/"+rid))

def remaining(sent,at,cap,quota,consumption):
    n=sum(v==month(at) for v in sent.values())
    if quota.get("type")=="limited":
        available=max(0,int(quota["value"])-int(consumption["totalUsage"]))
    elif quota.get("type")=="none":
        available=cap
    else:
        raise ValueError("unknown_quota")
    return max(0,min(cap-n,available))

def get_file(path,missing_ok=False):
    p=subprocess.run(["gh","api","repos/"+REPO+"/contents/"+path,"--method","GET","-f","ref="+BRANCH],capture_output=True,timeout=30)
    if p.returncode:
        if missing_ok and b"HTTP 404" in p.stderr:
            return None,None
        raise RuntimeError("github_read_failed")
    doc=json.loads(p.stdout)
    raw=base64.b64decode(doc["content"])
    if len(raw)>850000:raise ValueError("github_payload_size")
    return json.loads(raw),doc["sha"]

def save_state(sent,sha):
    data={"schema":"micro-value-line-notified-v1","sent":sent}
    payload={"message":"Record accepted research notification IDs","branch":BRANCH,"content":base64.b64encode(json.dumps(data,separators=(",",":")).encode()).decode()}
    if sha:payload["sha"]=sha
    p=subprocess.run(["gh","api","repos/"+REPO+"/contents/"+STATE,"--method","PUT","--input","-"],input=json.dumps(payload).encode(),capture_output=True,timeout=30)
    if p.returncode:raise RuntimeError("github_notification_state_write_failed")
    return json.loads(p.stdout)["content"]["sha"]

def line_json(path,token,payload=None,retry_key=None):
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
    if retry_key:headers["X-Line-Retry-Key"]=retry_key
    body=None if payload is None else json.dumps(payload,ensure_ascii=False).encode("utf-8")
    for attempt in range(3):
        try:
            with urlopen(Request("https://api.line.me/v2/bot/"+path,data=body,headers=headers),timeout=10) as resp:
                return json.loads(resp.read(32768) or b"{}")
        except HTTPError as e:
            if e.code==409 and retry_key and e.headers.get("x-line-accepted-request-id"):
                return {}
            if not (500<=e.code<600 and attempt<2):
                raise RuntimeError("LINE_HTTP_"+str(e.code)) from None
        except (URLError,TimeoutError):
            if attempt==2:raise RuntimeError("LINE_network_error") from None
        time.sleep(2**attempt)
    raise RuntimeError("LINE_retry_exhausted")

def main():
    token=os.environ.get("MICRO_VALUE_LINE_TOKEN","").strip()
    user=os.environ.get("MICRO_VALUE_LINE_USER_ID","").strip()
    if os.environ.get("MICRO_VALUE_LINE_ENABLED")!="1":
        print("LINE notification disabled");return
    if not token or not re.fullmatch(r"U[a-fA-F0-9]{32}",user):
        raise ValueError("LINE_credentials_not_configured")
    cap=int(os.environ.get("MICRO_VALUE_LINE_MAX_MONTHLY") or "200")
    if not 1<=cap<=5000:raise ValueError("invalid_monthly_cap")
    feed,_=get_file(FEED)
    state,sha=get_file(STATE,missing_ok=True)
    if state is None:state={"schema":"micro-value-line-notified-v1","sent":{}}
    if state.get("schema")!="micro-value-line-notified-v1" or not isinstance(state.get("sent"),dict):
        raise ValueError("invalid_notification_state")
    sent=state["sent"]
    if any(not re.fullmatch(r"[0-9]{12}",k) or not re.fullmatch(r"[0-9]{6}",v) for k,v in sent.items()):
        raise ValueError("invalid_notification_ids")
    at=now()
    # Verify credentials without logging identity or API response.
    line_json("info",token)
    line_json("profile/"+user,token)
    quota=line_json("message/quota",token)
    consumption=line_json("message/quota/consumption",token)
    count=remaining(sent,at,cap,quota,consumption)
    eligible=candidates(feed,sent,at)
    accepted=0
    for r in eligible[:count]:
        rid=r["race_id"]
        if not candidates({"schema":"micro-value-fast-v1","paper_only":True,"automatic_promotion":False,"generated_at":feed["generated_at"],"races":[r]},sent,now()):
            continue
        line_json("message/push",token,{"to":user,"messages":[{"type":"text","text":text_for(r)}]},key_for(rid))
        sent[rid]=month(now())
        sha=save_state(sent,sha)
        accepted+=1
    print(json.dumps({"eligible":len(eligible),"accepted":accepted,"monthly_cap":cap,"quota_remaining_before":count}))

if __name__=="__main__":
    main()
