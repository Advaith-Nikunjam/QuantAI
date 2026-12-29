"""Reproducible research lab: shared engine, no live-order pathway."""
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
import tempfile,hashlib,json,random,statistics,math
from .config import Config
from .store import Store
from .engine import tick
from .market import Instrument
from .strategies import VERSIONS,features

def manifest(data,source,cfg):
    items={s:[b.json() for b in bars] for s,bars in sorted(data.items())}
    digest=hashlib.sha256(json.dumps(items,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"sha256":digest,"source":source,"counts":{s:len(b) for s,b in items.items()},"range":{s:[b[0]["ts"],b[-1]["ts"]] for s,b in items.items() if b},"strategy_versions":VERSIONS,"initial_inr":str(cfg.initial_inr),"fx":str(cfg.fx_inr),"slippage":str(cfg.slippage),"funding_8h":str(cfg.funding_rate) if cfg.funding_rate is not None else None,"paper_leverage":1,"paper_policy":"fixed-30m benchmark","method":"retrospective unleveraged completed-candle replay; not prospective or exchange fills"}

def metrics(s):
    pnl=[float(t["net"]) for t in s["trades"]];wins=[p for p in pnl if p>0];losses=[p for p in pnl if p<0];initial=float(s["initial"])
    return {"trades":len(pnl),"net_pnl":round(float(s["equity"])-initial,6),"closed_net":sum(pnl),"win_rate":len(wins)/len(pnl) if pnl else None,"profit_factor":sum(wins)/abs(sum(losses)) if losses else None,"expectancy":sum(pnl)/len(pnl) if pnl else None,"ending_equity":float(s["equity"]),"open_positions":len(s["positions"]),"current_drawdown":float(s["drawdown"]),"fees":sum(float(t["fees"]) for t in s["trades"])}

def run_replay(cfg,data,instruments, *, strategy="baseline", start=None,end=None,slip=None):
    """Each portfolio gets isolated ledger. Receives only bars available at each event.
    The retrospective fill model is shared, not an execution-quality claim."""
    if not data or not any(len(v)>=32 for v in data.values()):raise ValueError("Insufficient history")
    if cfg.fx_inr<=0:raise ValueError("Explicit modeled FX required")
    with tempfile.TemporaryDirectory() as tmp:
        c=replace(cfg,db=Path(tmp)/"research.sqlite3",source="replay",bulk_scanner=False,paper_policy_v2=False,adaptive_allocator=False,paper_entries=True,max_paper_leverage=1,strategy=strategy,slippage=cfg.slippage if slip is None else slip)
        store=Store(c)
        for sym in data:
            if sym in instruments:store.save_instrument(instruments[sym])
        with store.tx() as conn:store.set(conn,"paused","false");store.set(conn,"feed","connected")
        events={}
        for s,bs in data.items():
            last=0
            for b in bs:
                if b.ts<=last:raise ValueError("History must be strictly ordered and unique")
                last=b.ts;events.setdefault(b.ts,{})[s]=b
        seen={s:[] for s in data};peak=float(cfg.initial_inr);max_dd=0
        for ts,ev in sorted(events.items()):
            for sym,b in ev.items():
                seen[sym].append(b)
            if start is not None and ts<start:continue
            if end is not None and ts>end:break
            batch={sym:list(seen[sym][-160:]) for sym in ev}
            tick(store,batch,ts+300)
            with store.tx() as conn:eq=float(store.summary(conn)["equity"])
            peak=max(peak,eq);max_dd=max(max_dd,(peak-eq)/peak if peak else 1)
        # full closed history; snapshot is bounded for UI only
        with store.tx() as conn:
            s=store.summary(conn);s["trades"]=[dict(r) for r in conn.execute("SELECT * FROM trades ORDER BY id")]
        m=metrics(s);m["max_drawdown"]=max_dd;m["stress"]=stress([float(t["net"]) for t in s["trades"]],float(cfg.initial_inr))
        return m

def stress(pnl,initial,seed=42,runs=200,block=3,haircut=0.):
    if len(pnl)<5:return {"status":"insufficient_trades","sample":len(pnl)}
    rnd=random.Random(seed);dds=[];ruined=0
    for _ in range(runs):
        path=[]
        while len(path)<len(pnl):
            i=rnd.randrange(len(pnl));path.extend(pnl[(i+j)%len(pnl)]-haircut for j in range(block))
        capital=peak=initial;worst=0
        for x in path[:len(pnl)]:
            capital+=x;peak=max(peak,capital);worst=max(worst,(peak-capital)/peak)
        ruined+=capital<=0 or worst>=1;dds.append(worst)
    return {"status":"scenario_only","runs":runs,"block":block,"sample":len(pnl),"p95_drawdown":sorted(dds)[int(.95*(runs-1))],"ruin_fraction":ruined/runs,"assumptions":"resampled fixed cash P&L; omits changing position-size and regime structure"}

def arena(cfg,data,instruments,source):
    """Frozen candidates evaluated on a chronological outer holdout, with separate stress."""
    timestamps=sorted({b.ts for bs in data.values() for b in bs})
    if len(timestamps)<80:raise ValueError("At least 80 distinct completed bars required")
    cutoff=timestamps[int(len(timestamps)*.7)];finish=timestamps[-1]
    # No optimizing against this result. Explicit holdout starts from fresh capital.
    report={"holdout_start":cutoff,"holdout_end":finish,"candidate_count":len(VERSIONS),"selection":"fixed candidates; no automatic winner promotion","strategies":{},"source":source,"manual_benchmark":"unavailable_without_recorded_trades","warnings":["Instruments/FX assumptions are current or configured, not verified historical metadata.","Open positions marked at end, not forcibly sold.","Holdout metrics are not prospective validation; repeated requests can contaminate future research."]}
    for name in VERSIONS:
        report["strategies"][name]={"holdout":run_replay(cfg,data,instruments,strategy=name,start=cutoff,end=finish)}
    report["cost_stress"]=run_replay(cfg,data,instruments,strategy="baseline",start=cutoff,end=finish,slip=min(D(".05"),cfg.slippage*2))
    report["walk_forward"]=[]
    for a,b in ((.40,.55),(.55,.70)):
        first=timestamps[int(len(timestamps)*a)];last=timestamps[int(len(timestamps)*b)-1]
        report["walk_forward"].append({"start":first,"end":last,"baseline":run_replay(cfg,data,instruments,strategy="baseline",start=first,end=last),"ensemble":run_replay(cfg,data,instruments,strategy="ensemble",start=first,end=last)})
    report["ml"]=ml_experiment(data)
    return manifest(data,source,cfg),report

def vector(f):
    return [f[k] for k in ["trend","momentum","deviation","atr","volume_ratio","breakout"]]
def examples(data,horizon=6):
    rows=[]
    for sym,bars in data.items():
        for i in range(31,len(bars)-horizon):
            f=features(bars[max(0,i-31):i+1])
            if f is None or any(b.ts-a.ts!=300 for a,b in zip(bars[i:i+horizon],bars[i+1:i+horizon+1])):continue
            rows.append((bars[i].ts+300,bars[i+horizon].ts+300,vector(f),int(bars[i+horizon].close>bars[i].close)))
    return sorted(rows,key=lambda x:x[0])
def sigmoid(x):return 1/(1+math.exp(-max(-35,min(35,x))))
def ml_experiment(data):
    """Pure Python logistic model, fitted on train only; outer holdout embargo.
    Predictions are research scores only, never order instructions."""
    r=examples(data)
    if len(r)<80:return {"status":"insufficient_samples","samples":len(r)}
    ts=sorted({x[0] for x in r});cut=ts[int(.7*len(ts))]
    train=[x for x in r if x[1]<cut];test=[x for x in r if x[0]>=cut+1800]
    if len(train)<35 or len(test)<15 or len({r[3] for r in train})<2:return {"status":"insufficient_purged_split","train":len(train),"test":len(test)}
    means=[statistics.mean(x[2][j] for x in train) for j in range(6)]
    scales=[max(statistics.pstdev(x[2][j] for x in train),1e-8) for j in range(6)]
    norm=lambda v:[max(-6,min(6,(x-m)/s)) for x,m,s in zip(v,means,scales)]+[1.]
    w=[0.]*7
    for _ in range(160):
        g=[0.]*7
        for _,_,v,y in train:
            x=norm(v);err=sigmoid(sum(a*b for a,b in zip(w,x)))-y
            for j in range(7):g[j]+=err*x[j]
        for j in range(7):w[j]-=.15*(g[j]/len(train)+.01*w[j])
    pairs=[(sigmoid(sum(a*b for a,b in zip(w,norm(v)))),y) for _,_,v,y in test]
    prior=statistics.mean(x[3] for x in train)
    brier=statistics.mean((p-y)**2 for p,y in pairs)
    return {"status":"research_only","version":"logistic-v1","train":len(train),"test":len(test),"cutoff":cut,"training_last_label":max(x[1] for x in train),"holdout_first_feature":min(x[0] for x in test),"brier":brier,"constant_baseline_brier":statistics.mean((prior-y)**2 for _,y in pairs),"directional_accuracy":statistics.mean((p>=.5)==bool(y) for p,y in pairs),"coefficients":w,"train_means":means,"train_scales":scales,"approved":False,"note":"Uncalibrated direction classifier; not a trading probability. No model promotion."}

def run_archived(store,limit=1500):
    data=store.archive(limit)
    with store.tx() as c:
        instruments={r["symbol"]:Instrument.from_json(json.loads(r["definition"])) for r in c.execute("SELECT * FROM instruments")}
    m,r=arena(store.cfg,data,instruments,store.cfg.source)
    m["instrument_definitions"]={s:i.json() for s,i in instruments.items() if s in data}
    m["instrument_sha256"]=hashlib.sha256(json.dumps(m["instrument_definitions"],sort_keys=True).encode()).hexdigest()
    with store.tx() as c:
        m["archive_conflicts"]=c.execute("SELECT COUNT(*) FROM ingestion_conflicts").fetchone()[0]
    return {"id":store.report("arena",m,r),"manifest":m,"report":r}

if __name__=="__main__":
    print(json.dumps(run_archived(Store(Config())),indent=2))
