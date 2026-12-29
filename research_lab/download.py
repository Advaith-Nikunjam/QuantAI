"""Fetch official Binance USD-M futures 5m monthly archives, verify each SHA256.
All output is research-only. Never writes the trading database.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import time
import urllib.request
import zipfile

import numpy as np
import pandas as pd

BASE = "https://data.binance.vision/data/futures/um/monthly/klines"
SCHEMA = ["ts", "open", "high", "low", "close", "volume"]
INTERVAL_MS = 300_000
SYMBOL = re.compile(r"[A-Z0-9]{3,20}USDT\Z")
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])\Z")


def month_bounds(month):
    if not MONTH.fullmatch(month):
        raise ValueError("Use YYYY-MM")
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
    end = start.replace(year=start.year+1, month=1) if start.month == 12 else start.replace(month=start.month+1)
    return int(start.timestamp()*1000), int(end.timestamp()*1000)


def inclusive_months(first, last):
    start, _ = month_bounds(first)
    _, end = month_bounds(last)
    months = []
    while start < end:
        m = datetime.fromtimestamp(start/1000, timezone.utc).strftime("%Y-%m")
        months.append(m)
        _, start = month_bounds(m)
    if not months:
        raise ValueError("Empty month range")
    return months


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def get(url, limit, attempts=3):
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"QuantAI-research/1.0"}), timeout=25) as r:
                data = r.read(limit+1)
            if not data or len(data) > limit:
                raise ValueError("Empty or oversized download")
            return data
        except Exception:
            if attempt == attempts-1:
                raise
            time.sleep(2**attempt)


def parse_archive(blob, filename, month):
    start, end = month_bounds(month)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = filename.replace(".zip", ".csv")
        if z.namelist() != [name] or z.getinfo(name).file_size > 8_000_000:
            raise ValueError("Unexpected ZIP contents")
        raw = pd.read_csv(z.open(name), header=None, dtype=str)
    if str(raw.iloc[0,0]).lower().replace(" ","_") == "open_time":
        raw = raw.iloc[1:]
    if raw.shape[1] != 12:
        raise ValueError("Unexpected futures kline format")
    rows = raw.iloc[:,:6].copy()
    rows.columns = SCHEMA
    for k in SCHEMA:
        rows[k] = pd.to_numeric(rows[k], errors="raise")
    if not len(rows) or not np.isfinite(rows.to_numpy(dtype=float)).all():
        raise ValueError("Empty or nonfinite OHLCV")
    ts = rows.ts
    if not ((ts % INTERVAL_MS == 0) & (ts >= start) & (ts < end)).all():
        raise ValueError("Invalid timestamp/interval or outside source month")
    if not ts.is_monotonic_increasing or ts.duplicated().any():
        raise ValueError("Unordered or duplicate bars")
    if not ((rows.low > 0) & (rows.low <= rows[["open","close"]].min(axis=1)) &
            (rows.high >= rows[["open","close"]].max(axis=1)) & (rows.volume >= 0)).all():
        raise ValueError("Invalid OHLCV")
    rows["ts"] = (ts//1000).astype("int64")
    return rows.reset_index(drop=True)


def fetch_one(symbol, month, cache):
    if not SYMBOL.fullmatch(symbol):
        raise ValueError("Unsupported symbol format")
    filename = f"{symbol}-5m-{month}.zip"
    url = f"{BASE}/{symbol}/5m/{filename}"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache/filename
    checksum = get(url+".CHECKSUM", 4096).decode("ascii").strip().split()
    if len(checksum)!=2 or not re.fullmatch(r"[0-9a-fA-F]{64}",checksum[0]) or checksum[1].lstrip("*")!=filename:
        raise ValueError("Unexpected checksum file")
    digest = checksum[0].lower()
    blob = path.read_bytes() if path.exists() else b""
    if sha256(blob) != digest:
        blob = get(url, 10_000_000)
        if sha256(blob) != digest:
            raise ValueError("SHA256 mismatch")
        tmp = path.with_suffix(".partial")
        tmp.write_bytes(blob)
        tmp.replace(path)
    rows = parse_archive(blob,filename,month)
    a,b = month_bounds(month)
    record = {"symbol":symbol,"month":month,"source_url":url,"sha256":digest,
              "rows":len(rows),"missing_bars":(b-a)//INTERVAL_MS-len(rows),
              "first_ts":int(rows.ts.iloc[0]),"last_ts":int(rows.ts.iloc[-1])}
    print(f"VERIFIED {symbol} {month}: {len(rows)} bars",flush=True)
    return rows, record


def collect(symbols, months, output, workers=4):
    output.mkdir(parents=True, exist_ok=True)
    # Invalidate any previous run's manifest before replacing symbol outputs.
    (output/"manifest.json").unlink(missing_ok=True)
    jobs = [(s,m) for s in symbols for m in months]
    records = []
    batches = {s:[] for s in symbols}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for (s,m),(rows,record) in zip(jobs,pool.map(lambda j:fetch_one(*j,output/"archives"),jobs)):
            batches[s].append(rows)
            records.append(record)
    files = {}
    for s, parts in batches.items():
        rows = pd.concat(parts,ignore_index=True)
        if rows.ts.duplicated().any() or not rows.ts.is_monotonic_increasing:
            raise ValueError("Duplicate or out-of-order cross-month data")
        path = output/f"{s}.csv"
        rows.to_csv(path,index=False)
        files[s] = {"file":path.name,"rows":len(rows),"sha256":sha256(path.read_bytes())}
    manifest = {"source":"binance_usdm_futures_official_archive","interval_seconds":300,
                "requested_symbols":symbols,"requested_months":months,"records":records,"files":files,
                "collected_utc":datetime.now(timezone.utc).isoformat(),
                "limitation":"Checksums verify archive integrity, not profitability or CoinDCX execution equivalence."}
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    return manifest


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--symbols",nargs="+",required=True)
    a.add_argument("--first",required=True)
    a.add_argument("--last",required=True)
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--workers",type=int,default=4)
    x = a.parse_args()
    if not 1<=x.workers<=8 or len(x.symbols)!=len(set(x.symbols)) or len(x.symbols)>100:
        a.error("Use 1-8 workers and 1-100 distinct symbols")
    m = collect(x.symbols,inclusive_months(x.first,x.last),x.out,x.workers)
    print(f"Complete: {sum(v['rows'] for v in m['files'].values())} checked bars",flush=True)


if __name__ == "__main__":
    main()
