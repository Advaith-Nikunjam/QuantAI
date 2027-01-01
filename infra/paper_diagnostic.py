"""Read-only production paper audit. Run inside the existing worker container.
No Store construction, network calls, order actions, or secret output.
"""
import json
import sqlite3
import time
from collections import defaultdict
from decimal import Decimal as D
from datetime import datetime, timezone
from pathlib import Path

from quantai.config import Config


def num(value):
    return f"{D(value):+.2f}"


def audit(cfg, now=None):
    now = int(time.time()) if now is None else int(now)
    start = now - 7 * 86400
    day_start = now // 86400 * 86400
    c = sqlite3.connect(Path(cfg.db).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        def rows(sql, params=()):
            return list(c.execute(sql, params))
        def meta(key, fallback="?"):
            r = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return r[0] if r else fallback
        def age(key):
            try:
                return f"{now-int(meta(key))}s"
            except (ValueError, TypeError):
                return "unknown"
        checks = ("source", "paper_entries", "strategy", "paper_policy_v2",
                  "adaptive_allocator", "bulk_scanner", "max_paper_leverage")
        print("=== PAPER AUDIT (read-only) ===")
        print("UTC", datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d %H:%M"))
        print(" ".join(f"{k}={getattr(cfg,k,'unsupported')}" for k in checks))
        print(f"paused={meta('paused')} | feed={meta('feed')} | quotes={meta('quote_feed')}")
        print(f"last worker={age('worker')} | cycle={age('last_cycle')} | quotes={age('quote_received')}")
        print(f"universe={meta('universe_count')} scanned={meta('scan_count')} fresh={meta('scan_fresh')} stale={meta('scan_stale')} ready={meta('scan_ready')}")
        print(f"cycle_s={meta('scan_duration')} revisions={meta('revision_quarantine_count')} deferred={meta('scan_deferred')} | error={str(meta('last_error',''))[:80] or 'none'}")
        ledger = rows("SELECT amount,kind,ts FROM ledger")
        cash = sum((D(r["amount"]) for r in ledger), D(0))
        daily = sum((D(r["amount"]) for r in ledger if r["kind"]!="deposit" and r["ts"]>=day_start), D(0))
        initial = D(meta("initial"))
        positions = rows("SELECT * FROM positions")
        unreal = sum(((D(p["mark"])-D(p["entry"]))*D(p["qty"])*D(p["fx"])*D(p["side"]) for p in positions),D(0))
        margin = sum((D(p["margin"]) for p in positions),D(0))
        equity = cash + unreal
        peak = max([initial,equity]+[D(r[0]) for r in rows("SELECT value FROM equity")])
        dd = (1-equity/peak)*100 if peak>0 else D(100)
        print(f"equity INR {equity:.2f} | peak {peak:.2f} | drawdown {dd:.2f}% (limit 5%)")
        print(f"open={len(positions)} margin={margin:.2f} | UTC day ledger {num(daily)} (loss limit {-initial*D('.02'):.2f})")
        print("drawdown limit reached:", dd>=5, "| current UTC day loss limit reached:", daily<=-initial*D(".02"))
        if "validation" in tables:
            print("frozen validation:",bool(rows("SELECT 1 FROM validation LIMIT 1")))
        print("\n=== ENTRY decisions ===")
        for label, cutoff in (("7d",start),("24h",now-86400)):
            counts=rows("SELECT state,COUNT(*) n FROM decisions WHERE ts>=? AND event_key LIKE 'entry:%' GROUP BY state ORDER BY n DESC",(cutoff,))
            print(label, " ".join(f"{r['state']}={r['n']}" for r in counts) or "none")
        print("Rejections (7d | 24h):")
        rejected=rows("SELECT reason, COUNT(*) n, SUM(ts>=?) recent FROM decisions WHERE ts>=? AND event_key LIKE 'entry:%' AND state='rejected' GROUP BY reason ORDER BY n DESC,reason",(now-86400,start))
        for r in rejected[:9]:
            print(f"{r['n']} | {r['recent']}  {r['reason']}")
        if len(rejected)>9: print("Other rejections:",sum(r['n'] for r in rejected[9:]))
        if "strategy_signals" in tables:
            votes=rows("SELECT strategy,COUNT(*) n,SUM(side!=0) hits FROM strategy_signals WHERE observed>=? GROUP BY strategy ORDER BY strategy",(start,))
            print("7d signals (active/evaluated):", " ".join(f"{r['strategy']}:{r['hits']}/{r['n']}" for r in votes) or "none")
        print("\n=== CLOSED PAPER TRADES ===")
        trades=rows("SELECT * FROM trades ORDER BY closed DESC,id DESC")
        if not trades:
            print("No closed trades")
            return
        # The entire ledger is a separate cohort from the most recent 7 days.
        for label, cohort in (("All",trades),("7d",[r for r in trades if r["closed"]>=start])):
            wins=sum(D(r["net"])>0 for r in cohort)
            losses=sum(D(r["net"])<0 for r in cohort)
            print(f"{label}: {len(cohort)} trades W/L/flat={wins}/{losses}/{len(cohort)-wins-losses} net INR {num(sum((D(r['net']) for r in cohort),D(0)))} fees {sum((D(r['fees']) for r in cohort),D(0)):.2f}")
        recent=[r for r in trades if r["closed"]>=start]
        groups=defaultdict(list)
        for r in recent:
            reason=r["reason"] or "Unknown"
            groups[reason].append(r)
        print("7d exit reasons (count / net INR):")
        for reason, group in sorted(groups.items(),key=lambda item:(-len(item[1]),item[0]))[:8]:
            print(f"{len(group)} / {num(sum((D(r['net']) for r in group),D(0)))}  {reason}")
        fee_flips=sum(D(r["net"])<0 and D(r["net"])+D(r["fees"])>0 for r in recent)
        print("7d losses that were positive before fees (after modeled slip/funding):",fee_flips)
        print("Last 8: pair side leverage net fees minutes quality exit")
        for r in trades[:8]:
            reason=(r["reason"] or "unknown").lower()
            kind="SL" if "protective stop" in reason else "TP" if "target observed" in reason else "LIQ" if "liquidation" in reason else "TIME" if "horizon" in reason or "holding time" in reason or "time exit" in reason else "OTHER"
            if "degraded" in reason:kind+="*"
            quality="-"
            if "opportunity_ranks" in tables:
                rank=c.execute("SELECT body FROM opportunity_ranks WHERE symbol=? AND bar=?",(r["symbol"],r["opened"])).fetchone()
                if rank:
                    try:quality=f"{D(json.loads(rank[0])['quality']):.1f}"
                    except (KeyError,ValueError,TypeError,ArithmeticError):pass
            leverage=r["leverage"] if "leverage" in r.keys() else 1
            print(f"{r['symbol'].removeprefix('B-').removesuffix('_USDT')} {'L' if r['side']==1 else 'S'} {leverage}x {num(r['net'])} {D(r['fees']):.2f} {(r['closed']-r['opened'])//60}m q={quality} {kind}")
        print("* = degraded observations; quality is not probability")
    finally:
        c.close()


if __name__=="__main__":
    audit(Config())
