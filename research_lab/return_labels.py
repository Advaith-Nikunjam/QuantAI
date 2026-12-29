"""Wave-2 candidate labels with OHLCV-only V2 and volatility-aware exit proxies.

No trading code imports this module. Comparisons use assumed costs and risk units;
they do not reproduce venue liquidation, orderbook, allocation, or account P&L.
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd
from .examples import features_and_votes, STRATEGIES, FEATURES

POLICIES=("v2_proxy","atr_60","atr_180")
EXTRA_FEATURES=("close_vs_prior_max","close_vs_prior_min","volatility_change",
                "range_overlap","body_rejection","trend_1h","trend_4h",
                "double_top_proximity","double_bottom_proximity",
                "signed_volume_pressure","utc_weekend")
RETURN_FEATURES=tuple(f for f in FEATURES if f not in ("strategy_baseline","strategy_trend","strategy_momentum","strategy_reversion","strategy_ensemble"))+tuple("strategy_"+s for s in STRATEGIES)+EXTRA_FEATURES
MAX_BARS=36

@dataclass(frozen=True)
class Friction:
    fee:float=.00059
    slip:float=.0007
    funding:float=.0001
    def __post_init__(self):
        if not (0<=self.fee<.02 and 0<=self.slip<.05 and 0<=self.funding<.05):
            raise ValueError("Invalid cost assumptions")

BASE=Friction()
STRESS=Friction(fee=BASE.fee*1.5,slip=BASE.slip*2,funding=BASE.funding*2)


def policy_levels(policy,atr):
    if policy=="v2_proxy":
        return np.full_like(atr,.008,dtype=float),np.full_like(atr,.018,dtype=float),18
    if policy=="atr_60":
        stop=np.clip(2.5*atr,.006,.025)
        return stop,stop*2.2,12
    if policy=="atr_180":
        stop=np.clip(3*atr,.008,.03)
        return stop,stop*2.2,36
    raise ValueError("Unknown exit policy")


def label_policy(b,indices,side,atr,policy,cost):
    """Following completed close as entry; stop first on same candle.
    v2_proxy mirrors protective target/stop + trailing and 30–90m adaptive
    horizon for contiguous observations; costs are conservative assumptions.
    Alternative ATR paths have fixed horizons and static target/stop.
    """
    i=np.asarray(indices,dtype=np.int64);s=np.asarray(side,dtype=float)
    if np.any((s!=1)&(s!=-1)):
        raise ValueError("Side must be +1 or -1")
    ts,o,h,l,c=(b[k].to_numpy() for k in ("ts","open","high","low","close"))
    sf,tf,maxbars=policy_levels(policy,np.asarray(atr,dtype=float))
    if np.any(i+maxbars>=len(b)):
        raise ValueError("Incomplete forward label window")
    entry=c[i]*(1+s*cost.slip)
    stop=entry*(1-s*sf)
    target=entry*(1+s*tf)
    peak=entry.copy()
    # Modeled initial stop loss plus round-trip costs (not a guarantee).
    unit=sf+2*(cost.fee+cost.slip)+cost.funding
    state=np.zeros(len(i),dtype=np.int8)
    end=np.zeros(len(i),dtype=np.int64)
    net=np.zeros(len(i),dtype=float)
    for step in range(1,maxbars+1):
        j=i+step
        active=state==0
        if not active.any():break
        hit_sl=np.where(s>0,l[j]<=stop,h[j]>=stop)
        hit_tp=np.where(s>0,h[j]>=target,l[j]<=target)&~hit_sl
        # Absolute adverse modeled funding per crossing; never reward holding.
        funding=((ts[j]+300)//28800-(ts[i]+300)//28800)*cost.funding
        mark=c[j]*(1-s*cost.slip)
        mark_net=s*(mark-entry)/entry-cost.fee*(1+mark/entry)-funding
        if policy=="v2_proxy":
            progress=s*(c[j]-entry)/np.abs(target-entry)
            aligned=s*(c[j]-c[j-2])>0
            timed=(step==maxbars)|((step>=6)&~((progress>=.25)&(mark_net>0)&aligned))
        else:
            timed=(step==maxbars)
        closing=active&(hit_sl|hit_tp|timed)
        raw_sl=np.where(s>0,np.minimum(np.minimum(c[j],stop),o[j]),np.maximum(np.maximum(c[j],stop),o[j]))
        raw_tp=np.where(s>0,np.minimum(c[j],target),np.maximum(c[j],target))
        raw=np.where(hit_sl,raw_sl,np.where(hit_tp,raw_tp,c[j]))
        px=raw*(1-s*cost.slip)
        ret=s*(px-entry)/entry-cost.fee*(1+px/entry)-funding
        state[closing]=np.where(hit_sl,-1,np.where(hit_tp,1,2))[closing]
        net[closing]=ret[closing]
        end[closing]=ts[j][closing]+300
        if policy=="v2_proxy":
            remaining=state==0
            peak=np.where(remaining,np.where(s>0,np.maximum(peak,c[j]),np.minimum(peak,c[j])),peak)
            distance=np.where(s*(peak-entry)/np.abs(target-entry)>=.8,.0025,.005)
            next_stop=np.where(s>0,np.maximum(stop,peak*(1-distance)),np.minimum(stop,peak*(1+distance)))
            trail=(s*(peak-entry)/entry>.008)&remaining
            stop=np.where(trail,next_stop,stop)
    if np.any(state==0):raise AssertionError("Unclosed outcome")
    return {"net":net,"r":net/unit,"state":state,"exit_ts":end,"risk_unit":unit}


def extended_features(b,f):
    c,h,l,v=(b[k].astype(float) for k in ("close","high","low","volume"))
    p=c.shift(1)
    # Causal range comparisons, not claims of fully recognized named patterns.
    hi=h.shift(1).rolling(20).max();lo=l.shift(1).rolling(20).min()
    old_hi=h.shift(21).rolling(20).max();old_lo=l.shift(21).rolling(20).min()
    width=(hi-lo).replace(0,np.nan)
    f["close_vs_prior_max"]=c/hi-1
    f["close_vs_prior_min"]=c/lo-1
    f["volatility_change"]=f.atr/f.atr.shift(24).replace(0,np.nan)
    f["range_overlap"]=(np.minimum(hi,old_hi)-np.maximum(lo,old_lo)).clip(lower=0)/width
    f["body_rejection"]=f.upper_wick-f.lower_wick
    f["trend_1h"]=c/c.shift(12)-1
    f["trend_4h"]=c/c.shift(48)-1
    f["double_top_proximity"]=(hi/old_hi-1).abs()
    f["double_bottom_proximity"]=(lo/old_lo-1).abs()
    signed=np.sign(c-p)*v
    f["signed_volume_pressure"]=signed.rolling(12).sum()/v.rolling(12).sum().replace(0,np.nan)
    f["utc_weekend"]=(pd.to_datetime(b.ts,unit="s",utc=True).dt.dayofweek>=5).astype(float)
    return f


def segment_rows(b,symbol):
    if len(b)<100+1+MAX_BARS:
        return pd.DataFrame()
    f,votes,strength=features_and_votes(b)
    f=extended_features(b,f)
    # Require 100 completed contiguous bars. Reset features across any gap.
    f.iloc[:99]=np.nan
    complete=np.isfinite(f.to_numpy()).all(axis=1)
    chunks=[]
    values=votes.to_numpy()
    strengths=strength.to_numpy()
    for side in (1,-1):
        matches=values==side
        ix=np.flatnonzero(complete&matches.any(axis=1))
        ix=ix[ix+1+MAX_BARS<len(b)]
        if not len(ix):continue
        i=ix+1;sg=np.full(len(i),side)
        rows=f.iloc[ix].reset_index(drop=True).copy()
        rows["symbol"]=symbol;rows["side"]=sg
        rows["entry_ts"]=b.ts.to_numpy()[i]+300
        rows["signal_ts"]=b.ts.to_numpy()[ix]+300
        rows["label_end"]=rows.entry_ts+MAX_BARS*300
        rows["strength"]=np.max(np.where(matches[ix],strengths[ix],0),axis=1)
        rows["agreement"]=matches[ix].sum(axis=1)
        rows["entry_move"]=b.close.to_numpy()[i]/b.close.to_numpy()[ix]-1
        phase=rows.entry_ts%86400/86400*2*np.pi
        rows["hour_sin"],rows["hour_cos"]=np.sin(phase),np.cos(phase)
        for k,name in enumerate(STRATEGIES):
            rows["strategy_"+name]=matches[ix,k].astype(float)
        # Fixed columns per policy avoid duplicating candidate feature rows.
        for name in POLICIES:
            base=label_policy(b,i,sg,rows.atr.to_numpy(),name,BASE)
            stress=label_policy(b,i,sg,rows.atr.to_numpy(),name,STRESS)
            for k in ("net","r","state","exit_ts","risk_unit"):
                rows[name+"_"+k]=base[k]
            rows[name+"_stress_net"]=stress["net"]
            # Same base risk denominator for identical notional at higher costs.
            rows[name+"_stress_r"]=stress["net"]/base["risk_unit"]
            rows[name+"_stress_exit_ts"]=stress["exit_ts"]
        chunks.append(rows)
    return pd.concat(chunks,ignore_index=True) if chunks else pd.DataFrame()


def build_rows(bars,symbol):
    if bars.ts.duplicated().any() or not bars.ts.is_monotonic_increasing:
        raise ValueError("Unordered or duplicate bars")
    chunks=[]
    for _,segment in bars.groupby((bars.ts.diff()!=300).cumsum(),sort=False):
        r=segment_rows(segment.reset_index(drop=True),symbol)
        if len(r):chunks.append(r)
    return pd.concat(chunks,ignore_index=True) if chunks else pd.DataFrame()
