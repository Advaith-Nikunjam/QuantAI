import tempfile,unittest,time,json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from fastapi.testclient import TestClient
import httpx
from quantai.config import Config
from quantai.store import Store
from quantai.market import Candle,Instrument,FixtureMarket,normalize_book
from quantai.engine import tick,guardian_size
from quantai.strategies import annotations,candidate,similar_patterns,VERSIONS
from quantai.research import arena,run_replay,ml_experiment,manifest,stress
from quantai.intelligence import parse_call,ingest,evaluate,report,telegram_cycle,rss_cycle
from quantai.validation import start,report as validation_report
from quantai.backup import copy_database
from quantai.worker import cycle
from quantai.api import create_app

class PhaseTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory()
    self.cfg=Config(db=Path(self.tmp.name)/'paper.sqlite3',source='replay',paper_entries=True,fx_inr=D(85),funding_rate=D('.0001'),symbols=('B-BTC_USDT',))
    self.store=Store(self.cfg);self.sym=self.cfg.symbols[0]
    self.now=1800000000;self.spec=Instrument(self.sym,D('.000001'),D('.000001'),D(1),D('.00059'),D(1000),D(1))
 def tearDown(self):self.tmp.cleanup()
 def history(self,n=160):
    return FixtureMarket().candles(self.sym,now=self.now)[-n:]
 def test_archive_dedup_and_conflict(self):
    bars=self.history()
    self.store.update_market(self.sym,'5m',bars,self.now)
    self.store.update_market(self.sym,'5m',bars,self.now+1)
    self.assertEqual(self.store.snapshot()['archive_count'],len(bars))
    b=bars[-1];bad=replace(b,volume=b.volume+1)
    with self.assertRaises(ValueError):self.store.update_market(self.sym,'5m',bars[:-1]+[bad],self.now+2)
    self.assertEqual(self.store.archive()[self.sym][-1],b)
    with self.store.tx() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM ingestion_conflicts').fetchone()[0],1)
 def test_archive_decimal_format_not_conflict(self):
    b=self.history()[-1]
    self.store.update_market(self.sym,'5m',[b],self.now)
    self.store.update_market(self.sym,'5m',[replace(b,volume=D(str(b.volume)+'.00'))],self.now+1)
    self.assertEqual(self.store.snapshot()['archive_count'],1)
 def test_book_invalid_and_valid(self):
    x={'ts':self.now*1000,'bids':{'100':'2'},'asks':{'101':'3'}}
    self.assertEqual(D(normalize_book(x,self.now)['ask_depth']),D(303))
    with self.assertRaises(ValueError):normalize_book(x,self.now+121)
    with self.assertRaises(ValueError):normalize_book({**x,'asks':{'99':'1'}},self.now)
 def test_guardian_aggregate_risk(self):
    p={'entry':'100','stop':'90','side':1,'qty':'2','fx':'1','fee_rate':'.00059'}
    summary={'equity':'1000','free':'1000','margin':'0','drawdown':'0','positions':[p]}
    self.assertEqual(guardian_size(summary,D(100),D(99),D(1),self.spec)[0],0)
 def test_lease_and_restart(self):
    self.assertTrue(self.store.lease('a',100,10));self.assertFalse(Store(self.cfg).lease('b',105,10))
    self.assertTrue(self.store.lease('b',110,10))
 def test_patterns_causal(self):
    bs=self.history()
    for a in similar_patterns(bs):
        self.assertLessEqual(a['available_at'],bs[-12].ts)
    self.assertTrue(annotations(bs))
    self.assertEqual(candidate(bs[:-2]+bs[-1:],'ensemble')[0],0)
    for version in VERSIONS:candidate(bs,version)
 def test_replay_no_lookahead(self):
    bs=self.history();cut=bs[100].ts
    a=run_replay(self.cfg,{self.sym:bs},{self.sym:self.spec},end=cut)
    mutated=bs[:101]+[replace(b,volume=b.volume*100) for b in bs[101:]]
    b=run_replay(self.cfg,{self.sym:mutated},{self.sym:self.spec},end=cut)
    self.assertEqual(a,b)
    self.assertEqual(self.store.snapshot()['trades'],[])
 def test_arena_isolation_and_manifest(self):
    data={self.sym:self.history()}
    m,r=arena(self.cfg,data,{self.sym:self.spec},'replay')
    self.assertEqual(set(r['strategies']),set(VERSIONS))
    self.assertEqual(r['strategies']['cash']['holdout']['trades'],0)
    self.assertEqual(r['strategies']['cash']['holdout']['ending_equity'],1000)
    self.assertEqual(len(r['walk_forward']),2)
    self.assertEqual(m['sha256'],manifest(data,'replay',self.cfg)['sha256'])
    self.assertEqual(self.store.snapshot()['equity'],'1000')
    self.assertEqual(stress([1,2],1000)['status'],'insufficient_trades')
 def test_ml_purged(self):
    r=ml_experiment({self.sym:self.history()})
    if r['status']=='research_only':
       self.assertLess(r['training_last_label'],r['cutoff']);self.assertGreaterEqual(r['holdout_first_feature'],r['cutoff']+1800);self.assertFalse(r['approved'])
    else:self.assertIn(r['status'],['insufficient_samples','insufficient_purged_split'])
 def test_intel_parse_and_revision(self):
    body='BTC/USDT LONG ENTRY: 100 STOP: 98 TARGET: 104'
    self.assertEqual(parse_call(body)['symbol'],self.sym)
    self.assertIsNone(parse_call(body.replace('100','100-101')))
    self.assertIsNone(parse_call('BTC/USDT LONG ENTRY: 100 TARGET: 104'))
    self.assertTrue(ingest(self.store,'telegram:1','1',body,self.now,self.now))
    self.assertFalse(ingest(self.store,'telegram:1','1',body,self.now,self.now+1))
    self.assertTrue(ingest(self.store,'telegram:1','1',body.replace('104','105'),self.now,self.now+2))
    r=report(self.store,self.now+2);self.assertEqual(len(r['events']),2);self.assertEqual(r['events'][0]['outcome'],'edited_excluded')
 def test_source_no_hindsight(self):
    c=parse_call('BTC/USDT LONG ENTRY: 100 SL: 98 TP: 104')
    mk=lambda t,l,h:Candle(t,D(100),D(h),D(l),D(100),D(1))
    # An earlier target touch does not count before first receipt; ambiguous entry bar is not a win.
    prior=mk(self.now-300,99,105)
    self.assertEqual(evaluate(c,self.now,[prior],self.now+1),'pending')
    self.assertEqual(evaluate(c,self.now,[mk(self.now,99,105)],self.now+300),'ambiguous_entry_bar')
    self.assertEqual(evaluate(c,self.now,[mk(self.now,99,101),mk(self.now+300,99,105)],self.now+600),'target_observed')
    self.assertEqual(evaluate(c,self.now,[mk(self.now+300,99,105)],self.now+600),'unverified_gap')
 def test_telegram_authorized_and_dedup(self):
    now=int(time.time())
    body='BTC/USDT LONG ENTRY: 100 SL: 98 TP: 104'
    def handler(req):
       return httpx.Response(200,json={'ok':True,'result':[{'update_id':1,'channel_post':{'chat':{'id':10},'message_id':1,'date':now,'text':body}},{'update_id':2,'channel_post':{'chat':{'id':20},'message_id':2,'date':now,'text':body}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
       telegram_cycle(self.store,client,'123:abc',{'10'});telegram_cycle(self.store,client,'123:abc',{'10'})
    self.assertEqual(len(report(self.store)['events']),1)
    self.assertEqual(report(self.store)['events'][0]['source'],'telegram:10')
 def test_rss_security_and_ingest(self):
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,content=b'<rss><channel><item><title>Market headline</title><guid>1</guid><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>'))) as client:
       rss_cycle(self.store,client,'https://example.org/feed')
       with self.assertRaises(ValueError):rss_cycle(self.store,client,'http://example.org/feed')
    self.assertEqual(report(self.store)['events'][0]['excerpt'],'Market headline')
 def test_validation_gated(self):
    with self.assertRaises(ValueError):start(self.store)
    cfg=replace(self.cfg,source='coindcx',db=Path(self.tmp.name)/'public.sqlite3')
    s=Store(cfg)
    with self.assertRaises(ValueError):start(s,self.now)
    with s.tx() as c:s.set(c,'worker',self.now);s.set(c,'feed','connected')
    r=start(s,self.now)
    self.assertFalse(r['live_approved']);self.assertEqual(r['closed_trades'],0)
    with self.assertRaises(ValueError):start(s,self.now)
    altered=Store(replace(cfg,strategy='trend'))
    self.assertIn('Frozen configuration changed',validation_report(altered,self.now)['blockers'])
 def test_backup_restore(self):
    dst=Path(self.tmp.name)/'backup.sqlite3'
    copy_database(self.cfg.db,dst)
    self.assertEqual(Store(replace(self.cfg,db=dst)).snapshot()['equity'],'1000')
    with self.assertRaises(FileExistsError):copy_database(self.cfg.db,dst)
 def test_api_new_pages_auth_and_reports(self):
    cfg=replace(self.cfg,api_token='private-test')
    client=TestClient(create_app(cfg));hdr={'Authorization':'Bearer private-test'}
    for route in ('/api/research','/api/intelligence','/api/validation','/api/annotations/'+self.sym):
       self.assertEqual(client.get(route).status_code,401)
       self.assertEqual(client.get(route,headers=hdr).status_code,200)
    self.assertEqual(client.post('/api/research/run',headers=hdr).status_code,422)
    self.assertEqual(client.post('/api/validation/start',headers=hdr).status_code,409)
    self.assertIn('frame-ancestors',client.get('/').headers['content-security-policy'])
    self.store.save_instrument(self.spec);self.store.update_market(self.sym,'5m',self.history(),self.now)
    research=client.post('/api/research/run',headers=hdr)
    self.assertEqual(research.status_code,200,research.text)
    self.assertEqual(len(client.get('/api/research',headers=hdr).json()['reports']),1)
 def test_scan_rotation(self):
    cfg=replace(self.cfg,scan_limit=2)
    s=Store(cfg);market=FixtureMarket()
    cycle(cfg,s,market,self.now);cycle(cfg,s,market,self.now+300)
    self.assertEqual(s.snapshot()['scan_count'],'2');self.assertEqual(len(s.snapshot()['market']),4)
 def test_public_missing_funding_book_blocks_entry(self):
    cfg=replace(self.cfg,db=Path(self.tmp.name)/'public.sqlite3',source='coindcx',funding_rate=None)
    s=Store(cfg);s.save_instrument(self.spec)
    with s.tx() as c:s.set(c,'paused','false');s.set(c,'feed','connected')
    bs=[Candle(self.now-300*(40-i),D(100),D('100.1'),D('99.9'),D(100),D(50)) for i in range(38)]
    bs += [Candle(self.now-600,D(104),D('104.1'),D('103.9'),D(104),D(50)),Candle(self.now-300,D(105),D('105.1'),D('104.9'),D(105),D(50))]
    tick(s,{self.sym:bs},self.now)
    self.assertFalse(s.snapshot()['positions'])
    self.assertIn('Funding assumption',s.snapshot()['decisions'][0]['reason'])
 def test_adaptive_stop_and_funding_exactly_once(self):
    boundary=self.now//28800*28800
    # Entry executes at close of the bar immediately before the modeled funding boundary.
    opened=boundary-600
    bs=[Candle(opened-300*(39-i),D(100),D("100.05"),D("99.95"),D(100),D(50)) for i in range(38)]
    bs += [Candle(opened-300,D(104),D("104.05"),D("103.95"),D(104),D(50)),Candle(opened,D(105),D("105.05"),D("104.95"),D(105),D(50))]
    self.store.save_instrument(self.spec)
    with self.store.tx() as c:self.store.set(c,"paused","false");self.store.set(c,"feed","connected")
    tick(self.store,{self.sym:bs},opened+300)
    p=self.store.snapshot()["positions"][0]
    self.assertEqual(len(self.store.snapshot()["strategy_signals"]),len(VERSIONS))
    close=D(p["entry"])*D("1.015")
    new=Candle(opened+300,close,close+D(".01"),close-D(".01"),close,D(50))
    tick(self.store,{self.sym:bs+[new]},boundary)
    q=self.store.snapshot()["positions"][0]
    self.assertGreater(D(q["stop"]),D(p["stop"]))
    tick(self.store,{self.sym:bs+[new]},boundary)
    with self.store.tx() as c:
        self.assertEqual(c.execute("SELECT COUNT(*) FROM ledger WHERE kind='modeled_funding'").fetchone()[0],1)
    end=D(q["stop"])-D(".1")
    last=Candle(boundary,end,end+D(".01"),end-D(".01"),end,D(50))
    tick(self.store,{self.sym:bs+[new,last]},boundary+300)
    s=self.store.snapshot();self.assertEqual(len(s["trades"]),1)
    self.assertEqual(D(s["equity"]),D(1000)+D(s["trades"][0]["net"]))
 def test_production_token_fail_closed(self):
    with self.assertRaises(ValueError):replace(self.cfg,require_token=True,api_token='short')

if __name__=='__main__':unittest.main()
