"""Baseline paper research engine; one transaction owns every mutation.
No authenticated exchange calls. Optional modeled paper leverage. No profitability claim."""
from decimal import Decimal as D, ROUND_DOWN, ROUND_UP
from dataclasses import replace
import json,time
from .market import Instrument
from .strategies import candidate, VERSIONS
from . import learning
from .paper_loss_mode import bypassed
from .allocation import quality_score, targets, exposure_correlation, volatility_leverage_cap, FLOOR

SLIP=D(".0007")
MAX_RISK=D(".01")
MAX_EXPOSURE=D(".30")
MAX_DRAWDOWN=D(".05")
PARALLEL_SLOTS=2
SLOT_MARGIN=MAX_EXPOSURE/PARALLEL_SLOTS
ADAPTIVE_HOLD="adaptive-horizon-v1"
FIXED_HOLD="fixed-30m"
ENTRY_MAX_AGE=120

def decision(c, symbol, bar, state, reason, score, key, now):
    inserted=c.execute("INSERT OR IGNORE INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)",(symbol,bar,state,reason,str(score),key,now)).rowcount
    if inserted and key.startswith("entry:"):learning.record_decision(c,symbol,bar,state,reason,now)

def signal(bars):
    """Simple baseline; no incomplete candles, no calibrated confidence."""
    if len(bars)<30 or any(b.ts-a.ts!=300 for a,b in zip(bars[-30:],bars[-29:])):return 0,D(0),"Insufficient completed candles"
    prior=bars[-21:-1];last=bars[-1].close
    upper=max(x.high for x in prior);lower=min(x.low for x in prior)
    mean=sum(x.close for x in prior)/20
    if last>upper and last>mean:return 1,(last-upper)/last,"Completed-bar breakout baseline"
    if last<lower and last<mean:return -1,(lower-last)/last,"Completed-bar breakdown baseline"
    return 0,D(0),"No qualifying baseline setup"

def maintenance_margin(notional,tiers):
    """Marginal maintenance tiers in USDT; None if the amount is outside observed tiers."""
    remaining=notional; total=D(0); prior=D(0)
    for ceiling,rate in tiers:
        segment=min(remaining,ceiling-prior)
        total+=segment*rate; remaining-=segment; prior=ceiling
        if remaining<=0:return total
    return None

def guardian_size(summary, price, stop, fx, spec, slippage=SLIP, leverage=1, funding_buffer=D(0), *, split_margin=False, margin_fraction=None, risk_fraction=None, enforce_drawdown=True):
    equity=D(summary["equity"]); free=D(summary["free"]); existing=D(summary["margin"])
    if equity<=0 or fx<=0:return D(0),"Capital or FX unavailable"
    if enforce_drawdown and D(summary["drawdown"])>=MAX_DRAWDOWN:return D(0),"Drawdown circuit breaker"
    # Quantity is base-equivalent; currently support only linear unit contracts.
    if spec.contract_value!=1:return D(0),"Unsupported contract multiplier"
    if not 1<=leverage<=5:return D(0),"Unsupported modeled leverage"
    risk_per_unit=(abs(price-stop)+price*(spec.taker_fee*2+slippage*2+abs(funding_buffer)))*fx
    if risk_per_unit<=0:return D(0),"Invalid risk estimate"
    available=max(D(0),min(free,equity*MAX_EXPOSURE-existing))
    slot_fraction=SLOT_MARGIN if margin_fraction is None else max(D(0),min(MAX_EXPOSURE,D(margin_fraction)))
    if split_margin:
        if len(summary.get("positions",[]))>=PARALLEL_SLOTS:return D(0),"Parallel position limit reached"
        available=min(available,equity*slot_fraction)
    reserved=sum((max(D(0),(D(p["entry"])-D(p["stop"]))*D(p["side"]))*D(p["qty"])*D(p["fx"])+D(p["entry"])*D(p["qty"])*D(p["fx"])*(D(p["fee_rate"])*2+slippage*2+abs(funding_buffer)) for p in summary.get("positions",[])),D(0))
    risk_cap=MAX_RISK if risk_fraction is None else max(D(0),min(MAX_RISK,D(risk_fraction)))
    risk_budget=max(D(0),min(equity*risk_cap,equity*D(".02")-reserved))
    max_quantity=spec.max_qty
    if leverage>1:
        if not spec.leverage_tiers or not spec.maintenance_tiers or spec.liquidation_fee is None:
            return D(0),"Missing instrument leverage or maintenance tiers"
        tier_limit=max((limit for lev,limit in spec.leverage_tiers if lev>=leverage),default=D(0))
        if tier_limit<=0:return D(0),"Instrument leverage tier prohibits size"
        max_quantity=min(max_quantity,tier_limit/price,spec.maintenance_tiers[-1][0]/price)
    quantity=min(risk_budget/risk_per_unit,available/(price*fx*(D(1)/D(leverage)+spec.taker_fee)),max_quantity)
    quantity=(quantity/spec.quantity_increment).to_integral_value(rounding=ROUND_DOWN)*spec.quantity_increment
    if quantity<spec.min_quantity or quantity*price<spec.min_notional:
        if split_margin:
            minimum=(max(spec.min_quantity,spec.min_notional/price)/spec.quantity_increment).to_integral_value(rounding=ROUND_UP)*spec.quantity_increment
            margin_cost=minimum*price*fx*(D(1)/D(leverage)+spec.taker_fee)
            if margin_cost>min(free,equity*MAX_EXPOSURE-existing):return D(0),"Exchange minimum exceeds remaining portfolio margin budget"
            if margin_cost>equity*slot_fraction:return D(0),"Exchange minimum exceeds per-position margin allocation"
        return D(0),"Exchange minimum exceeds paper risk budget"
    if leverage>1:
        # Require collateral to remain above maintenance and exit charges in a stress
        # scenario beyond the stop. This is a research proxy, not a liquidation quote.
        side=D(1) if stop<price else D(-1)
        stressed=stop-side*price*D(".02")
        if stressed<=0:return D(0),"Invalid modeled liquidation stress price"
        mm=maintenance_margin(quantity*stressed,spec.maintenance_tiers)
        margin=quantity*price/D(leverage)
        available_margin=margin+(stressed-price)*quantity*side-quantity*price*abs(funding_buffer)
        required=None if mm is None else mm+quantity*stressed*(spec.taker_fee+spec.liquidation_fee)
        if required is None or available_margin<=required:
            return D(0),"Modeled liquidation buffer insufficient"
    return quantity,"Guardian approved within modeled limits"

def choose_size(summary,price,stop,cfg,spec,allocation=None,*,enforce_drawdown=True):
    """Size by modeled stop-loss risk first; choose least leverage for the largest
    feasible risk-constrained size, without treating a signal score as probability."""
    cap=min(cfg.max_paper_leverage,allocation.get("max_leverage",cfg.max_paper_leverage)) if allocation else cfg.max_paper_leverage
    funding_buffer=abs(cfg.funding_rate or D(0)) if cfg.max_paper_leverage>1 else D(0)
    margin_fraction=allocation["margin_fraction"] if allocation else None
    risk_fraction=allocation["risk_fraction"] if allocation else None
    attempts=[(guardian_size(summary,price,stop,cfg.fx_inr,spec,cfg.slippage,L,funding_buffer,split_margin=cfg.paper_policy_v2,margin_fraction=margin_fraction,risk_fraction=risk_fraction,enforce_drawdown=enforce_drawdown),L) for L in range(1,cap+1)]
    best,L=max(attempts,key=lambda x:(x[0][0],-x[1]))
    qty,reason=best
    if not qty and cfg.paper_policy_v2 and cap>1:
        if not spec.leverage_tiers or not spec.maintenance_tiers or spec.liquidation_fee is None:
            if reason.startswith("Exchange minimum"):reason="Missing instrument leverage or maintenance tiers"
        elif reason.startswith("Exchange minimum"):reason=attempts[-1][0][1]
    elif not qty and cap>1 and reason=="Exchange minimum exceeds paper risk budget":
        if not spec.leverage_tiers or not spec.maintenance_tiers or spec.liquidation_fee is None:
            reason="Missing instrument leverage or maintenance tiers"
        elif attempts[-1][0][1]!="Guardian approved within modeled limits":
            reason=attempts[-1][0][1]
    if not qty and cfg.paper_policy_v2 and len(summary.get("positions",[]))<PARALLEL_SLOTS and reason.startswith("Exchange minimum"):
        # The target slot is not a hard cap if the venue's smallest order fits
        # the ORIGINAL portfolio and stop-risk limits. Use only that minimum
        # and minimize collateral, preserving as much other-slot room as possible.
        minimum=(max(spec.min_quantity,spec.min_notional/price)/spec.quantity_increment).to_integral_value(rounding=ROUND_UP)*spec.quantity_increment
        if minimum<=spec.max_qty:
            min_spec=replace(spec,max_qty=minimum)
            feasible=[(guardian_size(summary,price,stop,cfg.fx_inr,min_spec,cfg.slippage,lev,funding_buffer,risk_fraction=risk_fraction,enforce_drawdown=enforce_drawdown),lev) for lev in range(1,cap+1)]
            for (q,_),lev in reversed(feasible):
                if q==minimum:
                    return q,lev,"Guardian approved venue-minimum exception within total paper limits"
    return qty,L,reason

def modeled_liquidation(p,observed,funding):
    """Check adverse OHLC extreme against isolated collateral, tier maintenance
    and modeled liquidation/exit fees. Missing tick/mark path means conservative
    precedence over stop/target if both appear within an observed bar."""
    if int(p["leverage"])<=1 or not observed:return None
    side=D(p["side"]); q=D(p["qty"]); fx=D(p["fx"]); entry=D(p["entry"])
    tiers=tuple((D(a),D(b)) for a,b in json.loads(p["maintenance_tiers"]))
    adverse=min(b.low for b in observed) if side==1 else max(b.high for b in observed)
    mm=maintenance_margin(q*adverse,tiers)
    available=D(p["margin"])+funding+(adverse-entry)*q*fx*side
    fees=q*adverse*fx*(D(p["fee_rate"])+D(p["liquidation_fee"]))
    if mm is None or available<=mm*fx+fees:return adverse
    return None

def adaptive_horizon(p,bars,funding,slip,degraded):
    """Only extend a profitable, still-progressing trade; never override protection."""
    latest=bars[-1]
    age=latest.ts-p["opened"]
    if age<1800:return None
    if p.get("hold_policy")!=ADAPTIVE_HOLD:return "Paper research horizon reached"
    if age>=5400:return "Adaptive maximum holding time reached (90m)"
    side,entry,qty,fx,fee=(D(p[k]) for k in ("side","entry","qty","fx","fee_rate"))
    progress=(latest.close-entry)*side/abs(D(p["target"])-entry)
    fill=latest.close*(1-side*slip)
    net=(fill-entry)*qty*fx*side-fill*qty*fx*fee-D(p["entry_fee"])+funding
    continuous=len(bars)>=3 and all(b.ts-a.ts==300 for a,b in zip(bars[-3:],bars[-2:]))
    aligned=continuous and (latest.close-bars[-3].close)*side>0
    if not degraded and progress>=D(".25") and net>0 and aligned:return None
    return "Adaptive time exit: profit progress or momentum not confirmed"


def tick(store,batches,now,*,blocked_symbols=(),entry_ready=None,exit_only=False):
    cfg=store.cfg
    slip=cfg.slippage
    with store.tx() as c:
        paused=store.get(c,"paused")=="true"
        loss_bypass=bypassed(c,cfg)
        missing_open=any(p[0] not in batches for p in c.execute("SELECT symbol FROM positions"))
        feed_safe=store.get(c,"feed")=="connected" and not missing_open
        if cfg.bulk_scanner:
            entry_ready=set(entry_ready or ())
            from .market import QUOTE_MAX_AGE
            def fresh_quote(symbol):
                return store.get(c,"quote_feed")=="connected" and c.execute("SELECT 1 FROM quotes WHERE symbol=? AND ts BETWEEN ? AND ? AND retrieved BETWEEN ? AND ?",(symbol,now-QUOTE_MAX_AGE,now+5,now-QUOTE_MAX_AGE,now+5)).fetchone() is not None
            held={r[0] for r in c.execute("SELECT symbol FROM positions")}
            # Partial unrelated instruments are isolated; all held instruments and the
            # actual candidate must still have complete, fresh public observations.
            feed_safe=(store.get(c,"feed") in ("connected","partial") and not missing_open
                       and held.issubset(entry_ready) and all(fresh_quote(s) and now-(batches[s][-1].ts+300)<=330 for s in held)
                       and store.get(c,"quote_feed")=="connected"
                       and now-QUOTE_MAX_AGE<=int(store.get(c,"quote_received","0"))<=now+5
                       and now>=int(store.get(c,"scanner_cooldown_until","0")))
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
                funding=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE event_key LIKE ?",("funding:"+str(p["id"])+":%",))),D(0))
                if not observed:continue
                liquidation=modeled_liquidation(p,observed,funding)
                hit_stop=any((side==1 and b.low<=stop) or (side==-1 and b.high>=stop) for b in observed)
                hit_target=any((side==1 and b.high>=target) or (side==-1 and b.low<=target) for b in observed)
                reason=None
                if liquidation is not None:reason="Modeled liquidation threshold crossed; adverse candle proxy"
                elif hit_stop:reason="Protective stop observed in completed bar"
                elif hit_target:reason="Target observed in completed bar"
                # Mark any missed observations or archived revision recovery as
                # degraded execution evidence, without modifying the ledger history.
                recovery_key="recovery:"+str(p["id"])
                if (prev is not None and latest.ts-int(prev)>300) or symbol in blocked_symbols:
                    store.set(c,recovery_key,"true")
                degraded=store.get(c,recovery_key)=="true"
                if not reason:
                    reason=adaptive_horizon(p,bars,funding,slip,degraded)
                    if not reason and p.get("hold_policy")==ADAPTIVE_HOLD and latest.ts-p["opened"]>=1800:
                        decision(c,symbol,latest.ts,"hold","Adaptive hold: profitable progress and momentum confirmed",0,"hold:"+symbol+":"+str(latest.ts),now)
                if reason:
                    if store.get(c,recovery_key)=="true":reason="Degraded observation recovery; "+reason
                    raw=close
                    if liquidation is not None:raw=liquidation
                    elif hit_stop:raw=min(close,stop,*(b.open for b in observed)) if side==1 else max(close,stop,*(b.open for b in observed))
                    elif hit_target:raw=min(close,target) if side==1 else max(close,target)
                    px=raw*(1-side*slip); gross=(px-entry)*q*fx*side
                    exit_fee=px*q*fx*(fee+(D(p["liquidation_fee"]) if liquidation is not None else D(0)))
                    net=gross-exit_fee-D(p["entry_fee"])+funding
                    store.ledger(c,"close",gross-exit_fee,"close:"+str(p["id"]),now)
                    trade_id=c.execute("INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason,leverage,margin,hold_policy) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(symbol,int(side),str(q),str(entry),str(px),str(net),str(exit_fee+D(p["entry_fee"])),p["opened"],latest.ts,reason,p["leverage"],p["margin"],p["hold_policy"])).lastrowid
                    learning.record_actual(c,cfg,p,trade_id,reason,net,exit_fee+D(p["entry_fee"]),px,latest.ts,now)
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
        if exit_only:return
        candidates=[];vote_cache={}
        for symbol,bars in batches.items():
            if len(bars)<32 or any(b.ts-a.ts!=300 for a,b in zip(bars[-32:],bars[-31:])):continue
            latest=bars[-1]; key=f"entry:{symbol}:{latest.ts}"
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",(key,)).fetchone():continue
            if now<latest.ts+300 or now-(latest.ts+300)>(ENTRY_MAX_AGE if cfg.source=="coindcx" else 900):
                age=now-(latest.ts+300)
                reason="Completed candle outside 120s entry window" if cfg.paper_policy_v2 and cfg.source=="coindcx" and ENTRY_MAX_AGE<age<300 else "Stale or incomplete candle"
                decision(c,symbol,latest.ts,"rejected",reason,0,key,now);continue
            if symbol in blocked_symbols:
                decision(c,symbol,latest.ts,"rejected","Candle revision in entry lookback",0,key,now);continue
            # Signal is based on prior completed bar; fill uses following observed close.
            # Each frozen candidate runs against the identical prior snapshot.
            # Shadow outputs are auditable; only explicitly configured strategy controls paper entries.
            votes={}
            for name,version in VERSIONS.items():
                vote=signal(bars[:-1]) if name=="baseline" else candidate(bars[:-1],name)
                votes[name]=vote
                c.execute("INSERT OR IGNORE INTO strategy_signals VALUES(?,?,?,?,?,?,?,?)",(symbol,latest.ts,name,version,vote[0],str(vote[1]),vote[2],now))
            learning.capture(c,cfg,symbol,bars,votes,now)
            side,score,why=votes[cfg.strategy]
            why=VERSIONS[cfg.strategy]+": "+why
            if not side:
                decision(c,symbol,latest.ts,"wait",why,0,key,now);continue
            candidates.append((score,symbol,latest,side,why,key))
            if cfg.adaptive_allocator:vote_cache[symbol]=votes
        rankings={}
        if cfg.adaptive_allocator:
            initial_summary=store.summary(c)
            for score,symbol,bar,side,why,key in candidates:
                # Existing exposure, nonfresh observations and incomplete book/spec cannot compete.
                if c.execute("SELECT 1 FROM positions WHERE symbol=?",(symbol,)).fetchone() or c.execute("SELECT 1 FROM decisions WHERE event_key=?",("exit:"+symbol+":"+str(bar.ts),)).fetchone():continue
                if symbol not in entry_ready or not fresh_quote(symbol):continue
                raw=c.execute("SELECT definition FROM instruments WHERE symbol=?",(symbol,)).fetchone()
                book=c.execute("SELECT body,retrieved FROM books WHERE symbol=?",(symbol,)).fetchone()
                if not raw or not book or cfg.fx_inr<=0 or cfg.funding_rate is None or now-book["retrieved"]>120:continue
                try:
                    spec=Instrument.from_json(json.loads(raw[0]));bd=json.loads(book["body"])
                    if now-int(bd["ts"])>120 or D(bd["spread"])>D(".003"):continue
                    entry=bar.close*(1+D(side)*slip)
                    rankings[symbol]=quality_score(batches[symbol][:-1],side,score,vote_cache[symbol],spec,bd,entry,slip,cfg.funding_rate,cfg.fx_inr,D(initial_summary["equity"]))
                except (ValueError,TypeError,KeyError,ArithmeticError):
                    continue
            original_scores={item[1]:item[0] for item in candidates}
            ranked=sorted(rankings,key=lambda s:(D(rankings[s]["quality"]),original_scores[s],s),reverse=True)
            for n,symbol in enumerate(ranked,1):
                rankings[symbol].update(rank=n,pool_size=len(ranked),symbol=symbol,status="evaluated")
                # Persist every scored opportunity, including rejected/paused; no score rewrites.
                c.execute("INSERT OR IGNORE INTO opportunity_ranks(symbol,bar,observed,body) VALUES(?,?,?,?)",
                          (symbol,batches[symbol][-1].ts,now,json.dumps(rankings[symbol])))
        def order_key(item):
            return (D(rankings[item[1]]["quality"]) if item[1] in rankings else D(-1),item[0],item[1]) if cfg.adaptive_allocator else (item[0],item[1])
        def audit(symbol,bar,status,reason,extra=None):
            if symbol not in rankings:return
            row=rankings[symbol]
            row.update(status=status,reason=reason)
            if extra:row.update(extra)
            c.execute("UPDATE opportunity_ranks SET body=? WHERE symbol=? AND bar=?",(json.dumps(row),symbol,bar))

        for score,symbol,bar,side,why,key in sorted(candidates,key=order_key,reverse=True):
            if learning.veto(c,cfg,symbol,bar.ts,side,now):
                decision(c,symbol,bar.ts,"rejected","Validated paper learner veto or unavailable prediction",score,key,now);continue
            if c.execute("SELECT 1 FROM decisions WHERE event_key=?",("exit:"+symbol+":"+str(bar.ts),)).fetchone():
                decision(c,symbol,bar.ts,"wait","Exit processed in same bar",score,key,now);continue
            if c.execute("SELECT 1 FROM positions WHERE symbol=?",(symbol,)).fetchone():
                decision(c,symbol,bar.ts,"wait","Existing exposure",score,key,now);continue
            if cfg.bulk_scanner and (symbol not in entry_ready or not fresh_quote(symbol)):
                decision(c,symbol,bar.ts,"rejected","Incomplete or stale candidate quote, instrument or book",score,key,now);continue
            if not feed_safe or any(now-(bs[-1].ts+300)>900 for sym,bs in batches.items() if sym in {r[0] for r in c.execute("SELECT symbol FROM positions")}):
                decision(c,symbol,bar.ts,"rejected","Incomplete feed or position observations",score,key,now);continue
            if paused or not cfg.paper_entries:
                decision(c,symbol,bar.ts,"shadow","Entry disabled; research candidate",score,key,now);continue
            day_start=bar.ts//86400*86400
            daily=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE ts>=? AND kind!='deposit'",(day_start,))),D(0))
            if not loss_bypass and daily <= -D(store.summary(c)["initial"])*D(".02"):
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
            allocation=None;allocation_info={}
            summary=store.summary(c)
            if cfg.adaptive_allocator:
                ranking=rankings.get(symbol)
                if not ranking:
                    decision(c,symbol,bar.ts,"rejected","Opportunity quality inputs unavailable",score,key,now);continue
                quality=D(ranking["quality"])
                if D(ranking["net_reward_risk"])<1:
                    decision(c,symbol,bar.ts,"rejected","Modeled net reward/risk below 1",score,key,now);continue
                if quality<FLOOR:
                    decision(c,symbol,bar.ts,"rejected","Opportunity quality below experimental threshold",score,key,now);continue
                corr=[]
                for held_pos in summary["positions"]:
                    held_bars=batches.get(held_pos["symbol"])
                    if held_bars:
                        value=exposure_correlation(batches[symbol][:-1],held_bars[:-1],side,held_pos["side"])
                        if value is not None:corr.append(value)
                # Compare with strongest remaining qualified competitor only while flat.
                peers=[D(rankings[s]["quality"]) for s in ranked if s!=symbol and rankings[s]["rank"]>ranking["rank"] and D(rankings[s]["net_reward_risk"])>=1][:1] if not summary["positions"] else []
                allocation=targets(quality,peers,max(corr) if corr else None)
                if allocation is None:
                    decision(c,symbol,bar.ts,"rejected","Opportunity quality below experimental threshold",score,key,now);continue
                allocation["max_leverage"]=volatility_leverage_cap(ranking["atr_fraction"],cfg.max_paper_leverage)
                allocation_info={"volatility_leverage_cap":allocation["max_leverage"],"risk_fraction":str(allocation["risk_fraction"]),"margin_fraction":str(allocation["margin_fraction"]),
                                 "risk_target_inr":str(D(summary["equity"])*allocation["risk_fraction"]),
                                 "margin_target_inr":str(D(summary["equity"])*allocation["margin_fraction"]),
                                 "signed_exposure_correlation":str(allocation["correlation"]) if allocation["correlation"] is not None else None,
                                 "correlation_reduced":allocation["correlation_reduced"]}
                audit(symbol,bar.ts,"evaluated","Ranking and portfolio allocation calculated",allocation_info)
            if cfg.adaptive_allocator and cfg.source=="coindcx":
                depth_cap=D(bd["ask_depth"] if side==1 else bd["bid_depth"])*D(".01")/price
                if depth_cap<max(spec.min_quantity,spec.min_notional/price):
                    decision(c,symbol,bar.ts,"rejected","Insufficient modeled book depth for exchange minimum",score,key,now);continue
                spec=replace(spec,max_qty=min(spec.max_qty,depth_cap))
            qty,leverage,reason=choose_size(summary,price,stop,cfg,spec,allocation,enforce_drawdown=not loss_bypass)
            if cfg.source=="coindcx" and qty>0 and qty*price>D(bd["ask_depth"] if side==1 else bd["bid_depth"])*D(".01"):
                qty=D(0);reason="Insufficient modeled book depth"
            if qty<=0:decision(c,symbol,bar.ts,"rejected",reason,score,key,now);continue
            notional=price*qty*cfg.fx_inr; margin=notional/D(leverage);fee=notional*spec.taker_fee
            store.ledger(c,"entry_fee",-fee,key,now)
            c.execute("INSERT INTO positions(symbol,side,qty,entry,stop,target,margin,fx,fee_rate,mark,opened,entry_fee,peak,leverage,maintenance_tiers,liquidation_fee,hold_policy) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(symbol,side,str(qty),str(price),str(stop),str(target),str(margin),str(cfg.fx_inr),str(spec.taker_fee),str(bar.close),bar.ts,str(fee),str(bar.close),leverage,json.dumps([[str(a),str(b)] for a,b in spec.maintenance_tiers]),str(spec.liquidation_fee or 0),ADAPTIVE_HOLD if cfg.paper_policy_v2 else FIXED_HOLD))
            learning.record_plan(c,cfg,symbol,bar.ts,side,price,stop,target,qty,margin,leverage,fee,ADAPTIVE_HOLD if cfg.paper_policy_v2 else FIXED_HOLD)
            if cfg.adaptive_allocator:
                audit(symbol,bar.ts,"paper_open",reason,{**allocation_info,"leverage":leverage,
                      "actual_margin_inr":str(margin),"notional_inr":str(notional)})
                why+=f"; quality {D(rankings[symbol]['quality']):.1f}/100; rank {rankings[symbol]['rank']}/{rankings[symbol]['pool_size']}"
            if loss_bypass:why+="; exploratory paper loss limits bypassed"
            decision(c,symbol,bar.ts,"paper_open",why+"; "+reason+f"; adaptive-paper-v1 {leverage}x; notional INR {notional:.2f}; margin INR {margin:.2f}; holding {ADAPTIVE_HOLD if cfg.paper_policy_v2 else FIXED_HOLD}",score,key,now)
        if cfg.adaptive_allocator:
            for symbol,row in rankings.items():
                if row["status"]=="paper_open":continue
                d=c.execute("SELECT state,reason FROM decisions WHERE event_key=?",(f"entry:{symbol}:{batches[symbol][-1].ts}",)).fetchone()
                if d:audit(symbol,batches[symbol][-1].ts,d["state"],d["reason"])
        equity=store.summary(c)["equity"]
        c.execute("INSERT OR REPLACE INTO equity(ts,value) VALUES(?,?)",(now,equity))
        store.set(c,"last_cycle",now)
