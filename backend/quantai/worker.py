"""Independent public-data worker. Every entry requires fresh complete feeds."""
import time,logging,uuid,re
from .config import Config
from .market import CoinDCX, FixtureMarket
from .store import Store
from .engine import tick
logging.basicConfig(level=logging.INFO)
log=logging.getLogger("quantai")

def cycle(cfg,store,market,now=None):
    clock=(lambda:int(time.time())) if now is None else (lambda:now)
    now=clock()
    with store.tx() as c:
        store.set(c,"worker",now)
        held=[r[0] for r in c.execute("SELECT symbol FROM positions")]
        cursor=int(store.get(c,"scan_cursor","0"))
    batches={};errors=[];revision_symbols=set();blocked_symbols=set()
    try:
        active={s for s in market.active() if re.fullmatch(r"B-[A-Z0-9]+_USDT",s)}
    except Exception as exc:
        with store.tx() as c:
            store.set(c,"feed","unavailable");store.set(c,"last_error",type(exc).__name__);c.execute("INSERT OR REPLACE INTO feed_cycles VALUES(?,?,?,?)",(clock(),"unavailable",0,0))
        return
    # Always monitor positions. Rotate the remaining budget deterministically.
    pool=[s for s in dict.fromkeys(cfg.symbols+tuple(sorted(active))) if s in active and s not in held]
    remaining=max(0,cfg.scan_limit-len(held))
    chosen=held+([pool[(cursor+i)%len(pool)] for i in range(min(remaining,len(pool)))] if pool else [])
    for symbol in chosen:
        try:
            if symbol not in active:raise ValueError("Inactive held instrument")
            spec=market.instrument(symbol);store.save_instrument(spec)
            received=clock();bars=market.candles(symbol,"5m",received);received=clock()
            conflicts=store.update_market(symbol,"5m",bars,received,allow_revisions=cfg.source=="coindcx")
            if conflicts:
                revision_symbols.add(symbol)
                # All candidates use at most 32 prior bars plus the fill bar.
                if any(b.ts in conflicts for b in bars[-33:]):blocked_symbols.add(symbol)
            if received-(bars[-1].ts+300)>900:raise ValueError("Stale market data")
            batches[symbol]=bars
            if cfg.source=="coindcx" and hasattr(market,"book"):
                store.save_book(symbol,market.book(symbol,clock()),clock())
        except Exception as exc:errors.append(symbol+":"+type(exc).__name__)
    now=clock()
    with store.tx() as c:
        store.set(c,"worker",now)
        store.set(c,"feed",("partial" if errors else "connected") if batches else "unavailable")
        store.set(c,"last_error","; ".join(errors))
        c.execute("INSERT OR REPLACE INTO feed_cycles VALUES(?,?,?,?)",(now,store.get(c,"feed"),len(chosen),len(batches)))
        store.set(c,"last_cycle",now)
        store.set(c,"scan_cursor",cursor+remaining)
        store.set(c,"universe_count",len(active))
        store.set(c,"scan_count",len(chosen))
        store.set(c,"revision_symbols",len(revision_symbols))
        store.set(c,"revision_quarantine_count",len(blocked_symbols))
    if batches:tick(store,batches,now,blocked_symbols=blocked_symbols)

def main():
    cfg=Config();store=Store(cfg);market=FixtureMarket() if cfg.source=="replay" else CoinDCX();owner=uuid.uuid4().hex
    if cfg.bulk_scanner:
        from .scanner import run_bulk
        return run_bulk(cfg,store,CoinDCX(),market,owner)
    while True:
        try:
            if store.lease(owner,int(time.time()),ttl=900):cycle(cfg,store,market)
            else:log.warning("Worker lease held by another instance")
        except Exception:
            log.exception("Worker cycle failed")
            with store.tx() as c:store.set(c,"feed","unavailable");store.set(c,"last_error","worker cycle failed")
        time.sleep(cfg.poll_seconds)
if __name__=="__main__":main()
