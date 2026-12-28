import time,logging
from .config import Config
from .market import CoinDCX, FixtureMarket
from .store import Store
from .engine import tick
logging.basicConfig(level=logging.INFO)
log=logging.getLogger("quantai")

def cycle(cfg,store,market,now=None):
    now=int(time.time()) if now is None else now
    with store.tx() as c:
        store.set(c,"worker",now)
    batches={};errors=[]
    try:active=market.active()
    except Exception as exc:
        with store.tx() as c:store.set(c,"feed","unavailable");store.set(c,"last_error",type(exc).__name__)
        return
    for symbol in cfg.symbols:
        if symbol not in active:continue
        try:
            spec=market.instrument(symbol);store.save_instrument(spec)
            bars=market.candles(symbol,"5m",now);store.update_market(symbol,"5m",bars,now)
            if now-(bars[-1].ts+300)>900:raise ValueError("Stale market data")
            batches[symbol]=bars
        except Exception as exc:errors.append(symbol+":"+type(exc).__name__)
    with store.tx() as c:
        store.set(c,"feed",("partial" if errors else "connected") if batches else "unavailable")
        store.set(c,"last_error","; ".join(errors))
    if batches:tick(store,batches,now)

def main():
    cfg=Config();store=Store(cfg);market=FixtureMarket() if cfg.source=="replay" else CoinDCX()
    while True:
        try:cycle(cfg,store,market)
        except Exception:
            log.exception("Worker cycle failed")
            with store.tx() as c:store.set(c,"feed","unavailable");store.set(c,"last_error","worker cycle failed")
        time.sleep(cfg.poll_seconds)
if __name__=="__main__":main()
