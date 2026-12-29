"""Point-in-time candidate labels with a fixed 30m OHLCV-only exit proxy.
Research features and labels never interact with the production database.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd

STRATEGIES = ("baseline","trend","momentum","reversion","ensemble")
FEATURES = ("side","strength","agreement","trend","momentum","deviation","atr",
            "volume_ratio","breakout","range_position","range_width","range_compression",
            "ret_1","ret_12","ret_24","rsi","macd","macd_change","body","upper_wick",
            "lower_wick","entry_move","hour_sin","hour_cos","strategy_baseline",
            "strategy_trend","strategy_momentum","strategy_reversion","strategy_ensemble")
VERSION = "candidate-outcomes-v1-fixed30m"


@dataclass(frozen=True)
class Costs:
    fee: float = .00059       # assumed each way; not a historical fee record
    slip: float = .0007       # assumed each way
    funding: float = .0001    # adverse charge at each modeled 8h boundary
    stop: float = .008
    target: float = .018
    horizon: int = 6

    def __post_init__(self):
        if not (0 <= self.fee < .02 and 0 <= self.slip < .05 and 0 <= self.funding < .05
                and 0 < self.stop < .2 and 0 < self.target < .2 and self.horizon==6):
            raise ValueError("Invalid cost settings")

    def json(self):
        return asdict(self)


def sign(x):
    return np.sign(x).astype(float)


def features_and_votes(b):
    # Each row is the signal candle, based on itself and the preceding completed bars.
    c,h,l,o,v = (b[k].astype(float) for k in ["close","high","low","open","volume"])
    p = c.shift(1)
    hi,lo = h.shift(1).rolling(20).max(),l.shift(1).rolling(20).min()
    slow,fast = c.rolling(25).mean(),c.rolling(8).mean()
    tr = pd.concat([h-l,(h-p).abs(),(l-p).abs()],axis=1).max(axis=1)
    # Production features use 14 true ranges ending at the signal candle.
    atr = tr.rolling(14).mean()
    vr = v.shift(1).rolling(20).median()
    width = (hi-lo)/c
    body = (c-o)/c
    delta = c.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rsi = (gain/(gain+loss).replace(0,np.nan)).fillna(.5)
    macd = (c.ewm(span=12,adjust=False,min_periods=12).mean()-c.ewm(span=26,adjust=False,min_periods=26).mean())/c
    f = pd.DataFrame({
        "trend":fast/slow-1,"momentum":c/c.shift(6)-1,"deviation":c/slow-1,
        "atr":atr/c,"volume_ratio":(v/vr.replace(0,np.nan)).fillna(0).clip(0,100),
        "breakout":np.where(c>hi,(c-hi)/c,np.where(c<lo,(c-lo)/c,0)),
        "range_position":((c-lo)/(hi-lo).replace(0,np.nan)).fillna(.5),
        "range_width":width,"range_compression":width/width.shift(20).replace(0,np.nan),
        "ret_1":c/p-1,"ret_12":c/c.shift(12)-1,"ret_24":c/c.shift(24)-1,
        "rsi":rsi,"macd":macd,"macd_change":macd.diff(3),
        "body":body,"upper_wick":(h-pd.concat([o,c],axis=1).max(axis=1))/c,
        "lower_wick":(pd.concat([o,c],axis=1).min(axis=1)-l)/c,
    })
    br,ma,mo,d,a = (f[k] for k in ("breakout","trend","momentum","deviation","atr"))
    baseline = sign(br).where(((br>0)&(c>c.shift(1).rolling(20).mean()))|((br<0)&(c<c.shift(1).rolling(20).mean())),0)
    normal = a<=.03
    # Same directional filters as the existing strategies; not a portfolio replay.
    range_vote = sign(br).where(normal,0)
    trend = sign(ma).where(normal & (ma.abs()>np.maximum(.001,a)) & (sign(ma)==sign(mo)),0)
    momentum = sign(mo).where(normal & (mo.abs()>np.maximum(.004,a*2)) & (f.volume_ratio>=1.1),0)
    reversion = -sign(d).where(normal & ((fast-slow).abs()<=atr) & (d.abs()>np.maximum(.003,a*2)),0)
    sub = pd.concat([range_vote,trend,momentum,reversion],axis=1).fillna(0)
    pos,neg = (sub>0).sum(axis=1),(sub<0).sum(axis=1)
    ensemble = pd.Series(np.where((pos>=2)&(neg==0),1,np.where((neg>=2)&(pos==0),-1,0)),index=b.index)
    vote = pd.DataFrame(dict(baseline=baseline,trend=trend,momentum=momentum,reversion=reversion,ensemble=ensemble))
    strength = pd.DataFrame(dict(baseline=br.abs(),trend=ma.abs(),momentum=mo.abs(),reversion=d.abs()))
    # Ensemble signal strength: average explicitly qualifying component magnitudes.
    strengths = pd.concat([br.abs(),ma.abs(),mo.abs(),d.abs()],axis=1).to_numpy()
    active = sub.to_numpy()!=0
    strength["ensemble"]=(np.where(active,strengths,0).sum(axis=1)/np.maximum(1,active.sum(axis=1)))
    # At least 60 contiguous observations before features (reset across gaps).
    f.iloc[:59] = np.nan
    return f,vote.fillna(0),strength


def outcome(b, entry_indices, side, costs):
    """Conservative completed-bar barrier observation. Same-bar stop takes precedence.
    Entry at next completed candle's adversely slipped close; no same-bar exits.
    Fee on actual entry and exit notional; adverse modeled funding at crossings.
    Label end is the actual exit observation, including timed exits.
    """
    i = np.asarray(entry_indices,dtype=int)
    s = np.asarray(side,dtype=float)
    ts,o,h,l,c = (b[k].to_numpy() for k in ("ts","open","high","low","close"))
    entry = c[i]*(1+s*costs.slip)
    stop = entry*(1-s*costs.stop)
    target = entry*(1+s*costs.target)
    state = np.zeros(len(i),dtype=np.int8) # -1 stop, 1 target, 2 time
    end = np.zeros(len(i),dtype=np.int64)
    net = np.full(len(i),np.nan)
    for step in range(1,costs.horizon+1):
        j = i+step
        active = state==0
        hit_sl = np.where(s>0,l[j]<=stop,h[j]>=stop)
        hit_tp = np.where(s>0,h[j]>=target,l[j]<=target)&~hit_sl
        closing = active&(hit_sl|hit_tp|(step==costs.horizon))
        raw_sl = np.where(s>0,np.minimum(np.minimum(c[j],stop),o[j]),np.maximum(np.maximum(c[j],stop),o[j]))
        raw_tp = np.where(s>0,np.minimum(c[j],target),np.maximum(c[j],target))
        raw = np.where(hit_sl,raw_sl,np.where(hit_tp,raw_tp,c[j]))
        px = raw*(1-s*costs.slip)
        elapsed_funding = (ts[j]+300)//28800-(ts[i]+300)//28800
        # Return in fractions of entry notional; not leveraged capital P&L.
        ret = s*(px-entry)/entry-costs.fee*(1+px/entry)-elapsed_funding*costs.funding
        state[closing] = np.where(hit_sl,-1,np.where(hit_tp,1,2))[closing]
        net[closing] = ret[closing]
        end[closing] = ts[j][closing]+300
    return state,net,end


def segment_examples(b, symbol, costs):
    if len(b)<60+1+costs.horizon:
        return pd.DataFrame()
    f,votes,strength = features_and_votes(b)
    complete = np.isfinite(f.to_numpy()).all(axis=1)
    chunks = []
    for strat in STRATEGIES:
        s = votes[strat].to_numpy()
        eligible = np.flatnonzero(complete & (s!=0))
        eligible = eligible[eligible+1+costs.horizon<len(b)]
        if not len(eligible):
            continue
        sign_side = s[eligible]
        i=eligible+1
        rows=f.iloc[eligible].reset_index(drop=True).copy()
        rows["symbol"]=symbol
        rows["strategy"]=strat
        rows["signal_ts"]=b.ts.to_numpy()[eligible]+300
        rows["entry_ts"]=b.ts.to_numpy()[i]+300
        rows["side"]=sign_side
        rows["strength"]=strength[strat].to_numpy()[eligible]
        rows["agreement"]=(votes.to_numpy()[eligible]==sign_side[:,None]).sum(axis=1)
        # Following candle close is known at entry decision, never at signal time.
        rows["entry_move"]=b.close.to_numpy()[i]/b.close.to_numpy()[eligible]-1
        phase=rows.entry_ts%86400/86400*2*np.pi
        rows["hour_sin"],rows["hour_cos"]=np.sin(phase),np.cos(phase)
        for name in STRATEGIES:
            rows["strategy_"+name]=float(name==strat)
        states,r,end=outcome(b,i,sign_side,costs)
        _,r_stress,_=outcome(b,i,sign_side,Costs(fee=costs.fee*1.5,slip=costs.slip*2,
                                                funding=costs.funding*2,stop=costs.stop,target=costs.target))
        rows["exit_state"],rows["net_return"],rows["exit_ts"]=states,r,end
        rows["stress_return"]=r_stress
        rows["profitable"]=(r>0).astype(int)
        # Max possible outcome window, including the stressed label's possibly different exit.
        rows["label_end"]=rows.entry_ts+costs.horizon*300
        chunks.append(rows)
    return pd.concat(chunks,ignore_index=True) if chunks else pd.DataFrame()


def build_examples(bars, symbol, costs):
    if not bars.ts.is_monotonic_increasing or bars.ts.duplicated().any():
        raise ValueError("Expected strictly ordered, unique candles")
    chunks=[]
    # Dropped or missing bars do not create fabricated returns or pattern history.
    segments=(bars.ts.diff()!=300).cumsum()
    for _,b in bars.groupby(segments,sort=False):
        rows=segment_examples(b.reset_index(drop=True),symbol,costs)
        if len(rows):
            chunks.append(rows)
    return pd.concat(chunks,ignore_index=True) if chunks else pd.DataFrame()
