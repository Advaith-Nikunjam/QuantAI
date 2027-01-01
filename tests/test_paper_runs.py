import hashlib,json,tempfile,unittest
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from fastapi.testclient import TestClient
from quantai.api import create_app
from quantai.config import Config
from quantai.paper_runs import create_run
from quantai.store import Store

class PaperRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name);self.cfg=Config(db=self.path/'quantai.sqlite3',source='coindcx',paper_entries=True,initial_inr=D('1000'))
        self.store=Store(self.cfg)
        with self.store.tx() as c:
            self.store.set(c,'paused','true')
            self.store.ledger(c,'close',D('-46.69'),'fixture-close',1798848000)
            c.execute('INSERT INTO equity VALUES(?,?)',(1798848000,'1004.55'))
            c.execute('INSERT INTO trades(id,symbol,net) VALUES(?,?,?)',(1,'B-BTC_USDT','-46.69'))
            c.execute('INSERT INTO archive VALUES(?,?,?,?,?)',('B-BTC_USDT','5m',1798847700,'{}',1798848000))
            c.execute('INSERT INTO ingestion_conflicts VALUES(?,?,?,?)',('B-BTC_USDT','5m',1798847700,1798848010))
            c.execute('INSERT INTO candle_revisions VALUES(?,?,?,?,?)',('B-BTC_USDT','5m',1798847700,1798848010,'{}'))
            c.execute('INSERT INTO validation VALUES(1,?,?,?,?)',(1798848000,'old-frozen',1,'1000'))
            self.store.set(c,'feed','connected')
    def digest(self):return hashlib.sha256(self.cfg.db.read_bytes()).hexdigest()
    def test_new_run_retains_old_data_and_protection(self):
        before=self.digest();dest=self.path/'paper-run-new.sqlite3'
        result=create_run(self.cfg,dest,'Explicit independent research after drawdown',now=1798850000)
        self.assertEqual(self.digest(),before);self.assertEqual(result['previous']['equity'],'953.31');self.assertTrue(result['paused'])
        fresh=Store(replace(self.cfg,db=dest));s=fresh.snapshot()
        self.assertEqual((s['equity'],s['realized'],s['drawdown'],s['paused']),('1000','0','0','true'))
        self.assertEqual(s['completed_paper_runs'][0]['net'],'-46.69');self.assertEqual(s['completed_paper_runs'][0]['closed_trades'],1)
        self.assertEqual(s['feed'],'not_connected');self.assertEqual(s['archive_count'],1);self.assertEqual(s['trades'],[])
        with fresh.tx() as c:
            for name in ('ingestion_conflicts','candle_revisions'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+name).fetchone()[0],1)
            for name in ('positions','trades','validation','worker_lease','quotes','decisions'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+name).fetchone()[0],0)
        with self.assertRaises(FileExistsError):create_run(self.cfg,dest,'Explicit independent research after drawdown')
        self.assertEqual(self.digest(),before)
    def test_requires_pause_flat_drawdown(self):
        dest=self.path/'paper-run-new.sqlite3'
        with self.store.tx() as c:self.store.set(c,'paused','false')
        with self.assertRaisesRegex(ValueError,'Pause'):create_run(self.cfg,dest,'Explicit independent research after drawdown')
        with self.store.tx() as c:
            self.store.set(c,'paused','true');c.execute('INSERT INTO positions(symbol) VALUES(?)',('B-BTC_USDT',))
        with self.assertRaisesRegex(ValueError,'flat'):create_run(self.cfg,dest,'Explicit independent research after drawdown')
        with self.store.tx() as c:
            c.execute('DELETE FROM positions');self.store.ledger(c,'close',D('30'),'fixture-recovery',1798848000)
        with self.assertRaisesRegex(ValueError,'drawdown'):create_run(self.cfg,dest,'Explicit independent research after drawdown')
        self.assertFalse(dest.exists())
    def test_resume_blocked_on_stopped_run(self):
        with TestClient(create_app(self.cfg)) as client:
            response=client.post('/api/control',json={'paused':False});self.assertEqual(response.status_code,409)
            self.assertEqual(client.get('/api/state').json()['paused'],'true')
