import os,tempfile,unittest
from pathlib import Path
from decimal import Decimal as D
import time
from quantai.config import Config
from quantai.market import Candle,Instrument,FixtureMarket,normalize_candles,CoinDCX
from quantai.store import Store
from quantai.worker import cycle
from quantai.engine import tick,guardian_size
import httpx
from fastapi.testclient import TestClient
from quantai.api import create_app

class QuantTests(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory()
    self.cfg=Config(db=Path(self.temp.name)/"test.sqlite3",source="replay",paper_entries=True,fx_inr=D("85"),symbols=("B-BTC_USDT",))
    self.store=Store(self.cfg)
    self.symbol=self.cfg.symbols[0]
    self.now=int(time.time())//300*300+1
    self.spec=Instrument(self.symbol,D(".000001"),D(".000001"),D("1"),D(".00059"),D("1000"),D("1"))
 def tearDown(self):self.temp.cleanup()
 def candles(self):
    start=self.now-300*40
    start=start//300*300
    def c(i,cl):return Candle(start+i*300,D(cl),D(cl)+D(".05"),D(cl)-D(".05"),D(cl),D("50"))
    return [c(i,"100") for i in range(38)]+[c(38,"104"),c(39,"105")]
 def allow(self):
    self.store.save_instrument(self.spec)
    with self.store.tx() as c:self.store.set(c,"paused","false");self.store.set(c,"feed","connected")
 def test_initial(self):
    s=self.store.snapshot();self.assertEqual(D(s["equity"]),D(1000));self.assertEqual(s["positions"],[]);self.assertEqual(s["paused"],"true")
 def test_pause_and_replay_isolated(self):
    cycle(self.cfg,self.store,FixtureMarket(),self.now);s=self.store.snapshot()
    self.assertEqual(s["source"],"replay");self.assertEqual(s["positions"],[]);self.assertEqual(s["feed"],"connected")
    self.assertRaises(ValueError,Store,Config(db=self.cfg.db,source="coindcx"))
 def test_breakout_opens_idempotently_and_closes(self):
    self.allow();bars=self.candles();now=bars[-1].ts+301
    tick(self.store,{self.symbol:bars},now)
    s=self.store.snapshot()
    self.assertEqual(len(s["positions"]),1,s["decisions"])
    p=s["positions"][0];self.assertLess(D(s["equity"]),D(1000))
    tick(self.store,{self.symbol:bars},now)
    self.assertEqual(len(self.store.snapshot()["positions"]),1)
    cl=D(p["target"])+D("2");new=Candle(bars[-1].ts+300,cl,cl+D(1),cl-D(".1"),cl,D(100))
    tick(self.store,{self.symbol:bars+[new]},now+300)
    s=self.store.snapshot();self.assertEqual(len(s["positions"]),0);self.assertEqual(len(s["trades"]),1)
    self.assertEqual(D(s["equity"]),D(1000)+D(s["trades"][0]["net"]))
    self.assertEqual(Store(self.cfg).snapshot()["equity"],s["equity"])
 def test_minimum_rejects(self):
    spec=Instrument(self.symbol,D(1000),D(1000),D(10000),D(".00059"),D(5000),D(1))
    q,reason=guardian_size(self.store.snapshot(),D(100),D(99),D(85),spec)
    self.assertEqual(q,0);self.assertIn("minimum",reason)
 def test_stale_rejects(self):
    self.allow();bars=self.candles();now=bars[-1].ts+3600
    tick(self.store,{self.symbol:bars},now);self.assertEqual(self.store.snapshot()["positions"],[])
 def test_partial_feed_no_entry(self):
    self.allow()
    with self.store.tx() as c:self.store.set(c,"feed","partial")
    bars=self.candles();tick(self.store,{self.symbol:bars},bars[-1].ts+301)
    self.assertEqual(self.store.snapshot()["positions"],[])
 def test_api_failure_no_fallback(self):
    class Bad:
        def active(self):raise IOError("unavailable")
    cycle(self.cfg,self.store,Bad(),self.now);s=self.store.snapshot()
    self.assertEqual(s["feed"],"unavailable");self.assertEqual(s["market"],[])
 def test_normalization_excludes_incomplete_and_duplicates(self):
    row={"time":300000,"open":100,"high":102,"low":99,"close":101,"volume":1}
    data={"s":"ok","data":[row,row,{**row,"time":600000}]}
    bars=normalize_candles(data,end_s=601,interval_s=300)
    self.assertEqual(len(bars),1);self.assertEqual(bars[0].ts,300)
    with self.assertRaises(ValueError):normalize_candles({"s":"error"},end_s=601,interval_s=300)
 def test_mock_public_endpoint(self):
    def handler(req):
        self.assertEqual(req.url.host,"public.coindcx.com")
        self.assertEqual(req.url.params["pcode"],"f")
        return httpx.Response(200,json={"s":"ok","data":[{"time":300000,"open":100,"high":102,"low":99,"close":101,"volume":1}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        self.assertEqual(CoinDCX(client).candles(self.symbol,now=601)[0].close,D(101))
 def test_api_state_and_control(self):
    c=TestClient(create_app(self.cfg));s=c.get("/api/state")
    self.assertEqual(s.status_code,200);self.assertEqual(s.json()["mode"],"paper")
    self.assertFalse(c.get("/api/health").json()["live_order_endpoint"])
    self.assertEqual(c.post("/api/control",json={"paused":False}).json()["paused"],False)
    self.assertEqual(c.get("/api/candles/UNKNOWN").status_code,400)
    self.assertEqual(c.get("/").status_code,200)
 def test_token(self):
    cfg=Config(db=Path(self.temp.name)/"auth.sqlite3",source="coindcx",api_token="private-test")
    c=TestClient(create_app(cfg))
    self.assertEqual(c.get("/api/state").status_code,401)
    self.assertEqual(c.get("/api/state",headers={"Authorization":"Bearer private-test"}).status_code,200)

if __name__=="__main__":unittest.main()
