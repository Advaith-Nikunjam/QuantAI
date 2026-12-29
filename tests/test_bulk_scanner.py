"""Deterministic public-feed mocks: no exchange requests or real orders."""
import tempfile,time,unittest
from pathlib import Path
from decimal import Decimal as D
from dataclasses import replace
import httpx
from quantai.config import Config
from quantai.market import normalize_quotes,Candle,Instrument,CoinDCX
from quantai.scanner import choose_symbols,quote_cycle,bulk_cycle
from quantai.store import Store
from quantai.engine import tick

class BulkScannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.now=int(time.time())//300*300
        self.sym="B-TEST_USDT";self.other="B-X_USDT"
        self.cfg=Config(db=Path(self.tmp.name)/"test.sqlite3",source="coindcx",bulk_scanner=True,paper_entries=True,fx_inr=D(100),funding_rate=D(".0001"),max_paper_leverage=5,scan_limit=12,poll_seconds=30,symbols=(self.sym,))
        self.store=Store(self.cfg)
        self.spec=Instrument(self.sym,D(".01"),D(".01"),D(6),D(".00059"),D(1000),D(1),((D(5),D(50000)),),((D(50000),D(".015")),),D(".01"))
        self.bars=[Candle(self.now-(50-i)*300,D(1),D("1.001"),D(".999"),D(1),D(100)) for i in range(48)]
        self.bars.extend([Candle(self.now-600,D("1.04"),D("1.041"),D("1.039"),D("1.04"),D(100)),Candle(self.now-300,D("1.05"),D("1.051"),D("1.049"),D("1.05"),D(100))])
        with self.store.tx() as c:self.store.set(c,"paused","false")
    def tearDown(self):self.tmp.cleanup()
    def quote(self,symbol=None,now=None,price="1.05"):
        symbol=symbol or self.sym;now=self.now if now is None else now
        return {symbol:{"mark":price,"ts":now,"volume":"100000","change":"2"}}
    def fake(self,bars=None,active=None,bad=None):
        t=self
        class Public:
            def active(self):return [t.sym] if active is None else active
            def candles(self,symbol,frame,now):return t.bars if bars is None else bars
            def instrument(self,symbol):
                if symbol==bad:raise ValueError("bad instrument")
                return replace(t.spec,symbol=symbol)
            def book(self,symbol,now):return {"ts":now,"bid":"1","ask":"1.0001","spread":".0001","bid_depth":"100000","ask_depth":"100000"}
            def quotes(self,now):return t.quote(now=now)
        return Public()
    def test_documented_bulk_payload_and_stale_rows(self):
        n=self.now;doc={"ts":n*1000,"prices":{self.sym:{"mp":"1.05","bmST":n*1000,"v":500,"pc":1.5},self.other:{"mp":"2","bmST":(n-31)*1000}, "B-NAN_USDT":{"mp":"NaN","bmST":n*1000},"B-FUT_USDT":{"mp":"2","bmST":(n+6)*1000},"B-NOVOL_USDT":{"mp":"3","bmST":n*1000,"v":None}}}
        rows=normalize_quotes(doc,n)
        self.assertEqual(set(rows),{self.sym,"B-NOVOL_USDT"})
        self.assertEqual(rows[self.sym]["mark"],"1.05")
        self.assertEqual(rows["B-NOVOL_USDT"]["change"],"")
        with self.assertRaises(ValueError):normalize_quotes(doc,n+31)
        def handler(r):
            self.assertEqual(str(r.url),"https://public.coindcx.com/market_data/v3/current_prices/futures/rt")
            return httpx.Response(200,json=doc)
        client=httpx.Client(transport=httpx.MockTransport(handler))
        self.assertEqual(CoinDCX(client).quotes(n),rows)
    def test_500_quotes_one_snapshot_no_archive_or_ledger_mutation(self):
        ts=int(time.time())
        q={f"B-X{i}_USDT":{"mark":"1","ts":ts,"volume":"100","change":"2"} for i in range(507)}
        self.store.save_quotes(q,ts)
        self.assertEqual(len(self.store.snapshot()["quotes"]),507)
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM quotes").fetchone()[0],507)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM archive").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM ledger").fetchone()[0],1)
    def test_priority_fairness_and_bounded_batch(self):
        active={f"B-X{i}_USDT" for i in range(507)}|{self.sym};ranked=sorted(active)
        held=["B-X500_USDT"];attempted={};hot=set();cold=set()
        for i in range(15):
            chosen,count=choose_symbols(self.cfg,active,held,ranked,attempted)
            self.assertEqual(len(chosen),12)
            self.assertEqual(chosen[0],held[0]);self.assertEqual(count,30)
            hot.update(chosen[1:9]);cold.update(chosen[9:])
            attempted.update({s:i+1 for s in chosen})
        self.assertIn(self.sym,hot);self.assertGreaterEqual(len(hot),29)
        self.assertGreaterEqual(len(cold),40)
    def test_candidate_freshness_and_isolated_invalid_symbol(self):
        self.store.save_quotes({**self.quote(),**self.quote(self.other)},self.now)
        bulk_cycle(self.cfg,self.store,self.fake(active=[self.sym,self.other],bad=self.other),self.now)
        s=self.store.snapshot()
        self.assertEqual(s["feed"],"partial")
        self.assertEqual([p["symbol"] for p in s["positions"]],[self.sym])
        self.assertTrue(any(d["symbol"]==self.other and d["state"]=="rejected" for d in s["decisions"]))
    def test_missing_quote_cannot_open_paper_position(self):
        bulk_cycle(self.cfg,self.store,self.fake(),self.now)
        s=self.store.snapshot()
        self.assertFalse(s["positions"])
        self.assertIn("Incomplete or stale candidate quote",s["decisions"][0]["reason"])
    def test_display_mark_is_separate_from_execution_mark(self):
        self.store.save_quotes(self.quote(),self.now)
        bulk_cycle(self.cfg,self.store,self.fake(),self.now)
        real=self.store.snapshot()["positions"][0]
        ts=int(time.time())
        self.store.save_quotes(self.quote(now=ts,price="1.055"),ts)
        s=self.store.snapshot()
        self.assertEqual(s["positions"][0]["mark"],"1.055")
        self.assertEqual(s["positions"][0]["mark_source"],"public mark price")
        with self.store.tx() as c:
            self.assertEqual(self.store.summary(c)["positions"][0]["mark"],real["mark"])
            self.assertEqual(c.execute("SELECT COUNT(*) FROM trades").fetchone()[0],0)
            self.store.set(c,"quote_feed","unavailable")
        self.assertEqual(self.store.snapshot()["positions"][0]["mark_source"],"completed candle")
    def test_held_exit_precedes_wider_scan_even_if_metadata_fails(self):
        self.store.save_quotes(self.quote(),self.now)
        bulk_cycle(self.cfg,self.store,self.fake(),self.now)
        p=self.store.snapshot()["positions"][0]
        with self.store.tx() as c:self.store.set(c,"paused","true")
        px=D(p["stop"])*D(".99")
        fresh=Candle(self.now,px,px*D("1.001"),px*D(".999"),px,D(100))
        bulk_cycle(self.cfg,self.store,self.fake(bars=self.bars+[fresh],bad=self.sym),self.now+300)
        s=self.store.snapshot()
        self.assertFalse(s["positions"]);self.assertEqual(len(s["trades"]),1)
        self.assertIn("Protective stop",s["trades"][0]["reason"])
    def test_rate_limit_cooldown_no_fabricated_quote(self):
        class Limited:
            def quotes(self,now):
                r=httpx.Response(429,request=httpx.Request("GET","https://public.coindcx.com/market_data/v3/current_prices/futures/rt"))
                r.raise_for_status()
        self.assertFalse(quote_cycle(self.store,Limited(),self.now))
        with self.store.tx() as c:
            self.assertEqual(self.store.get(c,"quote_feed"),"unavailable")
            self.assertEqual(int(self.store.get(c,"scanner_cooldown_until")),self.now+60)
        self.assertFalse(quote_cycle(self.store,self.fake(),self.now+10))
        self.assertTrue(quote_cycle(self.store,self.fake(),self.now+61))
    def test_bulk_mode_cannot_bypass_gate_by_calling_tick_directly(self):
        self.store.save_instrument(self.spec)
        with self.store.tx() as c:self.store.set(c,"feed","connected")
        tick(self.store,{self.sym:self.bars},self.now)
        self.assertFalse(self.store.snapshot()["positions"])

if __name__=="__main__":unittest.main()
