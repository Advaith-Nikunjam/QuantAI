"""Opt-in third-party research inputs. External text never becomes an order."""
import hashlib,json,os,re,time,logging,threading,xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from decimal import Decimal as D
from urllib.parse import urlparse
import httpx
from .config import Config
from .store import Store

def parse_call(text):
    # Deliberately strict. Ambiguous ranges, multiple targets and missing stops are not accepted.
    m=re.findall(r"\b([A-Z0-9]{2,15})\s*[/_-]\s*USDT\b",text.upper())
    s=re.findall(r"\b(LONG|SHORT)\b",text.upper())
    vals={k:re.findall(r"\b"+p+r"\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)(?![.\d])",text.upper()) for k,p in [("entry","ENTRY"),("stop","(?:STOP(?: LOSS)?|SL)"),("target","(?:TARGET|TP)")]}
    if len(m)!=1 or len(s)!=1 or any(len(v)!=1 for v in vals.values()):return None
    # Reject trailing ranges and multi-level lists after any labeled numeric field.
    if re.search(r"\b(?:ENTRY|STOP(?: LOSS)?|SL|TARGET|TP)\s*[:=]\s*[\d.]+\s*(?:[-–/]|,\s*\d)",text.upper()):return None
    v={k:D(a[0]) for k,a in vals.items()}
    if min(v.values())<=0 or not (v["stop"]<v["entry"]<v["target"] if s[0]=="LONG" else v["target"]<v["entry"]<v["stop"]):return None
    return {"symbol":"B-"+m[0]+"_USDT","side":s[0],**{k:str(a) for k,a in v.items()}}

def ingest(store,source,external_id,body,published,observed):
    if not 1<=len(source)<=180 or not 1<=len(external_id)<=256 or not 1<=len(body)<=16000:raise ValueError("Invalid source input")
    if not 0<published<=observed+60:raise ValueError("Invalid publication timestamp")
    digest=hashlib.sha256(body.encode()).hexdigest()
    with store.tx() as c:
        existing=c.execute("SELECT id FROM source_events WHERE source=? AND external_id=? AND digest=?",(source,external_id,digest)).fetchone()
        if existing:return False
        revision=c.execute("SELECT COUNT(*) FROM source_events WHERE source=? AND external_id=?",(source,external_id)).fetchone()[0]
        parsed=parse_call(body)
        c.execute("INSERT INTO source_events(source,external_id,digest,observed,published,revision,body,parsed) VALUES(?,?,?,?,?,?,?,?)",(source,external_id,digest,observed,published,revision,body,json.dumps(parsed)))
    return True

def status(store,source,state,detail=""):
    with store.tx() as c:c.execute("INSERT OR REPLACE INTO source_status VALUES(?,?,?,?)",(source,state,int(time.time()),detail))

def evaluate(call,observed,bars,now):
    # A signal only becomes eligible AFTER first receipt; no claiming historical wins.
    if not call:return "unparsed"
    start=((observed+299)//300)*300
    end=start+21600
    bs=[b for b in bars if start<=b.ts<end and b.ts+300<=now]
    e,sl,tp=(D(call[k]) for k in ("entry","stop","target"))
    entered=False;expected=start
    for b in bs:
        if b.ts!=expected:return "unverified_gap"
        expected+=300
        if not entered:
            if b.low<=e<=b.high:
                entered=True
                if b.low<=sl<=b.high or b.low<=tp<=b.high:return "ambiguous_entry_bar"
            continue
        loss=b.low<=sl if call["side"]=="LONG" else b.high>=sl
        win=b.high>=tp if call["side"]=="LONG" else b.low<=tp
        if loss and win:return "ambiguous_exit_bar"
        if loss:return "stop_observed"
        if win:return "target_observed"
    if now<end:return "pending"
    if expected<end:return "unverified_gap"
    return "expired" if entered else "entry_not_observed"

def headline_tags(text):
    words=text.lower()
    mapping={"security_incident":r"\b(hack(?:ed)?|exploit(?:ed)?|breach|stolen)\b","exchange_operations":r"\b(outage|halt(?:ed)?|suspend(?:ed|s)?)\b","regulation":r"\b(regulat(?:ion|ory)|lawsuit|enforcement|ban(?:ned)?)\b","macro":r"\b(inflation|interest rates?|fed|central bank)\b","listing":r"\b(listing|delisting|delist)\b"}
    return [tag for tag,pattern in mapping.items() if re.search(pattern,words)]

def report(store,now=None):
    now=int(time.time()) if now is None else now
    with store.tx() as c:
        rows=[dict(r) for r in c.execute("SELECT * FROM source_events ORDER BY id DESC LIMIT 300")]
        statuses=[dict(r) for r in c.execute("SELECT * FROM source_status")]
    history=store.archive(12000);counts={};events=[]
    for r in rows:
        call=json.loads(r["parsed"]);out="edited_excluded" if r["revision"] else evaluate(call,r["observed"],history.get(call["symbol"],[]) if call else [],now)
        k=counts.setdefault(r["source"],{});k[out]=k.get(out,0)+1
        if len(events)<80:events.append({**{k:r[k] for k in ("source","external_id","observed","published","revision","digest")},"excerpt":r["body"][:500],"tags":headline_tags(r["body"]) if r["source"].startswith("rss:") else [],"parsed":call,"outcome":out})
    return {"statuses":statuses,"events":events,"outcomes":counts,"sample_limit":300,"note":"Observational checks only; no order fills or reputation estimates. Edited messages excluded; missing/ambiguous outcomes not wins."}

def telegram_cycle(store,client,token,allowed):
    if not token or not allowed:status(store,"telegram","not_configured");return
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+",token):raise ValueError("Invalid bot token")
    with store.tx() as c:offset=int(store.get(c,"telegram_offset","0"))
    r=client.post("https://api.telegram.org/bot"+token+"/getUpdates",json={"offset":offset,"timeout":15,"limit":50,"allowed_updates":["channel_post","edited_channel_post","message","edited_message"]})
    r.raise_for_status();x=r.json()
    if x.get("ok") is not True:raise ValueError("Telegram response rejected")
    for update in sorted(x["result"],key=lambda a:a["update_id"]):
        msg=next((update[k] for k in ("channel_post","edited_channel_post","message","edited_message") if k in update),{})
        chat=str(msg.get("chat",{}).get("id",""));body=msg.get("text") or msg.get("caption")
        if chat in allowed and body:
            ingest(store,"telegram:"+chat,str(msg["message_id"]),body[:16000],int(msg["date"]),int(time.time()))
        with store.tx() as c:store.set(c,"telegram_offset",max(offset,update["update_id"]+1))
    status(store,"telegram","connected","Authorized chats only")

def rss_cycle(store,client,url):
    p=urlparse(url)
    if p.scheme!="https" or not p.hostname or p.username or p.password or p.port not in (None,443):raise ValueError("HTTPS feed required")
    source="rss:"+p.hostname+":"+hashlib.sha256(url.encode()).hexdigest()[:10]
    try:
        with client.stream("GET",url) as r:
            r.raise_for_status();chunks=[];size=0
            for b in r.iter_bytes():
                size+=len(b)
                if size>1_000_000:raise ValueError("Feed too large")
                chunks.append(b)
        raw=b"".join(chunks)
        if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)",raw,re.I):raise ValueError("XML entities disabled")
        root=ET.fromstring(raw);now=int(time.time())
        items=root.findall(".//item")+root.findall(".//{http://www.w3.org/2005/Atom}entry")
        for item in items[:100]:
            def field(*names):
                return next((item.findtext(n) for n in names if item.findtext(n)),None)
            title=field("title","{http://www.w3.org/2005/Atom}title")
            ident=field("guid","link","{http://www.w3.org/2005/Atom}id")
            date=field("pubDate","{http://www.w3.org/2005/Atom}published","{http://www.w3.org/2005/Atom}updated")
            if not title or not date:continue
            try:
                try: d=datetime.fromisoformat(date.replace("Z","+00:00"))
                except ValueError:d=parsedate_to_datetime(date)
                if d.tzinfo is None:continue
                published=int(d.timestamp())
            except (ValueError,TypeError,OverflowError):continue
            if 0<published<=now+60:ingest(store,source,hashlib.sha256((ident or title+date).encode()).hexdigest(),title[:16000],published,now)
        status(store,source,"connected","Published headlines only")
    except Exception as exc:status(store,source,"unavailable",type(exc).__name__)

def main():
    # Do not log request URLs: Telegram token is part of the URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    store=Store(Config());token=os.getenv("QUANTAI_TELEGRAM_BOT_TOKEN","")
    allowed=set(x.strip() for x in os.getenv("QUANTAI_TELEGRAM_CHAT_IDS","").split(",") if x.strip())
    urls=[x.strip() for x in os.getenv("QUANTAI_RSS_URLS","").split(",") if x.strip()][:10]
    if store.cfg.learning_enabled:
        from . import learning
        def learn():
            while True:
                try:learning.cycle(store)
                except Exception as exc:
                    logging.getLogger("quantai.learning").exception("Feedback cycle failed")
                    try:
                        with store.tx() as c:learning.put(c,"error",type(exc).__name__)
                    except Exception:pass
                time.sleep(60)
        threading.Thread(target=learn,name="paper-learning",daemon=True).start()
    with httpx.Client(timeout=25,follow_redirects=False) as client:
        while True:
            try:telegram_cycle(store,client,token,allowed)
            except Exception as exc:status(store,"telegram","unavailable",type(exc).__name__)
            if not urls:status(store,"rss","not_configured")
            for url in urls:
                try:rss_cycle(store,client,url)
                except ValueError:status(store,"rss","invalid_configuration")
            time.sleep(60)
if __name__=="__main__":main()
