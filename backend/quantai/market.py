"""Public-only CoinDCX adapter. No authentication or order endpoints."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import time,re
from urllib.parse import urlencode
import httpx

D=Decimal
FRAMES={"1m":("1",60),"5m":("5",300),"1h":("60",3600),"1D":("1D",86400)}

def dec(x):
    y=D(str(x))
    if not y.is_finite(): raise ValueError("non-finite number")
    return y

@dataclass(frozen=True)
class Candle:
    ts:int
    open:Decimal
    high:Decimal
    low:Decimal
    close:Decimal
    volume:Decimal
    def __post_init__(self):
        if self.ts <= 0 or self.low <= 0 or not self.low <= min(self.open,self.close) <= max(self.open,self.close) <= self.high or self.volume < 0:
            raise ValueError("Invalid OHLCV")
    def json(self): return {"ts":self.ts,"open":str(self.open),"high":str(self.high),"low":str(self.low),"close":str(self.close),"volume":str(self.volume)}

@dataclass(frozen=True)
class Instrument:
    symbol:str
    min_quantity:Decimal
    quantity_increment:Decimal
    min_notional:Decimal
    taker_fee:Decimal
    max_qty:Decimal
    contract_value:Decimal
    leverage_tiers:tuple=()  # (maximum leverage, maximum USDT notional)
    maintenance_tiers:tuple=()  # (upper USDT notional, marginal rate)
    liquidation_fee:Decimal|None=None  # modeled fraction of exit notional
    def __post_init__(self):
        if min(self.quantity_increment,self.min_quantity,self.min_notional,self.max_qty,self.contract_value)<=0 or not D("0") <= self.taker_fee < D("0.02"):
            raise ValueError("Invalid instrument constraints")
    def json(self):
        out={k:str(getattr(self,k)) for k in ("symbol","min_quantity","quantity_increment","min_notional","taker_fee","max_qty","contract_value")}
        out.update(leverage_tiers=[[str(a),str(b)] for a,b in self.leverage_tiers],maintenance_tiers=[[str(a),str(b)] for a,b in self.maintenance_tiers],liquidation_fee=None if self.liquidation_fee is None else str(self.liquidation_fee))
        return out
    @classmethod
    def from_json(cls,x):
        return cls(x["symbol"],*(dec(x[k]) for k in ["min_quantity","quantity_increment","min_notional","taker_fee","max_qty","contract_value"]),
                   tuple((dec(a),dec(b)) for a,b in x.get("leverage_tiers",[])),
                   tuple((dec(a),dec(b)) for a,b in x.get("maintenance_tiers",[])),
                   None if x.get("liquidation_fee") is None else dec(x["liquidation_fee"]))

def leverage_metadata(x):
    """Optional documented tier data; fail closed for leveraged entries, not observation."""
    try:
        leverage=tuple(sorted((dec(k),dec(v)) for k,v in x["dynamic_position_leverage_details"].items()))
        maintenance=tuple(sorted((dec(k),dec(v)/100) for k,v in x["dynamic_safety_margin_details"].items()))
        fee=dec(x["liquidation_fee"])/100
        if not leverage or not maintenance or any(a<1 or b<=0 for a,b in leverage) or any(a<=0 or b<=0 or b>=1 for a,b in maintenance) or not D(0)<=fee<D(".1"):
            raise ValueError("Invalid leverage metadata")
        if any(b[1]<a[1] for a,b in zip(maintenance,maintenance[1:])):
            raise ValueError("Nonmonotonic maintenance rates")
        return leverage,maintenance,fee
    except (KeyError,AttributeError,TypeError,ValueError,InvalidOperation):
        return (),(),None

def normalize_candles(response, *, end_s, interval_s):
    if not isinstance(response,dict) or response.get("s")!="ok" or not isinstance(response.get("data"),list):
        raise ValueError("Unexpected candle response")
    result={}
    for c in response["data"]:
        t=int(c["time"])//1000
        if t%interval_s or t+interval_s > end_s: continue # completed bars only
        row=Candle(t,*(dec(c[k]) for k in ["open","high","low","close","volume"]))
        if t in result and result[t]!=row: raise ValueError("conflicting duplicate candle")
        result[t]=row
    if not result: raise ValueError("No completed candles")
    return sorted(result.values(),key=lambda x:x.ts)

class CoinDCX:
    def __init__(self, client=None):
        self.client=client or httpx.Client(timeout=12,follow_redirects=False)
    def active(self):
        r=self.client.get("https://api.coindcx.com/exchange/v1/derivatives/futures/data/active_instruments",params={"margin_currency_short_name[]":"INR"})
        r.raise_for_status()
        xs=r.json()
        if not isinstance(xs,list) or not all(isinstance(x,str) for x in xs): raise ValueError("Invalid instrument list")
        return set(xs)
    def instrument(self,symbol):
        r=self.client.get("https://api.coindcx.com/exchange/v1/derivatives/futures/data/instrument",params={"pair":symbol,"margin_currency_short_name":"INR"})
        r.raise_for_status()
        x=r.json()["instrument"]
        if x["pair"]!=symbol or x["status"]!="active" or x["margin_currency_short_name"]!="INR" or x.get("exit_only",False) or x.get("is_inverse",True) or x.get("is_quanto",True) or x["quote_currency_short_name"]!="USDT":
            raise ValueError("Unsupported instrument or margin")
        return Instrument(symbol,dec(x["min_quantity"]),dec(x["quantity_increment"]),dec(x["min_notional"]),dec(x["taker_fee"])/100*D("1.18"),min(dec(x["max_quantity"]),dec(x["max_market_order_quantity"])),dec(x["unit_contract_value"]),*leverage_metadata(x))
    def candles(self,symbol,frame="5m",now=None):
        res,seconds=FRAMES[frame]; now=int(time.time()) if now is None else now
        r=self.client.get("https://public.coindcx.com/market_data/candlesticks",params={"pair":symbol,"from":now-seconds*160,"to":now,"resolution":res,"pcode":"f"})
        r.raise_for_status()
        return normalize_candles(r.json(),end_s=now,interval_s=seconds)

    def quotes(self,now=None):
        r=self.client.get("https://public.coindcx.com/market_data/v3/current_prices/futures/rt")
        r.raise_for_status()
        return normalize_quotes(r.json(),int(time.time()) if now is None else now)

    def book(self,symbol,now=None):
        r=self.client.get("https://public.coindcx.com/market_data/v3/orderbook/"+symbol+"-futures/50")
        r.raise_for_status();x=r.json()
        return normalize_book(x,int(time.time()) if now is None else now)

QUOTE_MAX_AGE=30

def normalize_quotes(x,now):
    """Public futures mark prices. Validate exchange timestamps, never synthesize prices."""
    if not isinstance(x,dict) or not isinstance(x.get("prices"),dict):
        raise ValueError("Invalid bulk price response")
    snapshot_ts=int(x["ts"])//1000
    if not now-QUOTE_MAX_AGE<=snapshot_ts<=now+5:raise ValueError("Stale bulk price snapshot")
    rows={}
    for symbol,item in x["prices"].items():
        if not re.fullmatch(r"B-[A-Z0-9]+_USDT",symbol):continue
        try:
            ts=int(item["bmST"])//1000;mark=dec(item["mp"])
            if not now-QUOTE_MAX_AGE<=ts<=now+5 or ts>snapshot_ts+5 or mark<=0:continue
            # Exchange-reported 24h volume is only an activity proxy, not verified liquidity.
            try:volume=max(D(0),dec(item.get("v",0)))
            except (ValueError,InvalidOperation,TypeError):volume=D(0)
            try:change=str(dec(item["pc"]))
            except (KeyError,ValueError,InvalidOperation,TypeError):change=""
            rows[symbol]={"mark":str(mark),"ts":ts,"volume":str(volume),"change":change}
        except (KeyError,ValueError,TypeError,InvalidOperation,AttributeError,OverflowError):continue
    if not rows:raise ValueError("No fresh futures mark prices")
    return rows

def normalize_book(x,now):
    ts=int(x["ts"])//1000
    if ts>now+10 or now-ts>120:raise ValueError("Stale order book")
    bids=[(dec(p),dec(q)) for p,q in x["bids"].items()]
    asks=[(dec(p),dec(q)) for p,q in x["asks"].items()]
    if not bids or not asks or any(p<=0 or q<=0 for p,q in bids+asks):raise ValueError("Invalid order book")
    bid=max(p for p,q in bids);ask=min(p for p,q in asks)
    if bid>=ask:raise ValueError("Crossed order book")
    mid=(bid+ask)/2
    return {"ts":ts,"bid":str(bid),"ask":str(ask),"spread":str((ask-bid)/mid),"bid_depth":str(sum(p*q for p,q in bids)),"ask_depth":str(sum(p*q for p,q in asks))}

class FixtureMarket:
    """Deterministic offline simulation only; never used as fallback."""
    def active(self): return {"B-BTC_USDT","B-ETH_USDT","B-SOL_USDT","B-XRP_USDT","B-BNB_USDT"}
    def instrument(self,symbol): return Instrument(symbol,D(".000001"),D(".000001"),D("1"),D(".00059"),D("1000"),D("1"))
    def candles(self,symbol,frame="5m",now=None):
        _,seconds=FRAMES[frame]; now=int(time.time()) if now is None else now
        end=now//seconds*seconds-seconds
        base={"B-BTC_USDT":D("60000"),"B-ETH_USDT":D("3000"),"B-SOL_USDT":D("100"),"B-XRP_USDT":D(".5"),"B-BNB_USDT":D("500")}[symbol]
        def val(t):
            i=t//seconds
            return base*(D("1") + D((i%120)-60)/D("1000") + D((i%7)-3)/D("2000"))
        return [Candle(t,val(t-seconds),max(val(t),val(t-seconds))*D("1.001"),min(val(t),val(t-seconds))*D(".999"),val(t),D(100+(t//seconds)%17)) for t in range(end-159*seconds,end+1,seconds)]
