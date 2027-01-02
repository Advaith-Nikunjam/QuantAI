import json, tempfile, unittest
from pathlib import Path
from decimal import Decimal as D
from quantai import adaptive as A, learning as L
from quantai.config import Config
from quantai.store import Store
from quantai.market import Candle

class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(Config(db=Path(self.tmp.name)/'db.sqlite3',source='coindcx',learning_enabled=True,funding_rate=D('.0001')))
        self.bar=1800000000; self.now=self.bar+10000;self.sym='B-TEST_USDT'
    def bars(self,c,start,end):
        for t in range(start,end+300,300):
            b=Candle(t,D(100),D(103),D(98),D(101),D(10))
            c.execute('INSERT OR IGNORE INTO archive VALUES(?,?,?,?,?)',(self.sym,'5m',t,json.dumps(b.json()),t+310))
    def actual(self,c,side=1,reason='Protective stop observed in completed bar'):
        bar=self.bar;closed=bar+600
        cid='actual-candidate';x={'x':[0]*len(L.FEATURES),'lookback_start':bar-9600,'baseline_side':side,'fee':'.00059','slip':'.0002','spread':'.001','funding':'.0001'}
        c.execute('INSERT INTO learning_candidates VALUES(?,?,?,?,?,?,?)',(cid,'run',self.sym,bar,bar+320,side,L.dumps(x)))
        c.execute('INSERT INTO learning_plans VALUES(?,?)',(cid,L.dumps({'entry':'100','stop':str(100-side),'target':str(100+2*side)})))
        o={'eligible':True,'symbol':self.sym,'side':side,'opened':bar,'closed':closed,'entry':'100','exit':str(100-side),'stop_at_exit':str(100-side),'target':str(100+2*side),'net_inr':'-4','net_bps':-40,'reason':reason}
        c.execute('INSERT INTO learning_actual VALUES(?,?,?,?)',('trade',cid,closed+320,L.dumps(o)))
        return c.execute('SELECT * FROM learning_actual').fetchone()
    def test_followup_waits_and_cannot_use_exit_bar(self):
        with self.s.tx() as c:
            r=self.actual(c);closed=self.bar+600
            self.bars(c,self.bar+300,closed+3600)
            self.assertIsNone(A.review_exit(c,r,closed+3600+300+L.REVIEW_DELAY-1))
            v=A.review_exit(c,r,self.now)
            self.assertTrue(v['eligible']);self.assertEqual(v['classification'],'target_later_observed')
            self.assertEqual(v['later_target_bar'],closed+300)
            self.assertEqual(len(v['counterfactuals']),4)
            # Both target and stop inside a bar: use stop first in replay.
            self.assertEqual(v['counterfactuals']['fixed_30m']['exit'],'stop')
    def test_missing_path_wait_and_revision_disqualify(self):
        with self.s.tx() as c:
            r=self.actual(c);closed=self.bar+600
            self.assertIsNone(A.review_exit(c,r,self.now))
            self.assertEqual(A.review_exit(c,r,closed+3600+300+A.MAX_WAIT)['reason'],'missing_path')
            self.bars(c,self.bar+300,closed+3600)
            c.execute('INSERT INTO ingestion_conflicts VALUES(?,?,?,?)',(self.sym,'5m',closed+300,self.now-1))
            self.assertEqual(A.review_exit(c,r,self.now)['reason'],'revision')
    def test_post_exit_review_is_immutable_and_separate(self):
        with self.s.tx() as c:
            self.actual(c);self.bars(c,self.bar+300,self.bar+4200)
        L.cycle(self.s,self.now);L.cycle(self.s,self.now+60)
        with self.s.tx() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM learning_exit_reviews').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM trades').fetchone()[0],0)
            self.assertEqual(A.report(c,self.now)['stop_followups'],{'target_later_observed':1})
            c.execute('INSERT INTO ingestion_conflicts VALUES(?,?,?,?)',(self.sym,'5m',self.bar+900,self.now+61))
            self.assertEqual(A.report(c,self.now+62)['excluded'],{'late_revision':1})
    def examples(self,c,n,start,available):
        for j in range(n):
            bar=start+j*3600;cid='c'+str(bar)
            x={'x':[float(j%4)]*len(L.FEATURES),'lookback_start':bar-9600,'baseline_side':1}
            c.execute('INSERT INTO learning_candidates VALUES(?,?,?,?,?,?,?)',(cid,'run',self.sym,bar,bar+320,1,L.dumps(x)))
            o={'eligible':True,'net_bps':float((j%4)-1)*20,'stress_bps':float((j%4)-1)*20-3,'exit':'stop' if j%4<2 else 'target'}
            c.execute('INSERT INTO learning_labels VALUES(?,?,?)',(cid,available,L.dumps(o)))
    def test_retrain_on_new_mature_data_not_every_cycle(self):
        now=self.now+400*3600
        with self.s.tx() as c:self.examples(c,300,self.bar,now-1)
        L.cycle(self.s,now)
        with self.s.tx() as c:
            first=L.get(c,'adaptive_proxy');self.assertIsNotNone(first)
            self.assertEqual(L.model(c,first)['family'],'adaptive_proxy')
            stop=L.get(c,'adaptive_stop_proxy');self.assertIsNotNone(stop)
            self.assertEqual(L.model(c,stop)['objective'],'stop')
            self.assertNotEqual(L.get(c,'trial'),first);self.assertIsNone(L.get(c,'approved'))
        L.cycle(self.s,now+3600)
        with self.s.tx() as c:
            self.assertEqual(L.get(c,'adaptive_proxy'),first)
            self.examples(c,20,self.bar+300*3600,now+3601)
        L.cycle(self.s,now+3900)
        with self.s.tx() as c:
            self.assertNotEqual(L.get(c,'adaptive_proxy'),first)
            self.assertIsNone(L.get(c,'approved'))
    def test_paired_compare_only_scores_before_outcome(self):
        with self.s.tx() as c:
            self.examples(c,1,self.bar,self.now)
            for mid,fam,score in [('a','adaptive_proxy',1),('b','proxy',-1)]:
                c.execute('INSERT INTO learning_models VALUES(?,?,?,?)',(mid,fam,self.bar,L.dumps({})))
                c.execute('INSERT INTO learning_predictions VALUES(?,?,?,?)',('c'+str(self.bar),mid,self.bar+320,score))
            self.assertEqual(A.paired_review(c,'proxy',self.now-1)['paired'],0)
            r=A.paired_review(c,'proxy',self.now)
            self.assertEqual(r['paired'],1);self.assertEqual(r['adaptive']['selected'],1)
            self.assertEqual(r['daily_reference']['mean_per_opportunity_bps'],0)
            c.execute('INSERT INTO learning_models VALUES(?,?,?,?)',('stop','adaptive_stop_proxy',self.bar,L.dumps({'training_stop_rate':.5})))
            c.execute('INSERT INTO learning_predictions VALUES(?,?,?,?)',('c'+str(self.bar),'stop',self.bar+320,1.))
            sr=A.stop_score_review(c,'proxy',self.now)
            self.assertEqual(sr['evaluated'],1);self.assertEqual(sr['squared_error'],0);self.assertEqual(sr['prevalence_error'],.25)
    def test_actual_net_and_stop_models_require_actual_labels(self):
        now=self.now+100*3600
        with self.s.tx() as c:
            self.examples(c,60,self.bar,now-1)
            for j,r in enumerate(c.execute('SELECT * FROM learning_candidates ORDER BY bar').fetchall()):
                label={'eligible':True,'net_bps':-30. if j%2 else 10.,'reason':'Protective stop observed in completed bar' if j%2 else 'Target observed in completed bar','symbol':self.sym,'side':1,'opened':r['bar'],'closed':r['bar']+300,'entry':'100','stop_at_exit':'99','target':'102','net_inr':'-3' if j%2 else '1'}
                c.execute('INSERT INTO learning_actual VALUES(?,?,?,?)',('a'+str(j),r['id'],now-1,L.dumps(label)))
        L.cycle(self.s,now)
        with self.s.tx() as c:
            self.assertIsNotNone(L.get(c,'adaptive_actual'));self.assertIsNotNone(L.get(c,'adaptive_stop_actual'))
            self.assertIsNone(L.get(c,'adaptive_proxy'));self.assertIsNone(L.get(c,'trial'));self.assertIsNone(L.get(c,'approved'))
    def test_recency_weights_change_fit(self):
        x=[0.]*len(L.FEATURES)
        rows=[(x,-10)]*150+[(x,10)]*150
        a=L.fit(rows,'proxy',self.now)
        b=L.fit(rows,'proxy',self.now,weights=[.2]*150+[1.]*150)
        self.assertAlmostEqual(a['intercept'],0);self.assertGreater(b['intercept'],0)
    def test_no_order_authority(self):
        with self.s.tx() as c:
            L.put(c,'adaptive_proxy','new-model')
            self.assertFalse(L.veto(c,self.s.cfg,self.sym,self.bar,1,self.now))
            self.assertIsNone(L.get(c,'approved'))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM positions').fetchone()[0],0)

if __name__=='__main__':unittest.main()
