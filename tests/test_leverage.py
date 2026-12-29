"""Unit tests for experimental paper leverage; no exchange orders or live network."""
import sqlite3,tempfile,unittest
from pathlib import Path
from decimal import Decimal as D
from dataclasses import replace
from quantai.config import Config
from quantai.engine import choose_size,guardian_size,maintenance_margin,tick
from quantai.market import Candle,Instrument,leverage_metadata
from quantai.store import Store

class LeverageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cfg=Config(db=Path(self.tmp.name)/"test.sqlite3",source="replay",paper_entries=True,fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5)
        self.store=Store(self.cfg)
        self.sym="B-TEST_USDT"
        self.spec=Instrument(self.sym,D(".01"),D(".01"),D(6),D(".00059"),D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01"))
        self.summary=self.store.snapshot()
    def tearDown(self): self.tmp.cleanup()
    def test_metadata_and_legacy(self):
        t=leverage_metadata({"dynamic_position_leverage_details":{"5":50000},"dynamic_safety_margin_details":{"50000":1.5},"liquidation_fee":1})
        self.assertEqual(t,(self.spec.leverage_tiers,self.spec.maintenance_tiers,self.spec.liquidation_fee))
        self.assertEqual(leverage_metadata({}), ((),(),None))
        self.assertEqual(Instrument.from_json(self.spec.json()),self.spec)
        x=self.spec.json()
        for key in ("leverage_tiers","maintenance_tiers","liquidation_fee"):del x[key]
        self.assertEqual(Instrument.from_json(x).leverage_tiers,())
        self.assertEqual(maintenance_margin(D(60000),((D(50000),D(".015")),(D(100000),D(".02")))),D(950))
    def test_minimum_and_adaptive_sizing(self):
        p=D(1);stop=D(".992")
        self.assertEqual(guardian_size(self.summary,p,stop,D(100),self.spec)[0],0)
        qty,L,_=choose_size(self.summary,p,stop,self.cfg,self.spec)
        self.assertGreaterEqual(L,3);self.assertLessEqual(L,5)
        self.assertGreaterEqual(qty*p,D(6))
        notional=qty*p*100
        self.assertLessEqual(notional*(D(".008")+2*(self.spec.taker_fee+self.cfg.slippage)+self.cfg.funding_rate),D(10))
        self.assertLessEqual(notional*(D(1)/L+self.spec.taker_fee),D(300))
        self.assertTrue(all(guardian_size(self.summary,p,stop,D(100),self.spec,self.cfg.slippage,k,self.cfg.funding_rate)[0]<qty for k in range(1,L)))
    def test_metadata_and_venue_cap_fail_closed(self):
        no=replace(self.spec,leverage_tiers=(),maintenance_tiers=(),liquidation_fee=None)
        self.assertEqual(choose_size(self.summary,D(1),D(".992"),self.cfg,no)[0],0)
        cap=replace(self.spec,leverage_tiers=((D(2),D(50000)),))
        self.assertEqual(choose_size(self.summary,D(1),D(".992"),self.cfg,cap)[0],0)
        unsafe=replace(self.spec,maintenance_tiers=((D(50000),D(".40")),))
        self.assertEqual(choose_size(self.summary,D(1),D(".992"),self.cfg,unsafe)[0],0)
        with self.assertRaises(ValueError):replace(self.cfg,max_paper_leverage=6)
    def open_trade(self):
        self.store.save_instrument(self.spec)
        with self.store.tx() as c:
            self.store.set(c,"paused","false");self.store.set(c,"feed","connected")
        now=1800000000; start=now-40*300
        bars=[Candle(start+i*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(38)]
        bars.extend([Candle(now-600,D("1.04"),D("1.041"),D("1.039"),D("1.04"),D(100)),Candle(now-300,D("1.05"),D("1.051"),D("1.049"),D("1.05"),D(100))])
        tick(self.store,{self.sym:bars},now)
        self.assertEqual(len(self.store.snapshot()["positions"]),1)
        p=self.store.snapshot()["positions"][0]
        self.assertGreater(p["leverage"],1)
        notional=D(p["entry"])*D(p["qty"])*D(p["fx"])
        self.assertEqual(D(p["margin"]),notional/D(p["leverage"]))
        self.assertEqual(D(p["entry_fee"]),notional*self.spec.taker_fee)
        self.assertLessEqual(D(p["margin"]),D(300))
        return bars,p,now
    def test_stop_and_full_notional_cost_accounting(self):
        bars,p,now=self.open_trade()
        close=D(p["stop"])*D(".999")
        new=Candle(now,close,close*D("1.001"),close*D(".999"),close,D(100))
        tick(self.store,{self.sym:bars+[new]},now+300)
        s=self.store.snapshot();self.assertFalse(s["positions"]);self.assertEqual(len(s["trades"]),1)
        t=s["trades"][0];self.assertEqual(t["leverage"],p["leverage"])
        self.assertIn("Protective stop",t["reason"])
        self.assertEqual(D(s["equity"]),D(1000)+D(t["net"]))
        tick(self.store,{self.sym:bars+[new]},now+300)
        self.assertEqual(len(self.store.snapshot()["trades"]),1)
    def test_conservative_liquidation_precedes_stop(self):
        bars,p,now=self.open_trade()
        new=Candle(now,D(".7"),D(".9"),D(".6"),D(".7"),D(100))
        tick(self.store,{self.sym:bars+[new]},now+300)
        s=self.store.snapshot();self.assertFalse(s["positions"]);self.assertEqual(len(s["trades"]),1)
        t=s["trades"][0];self.assertIn("Modeled liquidation",t["reason"])
        self.assertEqual(D(t["exit"]),D(".6")*(1-self.cfg.slippage))
        self.assertEqual(D(s["equity"]),D(1000)+D(t["net"]))
    def test_upgrade_legacy_schema_preserves_balance(self):
        db=Path(self.tmp.name)/"legacy.sqlite3"
        with sqlite3.connect(db) as c:
            c.execute("CREATE TABLE positions(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT UNIQUE,side INTEGER,qty TEXT,entry TEXT,stop TEXT,target TEXT,margin TEXT,fx TEXT,fee_rate TEXT,mark TEXT,opened INTEGER,entry_fee TEXT,peak TEXT)")
            c.execute("CREATE TABLE trades(id INTEGER PRIMARY KEY,symbol TEXT,side INTEGER,qty TEXT,entry TEXT,exit TEXT,net TEXT,fees TEXT,opened INTEGER,closed INTEGER,reason TEXT)")
            c.execute("INSERT INTO trades VALUES(1,'B-OLD_USDT',1,'1','1','2','1','0',1,2,'legacy')")
        cfg=replace(self.cfg,db=db)
        migrated=Store(cfg);self.assertEqual(migrated.snapshot()["trades"][0]["leverage"],1)
        self.assertEqual(Store(cfg).snapshot()["trades"][0]["reason"],"legacy")

if __name__=="__main__":unittest.main()
