#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
docker compose -f compose.prod.yaml ps --format 'table {{.Service}}\t{{.Status}}'
docker compose -f compose.prod.yaml exec -T api python - <<'PY'
import time,json
from quantai.config import Config
from quantai.store import Store
from quantai.learning import status
cfg=Config()
s=Store(cfg)
with s.tx() as c:
    now=int(time.time());summary=s.summary(c)
    print('=== PAPER ACCOUNT ===')
    print('paused:',s.get(c,'paused'),'equity:',summary['equity'],'drawdown:',summary['drawdown'],'open:',len(summary['positions']))
    for name in ('worker','last_cycle','quote_received'):
        ts=int(s.get(c,name,'0'))
        print(name+' age:',now-ts if ts else 'missing')
    print('feed:',s.get(c,'feed'),'quotes:',s.get(c,'quote_feed'),'error:',s.get(c,'last_error'))
print('=== LEARNING ===')
l=status(s);print(json.dumps(l,indent=2))
PY
