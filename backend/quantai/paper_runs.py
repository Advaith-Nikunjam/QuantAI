"""Operator-only paper experiment rollover; never modifies the source ledger.

All services must be stopped, the old account explicitly paused and flat. The
new account starts paused. Historical candle/conflict evidence is copied, but
no orders, current feed state, or lease. No endpoint or automatic restart.
"""
import argparse
from dataclasses import replace
from decimal import Decimal as D
import json, os, sqlite3, time
from pathlib import Path
from .config import Config
from .store import Store
from .validation import config_hash
from .engine import MAX_DRAWDOWN
from .learning import COPY_TABLES as LEARNING_TABLES
from .adaptive import COPY_TABLES as ADAPTIVE_TABLES

# These are immutable/public research observations, not execution state.
COPY_TABLES = {
    'archive': ('symbol','frame','bar_ts','body','first_received'),
    'ingestion_conflicts': ('symbol','frame','bar_ts','received'),
    'candle_revisions': ('symbol','frame','bar_ts','received','body'),
}

def read_prior(c, cfg, now):
    if cfg.source != 'coindcx' or Store.get(c,'source') != 'coindcx':
        raise ValueError('Only public CoinDCX paper runs may be rolled over')
    if Store.get(c,'paused') != 'true':raise ValueError('Pause paper entries first')
    if c.execute('SELECT 1 FROM positions LIMIT 1').fetchone():raise ValueError('Old portfolio must be flat')
    initial=D(Store.get(c,'initial'))
    if initial!=cfg.initial_inr:raise ValueError('Existing capital differs from configuration')
    cash=Store.cash(c);peak=max(initial,cash)
    for (v,) in c.execute('SELECT value FROM equity'):peak=max(peak,D(v))
    dd=max(D(0),D(1)-cash/peak) if peak>0 else D(1)
    if dd<MAX_DRAWDOWN:raise ValueError('Only an account stopped at the drawdown limit may use this recovery workflow')
    n=w=l=0;net=D(0)
    for (amount,) in c.execute('SELECT net FROM trades'):
        val=D(amount);n+=1;w+=val>0;l+=val<0;net+=val
    started=c.execute("SELECT ts FROM ledger WHERE event_key='initial'").fetchone()
    if not started:raise ValueError('Original initial deposit missing')
    prior={'run_id':Store.get(c,'paper_run_id',cfg.db.stem),'started':started[0],'ended':now,'initial':str(initial),'equity':str(cash),'peak':str(peak),'drawdown':str(dd),'net':str(net),'closed_trades':n,'wins':w,'losses':l,'status':'drawdown_stopped','config_hash_at_rollover':config_hash(cfg)}
    history=[]
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='completed_paper_runs'").fetchone():
        history=[(r[0],r[1],r[2]) for r in c.execute('SELECT run_id,ended,summary FROM completed_paper_runs')]
    return prior,history

def create_run(cfg, destination, reason, now=None):
    if not isinstance(reason,str) or not 12<=len(reason.strip())<=300:raise ValueError('Explicit experiment reason (12–300 chars) required')
    source=cfg.db.resolve();dest=Path(destination).resolve();now=int(time.time()) if now is None else now
    if not source.is_file() or dest==source or dest.parent!=source.parent or not dest.name.startswith('paper-run-') or dest.suffix!='.sqlite3':
        raise ValueError('Use a new sibling paper-run-*.sqlite3 path; never overwrite the original')
    # Source URI is read-only, even if the destination setup fails.
    with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as old:
        old.row_factory=sqlite3.Row;old.execute('PRAGMA query_only=ON');old.execute('BEGIN')
        if old.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Source database integrity check failed')
        prior,history=read_prior(old,cfg,now)
        fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
        try:
            new=Store(replace(cfg,db=dest))
            with new.tx() as c:
                new.set(c,'paper_run_id',dest.stem);new.set(c,'paper_run_reason',reason.strip())
                new.set(c,'paper_run_started',now);new.set(c,'paused','true')
                c.execute("UPDATE ledger SET ts=? WHERE event_key='initial'",(now,))
                c.executemany('INSERT INTO completed_paper_runs VALUES(?,?,?)',history)
                c.execute('INSERT INTO completed_paper_runs VALUES(?,?,?)',(prior['run_id'],now,json.dumps(prior,allow_nan=False)))
                for table,columns in {**COPY_TABLES,**LEARNING_TABLES,**ADAPTIVE_TABLES}.items():
                    if not old.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():continue
                    fields=','.join(columns);query=f'SELECT {fields} FROM {table}'
                    ins=f'INSERT INTO {table}({fields}) VALUES({",".join("?" for _ in columns)})'
                    cur=old.execute(query)
                    while True:
                        chunk=cur.fetchmany(1000)
                        if not chunk:break
                        c.executemany(ins,chunk)
                if new.summary(c)['equity']!=str(cfg.initial_inr) or new.summary(c)['drawdown']!='0':
                    raise ValueError('New account did not start at configured capital and zero drawdown')
                if c.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('New database integrity check failed')
            return {'previous':prior,'new_run_id':dest.stem,'starting_virtual_capital':str(cfg.initial_inr),'paused':True,'research_only':True}
        except Exception:
            # Exclusively created new file only, never the original.
            dest.unlink(missing_ok=True)
            for suffix in ('-wal','-shm','-journal'):Path(str(dest)+suffix).unlink(missing_ok=True)
            raise

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--destination',required=True,type=Path);ap.add_argument('--reason',required=True);ap.add_argument('--services-stopped',action='store_true',required=True);a=ap.parse_args()
    print(json.dumps(create_run(Config(),a.destination,a.reason),indent=2))
