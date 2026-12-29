"""Read-only active-position view, no network and no change to execution."""
import tempfile,unittest
from pathlib import Path
from decimal import Decimal as D
from dataclasses import replace
from quantai.config import Config
from quantai.engine import tick
from quantai.market import Candle,Instrument
from quantai.store import Store


class PositionViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cfg=Config(db=Path(self.tmp.name)/"test.sqlite3",source="replay",paper_entries=True,
                        fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5)
        self.store=Store(self.cfg)
        self.sym="B-TEST_USDT"
        self.store.save_instrument(Instrument(self.sym,D(".01"),D(".01"),D(6),D(".00059"),
                          D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01")))
        with self.store.tx() as c:
            self.store.set(c,"paused","false");self.store.set(c,"feed","connected")
    def tearDown(self):self.tmp.cleanup()

    def open(self,side=1,archived=True,strategy="baseline"):
        if strategy!="baseline":
            self.cfg=replace(self.cfg,strategy=strategy)
            self.store=Store(self.cfg)
        now=1800000000
        bars=[Candle(now-(40-i)*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(38)]
        for t,v in ((now-600,D(1)+side*D(".04")),(now-300,D(1)+side*D(".05"))):
            bars.append(Candle(t,v,v+D(".001"),v-D(".001"),v,D(200)))
        if archived:self.store.update_market(self.sym,"5m",bars,now)
        tick(self.store,{self.sym:bars},now)
        data=self.store.snapshot()
        self.assertEqual(len(data["positions"]),1)
        return data["positions"][0],bars,now

    def check_projection(self,p):
        side=D(p["side"]);quantity=D(p["qty"]);fx=D(p["fx"])
        proj=p["outcome_projection"]
        for prefix,level in (("tp","target"),("sl","stop")):
            px=D(p[level])*(1-side*self.cfg.slippage)
            expected=(px-D(p["entry"]))*quantity*fx*side-px*quantity*fx*D(p["fee_rate"])-D(p["entry_fee"])+D(proj["funding_inr"])
            self.assertEqual(D(proj[prefix+"_net_inr"]),expected)
            self.assertEqual(D(proj[prefix+"_fill_proxy"]),px)

    def test_long_projection_and_setup(self):
        p,bars,now=self.open()
        self.check_projection(p)
        s=p["entry_setup"]
        self.assertEqual(s["status"],"verified")
        self.assertEqual(s["label"],"Range breakout")
        self.assertEqual(s["signal_ts"],now-600)
        self.assertEqual(s["entry_bar"],now-300)
        self.assertEqual(s["range"]["high"],"1.001")
        self.assertEqual(s["range"]["low"],"0.999")
        self.assertGreater(D(p["outcome_projection"]["tp_net_inr"]),0)
        self.assertLess(D(p["outcome_projection"]["sl_net_inr"]),0)
        with self.store.tx() as c:
            self.store.ledger(c,"modeled_funding",D(".12"),f"funding:{p['id']}:1800000000",now)
            c.execute("UPDATE positions SET stop=?", (str(D(p["entry"])*D("1.01")),))
            ledger_before=c.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
        p=self.store.snapshot()["positions"][0]
        self.check_projection(p)
        self.assertEqual(p["outcome_projection"]["funding_inr"],"0.12")
        self.assertGreater(D(p["outcome_projection"]["sl_net_inr"]),0)
        with self.store.tx() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM ledger").fetchone()[0],ledger_before)
        self.store.update_market(self.sym,"5m",bars[:10]+[replace(bars[10],volume=D(101))]+bars[11:],now+1,allow_revisions=True)
        self.assertEqual(self.store.snapshot()["positions"][0]["entry_setup"]["status"],"unavailable")
    def test_short_projection_and_setup(self):
        p,_,_=self.open(-1)
        self.check_projection(p)
        self.assertEqual(p["entry_setup"]["label"],"Range breakdown")
        self.assertGreater(D(p["outcome_projection"]["tp_net_inr"]),0)
        self.assertLess(D(p["outcome_projection"]["sl_net_inr"]),0)
    def test_missing_archive(self):
        p,_,_=self.open(archived=False)
        self.check_projection(p)
        self.assertEqual(p["entry_setup"]["status"],"unavailable")
    def test_momentum_setup(self):
        p,_,_=self.open(strategy="momentum")
        self.check_projection(p)
        s=p["entry_setup"]
        self.assertEqual(s["status"],"verified")
        self.assertIsNotNone(s["momentum"])
        self.assertNotIn("range",s)


if __name__=="__main__":unittest.main()
