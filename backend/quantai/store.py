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
            CREATE TABLE IF NOT EXISTS instruments(symbol TEXT PRIMARY KEY,definition TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS positions(id INTEGER PRIMARY KEY AUTOINCREMENT,symbol TEXT UNIQUE,side INTEGER,qty TEXT,entry TEXT,stop TEXT,target TEXT,margin TEXT,fx TEXT,fee_rate TEXT,mark TEXT,opened INTEGER,entry_fee TEXT,peak TEXT);
            CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY,symbol TEXT,side INTEGER,qty TEXT,entry TEXT,exit TEXT,net TEXT,fees TEXT,opened INTEGER,closed INTEGER,reason TEXT);
            CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,kind TEXT,amount TEXT,event_key TEXT UNIQUE,ts INTEGER);
            CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY,symbol TEXT,bar INTEGER,state TEXT,reason TEXT,score TEXT,event_key TEXT UNIQUE,ts INTEGER);
            CREATE TABLE IF NOT EXISTS equity(ts INTEGER PRIMARY KEY,value TEXT NOT NULL);
            """)
            c.execute("INSERT OR IGNORE INTO meta VALUES('source',?)",(cfg.source,))
            if self.get(c,"source")!=cfg.source: raise ValueError("Cannot reuse database across source modes")
            c.execute("INSERT OR IGNORE INTO meta VALUES('initial',?)",(str(cfg.initial_inr),))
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
    def summary(self,c):
        ps=[dict(p) for p in c.execute("SELECT * FROM positions")]
        cash=self.cash(c);margin=sum((D(p["margin"]) for p in ps),D(0))
        unreal=sum((self.pnl(p) for p in ps),D(0)); realized=sum((D(r[0]) for r in c.execute("SELECT net FROM trades")),D(0))
        eq=cash+unreal
        initial=D(self.get(c,"initial"))
        peak=max([initial,eq]+[D(r[0]) for r in c.execute("SELECT value FROM equity")])
        return {"initial":str(initial),"equity":str(eq),"realized":str(realized),"unrealized":str(unreal),"free":str(cash-margin),"margin":str(margin),"drawdown":str(max(D(0),1-eq/peak) if peak>0 else D(1)),"positions":[dict(p,pnl=str(self.pnl(p))) for p in ps]}
    def update_market(self,symbol,frame,bars,now):
        with self.tx() as c:c.execute("INSERT INTO market VALUES(?,?,?,?) ON CONFLICT(symbol,frame) DO UPDATE SET bars=excluded.bars,retrieved=excluded.retrieved",(symbol,frame,json.dumps([b.json() for b in bars]),now))
    def save_instrument(self,spec):
        with self.tx() as c:c.execute("INSERT INTO instruments VALUES(?,?) ON CONFLICT(symbol) DO UPDATE SET definition=excluded.definition",(spec.symbol,json.dumps(spec.json())))
    def snapshot(self):
        with self.tx() as c:
            ret=self.summary(c)
            state={k:self.get(c,k) for k in ["source","feed","paused","worker","last_error","last_cycle"]}
            ret.update(state)
            ret["mode"]="paper";ret["phase"]="foundation";ret["entry_enabled"]=self.cfg.paper_entries
            ret["trades"]=[dict(r) for r in c.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100")]
            ret["decisions"]=[dict(r) for r in c.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT 80")]
            ret["equity_history"]=[dict(r) for r in c.execute("SELECT * FROM equity ORDER BY ts DESC LIMIT 120")][::-1]
            ret["market"]=[]
            for m in c.execute("SELECT * FROM market WHERE frame='5m'"):
                xs=json.loads(m["bars"]);ret["market"].append({"symbol":m["symbol"],"price":xs[-1]["close"],"ts":xs[-1]["ts"],"retrieved":m["retrieved"],"change":str((D(xs[-1]["close"])/D(xs[0]["open"])-1)*100)})
            return ret
    def bars(self,symbol,frame):
        with self.tx() as c:
            r=c.execute("SELECT * FROM market WHERE symbol=? AND frame=?",(symbol,frame)).fetchone()
            return {"source":self.cfg.source,"data":json.loads(r["bars"]) if r else [],"retrieved":r["retrieved"] if r else None}
