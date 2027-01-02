"""Account-level loss circuit override for public-paper research exclusively.

The operator may collect more simulated outcomes without resetting the ledger.
No order creation, no live mode, no automated activation or capital injection.
The switch expires automatically as a permitted mode whenever the invariants
are not met (e.g. frozen validation or a configured model veto).
"""
from .store import Store

KEY="paper_research_loss_bypass"
SCHEMA="""CREATE TABLE IF NOT EXISTS paper_loss_mode_events(
id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, bypass INTEGER NOT NULL,
reason TEXT NOT NULL);"""

def permitted(c,cfg):
    return (cfg.source=="coindcx" and cfg.paper_entries and cfg.learning_enabled
            and not cfg.learning_gate and Store.get(c,"source")=="coindcx"
            and not c.execute("SELECT 1 FROM validation").fetchone())

def bypassed(c,cfg):
    return Store.get(c,KEY,"false")=="true" and permitted(c,cfg)

def change(store,bypass,now):
    with store.tx() as c:
        if store.cfg.source!="coindcx" or Store.get(c,"source")!="coindcx":
            raise ValueError("Only public simulated paper accounts support this switch")
        if Store.get(c,"paused")!="true" or c.execute("SELECT 1 FROM positions").fetchone():
            raise ValueError("Pause paper entries and wait for all positions to close first")
        if bypass and not permitted(c,store.cfg):
            raise ValueError("Shadow learning and an unfrozen public paper account are required")
        old=Store.get(c,KEY,"false")=="true"
        if old!=bypass:
            Store.set(c,KEY,str(bypass).lower())
            c.execute("INSERT INTO paper_loss_mode_events(ts,bypass,reason) VALUES(?,?,?)",
                      (now,int(bypass),"Operator enabled exploratory paper-only loss-limit bypass" if bypass else "Operator restored paper account loss limits"))
        return {"bypassed":bypassed(c,store.cfg),"paused":True,"execution":"paper"}
