"""Read-only projections and reconstruction of recorded paper-entry evidence."""
import json
from decimal import Decimal as D, InvalidOperation
from .market import Candle
from .strategies import VERSIONS, candidate


def projection(c, p, slip):
    side, qty, fx, entry, fee = (D(p[k]) for k in ("side", "qty", "fx", "entry", "fee_rate"))
    funding = sum((D(r[0]) for r in c.execute(
        "SELECT amount FROM ledger WHERE event_key LIKE ?",
        ("funding:"+str(p["id"])+":%",))), D(0))
    out = {"funding_inr": str(funding), "slippage": str(slip)}
    for label, level in (("tp", "target"), ("sl", "stop")):
        px = D(p[level]) * (1-side*slip)
        gross = (px-entry)*qty*fx*side
        net = gross-px*qty*fx*fee-D(p["entry_fee"])+funding
        out[label+"_fill_proxy"] = str(px)
        out[label+"_net_inr"] = str(net)
    return out


def entry_setup(c, p):
    """Rebuild only when exact recorded signal agrees with immutable archived input."""
    decision = c.execute("SELECT * FROM decisions WHERE event_key=? AND state='paper_open'",
                         (f"entry:{p['symbol']}:{p['opened']}",)).fetchone()
    def unavailable(reason):
        return {"status": "unavailable", "reason": reason,
                "decision_reason": decision["reason"] if decision else None}
    if not decision:
        return unavailable("Recorded entry decision unavailable.")
    try:
        version = decision["reason"].split(": ", 1)[0]
        name = next((k for k,v in VERSIONS.items() if v == version), None)
        if not name:
            return unavailable("Entry strategy version is not supported.")
        record = c.execute("SELECT * FROM strategy_signals WHERE symbol=? AND bar=? AND strategy=? AND version=?",
                           (p["symbol"], p["opened"], name, version)).fetchone()
        if not record or record["observed"] > decision["ts"] or record["side"] != p["side"]:
            return unavailable("Matching recorded strategy signal unavailable.")
        count = 30 if name == "baseline" else 32
        end = p["opened"]-300
        start = end-(count-1)*300
        args = (p["symbol"], start, end)
        if c.execute("SELECT 1 FROM ingestion_conflicts WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? LIMIT 1", args).fetchone():
            return unavailable("Entry lookback contains a recorded candle revision.")
        rows = c.execute("SELECT body,first_received FROM archive WHERE symbol=? AND frame='5m' AND bar_ts BETWEEN ? AND ? ORDER BY bar_ts", args).fetchall()
        if len(rows) != count or any(r["first_received"] > decision["ts"] for r in rows):
            return unavailable("Original completed-candle lookback is unavailable.")
        bars = []
        for row in rows:
            d = json.loads(row["body"])
            bars.append(Candle(d["ts"], *(D(d[k]) for k in ("open","high","low","close","volume"))))
        if [b.ts for b in bars] != list(range(start,end+1,300)) or end+300 > decision["ts"]:
            return unavailable("Original candle timestamps cannot be verified.")
        from .engine import signal
        side, score, reason = signal(bars) if name == "baseline" else candidate(bars,name)
        if (side != p["side"] or score != D(record["score"]) or score != D(decision["score"])
                or reason != record["reason"] or not decision["reason"].startswith(version+": "+reason+";")):
            return unavailable("Archived setup does not reproduce the recorded signal.")
        components = [name] if name != "ensemble" else [
            k for k in ("baseline","trend","momentum","reversion") if candidate(bars,k)[0] == side]
        labels = {"baseline":"Range breakout" if side > 0 else "Range breakdown",
                  "trend":"Trend and momentum agreement","momentum":"Momentum with elevated volume",
                  "reversion":"Range mean reversion","ensemble":"Ensemble agreement"}
        explanation = []
        out = {"status":"verified","strategy":name,"label":labels[name],
               "decision_reason":decision["reason"],"signal_reason":reason,
               "signal_ts":end,"signal_close":str(bars[-1].close),
               "entry_bar":p["opened"],"series":[],"components":components}
        if "baseline" in components:
            prior = bars[-21:-1]
            out["range"] = {"start":prior[0].ts,"end":end,"high":str(max(b.high for b in prior)),
                            "low":str(min(b.low for b in prior))}
            explanation.append("The signal candle closed "+("above" if side>0 else "below")+" the range of the preceding 20 candles.")
        if "trend" in components or "reversion" in components:
            for n in (8,25):
                points = [{"ts":bars[i].ts,"value":str(sum((b.close for b in bars[i-n+1:i+1]),D(0))/n)}
                          for i in range(n-1,len(bars))]
                out["series"].append({"label":f"SMA {n}","points":points})
            if "trend" in components:
                explanation.append("The fast and slow averages agreed with six-bar momentum.")
            if "reversion" in components:
                explanation.append("The signal was a deviation from the 25-bar mean in a range regime.")
        if "momentum" in components or "trend" in components:
            out["momentum"] = {"start_ts":bars[-7].ts,"start_close":str(bars[-7].close),
                               "end_ts":end,"end_close":str(bars[-1].close)}
            if "momentum" in components:
                explanation.append("Six-bar price momentum qualified with elevated signal-candle volume.")
        out["explanation"] = " ".join(explanation+["Paper entry was modeled at the following completed candle's close."])
        return out
    except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError, ZeroDivisionError):
        return unavailable("Original entry inputs could not be verified.")
