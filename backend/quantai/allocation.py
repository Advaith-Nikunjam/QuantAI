"""Point-in-time paper allocation. Versioned heuristic scores, NOT win probabilities."""
from decimal import Decimal as D
from statistics import median

VERSION="quality-allocation-v1"
FLOOR=D(50)
WEIGHTS={"setup":25,"agreement":20,"trend_momentum":15,"volume":10,
         "liquidity":10,"cost_reward":10,"volatility":10}

def clamp(x,lo=D(0),hi=D(1)):
    return max(lo,min(hi,x))

def avg(values):
    return sum(values,D(0))/len(values)

def quality_score(bars,side,signal_score,votes,spec,book,entry,slip,funding,fx,equity):
    """Use only the recorded prior signal candles and observed entry costs/book."""
    if len(bars)<30 or any(b.ts-a.ts!=300 for a,b in zip(bars[-30:],bars[-29:])):
        raise ValueError("Incomplete score lookback")
    side=D(side);close=bars[-1].close;prior=bars[-21:-1]
    atr=avg([max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
             for a,b in zip(bars[-16:-1],bars[-15:])])/close
    atr=max(atr,D(".0001"))
    trend=(avg([b.close for b in bars[-8:]])/avg([b.close for b in bars[-25:]])-1)*side
    momentum=(close/bars[-7].close-1)*side
    volume=median([b.volume for b in prior])
    volume_ratio=bars[-1].volume/volume if volume>0 else D(0)
    agree=sum(votes[k][0]==int(side) for k in ("baseline","trend","momentum","reversion"))
    oppose=sum(votes[k][0]==-int(side) for k in ("baseline","trend","momentum","reversion"))
    spread=D(book["spread"]);depth=D(book["ask_depth"] if side>0 else book["bid_depth"])
    if not all(x.is_finite() for x in (spread,depth)) or spread<0 or depth<=0:raise ValueError("Invalid book score data")
    # Depth requirement uses the same 1% displayed-depth cap as the guardian.
    cost_fraction=D(".008")+2*(spec.taker_fee+slip)+abs(funding)
    modeled_notional=equity*D(".01")/cost_fraction/fx
    stop=entry*(1-side*D(".008"));target=entry*(1+side*D(".018"))
    def net_at(level):
        fill=level*(1-side*slip)
        return (fill-entry)*side-(fill+entry)*spec.taker_fee-entry*abs(funding)
    net_tp=net_at(target);net_sl=net_at(stop)
    rr=max(D(0),net_tp)/abs(net_sl) if net_sl<0 else D(0)
    values={
        "setup":clamp(abs(signal_score)/(2*atr)),
        "agreement":clamp(D(agree-oppose)/4),
        "trend_momentum":(clamp(trend/max(atr,D(".001")))+clamp(momentum/max(2*atr,D(".004"))))/2,
        "volume":clamp((volume_ratio-D(".5"))/D("1.5")),
        "liquidity":D(".7")*clamp(1-spread/D(".003"))+D(".3")*clamp(depth*D(".01")/max(modeled_notional,D(".0001"))),
        "cost_reward":clamp(rr/2),
        "volatility":clamp(D(".008")/atr),
    }
    points={k:values[k]*v for k,v in WEIGHTS.items()}
    total=sum(points.values(),D(0))
    return {"version":VERSION,"quality":str(total),"components":{k:str(v) for k,v in points.items()},
            "weights":WEIGHTS.copy(),"atr_fraction":str(atr),"volume_ratio":str(volume_ratio),
            "net_reward_risk":str(rr),"agreeing_votes":agree,"opposing_votes":oppose}

def exposure_correlation(bars,held_bars,side,held_side):
    # Align returns by completed-bar timestamp; never use missing data as diversification.
    def returns(bs):
        return {b.ts:b.close/a.close-1 for a,b in zip(bs[-21:-1],bs[-20:]) if b.ts-a.ts==300}
    left,right=returns(bars),returns(held_bars)
    times=sorted(set(left)&set(right))
    if len(times)<12:return None
    a=[left[t] for t in times];b=[right[t] for t in times]
    ma,mb=avg(a),avg(b)
    va=sum((x-ma)**2 for x in a);vb=sum((x-mb)**2 for x in b)
    if va<=0 or vb<=0:return None
    corr=sum((x-ma)*(y-mb) for x,y in zip(a,b))/(va*vb).sqrt()
    return clamp(corr*D(side)*D(held_side),D(-1),D(1))

def targets(quality,peer_scores=(),correlation=None):
    """Absolute confidence cap plus relative share; correlation may only reduce it."""
    quality=D(quality)
    if quality<FLOOR:return None
    strength=clamp((quality-FLOOR)/(100-FLOOR))
    risk=D(".006")+D(".004")*strength
    margin=D(".09")+D(".09")*strength
    peers=[D(p) for p in peer_scores if D(p)>=FLOOR]
    if peers:
        weight=max(D(1),quality-D(40))
        other=max(D(1),max(peers)-D(40))
        margin=min(margin,D(".30")*weight/(weight+other))
    correlated=correlation is not None and correlation>=D(".75")
    if correlated:risk*=D(".75");margin*=D(".75")
    return {"risk_fraction":risk,"margin_fraction":margin,"correlation":correlation,
            "correlation_reduced":correlated}


def volatility_leverage_cap(atr_fraction,configured_cap):
    """Conservative, experimental volatility ceiling; never raises configured cap."""
    atr=D(atr_fraction)
    ceiling=2 if atr>=D(".02") else 3 if atr>=D(".01") else 4 if atr>=D(".005") else 5
    return min(configured_cap,ceiling)
