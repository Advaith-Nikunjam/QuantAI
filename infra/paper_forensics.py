"""Read-only secondary audit of entry timing, archived revisions and trade excursions."""
import json
import sqlite3
import time
from collections import Counter
from decimal import Decimal as D
from pathlib import Path
from quantai.config import Config


def audit(cfg, now=None):
    now=int(time.time()) if now is None else now
    c=sqlite3.connect(Path(cfg.db).resolve().as_uri()+"?mode=ro",uri=True,timeout=5)
    c.row_factory=sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        print("=== CANDLE TIMING (last 24h) ===")
        start=now-86400
        # Age is measured from the completed 5m candle's closing boundary.
        timing=c.execute("""SELECT COUNT(*) n,
          SUM(ts-bar-300 BETWEEN 0 AND 120) in_window,
          SUM(ts-bar-300 BETWEEN 121 AND 299) after_window,
          SUM(ts-bar-300>=300) older_bar,
          SUM(ts-bar-300>=300 AND ts%300<=120) older_during_window,
          SUM(ts-bar-300<0) preclose
          FROM decisions WHERE ts>=? AND event_key LIKE 'entry:%'""",(start,)).fetchone()
        print("Recorded decisions:",timing["n"])
        print("Age 0-120s:",timing["in_window"] or 0,"| 121-299s:",timing["after_window"] or 0,"| >=300s:",timing["older_bar"] or 0)
        print("Older bar even in new-candle window:",timing["older_during_window"] or 0,"| preclose:",timing["preclose"] or 0)
        print("=== REVISED CANDLE PAYLOADS (recent 24h; max 2000) ===")
        rows=c.execute("""SELECT r.symbol,r.bar_ts,r.received,r.body revised,
           a.body original,a.first_received
           FROM candle_revisions r LEFT JOIN archive a
           ON a.symbol=r.symbol AND a.frame=r.frame AND a.bar_ts=r.bar_ts
           WHERE r.received>=? AND r.frame='5m' ORDER BY r.received DESC LIMIT 2000""",(start,)).fetchall()
        counts=Counter();pairs=set();early=0;late=0
        for r in rows:
            pairs.add((r["symbol"],r["bar_ts"]))
            if r["original"] is None:counts["missing_original"]+=1;continue
            orig,rev=json.loads(r["original"]),json.loads(r["revised"])
            changed={k for k in ("open","high","low","close","volume") if D(orig[k])!=D(rev[k])}
            counts["price_changed" if changed-{"volume"} else "volume_only" if changed else "same_numeric_ohlcv"]+=1
            early+=0<=r["first_received"]-(r["bar_ts"]+300)<=30
            late+=r["received"]-(r["bar_ts"]+300)>300
        print("Sample payloads:",len(rows),"distinct symbol-bars:",len(pairs))
        print("OHLC changed:",counts["price_changed"],"| volume only:",counts["volume_only"],"| same numeric:",counts["same_numeric_ohlcv"],"| missing original:",counts["missing_original"])
        print("Original received within 30s of close:",early,"| revision received >5m after close:",late)
        print("=== POST-ENTRY ARCHIVED PRICE EXCURSIONS ===")
        print("Last 14 closed trades; adverse/favorable extrema, not exact execution or stop fills.")
        print("Symbol side fill-price return% MAE% MFE% bars archive")
        for t in c.execute("SELECT * FROM trades ORDER BY closed DESC,id DESC LIMIT 14"):
            bars=c.execute("""SELECT a.bar_ts,a.body,EXISTS(SELECT 1 FROM candle_revisions r
              WHERE r.symbol=a.symbol AND r.frame=a.frame AND r.bar_ts=a.bar_ts) revised
              FROM archive a WHERE a.symbol=? AND a.frame='5m' AND a.bar_ts>? AND a.bar_ts<=?
              ORDER BY a.bar_ts""",(t["symbol"],t["opened"],t["closed"])).fetchall()
            expected=max(0,(t["closed"]-t["opened"])//300)
            complete=bool(bars) and len(bars)==expected and all(b["bar_ts"]==t["opened"]+300*(i+1) for i,b in enumerate(bars))
            amended=any(b["revised"] for b in bars)
            entry=D(t["entry"]);side=D(t["side"]);raw=(D(t["exit"])/entry-1)*side*100
            if complete:
                candles=[json.loads(b["body"]) for b in bars]
                extrema=[(D(b[k])/entry-1)*side*100 for b in candles for k in ("high","low")]
                mae=f"{min(D(0),min(extrema)):.2f}";mfe=f"{max(D(0),max(extrema)):.2f}"
            else:mae=mfe="n/a"
            sym=t["symbol"].removeprefix("B-").removesuffix("_USDT")
            print(f"{sym} {'L' if side==1 else 'S'} {raw:+.2f} {mae} {mfe} {len(bars)}/{expected} {'revised' if amended else 'complete' if complete else 'gap'}")
        print("Price return excludes fees/funding; first-seen archive can differ from operational observations.")
    finally:c.close()


if __name__=="__main__":
    audit(Config())
