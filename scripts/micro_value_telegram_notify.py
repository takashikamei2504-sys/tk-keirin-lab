"""Private, opt-in Telegram alerts of authenticated research publications.

Only race IDs and delivery states are persisted. No chat ID or token is logged.
Telegram Bot API has no idempotency key for sendMessage. Reserve before sending;
on uncertain delivery, do not retry automatically (at-most-once preference).
"""
import base64
import datetime as dt
import hmac
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from micro_value_line_notify import REPO, BRANCH, FEED, candidates, get_file, now, text_for, JST

STATE = "micro-value-telegram-notified.json"
SCHEMA = "micro-value-telegram-notified-v1"

class TelegramFailure(RuntimeError):
    def __init__(self, method, reason, rejected=False):
        super().__init__("telegram_"+method+"_"+reason)
        self.rejected=rejected

def api(token, method, data=None):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise ValueError("telegram_token_format")
    if method not in {"getMe","getUpdates","getChat","sendMessage"}:
        raise ValueError("telegram_method")
    for attempt in range(3):
        retry_after=2**attempt
        try:
            req=Request("https://api.telegram.org/bot"+token+"/"+method,
                        data=json.dumps(data or {},ensure_ascii=False).encode(),
                        headers={"Content-Type":"application/json"})
            with urlopen(req,timeout=15) as response:
                raw=response.read(1000001)
            if len(raw)>1000000:
                raise ValueError("response_size")
            result=json.loads(raw)
            if result.get("ok") is not True:
                raise ValueError("invalid_response")
            return result["result"]
        except HTTPError as e:
            code=e.code
            # 429 explicitly rejected the request: retry is safe even for a send.
            # For other send failures (including 5xx) delivery may be ambiguous.
            retry=code==429 or (method!="sendMessage" and code in (408,500,502,503,504))
            if code==429:
                try:
                    reply=json.loads(e.read(16384))
                    retry_after=max(1,int(reply.get("parameters",{}).get("retry_after",retry_after)))
                except (ValueError,TypeError,OSError):
                    pass
            failure=TelegramFailure(method,"http_"+str(code),rejected=code in (400,401,403,404,429))
        except (URLError,TimeoutError,OSError,ValueError,KeyError,TypeError) as e:
            retry=method!="sendMessage"
            failure=TelegramFailure(method,type(e).__name__)
        # Never log URLs, API bodies, chat IDs, message text or token.
        print("telegram_failure",str(failure),"attempt",attempt+1,"retry",retry and attempt<2 and retry_after<=20)
        if not retry or attempt==2 or retry_after>20:
            raise failure from None
        time.sleep(retry_after)
    raise RuntimeError("telegram_retry_exhausted")

def private_chat(update, code, at):
    m=update.get("message",{})
    chat=m.get("chat",{})
    sender=m.get("from",{})
    text=m.get("text","")
    ts=m.get("date",0)
    if chat.get("type")!="private" or sender.get("is_bot") is not False or chat.get("id")!=sender.get("id"):
        return None
    if not isinstance(ts,int) or not 0<=at.timestamp()-ts<=900:
        return None
    if not isinstance(text,str) or not hmac.compare_digest(text.encode(),("/pair "+code).encode()):
        return None
    cid=chat.get("id")
    return str(cid) if type(cid) is int and cid>0 else None

def pair(token,code):
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,64}",code):
        raise ValueError("pair_code_required_12_to_64_chars")
    updates=api(token,"getUpdates",{"limit":100,"timeout":0,"allowed_updates":["message"]})
    at=now()
    matches={cid for u in updates if (cid:=private_chat(u,code,at))}
    if len(matches)!=1:
        raise RuntimeError("pair_message_missing_or_ambiguous")
    cid=matches.pop()
    api(token,"sendMessage",{"chat_id":cid,"text":"Micro Value 接続設定\n次の数字を GitHub Secret MICRO_VALUE_TELEGRAM_CHAT_ID に登録してください。\n"+cid,"allow_paid_broadcast":False})
    print("Pairing response sent to matching private chat")

def check_chat(token,cid):
    if not re.fullmatch(r"[1-9][0-9]{3,19}",cid):
        raise ValueError("private_chat_id_required")
    chat=api(token,"getChat",{"chat_id":cid})
    if chat.get("type")!="private" or str(chat.get("id"))!=cid:
        raise ValueError("recipient_not_private_chat")

def save_state(states,sha):
    obj={"schema":SCHEMA,"sent":states}
    body={"message":"Record Telegram research notification delivery state","branch":BRANCH,
          "content":base64.b64encode(json.dumps(obj,separators=(",",":")).encode()).decode()}
    if sha:body["sha"]=sha
    p=subprocess.run(["gh","api","repos/"+REPO+"/contents/"+STATE,"--method","PUT","--input","-"],input=json.dumps(body).encode(),capture_output=True,timeout=30)
    if p.returncode:raise RuntimeError("notification_state_write_failed")
    return json.loads(p.stdout)["content"]["sha"]

def github_read(args,missing_ok=False):
    for attempt in range(3):
        try:
            p=subprocess.run(["gh","api",*args],capture_output=True,timeout=30)
            if p.returncode==0:
                return p.stdout
            m=re.search(rb"HTTP (\d{3})",p.stderr)
            code=int(m.group(1)) if m else None
            if missing_ok and code==404:
                return None
            retry=code is None or code in (403,408,429,500,502,503,504)
            reason="http_"+str(code) if code is not None else "command_failed"
        except subprocess.TimeoutExpired:
            retry=True
            reason="timeout"
        print("github_notification_read_error",reason,"attempt",attempt+1)
        if not retry or attempt==2:
            raise RuntimeError("github_notification_read_"+reason)
        time.sleep(3*(2**attempt))

def read_notification_state():
    raw=github_read(["repos/"+REPO+"/contents/"+STATE,"--method","GET","-f","ref="+BRANCH],missing_ok=True)
    if raw is None:return None,None
    doc=json.loads(raw)
    content=base64.b64decode(doc["content"])
    if len(content)>850000:raise ValueError("notification_state_oversize")
    return json.loads(content),doc["sha"]

def pinned_feed():
    # Resolve the branch once and read that exact immutable revision.
    ep="repos/"+REPO
    rev=github_read([ep+"/git/ref/heads/"+BRANCH,"--jq",".object.sha"]).decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}",rev):
        raise ValueError("invalid_feed_revision")
    encoded=github_read([ep+"/contents/"+FEED,"--method","GET","-f","ref="+rev,"--jq",".content"])
    raw=base64.b64decode(encoded)
    if len(raw)>850000:raise ValueError("feed_oversize")
    return json.loads(raw),rev

def race_text(row,rev):
    return text_for(row).replace("micro-value.html","micro-value.html?race="+row["race_id"]+"&feed="+rev+"#race-section")

def notify(token,cid):
    feed,rev=pinned_feed()
    state,sha=read_notification_state()
    if state is None:state={"schema":SCHEMA,"sent":{}}
    if state.get("schema")!=SCHEMA or not isinstance(state.get("sent"),dict):
        raise ValueError("notification_state_schema")
    states=state["sent"]
    if any(not re.fullmatch(r"[0-9]{12}",k) or v not in ("reserved","accepted","uncertain") for k,v in states.items()):
        raise ValueError("notification_state_entry")
    cutoff=(now().astimezone(JST).date()-dt.timedelta(days=3)).strftime("%Y%m%d")
    states={k:v for k,v in states.items() if k[:8]>=cutoff}
    eligible=candidates(feed,states,now())
    accepted=0
    errors=[]
    for row in eligible:
        rid=row["race_id"]
        if not candidates({**feed,"races":[row]},states,now()):continue
        # Durable reservation BEFORE network send prevents duplicates on timeout.
        states[rid]="reserved"
        sha=save_state(states,sha)
        try:
            api(token,"sendMessage",{"chat_id":cid,"text":race_text(row,rev),"link_preview_options":{"is_disabled":True},"allow_paid_broadcast":False})
        except TelegramFailure as exc:
            if exc.rejected:
                # A definite rejection can safely be retried by a later trigger.
                del states[rid]
            else:
                states[rid]="uncertain"
            sha=save_state(states,sha)
            errors.append(str(exc))
            print("notification_not_accepted",rid,"rejected" if exc.rejected else "uncertain")
            # Permanent/limit failures are likely to affect all remaining messages.
            if exc.rejected:
                break
            continue
        states[rid]="accepted"
        sha=save_state(states,sha)
        accepted+=1
        time.sleep(1.1)
    print(json.dumps({"eligible":len(eligible),"accepted":accepted,"errors":errors}))
    if errors:
        raise RuntimeError("telegram_delivery_incomplete")

def main():
    mode=os.environ.get("MICRO_VALUE_TELEGRAM_MODE","notify")
    token=os.environ.get("MICRO_VALUE_TELEGRAM_TOKEN","").strip()
    cid=os.environ.get("MICRO_VALUE_TELEGRAM_CHAT_ID","").strip()
    code=os.environ.get("MICRO_VALUE_TELEGRAM_PAIR_CODE","").strip()
    if mode=="notify" and (not token or not cid):
        print("Telegram notification not configured");return
    api(token,"getMe")
    if mode=="pair":
        pair(token,code);return
    check_chat(token,cid)
    if mode=="test":
        api(token,"sendMessage",{"chat_id":cid,"text":"Micro Value：Telegram接続テスト成功。研究記録の更新通知を受信できます。","allow_paid_broadcast":False})
        print("Test accepted by Telegram");return
    if mode!="notify":raise ValueError("invalid_mode")
    notify(token,cid)

if __name__=="__main__":
    main()
