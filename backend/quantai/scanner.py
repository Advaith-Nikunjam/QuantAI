"""Bounded two-speed public scanner. Bulk marks are display-only; fills use completed candles."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
import logging,re,time
import httpx
from .market import QUOTE_MAX_AGE
from .engine import tick, signal, ENTRY_MAX_AGE
from .strategies import candidate

log=logging.getLogger("quantai")
MAX_PARALLEL=3
BACKOFF=60

def limited(exc):
    return isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==429

def cooldown(store,now):
    with store.tx() as c:
        store.set(c,"scanner_cooldown_until",max(now+BACKOFF,int(store.get(c,"scanner_cooldown_until","0"))))
        store.set(c,"quote_feed","unavailable")
        store.set(c,"quote_error","Public API rate limited; cooldown")

def quote_cycle(store,market,now=None):
    clock=(lambda:int(time.time())) if now is None else (lambda:now)
    with store.tx() as c:
        if clock()<int(store.get(c,"scanner_cooldown_until","0")):return False
    try:
        quotes=market.quotes() if now is None else market.quotes(now)
        store.save_quotes(quotes,clock())
        return True
    except Exception as exc:
        if limited(exc):cooldown(store,clock())
        with store.tx() as c:
            store.set(c,"quote_feed","unavailable");store.set(c,"quote_error",type(exc).__name__)
        return False

def choose_symbols(cfg,active,held,ranked,attempted):
    """Priority pool: configured majors plus highest reported volume; retain cold rotation."""
    majors=[s for s in dict.fromkeys(cfg.symbols) if s in active]
    hot=list(dict.fromkeys(majors+[s for s in ranked if s in active]))[:cfg.hot_universe]
    hotset=set(hot);held=list(dict.fromkeys(held));heldset=set(held)
    hot=[s for s in hot if s not in heldset]
    cold=active-hotset-heldset
    remaining=max(0,cfg.scan_limit-len(held))
    order=lambda s:(attempted.get(s,0),s)
    # Reserve at least one cold slot where budget allows to prevent starvation.
    cold_slots=max(1,(remaining+3)//4) if cold and remaining>1 else (1 if cold and not hot else 0)
    hs=sorted(hot,key=order)[:max(0,remaining-cold_slots)]
    cs=sorted(cold,key=order)[:remaining-len(hs)]
    if len(hs)+len(cs)<remaining:
        hs+=sorted(set(hot)-set(hs),key=order)[:remaining-len(hs)-len(cs)]
    return held+hs+cs,len(hotset)

def bulk_cycle(cfg,store,market,now=None):
    clock=(lambda:int(time.time())) if now is None else (lambda:now)
    started=clock()
    with store.tx() as c:
        if started<int(store.get(c,"scanner_cooldown_until","0")):return
        held=[r[0] for r in c.execute("SELECT symbol FROM positions")]
        attempted=dict(c.execute("SELECT symbol,attempted FROM scan_attempts"))
        quote_rows=[dict(r) for r in c.execute("SELECT * FROM quotes WHERE ts BETWEEN ? AND ? AND retrieved BETWEEN ? AND ?",(started-QUOTE_MAX_AGE,started+5,started-QUOTE_MAX_AGE,started+5))]
        store.set(c,"worker",started)
    active_error=None
    try:
        active={s for s in market.active() if re.fullmatch(r"B-[A-Z0-9]+_USDT",s)}
    except Exception as exc:
        if limited(exc):cooldown(store,clock())
        active=set();active_error=type(exc).__name__
    # Screen the whole available quote snapshot: use volume and a small allocation
    # to 24h movers within the more active half. Neither is a trade signal.
    volume_ranked=sorted((r for r in quote_rows if r["symbol"] in active),key=lambda r:(-D(r["volume"]),r["symbol"]))
    movers=sorted((r for r in volume_ranked[:max(1,len(volume_ranked)//2)] if r["change"]!=""),key=lambda r:(-abs(D(r["change"])),r["symbol"]))[:max(1,cfg.hot_universe//6)]
    ranked=[r["symbol"] for r in movers+volume_ranked]
    chosen,hot_count=choose_symbols(cfg,active,held,ranked,attempted)
    if not cfg.adaptive_allocator:
        with store.tx() as c:
            c.executemany("INSERT INTO scan_attempts VALUES(?,?) ON CONFLICT(symbol) DO UPDATE SET attempted=excluded.attempted",((s,started) for s in chosen))
    batches={};ready=set();complete=set();blocked=set();revised=set();errors=[];rate=False
    skipped=set();attempted_this_cycle=set()
    # Only new, eligible bars can produce a new entry in this scan. Checking the
    # exact current completed bar avoids repeated metadata/order-book requests.
    with store.tx() as c:
        expected_bar=started//300*300-300
        decided={s for s in chosen if c.execute("SELECT 1 FROM decisions WHERE event_key=?",(f"entry:{s}:{expected_bar}",)).fetchone()}
    held_set=set(held)
    if active_error:errors.append("active:"+active_error)

    def fetch(symbol):
        bars=spec=book=None;problems=[];limited_here=False;skip=False
        # Candle observation is independent of metadata and book failures, especially for held positions.
        try:
            bars=market.candles(symbol,"5m",clock())
            if not bars or clock()-(bars[-1].ts+300)>900 or bars[-1].ts+300>clock():raise ValueError("Stale or incomplete candle")
        except Exception as exc:
            bars=None;problems.append("candle:"+type(exc).__name__);limited_here=limited(exc)
        if cfg.paper_policy_v2 and bars and symbol not in held_set:
            # Reuse the same deterministic strategy as tick; this is a network
            # prefilter only, not an alternate entry signal or execution path.
            age=clock()-(bars[-1].ts+300)
            skip=(age>ENTRY_MAX_AGE or (bars[-1].ts==expected_bar and symbol in decided)
                  or len(bars)<32 or any(b.ts-a.ts!=300 for a,b in zip(bars[-32:],bars[-31:])))
            if not skip:
                vote=signal(bars[:-1]) if cfg.strategy=="baseline" else candidate(bars[:-1],cfg.strategy)
                skip=not bool(vote[0])
        if bars and symbol in active and not limited_here and not skip:
            try:spec=market.instrument(symbol)
            except Exception as exc:problems.append("instrument:"+type(exc).__name__);limited_here=limited(exc)
            if spec and not limited_here:
                try:book=market.book(symbol,clock())
                except Exception as exc:problems.append("book:"+type(exc).__name__);limited_here=limited(exc)
        elif symbol not in active:problems.append("inactive or unconfirmed instrument")
        return symbol,bars,spec,book,problems,limited_here,clock(),skip

    def collect(symbols,pool,evaluate=False):
        nonlocal rate
        for i in range(0,len(symbols),MAX_PARALLEL):
            if rate:break
            # Keep held exits first. In ranking mode, avoid starting another network
            # group when a prepared entry cohort approaches its original 120s deadline.
            # This is a bounded cohort, not a global ranking of all quoted instruments.
            if cfg.adaptive_allocator and evaluate and ready-held_set and started%300<=ENTRY_MAX_AGE and clock()>=started//300*300+ENTRY_MAX_AGE-30:
                break
            wave=symbols[i:i+MAX_PARALLEL]
            with store.tx() as c:
                if clock()<int(store.get(c,"scanner_cooldown_until","0")):break
                if cfg.adaptive_allocator:
                    c.executemany("INSERT INTO scan_attempts VALUES(?,?) ON CONFLICT(symbol) DO UPDATE SET attempted=excluded.attempted",((s,clock()) for s in wave))
            attempted_this_cycle.update(wave)
            for sym,bars,spec,book,problems,rl,received,skip in pool.map(fetch,wave):
                if rl:rate=True;cooldown(store,clock())
                if problems:errors.append(sym+":"+",".join(problems))
                if bars:
                    try:
                        conflicts=store.update_market(sym,"5m",bars,received,allow_revisions=True)
                        if conflicts:revised.add(sym)
                        if any(b.ts in conflicts for b in bars[-33:]):blocked.add(sym)
                        batches[sym]=bars
                        if spec:store.save_instrument(spec)
                        if book:store.save_book(sym,book,received)
                        if not problems and spec and book:ready.add(sym);complete.add(sym)
                        if not problems and skip:skipped.add(sym);complete.add(sym)
                    except Exception as exc:errors.append(sym+":"+type(exc).__name__)
            if evaluate and cfg.paper_policy_v2 and not cfg.adaptive_allocator and batches:
                # Evaluate each bounded wave before subsequent requests consume
                # its 120-second entry window. Held observations remain in the
                # cumulative batch and all existing risk gates still run.
                with store.tx() as c:
                    store.set(c,"feed","partial" if errors else "connected")
                tick(store,batches,clock(),blocked_symbols=blocked,entry_ready=ready)
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        collect(held,pool)
        # Process completed candles for held exposure before the wider scan.
        if batches:tick(store,batches,clock(),blocked_symbols=blocked,exit_only=True)
        collect([s for s in chosen if s not in held_set],pool,evaluate=True)
    finished=clock()
    actual_count=len(attempted_this_cycle) if cfg.adaptive_allocator else len(chosen)
    with store.tx() as c:
        store.set(c,"worker",finished)
        state=("partial" if errors or len(complete)!=actual_count else "connected") if batches else "unavailable"
        store.set(c,"feed",state);store.set(c,"last_error","; ".join(errors)[:1000])
        store.set(c,"universe_count",len(active));store.set(c,"scan_count",actual_count);store.set(c,"hot_count",hot_count)
        store.set(c,"revision_symbols",len(revised));store.set(c,"revision_quarantine_count",len(blocked))
        store.set(c,"last_cycle",finished)
        if cfg.paper_policy_v2:
            store.set(c,"scan_fresh",sum(0<=finished-(b[-1].ts+300)<=ENTRY_MAX_AGE for b in batches.values()))
            store.set(c,"scan_stale",sum(finished-(b[-1].ts+300)>ENTRY_MAX_AGE for b in batches.values()))
            store.set(c,"scan_ready",len(ready));store.set(c,"scan_skipped",len(skipped))
            store.set(c,"scan_duration",finished-started)
            store.set(c,"scan_deferred",len(chosen)-actual_count)
        c.execute("INSERT OR REPLACE INTO feed_cycles VALUES(?,?,?,?)",(finished,state,actual_count,len(complete)))
    if batches:tick(store,batches,finished,blocked_symbols=blocked,entry_ready=ready)

def run_bulk(cfg,store,quote_market,candle_market,owner):
    """One worker lease; independent quote clock and single nonoverlapping candle task."""
    next_quote=next_scan=next_lease=0.;future=None
    with ThreadPoolExecutor(max_workers=1) as executor:
        while True:
            try:
                t=time.monotonic()
                if t>=next_lease:
                    if not store.lease(owner,int(time.time()),ttl=900):
                        log.warning("Worker lease held by another instance")
                        time.sleep(cfg.quote_poll_seconds);continue
                    next_lease=t+30
                if future and future.done():
                    completed=future;future=None;completed.result()
                if t>=next_quote:
                    next_quote=t+cfg.quote_poll_seconds
                    quote_cycle(store,quote_market)
                if t>=next_scan and future is None:
                    next_scan=t+cfg.poll_seconds
                    future=executor.submit(bulk_cycle,cfg,store,candle_market)
            except Exception:
                log.exception("Scanner loop failed")
                with store.tx() as c:
                    store.set(c,"feed","unavailable");store.set(c,"last_error","scanner loop failed")
            time.sleep(1)
