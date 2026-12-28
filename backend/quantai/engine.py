"""Baseline paper research engine; one transaction owns every mutation.
No authenticated exchange calls. No leverage. No profitability claim."""
from decimal import Decimal as D, ROUND_DOWN
import json,time
from .market import Instrument

SLIP=D(".0007")
MAX_RISK=D(".01")
MAX_EXPOSURE=D(".30")
MAX_DRAWDOWN=D(".05")

def decision(c, symbol, bar, state, reason, score, key, now):
    c.execute("INSERT OR IGNORE INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)",(symbol,bar,state,reason,str(score),key,now))

def signal(bars):
    """Simple baseline; no incomplete candles, no calibrated confidence."""
    if len(bars)<30:return 0,D(0),"Insufficient completed candles"
    prior=bars[-21:-1];last=bars[-1].close
    upper=max(x.high for x in prior);lower=min(x.low for x in prior)
    mean=sum(x.close for x in prior)/20
    if last>upper and last>mean:return 1,(last-upper)/last,"Completed-bar breakout baseline"
    if last<lower and last<mean:return -1,(lower-last)/last,"Completed-bar breakdown baseline"
    return 0,D(0),"No qualifying baseline setup"

def guardian_size(summary, price, stop, fx, spec):
    equity=D(summary["equity"]); free=D(summary["free"]); existing=D(summary["margin"])
    if equity<=0 or fx<=0:return D(0),"Capital or FX unavailable"
    if D(summary["drawdown"])>=MAX_DRAWDOWN:return D(0),"Drawdown circuit breaker"
    # Quantity is base-equivalent; currently support only linear unit contracts.
    if spec.contract_value!=1:return D(0),"Unsupported contract multiplier"
    risk_per_unit=(abs(price-stop)+price*(spec.taker_fee*2+SLIP*2))*fx
    if risk_per_unit<=0:return D(0),"Invalid risk estimate"
    available=max(D(0),min(free,equity*MAX_EXPOSURE-existing))
    quantity=min(equity*MAX_RISK/risk_per_unit,available/(price*fx*(1+spec.taker_fee)),spec.max_qty)
    quantity=(quantity/spec.quantity_increment).to_integral_value(rounding=ROUND_DOWN)*spec.quantity_increment
    if quantity<spec.min_quantity or quantity*price<spec.min_notional:return D(0),"Exchange minimum exceeds paper risk budget"
    return quantity,"Guardian approved within modeled limits"

def tick(store,batches,now):
    cfg=store.cfg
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
                # No intra-bar hindsight; gap/slippage handled by execution at observed close.
                hit_stop=(side==1 and latest.low<=stop) or (side==-1 and latest.high>=stop)
                hit_target=(side==1 and latest.high>=target) or (side==-1 and latest.low<=target)
                reason=None
                if hit_stop:reason="Protective stop observed in completed bar"
                elif hit_target:reason="Target observed in completed bar"
                elif latest.ts-p["opened"]>=1800:reason="Paper research horizon reached"
                if reason:
                    raw=close
                    if hit_stop:raw=min(close,stop) if side==1 else max(close,stop)
                    px=raw*(1-side*SLIP); gross=(px-entry)*q*fx*side; exit_fee=px*q*fx*fee
                    net=gross-exit_fee-D(p["entry_fee"])
                    store.ledger(c,"close",gross-exit_fee,"close:"+str(p["id"]),now)
                    c.execute("INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason) VALUES(?,?,?,?,?,?,?,?,?,?)",(symbol,int(side),str(q),str(entry),str(px),str(net),str(exit_fee+D(p["entry_fee"])),p["opened"],latest.ts,reason))
                    c.execute("DELETE FROM positions WHERE id=?",(p["id"],))
                    decision(c,symbol,latest.ts,"exit",reason,0,"exit:"+symbol+":"+str(latest.ts),now)
                else:
                    peak=max(D(p["peak"]),close) if side==1 else min(D(p["peak"]),close)
                    # Trail at completed close only; never widen existing protective stop.
                    newstop=max(stop,peak*D(".995")) if side==1 and peak>entry*D("1.008") else min(stop,peak*D("1.005")) if side==-1 and peak<entry*D(".992") else stop
                    c.execute("UPDATE positions SET mark=?,stop=?,peak=? WHERE id=?",(str(close),str(newstop),str(peak),p["id"]))
                continue
        candidates=[]
        for symbol,bars in batches.items():
            if len(bars)<32:continue
            latest=bars[-1]; key=f"entry:{symbol}:{latest.ts}"
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",(key,)).fetchone():continue
            if now<latest.ts+300 or now-(latest.ts+300)>900:
                decision(c,symbol,latest.ts,"rejected","Stale or incomplete candle",0,key,now);continue
            # Signal is based on prior completed bar; fill uses following observed close.
            side,score,why=signal(bars[:-1])
            if not side:
                decision(c,symbol,latest.ts,"wait",why,0,key,now);continue
            candidates.append((score,symbol,latest,side,why,key))
        for score,symbol,bar,side,why,key in sorted(candidates,reverse=True):
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",("exit:"+symbol+":"+str(bar.ts),)).fetchone():
                decision(c,symbol,bar.ts,"wait","Exit processed in same bar",score,key,now);continue
            if c.execute("SELECT 1 FROM positions WHERE symbol=?",(symbol,)).fetchone():
                decision(c,symbol,bar.ts,"wait","Existing exposure",score,key,now);continue
            if not feed_safe:
                decision(c,symbol,bar.ts,"rejected","Incomplete feed or position observations",score,key,now);continue
            if paused or not cfg.paper_entries:
                decision(c,symbol,bar.ts,"shadow","Entry disabled; research candidate",score,key,now);continue
            if cfg.fx_inr<=0:
                decision(c,symbol,bar.ts,"rejected","Explicit research INR conversion missing",score,key,now);continue
            row=c.execute("SELECT definition FROM instruments WHERE symbol=?",(symbol,)).fetchone()
            if not row:
                decision(c,symbol,bar.ts,"rejected","Instrument rules unavailable",score,key,now);continue
            spec=Instrument.from_json(json.loads(row[0]));price=bar.close*(1+D(side)*SLIP);stop=price*(1-D(side)*D(".008"));target=price*(1+D(side)*D(".018"))
            qty,reason=guardian_size(store.summary(c),price,stop,cfg.fx_inr,spec)
            if qty<=0:decision(c,symbol,bar.ts,"rejected",reason,score,key,now);continue
            margin=price*qty*cfg.fx_inr;fee=margin*spec.taker_fee
            store.ledger(c,"entry_fee",-fee,key,now)
            c.execute("INSERT INTO positions(symbol,side,qty,entry,stop,target,margin,fx,fee_rate,mark,opened,entry_fee,peak) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(symbol,side,str(qty),str(price),str(stop),str(target),str(margin),str(cfg.fx_inr),str(spec.taker_fee),str(bar.close),bar.ts,str(fee),str(bar.close)))
            decision(c,symbol,bar.ts,"paper_open",why+"; "+reason,score,key,now)
        equity=store.summary(c)["equity"]
        c.execute("INSERT OR REPLACE INTO equity(ts,value) VALUES(?,?)",(now,equity))
        store.set(c,"last_cycle",now)
