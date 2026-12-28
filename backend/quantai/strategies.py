"""Point-in-time quantitative research. Scores are ranking features, not probabilities."""
from decimal import Decimal as D
from statistics import median

VERSIONS={"baseline":"range-v1","trend":"trend-v1","momentum":"momentum-v1","reversion":"mean-v1","ensemble":"ensemble-v1","cash":"cash-v1"}

def avg(xs): return sum(xs,D(0))/len(xs)
def features(bars):
    if len(bars)<32 or any(b.ts-a.ts!=300 for a,b in zip(bars[-32:],bars[-31:])): return None
    x=bars[-1]; close=x.close; prior=bars[-21:-1]
    cl=[b.close for b in bars]
    slow=avg(cl[-25:]);fast=avg(cl[-8:])
    atr=avg([max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)) for a,b in zip(bars[-15:-1],bars[-14:])])
    vol=median([b.volume for b in prior])
    upper=max(b.high for b in prior);lower=min(b.low for b in prior)
    returns=[float(b.close/a.close-1) for a,b in zip(bars[-21:-1],bars[-20:])]
    regime="trending" if abs(fast-slow)>atr else "range"
    if atr/close>D(".03"):regime="extreme_volatility"
    return {"trend":float(fast/slow-1),"momentum":float(close/cl[-7]-1),"deviation":float(close/slow-1),"atr":float(atr/close),"volume_ratio":float(x.volume/vol) if vol else 0.,"breakout":float((close-upper)/close if close>upper else (close-lower)/close if close<lower else D(0)),"regime":regime,"range_high":str(upper),"range_low":str(lower),"returns":returns}

def candidate(bars,name):
    f=features(bars)
    if name=="cash":return 0,D(0),"Cash benchmark; abstain"
    if not f:return 0,D(0),"Insufficient or non-contiguous completed candles"
    if f["regime"]=="extreme_volatility":return 0,D(0),"Extreme volatility; abstain"
    tr,mo,dev,atr,br=map(lambda k:D(str(f[k])),["trend","momentum","deviation","atr","breakout"])
    sign=lambda n:1 if n>0 else -1 if n<0 else 0
    if name=="baseline" and br:return sign(br),abs(br),"Completed-bar range breakout"
    if name=="trend" and abs(tr)>max(D(".001"),atr) and sign(tr)==sign(mo):return sign(tr),abs(tr),"Fast/slow trend with momentum agreement"
    if name=="momentum" and abs(mo)>max(D(".004"),atr*2) and f["volume_ratio"]>=1.1:return sign(mo),abs(mo),"Momentum with elevated observed volume"
    if name=="reversion" and f["regime"]=="range" and abs(dev)>max(D(".003"),atr*2):return -sign(dev),abs(dev),"Range-regime mean-reversion challenger"
    if name=="ensemble":
        votes=[candidate(bars,k) for k in ("baseline","trend","momentum","reversion")]
        sides=[v[0] for v in votes if v[0]]
        if len(sides)>=2 and all(x==sides[0] for x in sides):return sides[0],avg([v[1] for v in votes if v[0]]),"Agreement among research strategies; correlated evidence"
    return 0,D(0),"No qualifying "+name+" setup"

def similar_patterns(bars,window=12,horizon=6,top=5):
    """Historical analogs wholly before the latest query window; no overlapping future outcome."""
    if len(bars)<window*3+horizon:return []
    closes=[b.close for b in bars]
    def norm(start):return [float(closes[start+i]/closes[start]-1) for i in range(window)]
    query=norm(len(closes)-window);c=[]
    for i in range(len(closes)-2*window-horizon+1):
        outcome_index=i+window-1+horizon
        if outcome_index>=len(closes)-window:continue
        dist=sum((a-b)**2 for a,b in zip(query,norm(i)))**.5
        c.append({"start":bars[i].ts,"available_at":bars[outcome_index].ts+300,"distance":dist,"subsequent_return":float(closes[outcome_index]/closes[i+window-1]-1)})
    return sorted(c,key=lambda x:x["distance"])[:top]

def annotations(bars):
    f=features(bars)
    if not f:return {}
    return {"available_at":bars[-1].ts+300,"regime":f["regime"],"range_high":f["range_high"],"range_low":f["range_low"],"historical_analogs":similar_patterns(bars)}
