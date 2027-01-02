#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
git log -1 --oneline
docker compose -f compose.prod.yaml ps --format 'table {{.Service}}\t{{.Status}}'
docker compose -f compose.prod.yaml exec -T api python - <<'PY'
import time,json
from decimal import Decimal as D
from quantai.config import Config
from quantai.store import Store
from quantai.learning import status
cfg=Config();s=Store(cfg);now=int(time.time())
with s.tx() as c:
    summary=s.summary(c)
    print('=== PAPER ACCOUNT ===')
    print('paused:',s.get(c,'paused'),'equity:',summary['equity'],'drawdown:',summary['drawdown'],'open:',len(summary['positions']))
    print('loss limits bypass:',s.get(c,'paper_research_loss_bypass','false'),'frozen validation:',bool(c.execute('SELECT 1 FROM validation').fetchone()))
    daily=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger WHERE ts>=? AND kind!='deposit'",(now//86400*86400,))),D(0))
    print('UTC day ledger:',str(daily),'daily limit:',str(-D(summary['initial'])*D('.02')))
    for name in ('worker','last_cycle','quote_received'):
        ts=int(s.get(c,name,'0'))
        print(name+' age:',now-ts if ts else 'missing')
    print('feed:',s.get(c,'feed'),'quotes:',s.get(c,'quote_feed'),'error:',s.get(c,'last_error'))
    print('scan fresh:',s.get(c,'scan_fresh'),'stale:',s.get(c,'scan_stale'),'ready:',s.get(c,'scan_ready'),'revisions:',s.get(c,'revision_quarantine_count'))
    print('=== LAST 24H DECISIONS ===')
    for row in c.execute("SELECT state,COUNT(*) FROM decisions WHERE ts>=? AND event_key LIKE 'entry:%' GROUP BY state ORDER BY COUNT(*) DESC",(now-86400,)):
        print(row[0],row[1])
    print('Top rejections:')
    for row in c.execute("SELECT reason,COUNT(*) FROM decisions WHERE ts>=? AND state='rejected' GROUP BY reason ORDER BY COUNT(*) DESC LIMIT 8",(now-86400,)):
        print(row[1],row[0])
    print('=== CURRENT RUN CLOSED PAPER TRADES ===')
    trades=list(c.execute("SELECT net,fees,reason FROM trades"))
    print('closed:',len(trades),'wins:',sum(D(r[0])>0 for r in trades),'losses:',sum(D(r[0])<0 for r in trades),'net:',str(sum((D(r[0]) for r in trades),D(0))),'fees:',str(sum((D(r[1]) for r in trades),D(0))))
    for row in c.execute("SELECT reason,COUNT(*) FROM trades GROUP BY reason ORDER BY COUNT(*) DESC LIMIT 6"):
        print(row[1],row[0])
print('=== LEARNING ===')
l=status(s);l['heartbeat_age']=now-l['last_cycle'] if l['last_cycle'] is not None else None
print(json.dumps(l,indent=2))
PY
