#!/bin/sh
# Read-only compact report for Azure Run Command output.
set -eu
cd "$(dirname "$0")/.."
git log -1 --oneline
docker compose -f compose.prod.yaml exec -T api python - <<'PY'
import json,time
from quantai.config import Config
from quantai.store import Store
from quantai.learning import status
cfg=Config();s=Store(cfg);l=status(s)
print('=== ADAPTIVE PAPER LEARNING ===')
print('mode:',l['mode'],'heartbeat age:',int(time.time())-l['last_cycle'] if l['last_cycle'] else 'missing','error:',l['error'])
for k,p in l['adaptive'].items():
    print(k,'eligible:',p['eligible_distinct'],'/',p['minimum'],'new:',p['new_since_fit'],'state:',p['state'],'model:',p['model_id'])
for k,p in l['adaptive_forward_comparison'].items():
    print(k,'paired:',p['paired'],'days:',p['days'],'adaptive:',p['adaptive']['mean_per_opportunity_bps'],'daily:',p['daily_reference']['mean_per_opportunity_bps'],'bps/opportunity')
    sr=p.get('stop_risk',{});print(k,'stop score evaluated:',sr.get('evaluated',0),'error vs prevalence:',sr.get('squared_error'),sr.get('prevalence_error'))
r=l['post_trade_review']
print('=== EXIT FOLLOW-UP (60m) ===')
print('reviewed:',r['reviewed_recent'],'eligible:',r['eligible_recent'],'pending:',r['pending'],'excluded:',json.dumps(r['excluded']))
print('stop paths:',json.dumps(r['stop_followups']))
for k,v in r['alternatives'].items():
    print(k,'matched n:',v['n'],'net/stress exit bps:',round(v['mean_net_bps'],2),round(v['mean_stress_bps'],2))
for v in r['recent']:
    print(v['symbol'],v['exit_reason'],v['net_inr'],v['classification'])
print('Shadow results only; no model authority or ledger changes.')
PY
