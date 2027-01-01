import contextlib,hashlib,io,tempfile,time,unittest
from pathlib import Path
from decimal import Decimal as D
from quantai.config import Config
from quantai.store import Store
from quantai.market import Candle
from infra.paper_forensics import audit

class IncidentForensicsTests(unittest.TestCase):
    def test_guardian_reports_peak_drawdown_and_daily_limit_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=Config(db=Path(directory)/"audit.sqlite3",source="coindcx",paper_entries=True)
            store=Store(cfg)
            now=int(time.time());day=now//86400*86400
            with store.tx() as c:
                store.set(c,"paused","false")
                store.ledger(c,"close",D("-46.69"),"historic-loss",day-100)
                c.execute("INSERT INTO equity VALUES(?,?)",(day-200,"1004.55"))
            g=store.snapshot()["guardian_status"]
            self.assertTrue(g["drawdown_blocked"])
            self.assertFalse(g["utc_day_loss_limit_reached"])
            self.assertAlmostEqual(float(g["drawdown"])*100,5.1008,places=3)
            self.assertEqual(g["entry_window_seconds"],120)
            with store.tx() as c:
                store.ledger(c,"close",D("-20"),"daily-loss",now)
            self.assertTrue(store.snapshot()["guardian_status"]["utc_day_loss_limit_reached"])

    def test_forensics_revisions_and_price_excursions_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=Config(db=Path(directory)/"audit.sqlite3",source="coindcx")
            store=Store(cfg)
            now=1798848000; sym="B-TEST_USDT"; bar=now-900
            original=Candle(bar,D(100),D(101),D(99),D(100),D(10))
            revised=Candle(bar,D(100),D(101),D(99),D(100),D(11))
            store.update_market(sym,"5m",[original],bar+305,allow_revisions=True)
            store.update_market(sym,"5m",[revised],now,allow_revisions=True)
            with store.tx() as c:
                c.execute("INSERT INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)",
                          (sym,bar,"rejected","Stale","0","entry:test",now))
                c.execute("INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (sym,1,"1","100","99","-1","0",bar-300,bar,"Protective stop observed in completed bar"))
            digest=lambda:hashlib.sha256(cfg.db.read_bytes()).hexdigest()
            before=digest();stream=io.StringIO()
            with contextlib.redirect_stdout(stream):audit(cfg,now)
            self.assertEqual(before,digest())
            self.assertIn("OHLC changed: 0 | volume only: 1",stream.getvalue())
            self.assertIn("TEST L -1.00 -1.00 1.00 1/1 revised",stream.getvalue())

if __name__=="__main__":unittest.main()
