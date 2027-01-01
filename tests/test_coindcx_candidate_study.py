import contextlib, hashlib, io, json, tempfile, unittest
from pathlib import Path
from decimal import Decimal as D
from quantai.config import Config
from quantai.market import Instrument
from quantai.store import Store
from quantai.strategies import VERSIONS
from infra.coindcx_candidate_study import side_rules, outcome, study

def bar(o,h,l,c):
    return {k:D(v) for k,v in zip(("open","high","low","close"),(o,h,l,c))}|{"volume":D(10)}

class CoinDCXStudyTests(unittest.TestCase):
    def test_confirm_requires_followthrough_and_trend(self):
        prior=bar("99","101","98","100")
        entry=bar("100","102","99","101")
        votes={"baseline":1,"trend":-1,"ensemble":0}
        rules=side_rules(votes,prior,entry)
        self.assertEqual(rules["confirm"],1)
        self.assertFalse(rules["trend_agree"])
        self.assertFalse(rules["confirm+trend"])
        self.assertFalse(side_rules(votes,prior,bar("100","103","99","100"))["confirm"])
        short=side_rules({"baseline":-1,"trend":-1},prior,bar("100","101","97","98"))
        self.assertEqual(short["confirm+trend"],-1)

    def test_stop_first_and_costs(self):
        entry=bar("100","101","99","100")
        both=bar("100","103","97","100")
        fast=[both]*6
        got,reason=outcome(entry,fast,1,D(".001"),D(".0007"),D(0),D(".005"),"fixed",0)
        stress,_=outcome(entry,fast,1,D(".001"),D(".0014"),D(0),D(".005"),"fixed",0)
        self.assertEqual(reason,"stop")
        self.assertLess(got,0)
        self.assertLess(stress,got)

    def test_study_uses_logged_votes_and_preserves_database(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg=Config(db=Path(directory)/"fixture.sqlite3",source="coindcx",funding_rate=D(".0001"))
            store=Store(cfg);now=1798848000;symbol="B-TEST_USDT"
            store.save_instrument(Instrument(symbol,D(".01"),D(".01"),D(6),D(".00059"),D(1000),D(1)))
            points=[now-2*86400,now-3600]
            with store.tx() as c:
                for point in points:
                    for t in range(point-15*300,point+7*300,300):
                        b=bar("100","101","99","100") if t<point else bar("100","102","99","101")
                        c.execute("INSERT INTO archive VALUES(?,?,?,?,?)",(symbol,"5m",t,json.dumps({k:str(v) for k,v in b.items()}),t+310))
                    for name in ("baseline","trend","ensemble"):
                        c.execute("INSERT INTO strategy_signals VALUES(?,?,?,?,?,?,?,?)",(symbol,point,name,VERSIONS[name],1,"1","fixture",point+320))
                c.execute("INSERT INTO ingestion_conflicts VALUES(?,?,?,?)",(symbol,"5m",points[-1]+300,points[-1]+610))
            digest=lambda:hashlib.sha256(cfg.db.read_bytes()).hexdigest()
            before=digest();result=io.StringIO()
            with contextlib.redirect_stdout(result):study(cfg,now)
            self.assertEqual(before,digest())
            output=result.getvalue()
            self.assertIn("comparable signal bars 2; future revised paths 1",output)
            self.assertIn("confirm+trend/fixed: 1 /",output)
            self.assertIn("No policy promotion",output)
            self.assertIn("FIRST OBSERVATION AGE",output)

if __name__=="__main__":unittest.main()
