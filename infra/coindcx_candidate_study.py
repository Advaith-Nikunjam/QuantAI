"""Bounded read-only retrospective study of previously recorded CoinDCX signals.

No portfolio simulation, model fitting, API requests, or order actions. Outcomes
use first-seen OHLC, current instrument fee metadata and configured cost proxies.
The time split is descriptive; neither window is an untouched forward test.
"""
import json
import sqlite3
import time
from collections import defaultdict
from decimal import Decimal as D
from datetime import datetime, timezone

from quantai.config import Config
from quantai.strategies import VERSIONS

BAR=300
HORIZON=6
RULES=("baseline","confirm","trend_agree","confirm+trend","ensemble","trend")
POLICIES=("fixed","atr")
ZERO=D(0)
ONE=D(1)

def dt(t):
    return datetime.fromtimestamp(t,timezone.utc).strftime("%m-%d %H:%MZ")

def candle(row):
    body=json.loads(row["body"])
    return {k:D(body[k]) for k in ("open","high","low","close","volume")}

def side_rules(votes,prior,entry):
    """Fixed rules; all inputs already observed by the logged decision time."""
    base=votes.get("baseline",0)
    trend=votes.get("trend",0)
    confirm=bool(base and (entry["close"]-prior["close"])*base>0
                 and (entry["close"]-(entry["high"]+entry["low"])/2)*base>=0)
    agree=bool(base and base==trend)
    return {"baseline":base,"confirm":base if confirm else 0,
            "trend_agree":base if agree else 0,
            "confirm+trend":base if confirm and agree else 0,
            "ensemble":votes.get("ensemble",0),"trend":trend}

def atr_fraction(history):
    # Fourteen true ranges using candles preceding the fill candle.
    ranges=[max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"]))
            for a,b in zip(history[-15:-1],history[-14:])]
    return sum(ranges,ZERO)/D(14)/history[-1]["close"]

def outcome(entry_bar,future,side,fee,slip,funding,atr,policy,entry_ts):
    entry=entry_bar["close"]*(ONE+D(side)*slip)
    stop_pct=D(".008") if policy=="fixed" else max(D(".006"),min(D(".015"),atr*D("1.5")))
    target_pct=D(".018") if policy=="fixed" else stop_pct*D("2.25")
    stop=entry*(ONE-D(side)*stop_pct)
    target=entry*(ONE+D(side)*target_pct)
    raw=future[-1]["close"];reason="time";exit_ts=entry_ts+BAR*HORIZON
    for i,b in enumerate(future,1):
        hit_stop=b["low"]<=stop if side==1 else b["high"]>=stop
        hit_target=b["high"]>=target if side==1 else b["low"]<=target
        if hit_stop:
            raw=min(b["close"],stop,b["open"]) if side==1 else max(b["close"],stop,b["open"])
            reason="stop"
        elif hit_target:
            raw=min(b["close"],target) if side==1 else max(b["close"],target)
            reason="target"
        else:continue
        exit_ts=entry_ts+BAR*i
        break
    fill=raw*(ONE-D(side)*slip)
    # Conservatively charge absolute assumed funding if the modeled trade crosses
    # an 8h UTC funding boundary; exact historical settlements are unavailable.
    fcost=abs(funding) if (entry_ts+BAR)//28800 < (exit_ts+BAR)//28800 else ZERO
    net=(fill/entry-ONE)*side-fee*(ONE+fill/entry)-fcost
    return net*10000,reason

def timing(c,now):
    # Compare denominators, not just the already-known revised candles.
    # Require at least 30m after close for a minimum opportunity to see a revision.
    rows=c.execute("""SELECT CASE
      WHEN a.first_received-a.bar_ts-300 BETWEEN 0 AND 30 THEN '0-30s'
      WHEN a.first_received-a.bar_ts-300 BETWEEN 31 AND 60 THEN '31-60s'
      WHEN a.first_received-a.bar_ts-300 BETWEEN 61 AND 120 THEN '61-120s'
      ELSE '>120s' END band, COUNT(*) n,
      SUM(EXISTS(SELECT 1 FROM candle_revisions r
          WHERE r.symbol=a.symbol AND r.frame=a.frame AND r.bar_ts=a.bar_ts AND r.received<=?)) revised
      FROM archive a WHERE a.frame='5m' AND a.bar_ts BETWEEN ? AND ?
      AND a.first_received>=a.bar_ts+300 AND a.first_received<=?
      GROUP BY band""",(now,now-86400,now-1800-BAR,now))
    print("=== FIRST OBSERVATION AGE (recent bars; observed revisions) ===")
    print("Age | archived | revised | rate")
    for r in sorted(rows,key=lambda r:("0-30s","31-60s","61-120s",">120s").index(r["band"])):
        print(f"{r['band']} {r['n']} {r['revised']} {100*r['revised']/r['n']:.2f}%")
    print("Revision detection is scan-dependent; age bands are not randomized.")

def record(stats,key,base,stress,reason,revised):
    v=stats[key]
    v[0]+=1;v[1]+=int(base>0);v[2]+=base;v[3]+=stress
    v[4]+=int(reason=="target");v[5]+=int(revised)

def describe(v):
    n,w,total,stress,tp,rev=v
    if not n:return "0 / -- / -- / --"
    return f"{n} / {100*w/n:.0f}% / {total/n:+.1f} / {stress/n:+.1f}"

def study(cfg,now=None):
    now=int(time.time()) if now is None else int(now)
    if cfg.source!="coindcx":raise ValueError("This study requires the public CoinDCX archive")
    if cfg.funding_rate is None:raise ValueError("Explicit modeled funding assumption required")
    start=now-7*86400
    last=now-(HORIZON+1)*BAR
    c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True,timeout=5,isolation_level=None)
    c.row_factory=sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        # Use short autocommit reads rather than holding a lengthy shared lock
        # against the active worker. Pin observed timestamps to the study cutoff.
        timing(c,now)
        # Bounds from actual evaluated signal timestamps, not exchange backfill extent.
        first,finish=c.execute("""SELECT MIN(bar),MAX(bar) FROM strategy_signals
              WHERE bar BETWEEN ? AND ? AND observed BETWEEN bar+300 AND bar+420
              AND observed<=?""",(start,last,now)).fetchone()
        if first is None or finish-first<24*3600:
            print("STUDY HOLD: less than 24h of timestamped eligible signals")
            return
        cut=first+int((finish-first)*.6)//BAR*BAR
        symbols=[r[0] for r in c.execute("SELECT DISTINCT symbol FROM strategy_signals WHERE bar BETWEEN ? AND ? ORDER BY symbol",(first,finish))]
        fees={}
        for r in c.execute("SELECT symbol,definition FROM instruments"):
            fee=D(json.loads(r["definition"])["taker_fee"])
            if fee.is_finite() and ZERO<=fee<D(".02"):fees[r["symbol"]]=fee
        print("=== COINDCX RECORDED-SIGNAL RESEARCH (read-only) ===")
        print(f"Early {dt(first)} to {dt(cut)}; later {dt(cut)} to {dt(finish)} (UTC)")
        print("Both descriptive; not untouched holdouts. 30m embargo before split.")
        stats=defaultdict(lambda:[0,0,ZERO,ZERO,0,0])
        rejected=defaultdict(int);used=0;future_revised=0
        for symbol in symbols:
            if symbol not in fees:
                rejected["missing_fee_symbols"]+=1;continue
            logs=defaultdict(dict)
            for r in c.execute("""SELECT bar,strategy,version,side,observed FROM strategy_signals
                 WHERE symbol=? AND bar BETWEEN ? AND ? AND observed BETWEEN bar+300 AND bar+420
                 AND observed<=? ORDER BY bar,strategy""",(symbol,first,finish,now)):
                if r["strategy"] in ("baseline","trend","ensemble") and r["version"]==VERSIONS[r["strategy"]]:
                    logs[r["bar"]][r["strategy"]]=(r["side"],r["observed"])
            if not logs:continue
            archived={r["bar_ts"]:(candle(r),r["first_received"]) for r in c.execute(
                "SELECT bar_ts,body,first_received FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ?",
                (symbol,first-15*BAR,finish+HORIZON*BAR))}
            revisions=dict(c.execute("""SELECT bar_ts,MIN(received) FROM ingestion_conflicts
                WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? GROUP BY bar_ts""",
                (symbol,first-32*BAR,finish+HORIZON*BAR)))
            blocked_until={}
            for bar,group in sorted(logs.items()):
                if set(group)!={"baseline","trend","ensemble"} or len({v[1] for v in group.values()})!=1:
                    rejected["incomplete_votes"]+=1;continue
                if not any(v[0] for v in group.values()):continue
                obs=next(iter(group.values()))[1]
                if bar<cut and bar+HORIZON*BAR>=cut:
                    rejected["split_embargo"]+=1;continue
                partition="early" if bar<cut else "later"
                pre=list(range(bar-15*BAR,bar+BAR,BAR))
                post=list(range(bar+BAR,bar+(HORIZON+1)*BAR,BAR))
                if any(t not in archived for t in pre+post):
                    rejected["missing_path"]+=1;continue
                if any(not t+BAR<=archived[t][1]<=obs for t in pre):
                    rejected["not_yet_observed"]+=1;continue
                if any(revisions.get(t,now+1)<=obs for t in range(bar-32*BAR,bar+BAR,BAR)):
                    rejected["known_revision"]+=1;continue
                if any(not t+BAR<=archived[t][1]<=now for t in post):
                    rejected["invalid_outcome_observation"]+=1;continue
                history=[archived[t][0] for t in pre[:-1]]
                entry=archived[bar][0]
                future=[archived[t][0] for t in post]
                atr=atr_fraction(history)
                rules=side_rules({k:v[0] for k,v in group.items()},history[-1],entry)
                revised=any(t in revisions and revisions[t]<=now for t in post)
                used+=1;future_revised+=revised
                # Fixed full-horizon cooldown per symbol/rule, even if an exit
                # occurs earlier. No overlapping outcomes in a rule's cohort.
                for rule,side in rules.items():
                    if side not in (-1,1) or bar<blocked_until.get((rule,partition),0):continue
                    blocked_until[(rule,partition)]=bar+(HORIZON+1)*BAR
                    for policy in POLICIES:
                        args=(entry,future,side,fees[symbol])
                        base,reason=outcome(*args,cfg.slippage,cfg.funding_rate,atr,policy,bar)
                        stress,_=outcome(*args,min(D(".05"),cfg.slippage*2),cfg.funding_rate,atr,policy,bar)
                        record(stats,(rule,policy,partition),base,stress,reason,revised)
        print(f"Symbols scanned {len(symbols)}; comparable signal bars {used}; future revised paths {future_revised}")
        print("Excluded:",", ".join(f"{k}={v}" for k,v in sorted(rejected.items())) or "none")
        print("Rule/stop | EARLY n/win/net/stress | LATER n/win/net/stress")
        for rule in RULES:
            for policy in POLICIES:
                a=stats[(rule,policy,"early")];b=stats[(rule,policy,"later")]
                print(f"{rule}/{policy}: {describe(a)} | {describe(b)}")
        print("Net/stress: mean bps of equal entry notional, stress doubles slip.")
        print("Fixed 0.8%/1.8%; ATR 1.5x prior ATR clamped 0.6-1.5%, TP 2.25x stop.")
        print("30m hold, stop-first and observed-close proxy; no leverage, sizing, liquidity, portfolio or exact historical fees/fills.")
        print("No policy promotion. Future-revised paths retained, not filtered using hindsight.")
        print("Immutable records capped at the study cutoff; metadata read currently; not an atomic DB snapshot.")
    finally:c.close()

if __name__=="__main__":
    study(Config())
