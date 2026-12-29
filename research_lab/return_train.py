"""Wave-2 experiment: expected NET R prediction; frozen chronological evaluation.
Run independently from production, using checked monthly Binance candle data.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import platform
import time
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import Ridge, LinearRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_squared_error, mean_absolute_error
from .download import sha256
from .train import load_bars
from .return_labels import build_rows,RETURN_FEATURES,POLICIES,BASE,STRESS,MAX_BARS

VERSION="expected-net-r-wave2-v1"
# Frozen before inspecting any 2026 candidate returns.
BOUNDS=("2026-01-01","2026-06-01","2026-07-01","2026-09-01","2026-10-01","2026-12-01")
THRESHOLDS=(0.,.025,.05,.10,.20,.30)
MIN_TRADES_PER_SELECTION=100
TRAIN_CAP=150_000
SEED=42


def unix(date):
    return int(pd.Timestamp(date,tz="UTC").timestamp())


def split(rows):
    bounds=[unix(t) for t in BOUNDS]
    parts=[]
    for j,(start,end) in enumerate(zip(bounds,bounds[1:])):
        a=rows[(rows.entry_ts>=start+(MAX_BARS*300 if j else 0))&(rows.label_end<end)].reset_index(drop=True)
        if len(a)<1000:
            raise ValueError("Insufficient data in chronological window")
        parts.append(a)
    return parts


def x(rows):
    return rows[list(RETURN_FEATURES)].to_numpy(dtype=np.float32)


def make_regressors(extended):
    m={
      "ridge":make_pipeline(StandardScaler(),Ridge(alpha=20)),
      "random_forest":RandomForestRegressor(n_estimators=48,max_depth=8,min_samples_leaf=75,
                              max_features=.6,random_state=SEED,n_jobs=6),
      "hist_gradient_boosting":HistGradientBoostingRegressor(max_iter=100,max_leaf_nodes=15,min_samples_leaf=100,
                                            l2_regularization=10,random_state=SEED),
    }
    if extended:
        import xgboost,lightgbm
        m["xgboost"]=xgboost.XGBRegressor(n_estimators=100,max_depth=4,learning_rate=.045,
                           subsample=.8,colsample_bytree=.8,n_jobs=6,random_state=SEED,verbosity=0)
        m["lightgbm"]=lightgbm.LGBMRegressor(n_estimators=100,num_leaves=15,learning_rate=.045,
                          min_child_samples=100,n_jobs=6,random_state=SEED,verbosity=-1)
    return m


def calibrate(model,xc,yc):
    p=model.predict(xc)
    affine=LinearRegression().fit(p.reshape(-1,1),yc)
    # Negative or unstable relationships are not rewarded with an inverted strategy.
    slope=float(np.clip(affine.coef_[0],0,2))
    offset=float(yc.mean()-slope*p.mean())
    return slope,offset


def pred(model,cal,xx):
    return model.predict(xx)*cal[0]+cal[1]


def pick(rows,score,threshold,policy,baseline=False):
    """At most two distinct symbols; use only point-in-time score and timestamps.
    Reserve maximum horizon known at entry, not future outcome or realized exit.
    """
    p=np.asarray(score,dtype=float)
    mask=np.isfinite(p)&(p>=threshold)
    if baseline:
        mask &= rows.strategy_baseline.to_numpy()>0
    idx=np.flatnonzero(mask)
    if not len(idx):return rows.iloc[:0]
    times=rows.entry_ts.to_numpy()
    syms=rows.symbol.to_numpy()
    sides=rows.side.to_numpy()
    order=idx[np.lexsort((sides[idx],syms[idx],-p[idx],times[idx]))]
    held={}
    chosen=[]
    bars={"v2_proxy":18,"atr_60":12,"atr_180":36}[policy]
    for i in order:
        t=int(times[i]);s=syms[i]
        held={k:v for k,v in held.items() if v>=t}
        if len(held)>=2 or s in held:continue
        held[s]=t+bars*300
        chosen.append(i)
    return rows.iloc[chosen]


def block_lower(picked,policy,seed=SEED,bootstrap=600):
    """Day-grouped moving 7-day block bootstrap; descriptive uncertainty only.
    Retains cross-symbol/day clustering and includes no-trade days.
    """
    if len(picked)<20:return None
    day=(picked.entry_ts//86400).astype(int)
    daily=pd.DataFrame({"d":day,"r":picked[policy+"_stress_r"],"n":1}).groupby("d").sum()
    daily=daily.reindex(range(int(day.min()),int(day.max())+1),fill_value=0)
    n=len(daily)
    if n<14:return None
    vals=daily[["r","n"]].to_numpy()
    rng=np.random.default_rng(seed)
    starts=rng.integers(0,n,size=(bootstrap,int(np.ceil(n/7))))
    indices=((starts[:,:,None]+np.arange(7))%n).reshape(bootstrap,-1)[:,:n]
    agg=vals[indices].sum(axis=1)
    means=agg[:,0]/np.maximum(agg[:,1],1)
    return float(np.quantile(means,.025))


def stats(picked,policy,ci=False):
    if picked.empty:return {"trades":0}
    net=picked[policy+"_net"].to_numpy();r=picked[policy+"_r"].to_numpy()
    sn=picked[policy+"_stress_net"].to_numpy();sr=picked[policy+"_stress_r"].to_numpy()
    # Closed-outcome cumulative R drawdown: a diagnostic, not portfolio equity.
    ordered=picked.sort_values([policy+"_exit_ts","symbol"])[policy+"_r"].to_numpy()
    equity=np.r_[0,ordered.cumsum()]
    dd=np.maximum.accumulate(equity)-equity
    gains=r[r>0];losses=r[r<0]
    counts=picked.symbol.value_counts()
    state=picked[policy+"_state"]
    out={"trades":len(picked),"symbols":len(counts),"largest_symbol_fraction":float(counts.iloc[0]/len(picked)),
         "mean_r":float(r.mean()),"mean_stress_r":float(sr.mean()),
         "mean_net_bps":float(net.mean()*10000),"mean_stress_bps":float(sn.mean()*10000),
         "win_rate":float((net>0).mean()),"profit_factor_r":float(gains.sum()/abs(losses.sum())) if len(losses) else None,
         "total_r":float(r.sum()),"max_closed_r_drawdown":float(dd.max()),
         "target_rate":float((state==1).mean()),"stop_rate":float((state==-1).mean()),"time_rate":float((state==2).mean())}
    if ci:out["stress_r_block_lower_95"]=block_lower(picked,policy)
    return out


def eligible(s,baseline):
    return (s["trades"]>=MIN_TRADES_PER_SELECTION and s["symbols"]>=4 and s["largest_symbol_fraction"]<=.40
            and s["mean_r"]>max(0,baseline["mean_r"]) and s["mean_stress_r"]>0
            and s["stress_r_block_lower_95"] is not None and s["stress_r_block_lower_95"]>0)


def prediction_metrics(y,p,prior):
    # Convert BEFORE measuring variation: float32 accumulation can report a
    # spurious standard deviation for an exactly constant prediction.
    y,p=np.asarray(y,dtype=np.float64),np.asarray(p,dtype=np.float64)
    pearson=None
    if np.ptp(p)>1e-12 and np.ptp(y)>1e-12:
        value=float(np.corrcoef(y,p)[0,1])
        if np.isfinite(value):
            pearson=value
    return {"samples":len(y),"mean_outcome_r":float(np.mean(y)),"mean_predicted_r":float(np.mean(p)),
            "rmse":float(np.sqrt(mean_squared_error(y,p))),
            "constant_rmse":float(np.sqrt(np.mean((y-prior)**2))),
            "mae":float(mean_absolute_error(y,p)),"pearson":pearson}


def run(data,output,extended=True):
    start=time.monotonic()
    output.mkdir(parents=True,exist_ok=True)
    for name in ("report.json","research_model.joblib","selection_checkpoint.json"):
        (output/name).unlink(missing_ok=True)
    manifest=json.loads((data/"manifest.json").read_text())
    expected=["2026-"+str(i).zfill(2) for i in range(1,12)]
    if manifest["requested_months"]!=expected:
        raise ValueError("Wave-2 experiment requires the frozen Jan–Nov 2026 data window")
    chunks=[];counts={}
    for symbol,b in load_bars(data):
        r=build_rows(b,symbol)
        counts[symbol]={"candles":len(b),"candidates":len(r)}
        print(symbol,counts[symbol],flush=True)
        if len(r):chunks.append(r)
    rows=pd.concat(chunks,ignore_index=True).sort_values(["entry_ts","symbol","side"]).reset_index(drop=True)
    del chunks
    if not np.isfinite(x(rows)).all():
        raise ValueError("Nonfinite features")
    fit,cal,a,b,test=split(rows)
    print("Split counts",*[len(p) for p in (fit,cal,a,b,test)],flush=True)
    rng=np.random.default_rng(SEED)
    idx=np.sort(rng.choice(len(fit),size=min(TRAIN_CAP,len(fit)),replace=False))
    train=fit.iloc[idx]
    xf,xc,xa,xb=(x(p) for p in (train,cal,a,b))
    bs=[stats(pick(s,np.ones(len(s)),0,"v2_proxy",True),"v2_proxy",True) for s in (a,b)]
    print("Selection unfiltered V2 baseline",bs,flush=True)
    reports={};best=None;best_obj=None
    for policy in POLICIES:
        target=policy+"_r"
        # Squared-loss target is expected net R; wins alone do not drive learning.
        yf=train[target].to_numpy();yc=cal[target].to_numpy()
        reports[policy]={"unfiltered_selection":[stats(pick(s,np.ones(len(s)),0,policy,True),policy,True) for s in (a,b)],"models":{}}
        for name,model in make_regressors(extended).items():
            print("Fitting",policy,name,flush=True)
            model.fit(xf,yf)
            cc=calibrate(model,xc,yc)
            pa,pb=pred(model,cc,xa),pred(model,cc,xb)
            metrics={"calibration":{"slope":cc[0],"offset":cc[1]},
                     "selection_prediction":[prediction_metrics(s[target].to_numpy(),q,float(yf.mean())) for s,q in ((a,pa),(b,pb))],
                     "thresholds":{}}
            for t in THRESHOLDS:
                pick_a,pick_b=pick(a,pa,t,policy),pick(b,pb,t,policy)
                sa,sb=stats(pick_a,policy),stats(pick_b,policy)
                # Compute bootstrap only for preliminary profitable candidates.
                if all(z["trades"]>=MIN_TRADES_PER_SELECTION and z.get("mean_stress_r",-1)>0 for z in (sa,sb)):
                    sa,sb=stats(pick_a,policy,True),stats(pick_b,policy,True)
                passes=eligible(sa,bs[0]) and eligible(sb,bs[1]) if "stress_r_block_lower_95" in sa and "stress_r_block_lower_95" in sb else False
                metrics["thresholds"][str(t)]={"selection_a":sa,"selection_b":sb,"passes":passes}
                if passes:
                    rank=(min(sa["stress_r_block_lower_95"],sb["stress_r_block_lower_95"]),sa["trades"]+sb["trades"])
                    if best is None or rank>best[0]:
                        best=(rank,policy,name,t)
                        best_obj=(model,cc)
            reports[policy]["models"][name]=metrics
            tmp=output/"selection_checkpoint.tmp"
            tmp.write_text(json.dumps(reports,indent=2,allow_nan=False)+"\n")
            tmp.replace(output/"selection_checkpoint.json")
    # Freeze selection before calculating ANY final holdout outcomes.
    baseline=stats(pick(test,np.ones(len(test)),0,"v2_proxy",True),"v2_proxy",True)
    result={"version":VERSION,"source_manifest_sha256":sha256((data/"manifest.json").read_bytes()),
        "input":counts,"candidate_rows":len(rows),"train_fit_rows":len(train),"split_bounds_utc":list(BOUNDS),
        "splits":[{"window":n,"rows":len(s),"first":int(s.entry_ts.min()),"last":int(s.entry_ts.max()),"max_label_end":int(s.label_end.max())} for n,s in zip(("train","calibration","selection_a","selection_b","final_holdout"),(fit,cal,a,b,test))],
        "feature_names":list(RETURN_FEATURES),"base_friction":BASE.__dict__,"stress_friction":STRESS.__dict__,
        "selection_gate":{"min_trades_each":MIN_TRADES_PER_SELECTION,"min_symbols":4,"max_symbol_fraction":.4,
          "requires":"positive net R vs V2 baseline and positive cost-stress 95% lower bound in both disjoint selection windows"},
        "thresholds":list(THRESHOLDS),"v2_baseline_selection":bs,"experiments":reports,"v2_baseline_holdout":baseline,
        "selected":None,"approved_for_trading":False,"limits":[
        "12 preselected liquid USD-M futures symbols; no survivorship-free universe or historical CoinDCX execution.",
        "OHLCV-only V2 proxy and ATR alternatives, no live scanner, book, historical exchange constraints, exact funding or liquidation.",
        "Risk units are modeled initial stop+costs, not guaranteed losses or actual account returns; no leverage or INR equity simulation.",
        "Selection thresholds compare model-dependent equal-risk candidate proxy returns, not actual trading P&L.",
        "7-day block bootstrap is descriptive, not proof of future profitability and does not fully correct multiple testing.",
        "Final holdout must not be reused for selecting revised policies."
        ],"versions":{"python":platform.python_version(),"numpy":np.__version__,"pandas":pd.__version__,"sklearn":sklearn.__version__}}
    if extended:
        import xgboost,lightgbm
        result["versions"].update(xgboost=xgboost.__version__,lightgbm=lightgbm.__version__)
    if best:
        _,policy,name,t=best
        model,cc=best_obj
        p=pred(model,cc,x(test))
        chosen=pick(test,p,t,policy)
        s=stats(chosen,policy,True)
        passed=eligible(s,baseline) if "stress_r_block_lower_95" in s else False
        result["selected"]={"policy":policy,"model":name,"threshold":t,"holdout":s,
                            "holdout_gate_passed":passed,"holdout_prediction":prediction_metrics(test[policy+"_r"].to_numpy(),p,float(train[policy+"_r"].mean())),
                            "by_symbol":{k:stats(v,policy) for k,v in chosen.groupby("symbol")}}
        joblib.dump({"version":VERSION,"features":RETURN_FEATURES,"model":model,"calibration":cc,
                     "policy":policy,"threshold":t,"research_only":True,"source_manifest_sha256":result["source_manifest_sha256"]},
                    output/"research_model.joblib")
    else:
        result["decision"]="Abstain: no candidate passed both predeclared selection windows."
    result["elapsed_seconds"]=round(time.monotonic()-start,2)
    (output/"report.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:result[k] for k in ("candidate_rows","train_fit_rows","v2_baseline_selection","v2_baseline_holdout","selected","elapsed_seconds")},indent=2),flush=True)
    return result


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--data",type=Path,required=True);a.add_argument("--out",type=Path,required=True)
    a.add_argument("--without-extended",action="store_true")
    q=a.parse_args()
    run(q.data,q.out,not q.without_extended)

if __name__=="__main__":
    main()
