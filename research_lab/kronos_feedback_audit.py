"""Predeclared extended Kronos mini audit + point-in-time daily learning replay.
Research only. No order authority, no production DB access, no holdout promotion.
The 2026 archive has already been used for other experiments; this checks a new
forecast/feedback protocol, not an independently untouched trading holdout.
"""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from .download import sha256
from .train import load_bars
from .return_labels import BASE, STRESS, label_policy
from .unified_pilot import EXPECTED_HASHES, SOURCE_BLOBS, LOOKBACK, HORIZON

VERSION='kronos-mini-feedback-audit-v1'
SYMBOLS=('BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT','BNBUSDT','ADAUSDT')
# Fixed calendar segments spaced across 2026, not selected by profitability.
STARTS=('2026-02-01','2026-05-01','2026-08-01','2026-11-01')
DAYS=10
STEP_S=6*3600
HORIZONS=(3,6,12)
SEED=42
FLOOR_BPS=0.0 # expected net must be strictly positive; no threshold search
CAP=2
CONTEXT=['ret_5m','ret_15m','ret_30m','ret_1h','ret_4h','atr','volume_ratio','btc_1h','btc_4h','side']
FORECAST=['forecast_15m','forecast_30m','forecast_60m']
FEATURES=CONTEXT+FORECAST


def utc(x):return int(pd.Timestamp(x,tz='UTC').timestamp())
def boundaries():return [(utc(x),utc(x)+DAYS*86400) for x in STARTS]

def load_verified(path):
    bars={s:b for s,b in load_bars(path) if s in SYMBOLS}
    if set(bars)!=set(SYMBOLS):raise ValueError('Missing predefined symbol')
    timestamps=bars['BTCUSDT'].ts.to_numpy()
    for s,b in bars.items():
        if not np.array_equal(timestamps,b.ts.to_numpy()) or not np.all(np.diff(timestamps)==300):raise ValueError('Unaligned or missing 5m archive data: '+s)
    return bars

def verify_model(root):
    for path,digest in EXPECTED_HASHES.items():
        if sha256((root/path).read_bytes())!=digest:raise ValueError('Kronos weights/config hash mismatch '+path)
    for path,digest in SOURCE_BLOBS.items():
        b=(root/'source'/path).read_bytes()
        if hashlib.sha1(b'blob '+str(len(b)).encode()+b'\x00'+b).hexdigest()!=digest:raise ValueError('Kronos source mismatch '+path)

def market_features(b,i):
    h=b.iloc[i-14:i+1];c=float(b.close.iloc[i]);prev=h.close.iloc[:-1].to_numpy();hi=h.high.iloc[1:].to_numpy();lo=h.low.iloc[1:].to_numpy()
    atr=float(np.maximum(hi-lo,np.maximum(abs(hi-prev),abs(lo-prev))).mean()/c)
    v=float(b.volume.iloc[i-20:i].median())
    if not 0<atr<.1 or v<=0:raise ValueError('Unusable context')
    return {'ret_5m':c/b.close.iloc[i-1]-1,'ret_15m':c/b.close.iloc[i-3]-1,'ret_30m':c/b.close.iloc[i-6]-1,'ret_1h':c/b.close.iloc[i-12]-1,'ret_4h':c/b.close.iloc[i-48]-1,'atr':atr,'volume_ratio':b.volume.iloc[i]/v}

def make_tasks(bars):
    t=bars['BTCUSDT'].ts.to_numpy();tasks=[]
    for w,(begin,end) in enumerate(boundaries()):
        for now in range(begin,end,STEP_S):
            # A candle with open timestamp `now-300` has just completed.
            i=int(np.searchsorted(t,now-300))
            if i<LOOKBACK-1 or i+HORIZON>=len(t) or t[i]!=now-300 or t[i+HORIZON]+300>=end:raise ValueError('Incomplete declared observation')
            btc=market_features(bars['BTCUSDT'],i)
            for sym in SYMBOLS:
                f=market_features(bars[sym],i);f.update(btc_1h=btc['ret_1h'],btc_4h=btc['ret_4h'])
                tasks.append({'window':w,'symbol':sym,'index':i,'decision_ts':now,'label_end':int(t[i+HORIZON]+300),**f})
    return tasks

def run_forecasts(tasks,bars,predictor):
    for start in range(0,len(tasks),24):
        chunk=tasks[start:start+24];xs=[];ts=[];ys=[]
        for r in chunk:
            i=r['index'];h=bars[r['symbol']].iloc[i-LOOKBACK+1:i+1].copy();x=pd.to_datetime(h.ts,unit='s',utc=True);xs.append(h);ts.append(x)
            ys.append(pd.Series(pd.date_range(x.iloc[-1]+pd.Timedelta(minutes=5),periods=HORIZON,freq='5min')))
        preds=predictor.predict_batch(xs,ts,ys,HORIZON,sample_count=3,verbose=False)
        for r,p in zip(chunk,preds):
            c=p.close.to_numpy(dtype=float)
            if len(c)!=HORIZON or not np.isfinite(c).all() or not (c>0).all():raise ValueError('Invalid forecast, no imputation')
            for h,name in zip(HORIZONS,FORECAST):r[name]=float(c[h]/c[0]-1)
        if start%96==0 or start+len(chunk)==len(tasks):print(f'Forecasts {start+len(chunk)}/{len(tasks)}',flush=True)
    return pd.DataFrame(tasks)

def add_outcomes(observed,bars):
    # Deliberately after forecasting: both hypothetical sides, matured on the same
    # conservative ATR 60m stop/target simulator. Actual orders aren't inferred.
    contexts=[];paired=[]
    for sym,b in bars.items():
        g=observed[observed.symbol==sym].copy();idx=g['index'].to_numpy(dtype=int)+1
        for h,name in zip(HORIZONS,FORECAST):g['actual_'+name]=b.close.to_numpy()[idx+h]/b.close.to_numpy()[idx]-1
        contexts.append(g)
        for side in (1,-1):
            z=g.copy();z['side']=side;s=np.full(len(z),side)
            base=label_policy(b,idx,s,z.atr.to_numpy(), 'atr_60',BASE);stress=label_policy(b,idx,s,z.atr.to_numpy(),'atr_60',STRESS)
            z['net_bps']=base['net']*10000;z['stress_bps']=stress['net']*10000;z['exit_state']=base['state'];z['exit_ts']=base['exit_ts']
            if not (z.exit_ts<=z.label_end).all():raise AssertionError('Outcome exceeds availability time')
            paired.append(z)
    return pd.concat(contexts,ignore_index=True),pd.concat(paired,ignore_index=True).sort_values(['decision_ts','symbol','side']).reset_index(drop=True)

def metrics(actual,pred):
    a=np.asarray(actual,dtype=float);p=np.asarray(pred,dtype=float);nonzero=(p!=0)&(a!=0)
    corr=float(np.corrcoef(a,p)[0,1]) if np.std(p)>1e-12 and np.std(a)>1e-12 else None
    return {'observations':len(a),'mae_bps':float(np.mean(abs(a-p))*10000),'bias_bps':float(np.mean(p-a)*10000),'correlation':corr,'direction_accuracy':float(np.mean(np.sign(a[nonzero])==np.sign(p[nonzero]))) if nonzero.any() else None,'direction_coverage':float(nonzero.mean())}

def forecast_metrics(obs):
    out={}
    for w in range(len(STARTS)):
        x=obs[obs.window==w];out[str(w)]={}
        for name,mom in zip(FORECAST,('ret_15m','ret_30m','ret_1h')):
            a=x['actual_'+name];out[str(w)][name]={'kronos':metrics(a,x[name]),'persistence':metrics(a,np.zeros(len(a))),'momentum':metrics(a,x[mom])}
    return out

def learner(rows,features):
    m=make_pipeline(StandardScaler(),Ridge(alpha=20.0));m.fit(rows[features],rows.net_bps);return m

def choose(rows,score):
    z=rows.assign(score=np.asarray(score,dtype=float));z=z[np.isfinite(z.score)&(z.score>FLOOR_BPS)].sort_values(['decision_ts','score','symbol','side'],ascending=[True,False,True,True]);z=z.drop_duplicates(['decision_ts','symbol']);return z.groupby('decision_ts',sort=False).head(CAP)

def stats(picked):
    n=len(picked)
    if not n:return {'trades':0,'win_rate':None,'mean_net_bps':None,'mean_stress_bps':None,'profit_factor':None,'targets':0,'stops':0,'timeouts':0,'symbols':0}
    a=picked.net_bps.to_numpy();s=picked.stress_bps.to_numpy();e=picked.exit_state.to_numpy();return {'trades':n,'win_rate':float((a>0).mean()),'mean_net_bps':float(a.mean()),'mean_stress_bps':float(s.mean()),'profit_factor':float(a[a>0].sum()/abs(a[a<0].sum())) if (a<0).any() else None,'targets':int((e==1).sum()),'stops':int((e==-1).sum()),'timeouts':int((e==2).sum()),'symbols':int(picked.symbol.nunique())}

def feedback_replay(rows):
    # Time-separated warm-up blocks 0/1; deployment-like out-of-window 2/3.
    # Fixed champion vs daily retraining on ALL expired hypothetical candidates,
    # not just winners/losers selected by its earlier policy.
    warm=rows[rows.window<2];score_rows=rows[rows.window>=2].copy();start=score_rows.decision_ts.min()
    if not (warm.label_end<start).all():raise AssertionError('Warm-up label leak')
    models={'context':CONTEXT,'kronos_context':FEATURES};fits={k:learner(warm,f) for k,f in models.items()}
    scores={k+'_frozen':fits[k].predict(score_rows[f]) for k,f in models.items()}
    for k in models:scores[k+'_adaptive']=np.full(len(score_rows),np.nan)
    retraining=[];times=score_rows.decision_ts.to_numpy();days=times//86400
    for day in np.unique(days):
        cutoff=int(day)*86400;training=rows[(rows.label_end<=cutoff)&(rows.decision_ts<cutoff)];inds=np.flatnonzero(days==day)
        if not len(training):raise ValueError('No mature feedback')
        for k,f in models.items():scores[k+'_adaptive'][inds]=learner(training,f).predict(score_rows.iloc[inds][f])
        retraining.append({'utc_day':str(pd.Timestamp(cutoff,unit='s',tz='UTC').date()),'cutoff':cutoff,'training_labels':len(training),'latest_label_end':int(training.label_end.max())})
    # Direct forecast and past-return benchmark: compare gross directional move to
    # round trip fee/slip; labels still use path-dependent exits.
    friction=(2*(BASE.fee+BASE.slip)+BASE.funding)*10000
    for k,col in [('kronos_direct','forecast_60m'),('momentum_direct','ret_1h')]:scores[k]=score_rows[col].to_numpy()*score_rows.side.to_numpy()*10000-friction
    for k,v in scores.items():score_rows[k]=v
    out={}
    for k,v in scores.items():
        out[k]={'overall':stats(choose(score_rows,v)),'score_diagnostics':metrics(score_rows.net_bps.to_numpy()/10000,v/10000),'windows':{str(w):stats(choose(score_rows[score_rows.window==w],score_rows.loc[score_rows.window==w,k])) for w in (2,3)}}
    return out,retraining,score_rows

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,default=Path('data/ml-wave2'));p.add_argument('--models',type=Path,default=Path('data/kronos'));p.add_argument('--out',type=Path,default=Path('data/kronos-audit'));args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    verify_model(args.models);bars=load_verified(args.data);tasks=make_tasks(bars);print(f'{len(tasks)} point-in-time forecasts on {len(SYMBOLS)} assets',flush=True)
    sys.path.insert(0,str((args.models/'source').resolve()));import torch
    from model import Kronos,KronosTokenizer,KronosPredictor
    torch.set_num_threads(4);torch.manual_seed(SEED)
    predictor=KronosPredictor(Kronos.from_pretrained(str(args.models/'Kronos-mini')).eval(),KronosTokenizer.from_pretrained(str(args.models/'Kronos-Tokenizer-2k')).eval(),device='cpu',max_context=LOOKBACK)
    forecasts=run_forecasts(tasks,bars,predictor);obs,rows=add_outcomes(forecasts,bars)
    replay,retraining,scored=feedback_replay(rows)
    report={'version':VERSION,'approved_for_trading':False,'source':'binance_usdm_futures_official_archive','source_manifest_sha256':sha256((args.data/'manifest.json').read_bytes()),'symbols':list(SYMBOLS),'starts':list(STARTS),'days_per_window':DAYS,'cadence_seconds':STEP_S,'forecasts':len(obs),'feedback_labels':len(rows),'evaluation_forecasts':int((obs.window>=2).sum()),'evaluation_feedback_labels':int((rows.window>=2).sum()),'model_hashes':EXPECTED_HASHES,'source_git_blobs':SOURCE_BLOBS,'forecast_metrics':forecast_metrics(obs),'feedback_replay':replay,'retraining':retraining,'limitations':['Existing 2026 archive previously used for other research; not a fresh final holdout, model pretraining overlap unverified.','Mini variant only; no fine-tuning of Kronos weights. Three-path average forecast, not a calibrated probability.','Both long/short labels are simulated counterfactuals, not independent actual orders or CoinDCX fills.','Six-hour cadence, 60m ATR exit proxy, no real spread/depth/funding/instrument constraints, leverage or account Guardian.','No threshold search; no strategy automatically selected, no claim of profitability.']}
    (args.out/'report.json').write_text(json.dumps(report,allow_nan=False,indent=2)+'\n');rows.to_csv(args.out/'feedback.csv',index=False);scored.to_csv(args.out/'scored_feedback.csv',index=False)
    print(json.dumps({'forecasts':report['forecasts'],'feedback_labels':report['feedback_labels'],'evaluation_forecasts':report['evaluation_forecasts'],'retraining_days':len(retraining),'replay':{k:v['overall'] for k,v in replay.items()}},indent=2),flush=True)
if __name__=='__main__':main()
