"""Adaptive ranking and sizing tests using synthetic public-response fixtures only."""
import tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from quantai.config import Config
from quantai.engine import signal,choose_size,MAX_EXPOSURE
from quantai.allocation import quality_score,targets,exposure_correlation,volatility_leverage_cap,WEIGHTS
from quantai.strategies import candidate,VERSIONS
from quantai.market import Candle,Instrument
from quantai.scanner import bulk_cycle
from quantai.store import Store

class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.now=1800000000
        self.syms=["B-AAA_USDT","B-BBB_USDT","B-CCC_USDT","B-ZZZ_USDT"]
        self.cfg=Config(db=Path(self.tmp.name)/"public.sqlite3",source="coindcx",paper_entries=True,paper_policy_v2=True,adaptive_allocator=True,bulk_scanner=True,poll_seconds=30,scan_limit=12,fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5,symbols=tuple(self.syms))
        self.store=Store(self.cfg)
        self.spec=Instrument(self.syms[0],D(".01"),D(".01"),D(2),D(".00059"),D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01"))
        self.book={"ts":self.now,"bid":"1","ask":"1.0001","spread":".0001","bid_depth":"100000","ask_depth":"100000"}
        with self.store.tx() as c:self.store.set(c,"paused","false")
    def tearDown(self):self.tmp.cleanup()
    def candles(self,finish,vol):
        bars=[Candle(self.now-(40-i)*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(38)]
        v=D(finish)
        bars.extend([Candle(self.now-600,v,v+D(".0001"),v-D(".0001"),v,D(vol)),
                     Candle(self.now-300,v,v+D(".0001"),v-D(".0001"),v,D(vol))])
        return bars
    def rank(self,bars):
        v={name:signal(bars[:-1]) if name=="baseline" else candidate(bars[:-1],name) for name in VERSIONS}
        return quality_score(bars[:-1],v["baseline"][0],v["baseline"][1],v,self.spec,self.book,bars[-1].close*(1+self.cfg.slippage),self.cfg.slippage,self.cfg.funding_rate,self.cfg.fx_inr,D(1000))
    def test_weighted_actual_features(self):
        strong=self.rank(self.candles("1.04",220));weak=self.rank(self.candles("1.0011",60))
        self.assertEqual(sum(WEIGHTS.values()),100)
        self.assertGreater(D(strong["quality"]),D(weak["quality"]))
        self.assertGreaterEqual(D(strong["quality"]),D(50));self.assertLess(D(weak["quality"]),D(50))
        self.assertEqual(D(strong["quality"]),sum(D(x) for x in strong["components"].values()))
    def test_targets_and_correlation(self):
        hi=targets(D(90),[D(66)]);lo=targets(D(66),[D(90)])
        self.assertGreater(hi["margin_fraction"],lo["margin_fraction"])
        self.assertGreater(hi["risk_fraction"],lo["risk_fraction"])
        self.assertLessEqual(hi["margin_fraction"]+lo["margin_fraction"],D(".3"))
        reduced=targets(D(90),[D(66)],D(".90"))
        self.assertEqual(reduced["risk_fraction"],hi["risk_fraction"]*D(".75"))
        self.assertIsNone(targets(D(49)))
        self.assertEqual([volatility_leverage_cap(D(a),5) for a in (".001",".006",".012",".025")],[5,4,3,2])
        self.assertEqual(volatility_leverage_cap(D(".001"),3),3)
        bars=self.candles("1.04",220)
        self.assertGreater(exposure_correlation(bars,bars,1,1),D(".75"))
        self.assertLess(exposure_correlation(bars,bars,1,-1),D("-.75"))
    def test_guardian_respects_quality_risk_and_chooses_leverage(self):
        s=self.store.snapshot()
        qh,lh,_=choose_size(s,D(1),D(".992"),self.cfg,self.spec,targets(D(95)))
        ql,ll,_=choose_size(s,D(1),D(".992"),self.cfg,self.spec,targets(D(55)))
        self.assertGreater(qh,ql)
        self.assertTrue(1<=lh<=5 and 1<=ll<=5)
        q,lev,_=choose_size(s,D(1),D(".992"),self.cfg,self.spec,{**targets(D(95)),"max_leverage":2})
        self.assertGreater(q,0);self.assertLessEqual(lev,2)
        for q,a in ((qh,targets(D(95))),(ql,targets(D(55)))):
            risk=q*100*(D(".008")+2*(self.spec.taker_fee+self.cfg.slippage)+self.cfg.funding_rate)
            self.assertLessEqual(risk,1000*a["risk_fraction"])
        # Venue-minimum exception may not override a low quality risk target.
        expensive=replace(self.spec,min_notional=D(8))
        self.assertEqual(choose_size(s,D(1),D(".992"),self.cfg,expensive,targets(D(55)))[0],0)
    def test_rank_cohort_and_persist_decisions(self):
        t=self
        bars={self.syms[0]:self.candles("1.011",140),self.syms[1]:self.candles("1.008",130),self.syms[2]:self.candles("1.0011",60),self.syms[3]:self.candles("1.04",220)}
        self.store.save_quotes({s:{"mark":"1","ts":self.now,"volume":"10000","change":"0"} for s in self.syms},self.now)
        class Public:
            def active(self):return t.syms
            def candles(self,symbol,frame,now):return bars[symbol]
            def instrument(self,symbol):return replace(t.spec,symbol=symbol)
            def book(self,symbol,now):return t.book
        bulk_cycle(self.cfg,self.store,Public(),self.now)
        s=self.store.snapshot();r={x["symbol"]:x for x in s["opportunity_ranks"]}
        self.assertEqual(len(r),4)
        self.assertEqual(r[self.syms[-1]]["rank"],1)
        self.assertEqual(r[self.syms[-1]]["pool_size"],4)
        self.assertEqual(r[self.syms[-1]]["status"],"paper_open")
        self.assertEqual(r[self.syms[2]]["status"],"rejected")
        self.assertIn("below experimental",r[self.syms[2]]["reason"])
        self.assertEqual(len(s["positions"]),2);self.assertLessEqual(D(s["margin"]),D(1000)*MAX_EXPOSURE)
        self.assertTrue(all(p["allocation"]["status"]=="paper_open" for p in s["positions"]))
        self.assertTrue(any(x.get("correlation_reduced") for x in r.values()))
        self.assertEqual(s["positions"][0]["entry_setup"]["status"],"verified")
        # Subsequent scan may not re-rank already decided bars or double-open.
        bulk_cycle(self.cfg,self.store,Public(),self.now)
        self.assertEqual(len(self.store.snapshot()["opportunity_ranks"]),4)
        self.assertEqual(len(self.store.snapshot()["positions"]),2)

    def test_stale_quote_and_freshness_deadline_fail_closed(self):
        t=self;fake_clock=[self.now]
        self.store.save_quotes({s:{"mark":"1","ts":self.now,"volume":"10000","change":"0"} for s in self.syms},self.now)
        class DelayedPublic:
            def active(self):return t.syms
            def candles(self,symbol,frame,now):return t.candles("1.04",220)
            def instrument(self,symbol):return replace(t.spec,symbol=symbol)
            def book(self,symbol,now):
                fake_clock[0]=t.now+90
                return t.book
        with patch("quantai.scanner.time.time",side_effect=lambda:fake_clock[0]):
            bulk_cycle(self.cfg,self.store,DelayedPublic())
        s=self.store.snapshot()
        self.assertFalse(s["positions"])
        self.assertEqual(s["scan_deferred"],"1")
        self.assertEqual(s["scan_count"],"3")
        self.assertFalse(s["opportunity_ranks"])
        with self.store.tx() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM scan_attempts WHERE symbol=?",(self.syms[-1],)).fetchone())
    def test_config_requires_public_opt_in(self):
        with self.assertRaises(ValueError):replace(self.cfg,paper_policy_v2=False)
        with self.assertRaises(ValueError):replace(self.cfg,bulk_scanner=False)

if __name__=="__main__":unittest.main()
