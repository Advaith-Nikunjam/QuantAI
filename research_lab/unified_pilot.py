"""Frozen 14-day, four-symbol Kronos feasibility pilot; never executes orders.
Uses checksummed daily Binance USD-M futures archives NOT previously used by
Wave 2. No selection, tuning, or production approval from this short pilot.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import json
import sys
import time
import numpy as np
import pandas as pd
from .download import get, parse_archive, sha256
from .return_labels import BASE, STRESS, label_policy

VERSION = 'unified-regime-forecast-pilot-v1'
SYMBOLS = ('BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT')
DAYS = tuple(pd.date_range('2026-12-17','2026-12-30').strftime('%Y-%m-%d'))
LOOKBACK, HORIZON, STEP, CAP = 128, 13, 48, 2 # 4-hour decision cadence; 60m maximum hold after following close
FORECAST_FLOOR = .0045 # gross directional forecast; not calibrated probability
POLICY = 'atr_60'
SOURCE_BLOBS = {
 'model/kronos.py':'ce4494ee0b3ec8751b09d5488c93bde995e008e0',
 'model/module.py':'f2a05158b48a56e9235426f6583e384360d761f9',
 'model/__init__.py':'718d07a21b53b7eff4a6564e6dfcae8ee7e8c6b1',
 'LICENSE':'88b04125e828241d8aada64bfe7f700bb03bcef8',
}
ROOT_URL = 'https://data.binance.vision/data/futures/um/daily/klines'
EXPECTED_HASHES = {
 'Kronos-mini/config.json':'70daca2cb11e3a979dd6b8ac12ee08e2aace877acf28f5b8dfb4fe5609736201',
 'Kronos-mini/model.safetensors':'a7d5f37e2e9fbd9891f7d7d4f72574512dd1f704fee14223e0a8cd0fbf54197c',
 'Kronos-Tokenizer-2k/config.json':'0b30a443affb03e05a876a083857de9164f899feb7b4d261da02c485c9a3e3b6',
 'Kronos-Tokenizer-2k/model.safetensors':'b97ec46b3b72160509e289183eaf7bdf5f0dac5bb9b49522f6d46638a99a8717',
}

def download_one(symbol,day,root):
    name=f'{symbol}-5m-{day}.zip'; url=f'{ROOT_URL}/{symbol}/5m/{name}'
    path=root/name
    expected=get(url+'.CHECKSUM',4096).decode().split()
    if len(expected)!=2 or expected[1].lstrip('*')!=name:raise ValueError('Bad checksum record')
    raw=path.read_bytes() if path.exists() else b''
    if sha256(raw)!=expected[0].lower():
        raw=get(url,2_000_000)
        if sha256(raw)!=expected[0].lower():raise ValueError('Bad archive checksum')
        path.write_bytes(raw)
    bars=parse_archive(raw,name,day[:7]); start=int(pd.Timestamp(day,tz='UTC').timestamp())
    if not np.array_equal(bars.ts.to_numpy(),start+np.arange(288)*300):raise ValueError(f'Incomplete daily data {name}')
    return symbol,day,bars,{'symbol':symbol,'day':day,'sha256':sha256(raw),'url':url,'bars':len(bars)}

def collect(root):
    root.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        parts=list(pool.map(lambda pair:download_one(*pair,root),[(s,d) for s in SYMBOLS for d in DAYS]))
    print(f'Verified {len(parts)} daily archives',flush=True)
    by_symbol={s:pd.concat([b for sym,d,b,r in parts if sym==s],ignore_index=True) for s in SYMBOLS}
    return by_symbol,[r for _,_,_,r in parts]

def trend_side(b,i):
    # All bars in this slice are already completed at decision time.
    now=b.close.iloc[i]; one=now/b.close.iloc[i-12]-1; four=now/b.close.iloc[i-48]-1
    if one>0 and four>0:return 1
    if one<0 and four<0:return -1
    return 0

def planned_candidates(bars):
    """Same clock for all symbols. Only known prices determine eligibility."""
    btc=bars['BTCUSDT']; tasks=[]
    n=len(btc)
    for i in range(LOOKBACK-1,n-HORIZON,STEP):
        market=trend_side(btc,i)
        for symbol,b in bars.items():
            if not np.array_equal(b.ts.to_numpy(),btc.ts.to_numpy()):raise ValueError('Misaligned symbols')
            side=trend_side(b,i)
            if side==0 or side!=market:continue
            close=b.close.iloc[i]; ref=b.iloc[i-14:i+1]
            tr=np.maximum(ref.high.iloc[1:].to_numpy()-ref.low.iloc[1:].to_numpy(),np.maximum(abs(ref.high.iloc[1:].to_numpy()-ref.close.iloc[:-1].to_numpy()),abs(ref.low.iloc[1:].to_numpy()-ref.close.iloc[:-1].to_numpy())))
            atr=float(tr.mean()/close)
            if not 0<atr<=.03:continue
            tasks.append((symbol,i,side,atr))
    return tasks

def forecast_scores(bars,tasks,predictor):
    result=[]
    for start in range(0,len(tasks),16):
        chunk=tasks[start:start+16]; xs=[]; timestamps=[]; ys=[]
        for symbol,i,side,atr in chunk:
            b=bars[symbol]; history=b.iloc[i-LOOKBACK+1:i+1].copy(); xs.append(history)
            x=pd.to_datetime(history.ts,unit='s',utc=True); timestamps.append(x)
            # Future timestamps alone (no future candle inputs).
            ys.append(pd.Series(pd.date_range(x.iloc[-1]+pd.Timedelta(minutes=5),periods=HORIZON,freq='5min')))
        preds=predictor.predict_batch(xs,timestamps,ys,HORIZON,sample_count=3,verbose=False)
        for (symbol,i,side,atr),pred in zip(chunk,preds):
            c=pred.close.to_numpy(dtype=float)
            value=float(side*(c[-1]/c[0]-1)) if np.isfinite(c).all() and (c>0).all() else None
            result.append({'symbol':symbol,'index':i,'side':side,'atr':atr,'forecast':value})
        print(f'Forecasts {len(result)}/{len(tasks)}',flush=True)
    return result

def choose(rows,model):
    # One strategy: broad trend alignment + same-side forecast over friction floor.
    # Reference: same market filter without forecasting, deterministic symbol tie-break.
    valid=[r for r in rows if not model or (r['forecast'] is not None and r['forecast']>=FORECAST_FLOOR)]
    order=sorted(valid,key=lambda r:(r['index'], -(r['forecast'] if model else 0),r['symbol']))
    counts={};chosen=[]
    for r in order:
        i=r['index'];n=counts.get(i,0)
        if n>=CAP:continue
        counts[i]=n+1;chosen.append(r)
    return chosen

def outcomes(bars,selected):
    net=[];stress=[];exits=[];counts={}
    for symbol in SYMBOLS:
        rows=[r for r in selected if r['symbol']==symbol]
        if not rows:continue
        ix=np.array([r['index']+1 for r in rows]);side=np.array([r['side'] for r in rows]);atr=np.array([r['atr'] for r in rows])
        a=label_policy(bars[symbol],ix,side,atr,POLICY,BASE);b=label_policy(bars[symbol],ix,side,atr,POLICY,STRESS)
        net.extend(a['net']);stress.extend(b['net']);exits.extend(a['state']);counts[symbol]=len(rows)
    n=len(net)
    if not n:return {'trades':0,'symbols':counts}
    a=np.array(net);b=np.array(stress);e=np.array(exits)
    return {'trades':n,'symbols':counts,'win_rate':float((a>0).mean()),'mean_net_bps':float(a.mean()*1e4),'mean_stress_bps':float(b.mean()*1e4),
            'profit_factor':float(a[a>0].sum()/abs(a[a<0].sum())) if (a<0).any() else None,
            'stop_count':int((e==-1).sum()),'target_count':int((e==1).sum()),'time_count':int((e==2).sum())}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--models',type=Path,default=Path('data/kronos'));ap.add_argument('--out',type=Path,default=Path('data/unified-pilot'));args=ap.parse_args()
    for path,digest in EXPECTED_HASHES.items():
        if sha256((args.models/path).read_bytes())!=digest:raise ValueError('Unverified weights/config: '+path)
    for path,digest in SOURCE_BLOBS.items():
        blob=(args.models/'source'/path).read_bytes()
        if hashlib.sha1(b'blob '+str(len(blob)).encode()+b'\x00'+blob).hexdigest()!=digest:
            raise ValueError('Unverified Kronos source blob: '+path)
    sys.path.insert(0,str((args.models/'source').resolve()))
    import torch
    from model import Kronos,KronosTokenizer,KronosPredictor
    torch.set_num_threads(2);torch.manual_seed(42)
    model=Kronos.from_pretrained(str(args.models/'Kronos-mini')).eval();tokenizer=KronosTokenizer.from_pretrained(str(args.models/'Kronos-Tokenizer-2k')).eval()
    predictor=KronosPredictor(model,tokenizer,device='cpu',max_context=LOOKBACK)
    bars,manifest=collect(args.out/'archives');tasks=planned_candidates(bars)
    print(f'{len(tasks)} regime-aligned candidates',flush=True)
    scores=forecast_scores(bars,tasks,predictor)
    report={'version':VERSION,'source':'binance_usdm_futures_official_daily_archive','days':list(DAYS),'symbols':list(SYMBOLS),'archive_count':len(manifest),'candles':sum(r['bars'] for r in manifest),
            'archives':manifest,'model_hashes':EXPECTED_HASHES,'source_git_blobs':SOURCE_BLOBS,'eligible_candidates':len(scores),'finite_forecasts':sum(r['forecast'] is not None for r in scores),'forecast_floor':FORECAST_FLOOR,'base_friction':BASE.__dict__,'stress_friction':STRESS.__dict__,
            'regime_reference':outcomes(bars,choose(scores,False)),'unified_pilot':outcomes(bars,choose(scores,True)),'approved_for_trading':False,
            'limitations':['14-day feasibility sample, no model training or threshold selection; not a full validation','Binance not CoinDCX; OHLCV only, derived amount proxy; no actual spread, funding or fills','4h sampling, maximum two simultaneous equal-notional candidates, no account-sizing/Guardian replay','Kronos training data cutoff/overlap not independently verified; forecast is not a calibrated probability','A passing pilot would still require new unseen windows and exact CoinDCX prospective testing']}
    args.out.mkdir(parents=True,exist_ok=True);(args.out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:report[k] for k in ('candles','eligible_candidates','finite_forecasts','regime_reference','unified_pilot','approved_for_trading')},indent=2),flush=True)
if __name__=='__main__':main()
