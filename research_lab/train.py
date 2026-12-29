"""Train and evaluate isolated candidate-quality models on chronological splits.
No real orders, model promotion, account state, or Azure dependency.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import platform
import time
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import brier_score_loss, roc_auc_score, log_loss

from .download import SCHEMA, sha256
from .examples import Costs, FEATURES, VERSION, build_examples


def load_bars(path):
    manifest = json.loads((path/"manifest.json").read_text())
    if manifest.get("source")!="binance_usdm_futures_official_archive" or manifest.get("interval_seconds")!=300:
        raise ValueError("Unsupported research dataset provenance")
    for symbol, info in manifest["files"].items():
        f=path/info["file"]
        if f.resolve().parent!=path.resolve() or sha256(f.read_bytes())!=info["sha256"]:
            raise ValueError("Data file path or hash mismatch")
        b=pd.read_csv(f)
        if list(b.columns)!=SCHEMA or len(b)!=info["rows"] or not np.isfinite(b.to_numpy()).all():
            raise ValueError("Research data schema/row count mismatch")
        if not ((b.ts%300==0)&(b.ts>0)&(b.low>0)&(b.low<=b[["open","close"]].min(axis=1))&
                (b.high>=b[["open","close"]].max(axis=1))&(b.volume>=0)).all():
            raise ValueError("Invalid OHLCV")
        yield symbol,b


def split_chronological(rows):
    """One global clock for every asset, with purged full label horizon and embargo.
    Fit, probability calibration, policy selection, and untouched final test separate.
    """
    t=np.sort(rows.entry_ts.unique())
    if len(t)<200:
        raise ValueError("Too few distinct entry timestamps")
    cut=[int(t[int(len(t)*fraction)]) for fraction in (.55,.70,.85)]
    parts=[
        rows[rows.label_end<cut[0]],
        rows[(rows.entry_ts>=cut[0]+1800)&(rows.label_end<cut[1])],
        rows[(rows.entry_ts>=cut[1]+1800)&(rows.label_end<cut[2])],
        rows[rows.entry_ts>=cut[2]+1800],
    ]
    if any(len(p)<100 or p.profitable.nunique()<2 for p in parts):
        raise ValueError("Insufficient purged samples or class diversity in split")
    return [p.reset_index(drop=True) for p in parts],cut


def x(rows):
    return rows[list(FEATURES)].to_numpy(dtype=float)


def logit(p):
    p=np.clip(p,1e-6,1-1e-6)
    return np.log(p/(1-p)).reshape(-1,1)


def predict(model,calibrator,rows):
    return calibrator.predict_proba(logit(model.predict_proba(x(rows))[:,1]))[:,1]


def nonoverlap(rows,p,threshold):
    """Independent candidate-level proxy: at most two simultaneous symbols and one
    candidate per symbol. Rank by model score, with deterministic ties. No sizing,
    book, venue minimum, liquidation, or portfolio-equity assumptions.
    """
    eligible=rows.copy()
    eligible["probability"]=p
    eligible=eligible[eligible.probability>=threshold].sort_values(
        ["entry_ts","probability","symbol","strategy"],ascending=[True,False,True,True])
    held={}
    selected=[]
    for r in eligible.itertuples():
        # Conservatively reserve the full 30m outcome window for normal and stress.
        held={k:v for k,v in held.items() if v>=r.entry_ts}
        if r.symbol in held or len(held)>=2:
            continue
        held[r.symbol]=r.label_end
        selected.append(r.Index)
    return eligible.loc[selected]


def outcome_summary(selected):
    n=len(selected)
    if not n:
        return {"trades":0,"win_rate":None,"mean_net_bps":None,"mean_stress_bps":None,
                "profit_factor":None,"target_rate":None,"stop_rate":None,"time_exit_rate":None,
                "mean_win_bps":None,"mean_loss_bps":None}
    r=selected.net_return.to_numpy()
    gains=r[r>0];losses=r[r<0]
    # Units are per equal notional, never compounded account returns.
    return {"trades":n,"win_rate":float((r>0).mean()),
            "mean_net_bps":float(r.mean()*10000),"mean_stress_bps":float(selected.stress_return.mean()*10000),
            "profit_factor":float(gains.sum()/abs(losses.sum())) if len(losses) else None,
            "target_rate":float((selected.exit_state==1).mean()),"stop_rate":float((selected.exit_state==-1).mean()),
            "time_exit_rate":float((selected.exit_state==2).mean()),
            "mean_win_bps":float(gains.mean()*10000) if len(gains) else None,
            "mean_loss_bps":float(losses.mean()*10000) if len(losses) else None}


def classifier_metrics(rows,p,prior):
    y=rows.profitable.to_numpy()
    return {"samples":len(y),"positive_fraction":float(y.mean()),"brier":float(brier_score_loss(y,p)),
            "constant_brier":float(brier_score_loss(y,np.full(len(y),prior))),
            "roc_auc":float(roc_auc_score(y,p)),"log_loss":float(log_loss(y,p)),
            "accuracy_at_50":float(((p>=.5)==y).mean())}


def models(extended=False):
    output={
        "logistic":make_pipeline(StandardScaler(),LogisticRegression(max_iter=300,random_state=42)),
        "random_forest":RandomForestClassifier(n_estimators=80,max_depth=9,min_samples_leaf=40,
                                               max_features="sqrt",random_state=42,n_jobs=2),
        "hist_gradient_boosting":HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,
                                            min_samples_leaf=60,l2_regularization=2,random_state=42),
    }
    if extended:
        import xgboost
        import lightgbm
        output["xgboost"]=xgboost.XGBClassifier(n_estimators=120,max_depth=4,learning_rate=.05,
                           subsample=.8,colsample_bytree=.8,n_jobs=2,random_state=42,eval_metric="logloss")
        output["lightgbm"]=lightgbm.LGBMClassifier(n_estimators=120,num_leaves=15,learning_rate=.05,
                           min_child_samples=60,n_jobs=2,random_state=42,verbosity=-1)
    return output


def iso(t):
    return pd.Timestamp(t,unit="s",tz="UTC").isoformat()


def train(data_dir,output,extended=False):
    start=time.monotonic()
    costs=Costs()
    output.mkdir(parents=True,exist_ok=True)
    # No stale artifacts may accidentally be mistaken for this run.
    for name in ("report.json","research_model.joblib"):
        (output/name).unlink(missing_ok=True)
    blocks=[]
    for symbol,b in load_bars(data_dir):
        block=build_examples(b,symbol,costs)
        print(f"{symbol}: {len(b)} candles, {len(block)} candidate outcomes",flush=True)
        if len(block):
            blocks.append(block)
    if not blocks:
        raise ValueError("No candidate outcomes")
    rows=pd.concat(blocks,ignore_index=True).sort_values(["entry_ts","symbol","strategy"]).reset_index(drop=True)
    if not np.isfinite(x(rows)).all():
        raise ValueError("Nonfinite feature matrix")
    (fit,cal,choose,test),cut=split_chronological(rows)
    print(f"Fit / calibration / selection / holdout: {len(fit)} / {len(cal)} / {len(choose)} / {len(test)}",flush=True)
    prior=float(fit.profitable.mean())
    thresholds=(.45,.50,.55,.60,.65,.70,.75,.80)
    base_choose=choose[choose.strategy=="baseline"].reset_index(drop=True)
    base_stats=outcome_summary(nonoverlap(base_choose,np.ones(len(base_choose)),0))
    experiments={}
    best=None
    fitted={}
    for name,model in models(extended).items():
        print("Training",name,flush=True)
        model.fit(x(fit),fit.profitable)
        calibrator=LogisticRegression(random_state=42)
        calibrator.fit(logit(model.predict_proba(x(cal))[:,1]),cal.profitable)
        p=predict(model,calibrator,choose)
        tests={}
        for t in thresholds:
            stats=outcome_summary(nonoverlap(choose,p,t))
            tests[str(t)]=stats
            # Predeclared selection rule: enough nonoverlapping observations,
            # positive base+stress expectancy, and better base expectancy than
            # the unfiltered baseline (if available) on validation only.
            if (stats["trades"]>=100 and stats["mean_net_bps"]>0 and stats["mean_stress_bps"]>0
                and (base_stats["mean_net_bps"] is None or stats["mean_net_bps"]>base_stats["mean_net_bps"])):
                # Rank by stress expectancy to prefer robustness, not win rate.
                score=(stats["mean_stress_bps"],stats["trades"])
                if best is None or score>best[0]:
                    best=(score,name,t)
        experiments[name]={"selection_classifier":classifier_metrics(choose,p,prior),"thresholds":tests}
        fitted[name]=(model,calibrator)
    # Model + threshold frozen before any holdout prediction.
    baseline=test[test.strategy=="baseline"].reset_index(drop=True)
    baseline_test=outcome_summary(nonoverlap(baseline,np.ones(len(baseline)),0))
    result={"version":VERSION,"source_manifest_sha256":sha256((data_dir/"manifest.json").read_bytes()),
            "costs":costs.json(),"features":list(FEATURES),"sample_count":len(rows),
            "splits":{n:{"samples":len(p),"first_entry":iso(p.entry_ts.min()),"last_entry":iso(p.entry_ts.max()),
                          "last_label_end":iso(p.label_end.max())} for n,p in zip(("train","calibration","selection","holdout"),(fit,cal,choose,test))},
            "cutoffs":[iso(t) for t in cut],"selection_baseline":base_stats,"holdout_baseline":baseline_test,
            "experiments":experiments,"selected":None,"approved_for_trading":False,
            "limits":["Binance OHLCV only; no CoinDCX execution validation.",
                      "Fixed 30m exit proxy; not adaptive v2/near-target trailing, live scanner or portfolio replay.",
                      "No historical book, actual funding, exact fees, leverage, liquidation or exchange minimums.",
                      "Candidate labels overlap and models may see correlated symbols; policy counts restrict overlapping entries.",
                      "No account-equity returns, no real-money or deployment approval. Final holdout cannot be reused for tuning."],
            "versions":{"python":platform.python_version(),"numpy":np.__version__,"pandas":pd.__version__,"sklearn":sklearn.__version__}}
    if best is not None:
        _,name,t=best
        model,calibrator=fitted[name]
        p=predict(model,calibrator,test)
        picked=nonoverlap(test,p,t)
        stats=outcome_summary(picked)
        passed=(stats["trades"]>=100 and stats["mean_net_bps"]>0 and stats["mean_stress_bps"]>0
                and (baseline_test["mean_net_bps"] is None or stats["mean_net_bps"]>baseline_test["mean_net_bps"]))
        result["selected"]={"model":name,"threshold":t,"holdout_classifier":classifier_metrics(test,p,prior),
                            "holdout_policy":stats,"retrospective_gate_passed":bool(passed),
                            "by_symbol":{s:outcome_summary(group) for s,group in picked.groupby("symbol")},
                            "by_strategy":{s:outcome_summary(group) for s,group in picked.groupby("strategy")}}
        joblib.dump({"version":VERSION,"features":FEATURES,"model":model,"calibrator":calibrator,
                     "threshold":t,"research_only":True,"source_manifest_sha256":result["source_manifest_sha256"]},
                    output/"research_model.joblib")
    else:
        result["selection_decision"]="Abstain: no model/threshold met the predeclared validation gate."
    result["elapsed_seconds"]=round(time.monotonic()-start,2)
    serialized=json.dumps(result,indent=2,allow_nan=False)+"\n"
    (output/"report.json").write_text(serialized)
    print(json.dumps({k:result[k] for k in ("sample_count","splits","selection_baseline","holdout_baseline","selected","elapsed_seconds")},indent=2),flush=True)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--extended",action="store_true",help="Also compare XGBoost/LightGBM (optional dependencies)")
    a=parser.parse_args()
    train(a.data,a.out,a.extended)


if __name__=="__main__":
    main()
