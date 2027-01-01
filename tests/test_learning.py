import json,tempfile,unittest
from dataclasses import replace
from pathlib import Path
from decimal import Decimal as D
from quantai import learning
from quantai.config import Config
from quantai.store import Store
from quantai.market import Candle,Instrument
from quantai.strategies import VERSIONS
from quantai.paper_runs import create_run
from fastapi.testclient import TestClient

class LearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.cfg=Config(db=Path(self.tmp.name)/'test.sqlite3',source='coindcx',learning_enabled=True,paper_policy_v2=True,funding_rate=D('.0001'),fx_inr=D(90),api_token='test')
        self.s=Store(self.cfg);self.bar=1798848000;self.now=self.bar+320;self.sym='B-TEST_USDT'
        self.s.save_instrument(Instrument(self.sym,D('.01'),D('.01'),D(6),D('.00059'),D(1000),D(1)))
        self.bars=[Candle(t,D('100'),D('101'),D('99'),D('100'),D(10)) for t in range(self.bar-32*300,self.bar+300,300)]
        self.votes={k:(1 if k=='baseline' else -1 if k=='trend' else 0,D('.01'),'fixture') for k in VERSIONS}
        with self.s.tx() as c:c.execute('INSERT INTO books VALUES(?,?,?)',(self.sym,json.dumps({'spread':'.001','ts':self.now}),self.now))
    def capture(self):
        with self.s.tx() as c:
            learning.capture(c,self.cfg,self.sym,self.bars,self.votes,self.now)
            return list(c.execute('SELECT * FROM learning_candidates ORDER BY side'))
    def future(self,conflict=False):
        with self.s.tx() as c:
            for i in range(1,7):
                b=Candle(self.bar+i*300,D(100),D(102),D(99),D(101),D(10))
                c.execute('INSERT INTO archive VALUES(?,?,?,?,?)',(self.sym,'5m',b.ts,json.dumps(b.json()),b.ts+310))
            if conflict:c.execute('INSERT INTO ingestion_conflicts VALUES(?,?,?,?)',(self.sym,'5m',self.bar+300,self.bar+640))
    def test_snapshot_immutable_and_shadow_no_order_authority(self):
        rows=self.capture();self.assertEqual(len(rows),2)
        original=rows[0]['body'];self.votes['trend']=(1,D(9),'changed')
        self.capture()
        with self.s.tx() as c:
            self.assertEqual(c.execute('SELECT body FROM learning_candidates WHERE id=?',(rows[0]['id'],)).fetchone()[0],original)
            self.assertFalse(learning.veto(c,self.cfg,self.sym,self.bar,1,self.now))
            self.assertTrue(learning.veto(c,replace(self.cfg,learning_gate=True),self.sym,self.bar,1,self.now))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM positions').fetchone()[0],0)
    def test_future_labels_only_after_maturity(self):
        self.capture();self.future()
        learning.cycle(self.s,self.bar+7*300)
        self.assertEqual(learning.status(self.s)['mature_outcomes'],0)
        cutoff=self.bar+7*300+learning.REVIEW_DELAY
        learning.cycle(self.s,cutoff)
        with self.s.tx() as c:
            labels=list(c.execute('SELECT * FROM learning_labels'))
            self.assertEqual(len(labels),2)
            for r in labels:
                o=json.loads(r['body']);self.assertTrue(o['eligible']);self.assertLessEqual(o['stress_bps'],o['net_bps']);self.assertEqual(r['available'],cutoff)
            self.assertFalse(learning.training_rows(c,'proxy',cutoff))
            self.assertEqual(len(learning.training_rows(c,'proxy',cutoff+1)),2)
        learning.cycle(self.s,cutoff+60);self.assertEqual(learning.status(self.s)['mature_outcomes'],2)
    def test_revision_blocks_feedback_training(self):
        self.capture();self.future(True);learning.cycle(self.s,self.bar+7*300+learning.REVIEW_DELAY)
        with self.s.tx() as c:
            self.assertTrue(all(not json.loads(r[0])['eligible'] for r in c.execute('SELECT body FROM learning_labels')))
            self.assertEqual(learning.training_rows(c,'proxy',self.bar+10000),[])
    def test_actual_feedback_is_separate(self):
        self.capture();self.future()
        p={'symbol':self.sym,'side':1,'opened':self.bar,'margin':'200','leverage':4,'entry':'100','stop':'99','target':'102','hold_policy':'fixed-30m'}
        end=self.bar+3*300
        with self.s.tx() as c:
            learning.record_decision(c,self.sym,self.bar,'paper_open','observed setup',self.now)
            learning.record_plan(c,self.cfg,self.sym,self.bar,1,D(100),D(99),D(102),D(8),D(200),4,D(1),'fixed-30m')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM learning_decisions').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM learning_plans').fetchone()[0],1)
            learning.record_actual(c,self.cfg,p,1,'Protective stop observed in completed bar',D(-4),D(1),D(99),end,end+320)
            row=json.loads(c.execute('SELECT body FROM learning_actual').fetchone()[0])
            self.assertEqual(row['net_bps'],-50);self.assertTrue(row['eligible']);self.assertIsNotNone(row['mfe_bps'])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM learning_labels').fetchone()[0],0)
            self.assertEqual(len(learning.training_rows(c,'actual',end+330)),1)
            self.assertEqual(learning.training_rows(c,'proxy',end+330),[])
    def test_small_sample_and_causal_model_fit(self):
        x=[float(i) for i in range(len(learning.FEATURES))]
        self.assertIsNone(learning.fit([(x,10)]*299,'proxy',self.now))
        rows=[([v+(j%5) for v in x],float((j%5)-2)*20) for j in range(300)]
        m=learning.fit(rows,'proxy',self.now);self.assertIsNotNone(m)
        self.assertGreater(learning.score(m,[v+4 for v in x]),learning.score(m,x))
        with self.assertRaises(ValueError):learning.approve(self.s,m['id'],self.now)
    def test_learning_data_survives_explicit_rollover(self):
        self.capture()
        with self.s.tx() as c:
            self.s.ledger(c,'close',D(-60),'loss',self.now)
        dest=Path(self.tmp.name)/'paper-run-test.sqlite3'
        create_run(self.cfg,dest,'New research after stopped account',self.now)
        new=Store(replace(self.cfg,db=dest))
        self.assertEqual(learning.status(new)['candidates'],2)
        with new.tx() as c:self.assertEqual(new.summary(c)['equity'],'1000')
    def test_api_is_authenticated_and_status_is_not_promotion(self):
        from quantai.api import create_app
        client=TestClient(create_app(self.cfg))
        self.assertEqual(client.get('/api/learning').status_code,401)
        r=client.get('/api/learning',headers={'Authorization':'Bearer test'})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()['mode'],'shadow_only');self.assertFalse(r.json()['review']['qualified'])

if __name__=='__main__':unittest.main()
