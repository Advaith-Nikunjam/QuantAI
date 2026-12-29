"""Operational candle revision recovery, using only deterministic mock public feeds."""
import tempfile,unittest,json
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from quantai.config import Config
from quantai.store import Store
from quantai.market import Candle,Instrument
from quantai.worker import cycle

class RevisionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.sym="B-TEST_USDT"
        self.cfg=Config(db=Path(self.tmp.name)/"test.sqlite3",source="coindcx",paper_entries=True,fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5,scan_limit=1,symbols=(self.sym,))
        self.store=Store(self.cfg)
        self.spec=Instrument(self.sym,D(".01"),D(".01"),D(6),D(".00059"),D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01"))
        self.now=1800000000
        self.bars=[Candle(self.now-(50-i)*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(48)]
        self.bars.extend([Candle(self.now-600,D("1.04"),D("1.041"),D("1.039"),D("1.04"),D(100)),Candle(self.now-300,D("1.05"),D("1.051"),D("1.049"),D("1.05"),D(100))])
        with self.store.tx() as c:self.store.set(c,"paused","false")
    def tearDown(self):self.tmp.cleanup()
    def run_cycle(self,bars,now):
        sym,spec=self.sym,self.spec
        class PublicFeed:
            def active(self):return [sym]
            def instrument(self,symbol):return spec
            def candles(self,symbol,frame,t):return bars
            def book(self,symbol,t):return {"ts":t,"bid":"1","ask":"1.0001","spread":".0001","bid_depth":"100000","ask_depth":"100000"}
        cycle(self.cfg,self.store,PublicFeed(),now)
    def test_revisions_are_journaled_without_archival_rewrite(self):
        self.store.update_market(self.sym,"5m",self.bars,self.now)
        revised=list(self.bars);revised[0]=replace(revised[0],volume=D(101))
        fresh=replace(revised[-1],ts=self.now)
        conflicts=self.store.update_market(self.sym,"5m",revised+[fresh],self.now+300,allow_revisions=True)
        self.assertEqual(conflicts,{self.bars[0].ts})
        with self.store.tx() as c:
            prior=json.loads(c.execute("SELECT body FROM archive WHERE bar_ts=?",(revised[0].ts,)).fetchone()[0])
            self.assertEqual(D(prior["volume"]),D(100))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM archive").fetchone()[0],51)
            self.assertEqual(D(json.loads(c.execute("SELECT body FROM candle_revisions").fetchone()[0])["volume"]),D(101))
            self.assertEqual(json.loads(c.execute("SELECT bars FROM market").fetchone()[0])[-1]["ts"],self.now)
        self.assertEqual(self.store.update_market(self.sym,"5m",self.bars+[fresh],self.now+301,allow_revisions=True),conflicts)
    def test_held_position_exits_after_conflict_and_missed_observations(self):
        self.run_cycle(self.bars,self.now)
        p=self.store.snapshot()["positions"][0]
        self.assertGreater(p["leverage"],1)
        with self.store.tx() as c:self.store.set(c,"paused","true")
        revised=list(self.bars);revised[0]=replace(revised[0],volume=D(101))
        later=[replace(revised[-1],ts=self.now+i*300) for i in range(7)]
        self.run_cycle(revised+later,self.now+2100)
        s=self.store.snapshot()
        self.assertEqual(s["feed"],"connected")
        self.assertFalse(s["positions"])
        self.assertEqual(len(s["trades"]),1)
        t=s["trades"][0]
        self.assertIn("Degraded observation recovery",t["reason"])
        self.assertIn("horizon reached",t["reason"])
        self.assertEqual(D(s["equity"]),D(1000)+D(t["net"]))
        self.run_cycle(revised+later,self.now+2101)
        self.assertEqual(len(self.store.snapshot()["trades"]),1)
    def test_recent_revision_blocks_new_signal_not_entire_feed(self):
        self.store.update_market(self.sym,"5m",self.bars,self.now-1)
        revised=list(self.bars);revised[-3]=replace(revised[-3],volume=D(101))
        self.run_cycle(revised,self.now)
        s=self.store.snapshot()
        self.assertEqual(s["feed"],"connected")
        self.assertFalse(s["positions"])
        self.assertEqual(s["decisions"][0]["reason"],"Candle revision in entry lookback")
        self.assertFalse(s["strategy_signals"])
    def test_old_revision_does_not_block_unaffected_lookback(self):
        self.store.update_market(self.sym,"5m",self.bars,self.now-1)
        revised=list(self.bars);revised[0]=replace(revised[0],volume=D(101))
        self.run_cycle(revised,self.now)
        self.assertEqual(len(self.store.snapshot()["positions"]),1)

if __name__=="__main__":unittest.main()
