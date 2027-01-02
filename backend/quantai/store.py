"""Durable, transactional paper ledger. Decimal values persisted as text."""
import sqlite3,json,time
from contextlib import contextmanager
from decimal import Decimal as D

class Store:
    def __init__(self,cfg):
        self.cfg=cfg
        cfg.db.parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS market(symbol TEXT,frame TEXT,bars TEXT NOT NULL,retrieved INTEGER NOT NULL,PRIMARY KEY(symbol,frame));
            CREATE TABLE IF NOT EXISTS quotes(symbol TEXT PRIMARY KEY,mark TEXT NOT NULL,ts INTEGER NOT NULL,volume TEXT NOT NULL,change TEXT NOT NULL,retrieved INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS scan_attempts(symbol TEXT PRIMARY KEY,attempted INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS instruments(symbol TEXT PRIMARY KEY,definition TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS positions(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT UNIQUE,side INTEGER,qty TEXT,entry TEXT,stop TEXT,target TEXT,margin TEXT,fx TEXT,fee_rate TEXT,mark TEXT,opened INTEGER,entry_fee TEXT,peak TEXT);
            CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY,symbol TEXT,side INTEGER,qty TEXT,entry TEXT,exit TEXT,net TEXT,fees TEXT,opened INTEGER,closed INTEGER,reason TEXT);
            CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,kind TEXT,amount TEXT,event_key TEXT UNIQUE,ts INTEGER);
            CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY,symbol TEXT,bar INTEGER,state TEXT,reason TEXT,score TEXT,event_key TEXT UNIQUE,ts INTEGER);
            CREATE TABLE IF NOT EXISTS opportunity_ranks(symbol TEXT,bar INTEGER,observed INTEGER,body TEXT NOT NULL,PRIMARY KEY(symbol,bar));
            CREATE INDEX IF NOT EXISTS opportunity_ranks_time ON opportunity_ranks(observed);
            CREATE TABLE IF NOT EXISTS strategy_signals(symbol TEXT,bar INTEGER,strategy TEXT,version TEXT,side INTEGER,score TEXT,reason TEXT,observed INTEGER,PRIMARY KEY(symbol,bar,strategy,version));
            CREATE TABLE IF NOT EXISTS archive(symbol TEXT,frame TEXT,bar_ts INTEGER,body TEXT NOT NULL,first_received INTEGER NOT NULL,PRIMARY KEY(symbol,frame,bar_ts));
            CREATE TABLE IF NOT EXISTS ingestion_conflicts(symbol TEXT,frame TEXT,bar_ts INTEGER,received INTEGER,PRIMARY KEY(symbol,frame,bar_ts,received));
            CREATE TABLE IF NOT EXISTS candle_revisions(symbol TEXT,frame TEXT,bar_ts INTEGER,received INTEGER,body TEXT NOT NULL,PRIMARY KEY(symbol,frame,bar_ts,body));
            CREATE TABLE IF NOT EXISTS feed_cycles(ts INTEGER PRIMARY KEY, state TEXT NOT NULL, expected INTEGER, actual INTEGER);
            CREATE TABLE IF NOT EXISTS books(symbol TEXT PRIMARY KEY,body TEXT NOT NULL,retrieved INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS research_reports(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,created INTEGER,manifest TEXT,report TEXT);
            CREATE TABLE IF NOT EXISTS source_events(id INTEGER PRIMARY KEY AUTOINCREMENT,source TEXT,external_id TEXT,digest TEXT,observed INTEGER,published INTEGER,revision INTEGER,body TEXT,parsed TEXT,UNIQUE(source,external_id,digest));
            CREATE TABLE IF NOT EXISTS source_status(source TEXT PRIMARY KEY,status TEXT,updated INTEGER,detail TEXT);
            CREATE TABLE IF NOT EXISTS validation(id INTEGER PRIMARY KEY CHECK(id=1),started INTEGER,config_hash TEXT,baseline_ledger_id INTEGER,baseline_equity TEXT);
            CREATE TABLE IF NOT EXISTS completed_paper_runs(run_id TEXT PRIMARY KEY,ended INTEGER NOT NULL,summary TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS worker_lease(id INTEGER PRIMARY KEY CHECK(id=1),owner TEXT,expires INTEGER);
            CREATE INDEX IF NOT EXISTS archive_by_time ON archive(frame,bar_ts);
            CREATE INDEX IF NOT EXISTS ledger_by_time ON ledger(ts);
            CREATE INDEX IF NOT EXISTS decisions_by_time ON decisions(ts);
            CREATE TABLE IF NOT EXISTS equity(ts INTEGER PRIMARY KEY,value TEXT NOT NULL);
            """)
            from .learning import SCHEMA
            c.executescript(SCHEMA)
            from .adaptive import SCHEMA as ADAPTIVE_SCHEMA
            c.executescript(ADAPTIVE_SCHEMA)
            from .paper_loss_mode import SCHEMA as LOSS_MODE_SCHEMA
            c.executescript(LOSS_MODE_SCHEMA)
            # executescript may end the transaction; serialize idempotent schema migrations.
            if not c.in_transaction:c.execute("BEGIN IMMEDIATE")
            for table,columns in {
                "positions": (("leverage","INTEGER NOT NULL DEFAULT 1"),("maintenance_tiers","TEXT NOT NULL DEFAULT '[]'"),("liquidation_fee","TEXT NOT NULL DEFAULT '0'"),("hold_policy","TEXT NOT NULL DEFAULT 'fixed-30m'")),
                "trades": (("leverage","INTEGER NOT NULL DEFAULT 1"),("margin","TEXT"),("hold_policy","TEXT NOT NULL DEFAULT 'fixed-30m'")),
            }.items():
                present={r[1] for r in c.execute("PRAGMA table_info("+table+")")}
                for name,definition in columns:
                    if name not in present:c.execute("ALTER TABLE "+table+" ADD COLUMN "+name+" "+definition)
            c.execute("INSERT OR IGNORE INTO meta VALUES('source',?)",(cfg.source,))
            if self.get(c,"source")!=cfg.source: raise ValueError("Cannot reuse database across source modes")
            c.execute("INSERT OR IGNORE INTO meta VALUES('initial',?)",(str(cfg.initial_inr),))
            if D(self.get(c,"initial"))!=cfg.initial_inr:raise ValueError("Existing ledger has a different initial balance")
            c.execute("INSERT OR IGNORE INTO meta VALUES('paused','true')")
            c.execute("INSERT OR IGNORE INTO meta VALUES('feed','not_connected')")
            c.execute("INSERT OR IGNORE INTO ledger(kind,amount,event_key,ts) VALUES('deposit',?,'initial',?)",(str(cfg.initial_inr),int(time.time())))
    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.cfg.db,timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            c.execute("PRAGMA busy_timeout=10000")
            c.execute("BEGIN IMMEDIATE")
            yield c
            if c.in_transaction:c.commit()
        except Exception:
            if c.in_transaction:c.rollback()
            raise
        finally:c.close()
    @staticmethod
    def get(c,key,default=None):
        r=c.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()
        return r[0] if r else default
    @staticmethod
    def set(c,key,value):c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(value)))
    @staticmethod
    def ledger(c,kind,amount,event_key,ts):
        c.execute("INSERT INTO ledger(kind,amount,event_key,ts) VALUES(?,?,?,?)",(kind,str(amount),event_key,ts))
    @staticmethod
    def cash(c): return sum((D(x[0]) for x in c.execute("SELECT amount FROM ledger")),D(0))
    @staticmethod
    def pnl(p): return (D(p["mark"])-D(p["entry"]))*D(p["qty"])*D(p["fx"])*D(p["side"])
    def summary(self,c,*,display_quotes=False,now=None):
        ps=[dict(p) for p in c.execute("SELECT * FROM positions")]
        if display_quotes:
            from .market import QUOTE_MAX_AGE
            now=int(time.time()) if now is None else now
            for p in ps:
                seen=self.get(c,"seen:"+p["symbol"])
                candle_end=int(seen)+300 if seen else p["opened"]+300
                p["mark_source"]="completed candle";p["mark_time"]=candle_end
                if self.cfg.bulk_scanner and self.get(c,"quote_feed")=="connected":
                    q=c.execute("SELECT * FROM quotes WHERE symbol=?",(p["symbol"],)).fetchone()
                    if q and max(now-QUOTE_MAX_AGE,candle_end)<=q["ts"]<=now+5 and now-QUOTE_MAX_AGE<=q["retrieved"]<=now+5:
                        p["mark"]=q["mark"];p["mark_source"]="public mark price";p["mark_time"]=q["ts"]
        cash=self.cash(c);margin=sum((D(p["margin"]) for p in ps),D(0))
        unreal=sum((self.pnl(p) for p in ps),D(0)); realized=sum((D(r[0]) for r in c.execute("SELECT net FROM trades")),D(0))
        eq=cash+unreal
        initial=D(self.get(c,"initial"))
        peak=max([initial,eq]+[D(r[0]) for r in c.execute("SELECT value FROM equity")])
        return {"initial":str(initial),"equity":str(eq),"realized":str(realized),"unrealized":str(unreal),"free":str(cash-margin+min(unreal,D(0))),"margin":str(margin),"drawdown":str(max(D(0),1-eq/peak) if peak>0 else D(1)),"positions":[dict(p,pnl=str(self.pnl(p))) for p in ps]}
    def update_market(self,symbol,frame,bars,now,*,allow_revisions=False):
        """Keep first-seen research data immutable; public observations can advance separately.

        Return known conflicted timestamps in the supplied window, even if a later
        response agrees with the first observation. Strict callers still fail closed.
        """
        conflict=False;known=set()
        with self.tx() as c:
            old=c.execute("SELECT retrieved FROM market WHERE symbol=? AND frame=?",(symbol,frame)).fetchone()
            if old and old[0]>now:return set()
            records=[(b,json.dumps(b.json(),sort_keys=True)) for b in bars]
            for b,body in records:
                prior=c.execute("SELECT body FROM archive WHERE symbol=? AND frame=? AND bar_ts=?",(symbol,frame,b.ts)).fetchone()
                if prior and not all(D(json.loads(prior[0])[k])==D(b.json()[k]) for k in ("open","high","low","close","volume")):
                    c.execute("INSERT OR IGNORE INTO ingestion_conflicts VALUES(?,?,?,?)",(symbol,frame,b.ts,now));conflict=True
                    c.execute("INSERT OR IGNORE INTO candle_revisions VALUES(?,?,?,?,?)",(symbol,frame,b.ts,now,body))
            if records:
                known={r[0] for r in c.execute("SELECT DISTINCT bar_ts FROM ingestion_conflicts WHERE symbol=? AND frame=? AND bar_ts BETWEEN ? AND ?",(symbol,frame,bars[0].ts,bars[-1].ts))}
            if not conflict or allow_revisions:
                for b,body in records:c.execute("INSERT OR IGNORE INTO archive VALUES(?,?,?,?,?)",(symbol,frame,b.ts,body,now))
                c.execute("INSERT INTO market VALUES(?,?,?,?) ON CONFLICT(symbol,frame) DO UPDATE SET bars=excluded.bars,retrieved=excluded.retrieved",(symbol,frame,json.dumps([b.json() for b in bars]),now))
        if conflict and not allow_revisions:raise ValueError("Archived candle conflict; existing data preserved")
        return known
    def save_instrument(self,spec):
        with self.tx() as c:c.execute("INSERT INTO instruments VALUES(?,?) ON CONFLICT(symbol) DO UPDATE SET definition=excluded.definition",(spec.symbol,json.dumps(spec.json())))
    def save_quotes(self,quotes,now):
        """Replace the operational quote snapshot atomically; never alter candle archive."""
        with self.tx() as c:
            if int(self.get(c,"quote_received","0"))>now:return
            c.execute("DELETE FROM quotes")
            c.executemany("INSERT INTO quotes VALUES(?,?,?,?,?,?)",((symbol,q["mark"],q["ts"],q["volume"],q["change"],now) for symbol,q in quotes.items()))
            self.set(c,"quote_feed","connected");self.set(c,"quote_received",now);self.set(c,"quote_count",len(quotes));self.set(c,"quote_error","")
    def snapshot(self):
        with self.tx() as c:
            now=int(time.time())
            ret=self.summary(c,display_quotes=True,now=now)
            state={k:self.get(c,k) for k in ["source","feed","paused","worker","last_error","last_cycle","universe_count","scan_count","quote_feed","quote_received","quote_count","quote_error","hot_count","revision_quarantine_count","scanner_cooldown_until","scan_fresh","scan_stale","scan_ready","scan_duration","scan_skipped","scan_deferred"]}
            ret.update(state)
            ret["bulk_scanner"]=self.cfg.bulk_scanner
            ret["quote_poll_seconds"]=self.cfg.quote_poll_seconds
            ret["candle_poll_seconds"]=self.cfg.poll_seconds
            ret["quotes"]=[]
            if self.cfg.bulk_scanner and self.get(c,"quote_feed")=="connected":
                from .market import QUOTE_MAX_AGE
                ret["quotes"]=[dict(r) for r in c.execute("SELECT * FROM quotes WHERE ts BETWEEN ? AND ? AND retrieved BETWEEN ? AND ?",(now-QUOTE_MAX_AGE,now+5,now-QUOTE_MAX_AGE,now+5))]
            from . import learning
            ret["learning"]={"enabled":self.cfg.learning_enabled,"gate":self.cfg.learning_gate,"candidates":c.execute("SELECT COUNT(*) FROM learning_candidates").fetchone()[0],"mature_outcomes":c.execute("SELECT COUNT(*) FROM learning_labels").fetchone()[0],"actual_outcomes":c.execute("SELECT COUNT(*) FROM learning_actual").fetchone()[0],"last_cycle":learning.get(c,"last_cycle"),"error":learning.get(c,"error"),"latest_proxy":learning.get(c,"daily_proxy"),"latest_actual":learning.get(c,"daily_actual"),"approved":learning.get(c,"approved"),"qualified":learning.get(c,"review",{}).get("qualified",False),"adaptive":learning.get(c,"adaptive_progress",{}),"exit_reviews":c.execute("SELECT COUNT(*) FROM learning_exit_reviews").fetchone()[0]}
            ret["mode"]="paper";ret["phase"]="research";ret["entry_enabled"]=self.cfg.paper_entries
            ret["strategy"]=self.cfg.strategy
            ret["paper_run_id"]=self.get(c,"paper_run_id",self.cfg.db.stem)
            ret["paper_run_reason"]=self.get(c,"paper_run_reason","Original paper experiment")
            ret["paper_run_started"]=int(self.get(c,"paper_run_started") or c.execute("SELECT ts FROM ledger WHERE event_key='initial'").fetchone()[0])
            ret["completed_paper_runs"]=[json.loads(r[0]) for r in c.execute("SELECT summary FROM completed_paper_runs ORDER BY ended DESC,run_id")]

            ret["max_paper_leverage"]=self.cfg.max_paper_leverage
            from .engine import MAX_EXPOSURE,SLOT_MARGIN,PARALLEL_SLOTS,MAX_DRAWDOWN,ENTRY_MAX_AGE
            # Report the same completed-candle drawdown as the execution guardian,
            # not the display-only live mark. A UTC-day total is informational at
            # the midnight boundary (tick uses the candidate bar's UTC day).
            risk_summary=self.summary(c) if ret["positions"] else ret
            risk_dd=D(risk_summary["drawdown"])
            initial=D(risk_summary["initial"])
            daily=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE ts>=? AND kind!='deposit'",(now//86400*86400,))),D(0))
            from .paper_loss_mode import bypassed
            loss_bypass=bypassed(c,self.cfg)
            ret["guardian_status"]={
                "research_loss_bypass":loss_bypass,
                "drawdown_limit_reached":risk_dd>=MAX_DRAWDOWN,
                "utc_day_loss_blocked":not loss_bypass and daily<=-initial*D(".02"),
                "drawdown":str(risk_dd),"drawdown_limit":str(MAX_DRAWDOWN),
                "drawdown_blocked":not loss_bypass and risk_dd>=MAX_DRAWDOWN,
                "utc_day_ledger":str(daily),"utc_day_loss_limit":str(-initial*D(".02")),
                "utc_day_loss_limit_reached":daily<=-initial*D(".02"),
                "entry_window_seconds":ENTRY_MAX_AGE if self.cfg.source=="coindcx" else None,
                "seconds_since_candle_boundary":now%300 if self.cfg.source=="coindcx" else None,
            }
            equity=D(ret["equity"])
            ret["paper_policy_v2"]=self.cfg.paper_policy_v2
            ret["adaptive_allocator"]=self.cfg.adaptive_allocator
            ret["opportunity_ranks"]=[dict(json.loads(r["body"]),observed=r["observed"],bar=r["bar"]) for r in c.execute("SELECT * FROM opportunity_ranks ORDER BY observed DESC,bar DESC,symbol LIMIT 50")]
            ret["paper_limits"]={"max_positions":PARALLEL_SLOTS if self.cfg.paper_policy_v2 else None,
                                 "total_margin_cap":str(equity*MAX_EXPOSURE),
                                 "remaining_margin_budget":str(max(D(0),min(D(ret["free"]),equity*MAX_EXPOSURE-D(ret["margin"])))),
                                 "per_position_margin_target":str(equity*SLOT_MARGIN) if self.cfg.paper_policy_v2 and not self.cfg.adaptive_allocator else None}
            ret["recent_rejections"]=[{"reason":r[0],"count":r[1]} for r in c.execute("SELECT reason,COUNT(*) FROM decisions WHERE ts>=? AND state='rejected' GROUP BY reason ORDER BY COUNT(*) DESC LIMIT 8",(now-1800,))]
            ret["leverage_model"]="adaptive-tiered-paper-v1" if self.cfg.max_paper_leverage>1 else "unleveraged-paper"
            ret["funding_assumption"]=str(self.cfg.funding_rate) if self.cfg.funding_rate is not None else None
            ret["fx_assumption"]=str(self.cfg.fx_inr)
            ret["archive_count"]=c.execute("SELECT COUNT(*) FROM archive").fetchone()[0]
            ret["sources"]=[dict(r) for r in c.execute("SELECT * FROM source_status")]
            ret["books"]=[dict(symbol=r["symbol"],retrieved=r["retrieved"],**json.loads(r["body"])) for r in c.execute("SELECT * FROM books")]
            ret["orders"]=[dict(r) for r in c.execute("SELECT * FROM decisions WHERE state IN ('paper_open','exit','rejected') ORDER BY id DESC LIMIT 100")]
            ret["trades"]=[dict(r) for r in c.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100")]
            ret["strategy_signals"]=[dict(r) for r in c.execute("SELECT * FROM strategy_signals ORDER BY bar DESC,symbol,strategy LIMIT 120")]
            ret["decisions"]=[dict(r) for r in c.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT 80")]
            ret["equity_history"]=[dict(r) for r in c.execute("SELECT * FROM equity ORDER BY ts DESC LIMIT 120")][::-1]
            from .position_view import projection, entry_setup
            for p in ret["positions"]:
                p["last_mark_bar"]=self.get(c,"seen:"+p["symbol"])
                p["outcome_projection"]=projection(c,p,self.cfg.slippage)
                p["entry_setup"]=entry_setup(c,p)
            for p in ret["positions"]+ret["trades"]:
                rank=c.execute("SELECT body FROM opportunity_ranks WHERE symbol=? AND bar=?",(p["symbol"],p["opened"])).fetchone()
                if rank:p["allocation"]=json.loads(rank[0])
            ret["market"]=[]
            for m in c.execute("SELECT symbol,retrieved,json_extract(bars,'$[#-1].close') AS close,json_extract(bars,'$[#-1].ts') AS ts,json_extract(bars,'$[0].open') AS first FROM market WHERE frame='5m'"):
                if m["first"] and m["close"]:ret["market"].append({"symbol":m["symbol"],"price":m["close"],"ts":m["ts"],"retrieved":m["retrieved"],"change":str((D(m["close"])/D(m["first"])-1)*100)})
            return ret
    def bars(self,symbol,frame):
        with self.tx() as c:
            r=c.execute("SELECT * FROM market WHERE symbol=? AND frame=?",(symbol,frame)).fetchone()
            return {"source":self.cfg.source,"data":json.loads(r["bars"]) if r else [],"retrieved":r["retrieved"] if r else None}

    def archive(self,limit=5000):
        from .market import Candle,dec
        with self.tx() as c:
            out={}
            for r in c.execute("SELECT * FROM (SELECT * FROM archive WHERE frame='5m' ORDER BY bar_ts DESC LIMIT ?) ORDER BY bar_ts",(limit,)):
                d=json.loads(r["body"]);out.setdefault(r["symbol"],[]).append(Candle(d["ts"],*(dec(d[k]) for k in ("open","high","low","close","volume"))))
            return out
    def save_book(self,symbol,book,now):
        with self.tx() as c:c.execute("INSERT INTO books VALUES(?,?,?) ON CONFLICT(symbol) DO UPDATE SET body=excluded.body,retrieved=excluded.retrieved",(symbol,json.dumps(book),now))
    def report(self,kind,manifest,report):
        with self.tx() as c:
            cur=c.execute("INSERT INTO research_reports(kind,created,manifest,report) VALUES(?,?,?,?)",(kind,int(time.time()),json.dumps(manifest,sort_keys=True),json.dumps(report,allow_nan=False)))
            return cur.lastrowid
    def reports(self):
        with self.tx() as c:return [dict(id=r["id"],kind=r["kind"],created=r["created"],manifest=json.loads(r["manifest"]),report=json.loads(r["report"])) for r in c.execute("SELECT * FROM research_reports ORDER BY id DESC LIMIT 8")]
    def lease(self,owner,now,ttl=600):
        with self.tx() as c:
            r=c.execute("SELECT owner,expires FROM worker_lease WHERE id=1").fetchone()
            if r and r["owner"]!=owner and r["expires"]>now:return False
            c.execute("INSERT OR REPLACE INTO worker_lease VALUES(1,?,?)",(owner,now+ttl));return True
