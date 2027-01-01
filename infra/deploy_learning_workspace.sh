#!/bin/sh
# One consolidated upgrade from the previously deployed paper versions.
# Never enables entries, relaxes Guardian, changes credentials or deletes DBs.
set -eu
umask 077
cd "$(dirname "$0")/.."
test -f .env
case "${1:-}" in '') rollover=no;; --new-run-if-stopped) rollover=yes;; *) echo 'Usage: deploy_learning_workspace.sh [--new-run-if-stopped]'; exit 2;; esac
compose() { docker compose -f compose.prod.yaml "$@"; }
stamp=$(date -u +%Y%m%dT%H%M%SZ)
saved=$(mktemp -d /root/quantai-learning-deploy.XXXXXX)
cp .env "$saved/env"
echo '=== PRECHECK (existing service) ==='
# Pause must be explicit in website; existing open positions must finish first.
state=$(compose exec -T api python -c 'import sqlite3; from quantai.config import Config; from decimal import Decimal as D; cfg=Config(); c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); get=lambda k:c.execute("SELECT value FROM meta WHERE key=?",(k,)).fetchone()[0]; assert cfg.source=="coindcx" and get("source")=="coindcx" and cfg.paper_entries, "Public paper account required"; assert get("paused")=="true", "Pause paper entries in website first"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0, "Wait for existing positions to close"; assert c.execute("SELECT COUNT(*) FROM validation").fetchone()[0]==0, "Frozen validation exists; stop and review"; assert cfg.fx_inr>0 and cfg.funding_rate is not None, "Explicit FX and funding assumptions required"; initial=D(get("initial")); cash=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger")),D(0)); peak=max([initial,cash]+[D(r[0]) for r in c.execute("SELECT value FROM equity")]); assert peak>0; print("STOPPED" if 1-cash/peak>=D(".05") else "READY")')
echo "Existing account: $state. Paused/flat confirmed."
if [ "$state" = STOPPED ] && [ "$rollover" != yes ]; then
    echo 'Account stopped by Guardian. Upgrade may continue without rollover; new entries will remain blocked.'
fi
backup="/app/data/pre-learning-$stamp.sqlite3"
echo '=== CONSISTENT DATABASE BACKUP ==='
compose exec -T api python -m quantai.backup backup "$backup"
echo '=== BUILD ALL PENDING CHANGES ==='
docker compose --parallel 1 -f compose.prod.yaml build api worker intelligence >"$saved/build.log" 2>&1 || { tail -25 "$saved/build.log"; exit 1; }
# Older API and worker may have different versions; all are replaced together.
# Stop writers; no worker lease is deleted. Preserve any old images via backups.
rollback() {
    code=$?
    trap - EXIT HUP INT TERM
    if [ "$code" -ne 0 ]; then
        echo 'Upgrade interrupted. Restoring previous environment; databases and backup preserved. Entries must remain paused.' >&2
        cp "$saved/env" .env
        compose up -d --no-deps --force-recreate api worker intelligence || true
    fi
    exit "$code"
}
trap rollback EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
compose stop worker intelligence api
# Validate old DB is still paused/flat in new read-only container BEFORE any change.
compose run --rm --no-deps -T --entrypoint python api -c 'import sqlite3; from quantai.config import Config; cfg=Config(); c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); assert c.execute("SELECT value FROM meta WHERE key=?",("paused",)).fetchone()[0]=="true"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0; print("Final paused/flat check passed")'
echo '=== HISTORICAL FEEDBACK EXPORT ==='
# Use the offline backup, never the active database. Older schemas may not
# support this export; the full original ledger backup remains available.
if compose run --rm --no-deps -T --entrypoint python api -m infra.paper_feedback_journal --db "$backup" --out "/app/data/feedback-before-learning-$stamp.json" >"$saved/feedback.log" 2>&1; then tail -3 "$saved/feedback.log"; else echo 'Historical feedback export unavailable; full DB backup preserved.'; fi
echo '=== ENABLE SHADOW LEARNING ==='
# Preserve all existing risk, FX, capital, funding, credentials, strategy, and
# scan settings. Change only the two newly introduced learning options.
python3 - <<'PY'
import os,re,tempfile
from pathlib import Path
p=Path('.env')
rows=[line for line in p.read_text().splitlines() if not re.match(r'^\s*(?:export\s+)?QUANTAI_LEARNING_(?:ENABLED|GATE)\s*=',line)]
fd,name=tempfile.mkstemp(prefix='.learning-env-',dir='.')
with os.fdopen(fd,'w') as f:f.write('\n'.join(rows+['QUANTAI_LEARNING_ENABLED=true','QUANTAI_LEARNING_GATE=false'])+'\n')
os.replace(name,p)
PY
if [ "$state" = STOPPED ] && [ "$rollover" = yes ]; then
    echo '=== CREATE ISOLATED PAPER RUN ==='
    new_db="/app/data/paper-run-$stamp.sqlite3"
    compose run --rm --no-deps -T --entrypoint python api -m quantai.paper_runs --services-stopped --destination "$new_db" --reason 'Continuous-learning paper research after drawdown stop; previous experiment preserved'
    python3 - "$new_db" <<'PY'
import os,re,sys,tempfile
from pathlib import Path
p=Path('.env')
rows=[line for line in p.read_text().splitlines() if not re.match(r'^\s*(?:export\s+)?QUANTAI_DB\s*=',line)]
fd,name=tempfile.mkstemp(prefix='.learning-run-env-',dir='.')
with os.fdopen(fd,'w') as f:f.write('\n'.join(rows+['QUANTAI_DB='+sys.argv[1]])+'\n')
os.replace(name,p)
PY
fi
compose config --quiet
compose up -d --no-deps --force-recreate api worker intelligence
# Avoid waiting on a potentially 15-minute old lease during Azure Run Command.
# Verify the API after container creation; never resume automatically.
i=0
until compose exec -T api python -c 'from quantai.config import Config; from quantai.store import Store; from quantai import learning; cfg=Config(); assert cfg.source=="coindcx" and cfg.learning_enabled and not cfg.learning_gate; s=Store(cfg); print("DB:",cfg.db); print("Paused:",s.snapshot()["paused"]); assert s.snapshot()["paused"]=="true"; l=learning.status(s); print("Learning mode:",l["mode"]); print("Signal snapshots:",l["candidates"],"Reviewed labels:",l["mature_outcomes"]); print("VERIFIED: SHADOW LEARNING, ENTRIES PAUSED")' >"$saved/verify.log" 2>&1; do
    i=$((i+1))
    if [ "$i" -ge 15 ]; then tail -12 "$saved/verify.log"; exit 1; fi
    sleep 2
done
cat "$saved/verify.log"
trap - EXIT HUP INT TERM
git log -1 --oneline
compose ps --format 'table {{.Service}}\t{{.Status}}'
echo "Backup retained: $backup"
echo 'UPGRADE COMPLETE — wait for fresh worker and learning heartbeat; do not resume until verified.'
echo 'Previous worker lease may take up to 15 minutes to expire. Do not delete it.'
