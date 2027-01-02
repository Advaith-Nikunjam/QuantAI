"""Simulated public-paper fixtures; never send market or execution requests."""
import tempfile,unittest
from pathlib import Path
from decimal import Decimal as D
from dataclasses import replace
from fastapi.testclient import TestClient
from quantai.config import Config
from quantai.store import Store
from quantai.engine import tick,guardian_size,MAX_EXPOSURE
from quantai.market import Candle,Instrument
from quantai.paper_loss_mode import change,bypassed,KEY
from quantai import validation,learning
from quantai.api import create_app

class PaperLossModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.now=1800000000
        self.cfg=Config(db=Path(self.tmp.name)/'run.sqlite3',source='coindcx',paper_entries=True,
            learning_enabled=True,fx_inr=D(100),funding_rate=D('.0001'),paper_policy_v2=True)
        self.s=Store(self.cfg)
        self.sym='B-TEST_USDT'
        self.spec=Instrument(self.sym,D('.01'),D('.01'),D('.5'),D('.00059'),D(1000),D(1))
        self.s.save_instrument(self.spec)
        self.bars=[Candle(self.now-(40-i)*300,D(1),D('1.001'),D('.999'),D(1),D(100)) for i in range(38)]
        self.bars.extend([Candle(self.now-600,D('1.04'),D('1.041'),D('1.039'),D('1.04'),D(200)),Candle(self.now-300,D('1.05'),D('1.051'),D('1.049'),D('1.05'),D(200))])
        with self.s.tx() as c:
            self.s.set(c,'feed','connected')
            c.execute('INSERT INTO books VALUES(?,?,?)',(self.sym,'{"ts":'+str(self.now)+',"spread":"0.001","ask_depth":"100000","bid_depth":"100000"}',self.now))
    def loss(self,amount,ts):
        with self.s.tx() as c:self.s.ledger(c,'close',D(amount),'fixture-loss',ts)
    def resume(self):
        with self.s.tx() as c:self.s.set(c,'paused','false')
    def test_drawdown_default_blocked_then_exploratory_opens_without_reset(self):
        self.loss('-60',self.now-86400)
        q,why=guardian_size({'equity':'940','free':'940','margin':'0','drawdown':'.06'},D(1),D('.99'),D(100),self.spec)
        self.assertEqual(q,0);self.assertIn('Drawdown',why)
        self.assertTrue(self.s.snapshot()['guardian_status']['drawdown_blocked'])
        client=TestClient(create_app(self.cfg))
        self.assertEqual(client.post('/api/control',json={'paused':False}).status_code,409)
        r=client.post('/api/paper-research/loss-mode',json={'bypass':True})
        self.assertEqual(r.status_code,200);self.assertTrue(r.json()['bypassed']);self.assertTrue(r.json()['paused'])
        self.assertEqual(client.get('/api/state').json()['equity'],'940')
        g=client.get('/api/state').json()['guardian_status']
        self.assertTrue(g['drawdown_limit_reached']);self.assertFalse(g['drawdown_blocked'])
        self.assertEqual(client.post('/api/control',json={'paused':False}).status_code,200)
        tick(self.s,{self.sym:self.bars},self.now)
        state=self.s.snapshot();self.assertEqual(len(state['positions']),1, state['decisions'])
        self.assertLessEqual(D(state['margin']),D('940')*MAX_EXPOSURE)
        self.assertTrue(any('exploratory paper loss limits bypassed' in d['reason'] for d in state['decisions']))
        with self.s.tx() as c:self.assertEqual(c.execute("SELECT amount FROM ledger WHERE event_key='fixture-loss'").fetchone()[0],'-60')
    def test_browser_json_content_type_required(self):
        client=TestClient(create_app(self.cfg))
        bad=client.post('/api/paper-research/loss-mode',content='{"bypass":true}',headers={'Content-Type':'text/plain;charset=UTF-8'})
        self.assertEqual(bad.status_code,422)
        with self.s.tx() as c:self.assertFalse(bypassed(c,self.cfg))
        good=client.post('/api/paper-research/loss-mode',content='{"bypass":true}',headers={'Content-Type':'application/json'})
        self.assertEqual(good.status_code,200)
        self.assertTrue(good.json()['bypassed'])
        self.assertTrue(good.json()['paused'])
    def test_daily_stop_protected(self):
        self.loss('-25',self.now//86400*86400)
        self.resume();tick(self.s,{self.sym:self.bars},self.now)
        state=self.s.snapshot()
        self.assertFalse(state['positions'])
        self.assertTrue(any(d['reason']=='Daily loss circuit breaker' for d in state['decisions']))
    def test_daily_stop_bypassed_but_capital_and_freshness_still_enforced(self):
        self.loss('-25',self.now//86400*86400)
        change(self.s,True,self.now);self.resume()
        tick(self.s,{self.sym:self.bars},self.now)
        self.assertEqual(len(self.s.snapshot()['positions']),1)
        with self.s.tx() as c:self.assertTrue(bypassed(c,self.cfg))
        q,why=guardian_size({'equity':'0','free':'0','margin':'0','drawdown':'1'},D(1),D('.99'),D(100),self.spec,enforce_drawdown=False)
        self.assertEqual(q,0);self.assertIn('Capital',why)
    def test_stale_candles_still_rejected_while_bypassed(self):
        change(self.s,True,self.now);self.resume()
        tick(self.s,{self.sym:self.bars},self.now+121)
        state=self.s.snapshot();self.assertFalse(state['positions'])
        self.assertTrue(any('entry window' in d['reason'] or 'Stale' in d['reason'] for d in state['decisions']))
    def test_switch_requires_pause_and_flat_and_freeze_blocked(self):
        self.resume()
        with self.assertRaisesRegex(ValueError,'Pause'):change(self.s,True,self.now)
        with self.s.tx() as c:self.s.set(c,'paused','true')
        change(self.s,True,self.now)
        with self.assertRaisesRegex(ValueError,'Restore'):validation.start(self.s,self.now)
        with self.assertRaisesRegex(ValueError,'Restore'):learning.approve(self.s,'not-a-model',self.now)
        change(self.s,False,self.now+1)
        with self.s.tx() as c:
            self.assertFalse(bypassed(c,self.cfg));self.assertEqual(c.execute('SELECT COUNT(*) FROM paper_loss_mode_events').fetchone()[0],2)
            c.execute("INSERT INTO validation VALUES(1,?,?,?,?)",(self.now,'fixture',0,'1000'))
        with self.assertRaisesRegex(ValueError,'unfrozen'):change(self.s,True,self.now)
    def test_restore_does_not_clear_drawdown(self):
        self.loss('-60',self.now-86400)
        change(self.s,True,self.now);change(self.s,False,self.now+1)
        self.assertEqual(self.s.snapshot()['equity'],'940')
        with TestClient(create_app(self.cfg)) as client:
            self.assertEqual(client.post('/api/control',json={'paused':False}).status_code,409)
    def test_config_and_authentication_fail_closed(self):
        s=Store(replace(self.cfg,api_token='private',learning_enabled=False))
        with self.assertRaisesRegex(ValueError,'Shadow learning'):change(s,True,self.now)
        with TestClient(create_app(replace(self.cfg,api_token='private'))) as client:
            self.assertEqual(client.post('/api/paper-research/loss-mode',json={'bypass':True}).status_code,401)
        change(self.s,True,self.now)
        with self.s.tx() as c:self.assertFalse(bypassed(c,replace(self.cfg,learning_gate=True)))

if __name__=='__main__':unittest.main()
