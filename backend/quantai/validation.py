"""Immutable prospective experiment checkpoint. Never enables real-money trading."""
import json,hashlib,time
from .strategies import VERSIONS
from decimal import Decimal as D

def config_hash(cfg):
    d={"source":cfg.source,"strategy":VERSIONS[cfg.strategy],"initial":str(cfg.initial_inr),"fx":str(cfg.fx_inr),"funding":str(cfg.funding_rate),"slippage":str(cfg.slippage),"symbols":cfg.symbols,"scan_limit":cfg.scan_limit,"entries":cfg.paper_entries,"poll":cfg.poll_seconds,"guardian":"v3","execution":"adaptive-tiered-paper-v1","max_paper_leverage":cfg.max_paper_leverage,"scanner":"bulk-v1" if cfg.bulk_scanner else "legacy","quote_poll":cfg.quote_poll_seconds,"hot_universe":cfg.hot_universe}
    if cfg.paper_policy_v2:d["paper_policy"]="split-margin-two-slot-adaptive-horizon-fresh-wave-v1"
    if cfg.adaptive_allocator:d["allocation"]="quality-allocation-v1"
    if cfg.learning_gate:d["learning_gate"]="reviewed-frozen-paper-veto-v1"
    return hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest()

def start(store,now=None):
    now=int(time.time()) if now is None else now
    cfg=store.cfg
    if cfg.source!="coindcx" or not cfg.paper_entries or cfg.fx_inr<=0 or cfg.funding_rate is None:raise ValueError("Public paper source, explicit modeled FX/funding and entry setting required")
    with store.tx() as c:
        from .paper_loss_mode import KEY
        if store.get(c,KEY,"false")=="true":raise ValueError("Restore account loss limits before formal validation")
        if c.execute("SELECT 1 FROM validation").fetchone():raise ValueError("Experiment already frozen; use separate database for new experiment")
        if c.execute("SELECT 1 FROM positions").fetchone():raise ValueError("Require flat portfolio at freeze")
        if store.get(c,"feed")!="connected" or now-int(store.get(c,"worker","0"))>300:raise ValueError("Fresh connected public worker required")
        if cfg.bulk_scanner and (store.get(c,"quote_feed")!="connected" or not now-30<=int(store.get(c,"quote_received","0"))<=now+5):raise ValueError("Fresh bulk quote snapshot required")
        c.execute("INSERT INTO validation VALUES(1,?,?,?,?)",(now,config_hash(cfg),c.execute("SELECT COALESCE(MAX(id),0) FROM ledger").fetchone()[0],store.summary(c)["equity"]))
    return report(store,now)

def report(store,now=None):
    now=int(time.time()) if now is None else now
    with store.tx() as c:
        row=c.execute("SELECT * FROM validation WHERE id=1").fetchone()
        if not row:return {"status":"not_started","live_approved":False,"requirements":["Freeze configuration on connected public paper feed with flat account", "Prospective evidence; 60 calendar days and at least 200 closed trades are minimum research review thresholds, not approval."]}
        start=row["started"];days=max(0,(now-start)/86400)
        trades=[D(x[0]) for x in c.execute("SELECT net FROM trades WHERE opened+300>=? AND closed+300>=?",(start,start))]
        equity=[D(row["baseline_equity"])]+[D(r[0]) for r in c.execute("SELECT value FROM equity WHERE ts>=? ORDER BY ts",(start,))]
        peak=equity[0];dd=D(0)
        for val in equity:
            peak=max(val,peak);dd=max(dd,(peak-val)/peak if peak>0 else D(1))
        blocks=[]
        if config_hash(store.cfg)!=row["config_hash"]:blocks.append("Frozen configuration changed")
        if days<60:blocks.append("Less than 60 prospective calendar days")
        if len(trades)<200:blocks.append("Less than 200 closed paper trades")
        if sum(trades)<=0:blocks.append("Net closed paper P&L not positive")
        if dd>D(".05"):blocks.append("Observed drawdown exceeds modeled review threshold")
        if c.execute("SELECT 1 FROM ingestion_conflicts WHERE received>=?",(start,)).fetchone():blocks.append("Candle data conflicts during experiment")
        if c.execute("SELECT 1 FROM decisions WHERE ts>=? AND state='exit' AND reason LIKE 'Degraded observation recovery;%'",(start,)).fetchone():blocks.append("Degraded paper exit observations during experiment")
        if len(equity)<2:blocks.append("No prospective equity observations")
        cycles=[r for r in c.execute("SELECT * FROM feed_cycles WHERE ts>=? ORDER BY ts",(start,))]
        expected=max(1,(now-start)/store.cfg.poll_seconds)
        coverage=min(1.,sum(r["state"]=="connected" for r in cycles)/expected)
        if coverage<.95:blocks.append("Connected cycle coverage below 95% modeled schedule")
        blocks.append("Independent execution reconciliation, cost and operational validation required")
        return {"status":"review_blocked","days":days,"connected_cycle_coverage":coverage,"closed_trades":len(trades),"closed_net":str(sum(trades)),"max_observed_drawdown":str(dd),"started":start,"config_hash":row["config_hash"],"blockers":blocks,"live_approved":False}
