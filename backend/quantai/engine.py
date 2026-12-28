"""Baseline paper research engine; one transaction owns every mutation.
No authenticated exchange calls. No leverage. No profitability claim."""
from decimal import Decimal as D, ROUND_DOWN
import json,time
from .market import Instrument
from .strategies import candidate, VERSIONS

SLIP=D(".0007")
MAX_RISK=D(".01")
MAX_EXPOSURE=D(".30")
MAX_DRAWDOWN=D(".05")

def decision(c, symbol, bar, state, reason, score, key, now):
    c.execute("INSERT OR IGNORE INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)",(symbol,bar,state,reason,str(score),key,now))

def signal(bars):
    """Simple baseline; no incomplete candles, no calibrated confidence."""
    if len(bars)<30 or any(b.ts-a.ts!=300 for a,b in zip(bars[-30:],bars[-29:])):return 0,D(0),"Insufficient completed candles"
    prior=bars[-21:-1];last=bars[-1].close
    upper=max(x.high for x in prior);lower=min(x.low for x in prior)
    mean=sum(x.close for x in prior)/20
    if last>upper and last>mean:return 1,(last-upper)/last,"Completed-bar breakout baseline"
    if last<lower and last<mean:return -1,(lower-last)/last,"Completed-bar breakdown baseline"
    return 0,D(0),"No qualifying baseline setup"

def guardian_size(summary, price, stop, fx, spec, slippage=SLIP):
    equity=D(summary["equity"]); free=D(summary["free"]); existing=D(summary["margin"])
    if equity<=0 or fx<=0:return D(0),"Capital or FX unavailable"
    if D(summary["drawdown"])>=MAX_DRAWDOWN:return D(0),"Drawdown circuit breaker"
    # Quantity is base-equivalent; currently support only linear unit contracts.
    if spec.contract_value!=1:return D(0),"Unsupported contract multiplier"
    risk_per_unit=(abs(price-stop)+price*(spec.taker_fee*2+slippage*2))*fx
    if risk_per_unit<=0:return D(0),"Invalid risk estimate"
    available=max(D(0),min(free,equity*MAX_EXPOSURE-existing))
    reserved=sum((max(D(0),(D(p["entry"])-D(p["stop"]))*D(p["side"]))*D(p["qty"])*D(p["fx"])+D(p["entry"])*D(p["qty"])*D(p["fx"])*(D(p["fee_rate"])*2+slippage*2) for p in summary.get("positions",[])),D(0))
    risk_budget=max(D(0),min(equity*MAX_RISK,equity*D(".02")-reserved))
    quantity=min(risk_budget/risk_per_unit,available/(price*fx*(1+spec.taker_fee)),spec.max_qty)
    quantity=(quantity/spec.quantity_increment).to_integral_value(rounding=ROUND_DOWN)*spec.quantity_increment
    if quantity<spec.min_quantity or quantity*price<spec.min_notional:return D(0),"Exchange minimum exceeds paper risk budget"
    return quantity,"Guardian approved within modeled limits"

def tick(store,batches,now):
    cfg=store.cfg
    slip=cfg.slippage
    with store.tx() as c:
        paused=store.get(c,"paused")=="true"
        missing_open=any(p[0] not in batches for p in c.execute("SELECT symbol FROM positions"))
        feed_safe=store.get(c,"feed")=="connected" and not missing_open
        # exits always process if a fresh bar arrives; pause affects new entries only.
        for symbol,bars in batches.items():
            if len(bars)<2:continue
            latest=bars[-1]
            if now<latest.ts+300 or now-(latest.ts+300)>900:continue
            prev=store.get(c,"seen:"+symbol)
            if prev is not None and int(prev)>=latest.ts:continue
            store.set(c,"seen:"+symbol,latest.ts)
            pos=c.execute("SELECT * FROM positions WHERE symbol=?",(symbol,)).fetchone()
            if pos:
                p=dict(pos);side=D(p["side"]); entry=D(p["entry"]);q=D(p["qty"]);fx=D(p["fx"]);fee=D(p["fee_rate"])
                close=latest.close; stop=D(p["stop"]);target=D(p["target"])
                # Explicit modeled eight-hour funding. Not an exchange settlement record.
                if cfg.funding_rate is not None:
                    first=(p["opened"]+300)//28800*28800+28800
                    last=latest.ts+300
                    for boundary in range(first,last+1,28800):
                        key="funding:"+str(p["id"])+":"+str(boundary)
                        if not c.execute("SELECT 1 FROM ledger WHERE event_key=?",(key,)).fetchone():
                            store.ledger(c,"modeled_funding",-side*q*close*fx*cfg.funding_rate,key,now)
                # No intra-bar hindsight; gap/slippage handled by execution at observed close.
                observed=[b for b in bars if b.ts>p["opened"] and (prev is None or b.ts>int(prev))]
                hit_stop=any((side==1 and b.low<=stop) or (side==-1 and b.high>=stop) for b in observed)
                hit_target=any((side==1 and b.high>=target) or (side==-1 and b.low<=target) for b in observed)
                reason=None
                if hit_stop:reason="Protective stop observed in completed bar"
                elif hit_target:reason="Target observed in completed bar"
                elif latest.ts-p["opened"]>=1800:reason="Paper research horizon reached"
                if reason:
                    raw=close
                    if hit_stop:raw=min(close,stop,*(b.open for b in observed)) if side==1 else max(close,stop,*(b.open for b in observed))
                    if hit_target and not hit_stop:raw=min(close,target) if side==1 else max(close,target)
                    px=raw*(1-side*slip); gross=(px-entry)*q*fx*side; exit_fee=px*q*fx*fee
                    funding=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE event_key LIKE ?",("funding:"+str(p["id"])+":%",))),D(0))
                    net=gross-exit_fee-D(p["entry_fee"])+funding
                    store.ledger(c,"close",gross-exit_fee,"close:"+str(p["id"]),now)
                    c.execute("INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason) VALUES(?,?,?,?,?,?,?,?,?,?)",(symbol,int(side),str(q),str(entry),str(px),str(net),str(exit_fee+D(p["entry_fee"])),p["opened"],latest.ts,reason))
                    c.execute("DELETE FROM positions WHERE id=?",(p["id"],))
                    decision(c,symbol,latest.ts,"exit",reason,0,"exit:"+symbol+":"+str(latest.ts),now)
                else:
                    peak=max(D(p["peak"]),close) if side==1 else min(D(p["peak"]),close)
                    # Trail at completed close only; never widen existing protective stop.
                    progress=(peak-entry)*side/abs(target-entry)
                    distance=D(".0025") if progress>=D(".8") else D(".005")
                    newstop=max(stop,peak*(1-distance)) if side==1 and peak>entry*D("1.008") else min(stop,peak*(1+distance)) if side==-1 and peak<entry*D(".992") else stop
                    c.execute("UPDATE positions SET mark=?,stop=?,peak=? WHERE id=?",(str(close),str(newstop),str(peak),p["id"]))
                continue
        candidates=[]
        for symbol,bars in batches.items():
            if len(bars)<32 or any(b.ts-a.ts!=300 for a,b in zip(bars[-32:],bars[-31:])):continue
            latest=bars[-1]; key=f"entry:{symbol}:{latest.ts}"
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",(key,)).fetchone():continue
            if now<latest.ts+300 or now-(latest.ts+300)>(120 if cfg.source=="coindcx" else 900):
                decision(c,symbol,latest.ts,"rejected","Stale or incomplete candle",0,key,now);continue
            # Signal is based on prior completed bar; fill uses following observed close.
            # Each frozen candidate runs against the identical prior snapshot.
            # Shadow outputs are auditable; only explicitly configured strategy controls paper entries.
            votes={}
            for name,version in VERSIONS.items():
                vote=signal(bars[:-1]) if name=="baseline" else candidate(bars[:-1],name)
                votes[name]=vote
                c.execute("INSERT OR IGNORE INTO strategy_signals VALUES(?,?,?,?,?,?,?,?)",(symbol,latest.ts,name,version,vote[0],str(vote[1]),vote[2],now))
            side,score,why=votes[cfg.strategy]
            why=VERSIONS[cfg.strategy]+": "+why
            if not side:
                decision(c,symbol,latest.ts,"wait",why,0,key,now);continue
            candidates.append((score,symbol,latest,side,why,key))
        for score,symbol,bar,side,why,key in sorted(candidates,reverse=True):
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",("exit:"+symbol+":"+str(bar.ts),)).fetchone():
                decision(c,symbol,bar.ts,"wait","Exit processed in same bar",score,key,now);continue
            if c.execute("SELECT 1 FROM positions WHERE symbol=?",(symbol,)).fetchone():
                decision(c,symbol,bar.ts,"wait","Existing exposure",score,key,now);continue
            if not feed_safe or any(now-(bs[-1].ts+300)>900 for sym,bs in batches.items() if sym in {r[0] for r in c.execute("SELECT symbol FROM positions")}):
                decision(c,symbol,bar.ts,"rejected","Incomplete feed or position observations",score,key,now);continue
            if paused or not cfg.paper_entries:
                decision(c,symbol,bar.ts,"shadow","Entry disabled; research candidate",score,key,now);continue
            day_start=bar.ts//86400*86400
            daily=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE ts>=? AND kind!='deposit'",(day_start,))),D(0))
            if daily <= -D(store.summary(c)["initial"])*D(".02"):
                decision(c,symbol,bar.ts,"rejected","Daily loss circuit breaker",score,key,now);continue
            # Public-feed execution needs explicit funding assumption and a fresh book.
            if cfg.source=="coindcx":
                book=c.execute("SELECT body,retrieved FROM books WHERE symbol=?",(symbol,)).fetchone()
                if cfg.funding_rate is None or not book or now-book["retrieved"]>120:
                    decision(c,symbol,bar.ts,"rejected","Funding assumption or fresh book unavailable",score,key,now);continue
                bd=json.loads(book["body"])
                if now-int(bd["ts"])>120 or D(bd["spread"])>D(".003"):
                    decision(c,symbol,bar.ts,"rejected","Book stale or spread too wide",score,key,now);continue
            if cfg.fx_inr<=0:
                decision(c,symbol,bar.ts,"rejected","Explicit research INR conversion missing",score,key,now);continue
            row=c.execute("SELECT definition FROM instruments WHERE symbol=?",(symbol,)).fetchone()
            if not row:
                decision(c,symbol,bar.ts,"rejected","Instrument rules unavailable",score,key,now);continue
            spec=Instrument.from_json(json.loads(row[0]));price=bar.close*(1+D(side)*slip);stop=price*(1-D(side)*D(".008"));target=price*(1+D(side)*D(".018"))
            qty,reason=guardian_size(store.summary(c),price,stop,cfg.fx_inr,spec,slip)
            if cfg.source=="coindcx" and qty>0 and qty*price>D(bd["ask_depth"] if side==1 else bd["bid_depth"])*D(".01"):
                qty=D(0);reason="Insufficient modeled book depth"
            if qty<=0:decision(c,symbol,bar.ts,"rejected",reason,score,key,now);continue
            margin=price*qty*cfg.fx_inr;fee=margin*spec.taker_fee
            store.ledger(c,"entry_fee",-fee,key,now)
            c.execute("INSERT INTO positions(symbol,side,qty,entry,stop,target,margin,fx,fee_rate,mark,opened,entry_fee,peak) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(symbol,side,str(qty),str(price),str(stop),str(target),str(margin),str(cfg.fx_inr),str(spec.taker_fee),str(bar.close),bar.ts,str(fee),str(bar.close)))
            decision(c,symbol,bar.ts,"paper_open",why+"; "+reason,score,key,now)
        equity=store.summary(c)["equity"]
        c.execute("INSERT OR REPLACE INTO equity(ts,value) VALUES(?,?)",(now,equity))
        store.set(c,"last_cycle",now)
