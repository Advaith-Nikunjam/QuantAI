import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from quantai.config import Config
from quantai.store import Store
from infra.paper_diagnostic import audit


class PaperDiagnosticTests(unittest.TestCase):
    def test_read_only_populated_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=Config(db=Path(directory)/"diagnostic.sqlite3",source="coindcx")
            store=Store(cfg)
            now=1798848000
            with store.tx() as c:
                c.execute("INSERT INTO decisions(symbol,bar,state,reason,score,event_key,ts) VALUES(?,?,?,?,?,?,?)",
                          ("B-TEST_USDT",now-300,"rejected","Drawdown circuit breaker","0","entry:test",now))
                c.execute("INSERT INTO trades(symbol,side,qty,entry,exit,net,fees,opened,closed,reason,leverage) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          ("B-TEST_USDT",1,"1","100","100.1","-1","2",now-3600,now-1800,"Paper research horizon reached",3))
                c.execute("INSERT INTO opportunity_ranks VALUES(?,?,?,?)",("B-TEST_USDT",now-3600,now-3600,'{"quality":"72.5"}'))
            digest=lambda:hashlib.sha256(cfg.db.read_bytes()).hexdigest()
            before=digest()
            stream=io.StringIO()
            with contextlib.redirect_stdout(stream):
                audit(cfg,now)
            output=stream.getvalue()
            self.assertEqual(before,digest())
            for expected in ("Drawdown circuit breaker","W/L/flat=0/1/0","fees 2.00","q=72.5 TIME","before fees (after modeled slip/funding): 1"):
                self.assertIn(expected,output)
            self.assertNotIn("api_token",output)
