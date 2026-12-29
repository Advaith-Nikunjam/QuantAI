"""Opt-in paper policy tests; all prices and public responses are deterministic fixtures."""
import tempfile,unittest
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from quantai.config import Config
from quantai.engine import tick,choose_size,MAX_EXPOSURE,SLOT_MARGIN,ADAPTIVE_HOLD
from quantai.market import Candle,Instrument
from quantai.store import Store
from quantai.scanner import bulk_cycle

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.now=1800000000
        self.cfg=Config(db=Path(self.tmp.name)/"test.sqlite3",source="replay",paper_entries=True,fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5,paper_policy_v2=True)
        self.store=Store(self.cfg)
        self.symbols=["B-AAA_USDT","B-BBB_USDT","B-CCC_USDT"]
        self.spec=Instrument(self.symbols[0],D(".01"),D(".01"),D(6),D(".00059"),D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01"))
        for s in self.symbols:self.store.save_instrument(replace(self.spec,symbol=s))
        with self.store.tx() as c:self.store.set(c,"paused","false");self.store.set(c,"feed","connected")
        self.bars=[Candle(self.now-(40-i)*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(38)]
        self.bars.extend([Candle(self.now-600,D("1.04"),D("1.041"),D("1.039"),D("1.04"),D(200)),Candle(self.now-300,D("1.05"),D("1.051"),D("1.049"),D("1.05"),D(200))])
    def tearDown(self):self.tmp.cleanup()
    def open(self):
        sym=self.symbols[0]
        tick(self.store,{sym:self.bars},self.now)
        return self.store.snapshot()["positions"][0]
    def test_two_parallel_positions_and_third_blocked(self):
        tick(self.store,{s:self.bars for s in self.symbols},self.now)
        s=self.store.snapshot();self.assertEqual(len(s["positions"]),2)
        self.assertLessEqual(D(s["margin"]),D(1000)*MAX_EXPOSURE)
        self.assertTrue(all(D(p["margin"])<=D(1000)*SLOT_MARGIN for p in s["positions"]))
        self.assertTrue(all(p["hold_policy"]==ADAPTIVE_HOLD for p in s["positions"]))
        self.assertTrue(any(d["reason"]=="Parallel position limit reached" for d in s["decisions"]))
        self.assertEqual(s["paper_limits"]["max_positions"],2)
    def test_parallel_later_with_existing_position(self):
        first=self.open()
        tick(self.store,{first["symbol"]:self.bars,self.symbols[1]:self.bars},self.now)
        self.assertEqual(len(self.store.snapshot()["positions"]),2)
    def test_minimum_not_bypassed(self):
        spec=replace(self.spec,min_notional=D(20))
        qty,_,reason=choose_size(self.store.snapshot(),D(1),D(".992"),self.cfg,spec)
        self.assertEqual(qty,0);self.assertIn("minimum",reason)
    def test_minimum_exception_keeps_aggregate_risk_limits(self):
        spec=replace(self.spec,min_notional=D(8))
        qty,lev,reason=choose_size(self.store.snapshot(),D(1),D(".992"),self.cfg,spec)
        self.assertEqual(qty,D(8));self.assertEqual(lev,5)
        self.assertIn("venue-minimum exception",reason)
        self.assertLessEqual(qty*100/lev,D(300))
        # A second minimum-size order cannot be forced after the first one uses room.
        first={"entry":"1","stop":".992","side":1,"qty":"8","fx":"100","fee_rate":".00059"}
        summary={**self.store.snapshot(),"margin":"160","positions":[first],"free":"840"}
        self.assertEqual(choose_size(summary,D(1),D(".992"),self.cfg,spec)[0],0)
    def advance(self,p,bars,i,progress):
        v=D(p["entry"])*(1+D(progress))
        b=Candle(p["opened"]+i*300,v,v*D("1.0001"),v*D(".9999"),v,D(100))
        bars.append(b);tick(self.store,{p["symbol"]:bars},b.ts+300)
    def test_adaptive_hold_then_exit_on_reversal(self):
        p=self.open();bars=list(self.bars)
        for i in range(1,7):self.advance(p,bars,i,D(i)/1000)
        self.assertEqual(len(self.store.snapshot()["positions"]),1)
        self.assertTrue(any(d["state"]=="hold" for d in self.store.snapshot()["decisions"]))
        self.advance(p,bars,7,".003")
        t=self.store.snapshot()["trades"][0];self.assertIn("Adaptive time exit",t["reason"])
        self.assertEqual(t["closed"]-t["opened"],2100)
    def test_adaptive_hard_cap(self):
        p=self.open();bars=list(self.bars)
        for i in range(1,19):self.advance(p,bars,i,D(".005")+D(i)/10000)
        t=self.store.snapshot()["trades"][0];self.assertIn("maximum holding",t["reason"])
        self.assertEqual(t["closed"]-t["opened"],5400)
    def test_stop_takes_priority(self):
        p=self.open();bars=list(self.bars)
        for i in range(1,7):self.advance(p,bars,i,D(i)/1000)
        self.advance(p,bars,7,"-.009")
        self.assertIn("Protective stop",self.store.snapshot()["trades"][0]["reason"])
    def test_flat_progress_exits_at_30m(self):
        p=self.open();bars=list(self.bars)
        for i in range(1,7):self.advance(p,bars,i,".0005")
        self.assertIn("Adaptive time exit",self.store.snapshot()["trades"][0]["reason"])
    def test_freshness_prefilter_and_parallel_public_scans(self):
        cfg=replace(self.cfg,db=Path(self.tmp.name)/"public.sqlite3",source="coindcx",bulk_scanner=True,poll_seconds=30,scan_limit=12,symbols=tuple(self.symbols))
        store=Store(cfg)
        with store.tx() as c:store.set(c,"paused","false")
        symbols=self.symbols+["B-WAIT_USDT","B-STALE_USDT"]
        store.save_quotes({s:{"mark":"1","ts":self.now,"volume":"10000","change":"0"} for s in symbols},self.now)
        t=self;requested=[]
        class Public:
            def active(self):return symbols
            def candles(self,symbol,frame,now):
                if symbol=="B-WAIT_USDT":return [replace(b,open=D(1),high=D("1.001"),low=D(".999"),close=D(1)) for b in t.bars]
                if symbol=="B-STALE_USDT":return [replace(b,ts=b.ts-300) for b in t.bars]
                return t.bars
            def instrument(self,symbol):requested.append(symbol);return replace(t.spec,symbol=symbol)
            def book(self,symbol,now):return {"ts":now,"bid":"1","ask":"1.0001","spread":".0001","bid_depth":"100000","ask_depth":"100000"}
        bulk_cycle(cfg,store,Public(),self.now)
        s=store.snapshot()
        self.assertEqual(len(s["positions"]),2)
        self.assertNotIn("B-WAIT_USDT",requested);self.assertNotIn("B-STALE_USDT",requested)
        self.assertEqual(s["feed"],"connected");self.assertEqual(s["scan_skipped"],"2")
        self.assertEqual(s["scan_stale"],"1")
        self.assertTrue(any(d["symbol"]=="B-STALE_USDT" and d["state"]=="rejected" for d in s["decisions"]))
        self.assertTrue(any(d["symbol"]=="B-WAIT_USDT" and d["state"]=="wait" for d in s["decisions"]))

if __name__=="__main__":unittest.main()
