#!/bin/sh
# Explicit operator action: keep the stopped run, start a NEW virtual account.
# From /opt/QuantAI: pause entries in the UI before running this file.
set -eu
umask 077
cd "$(dirname "$0")/.."
test -f .env
compose() { docker compose -f compose.prod.yaml "$@"; }
preflight() {
  compose exec -T api python -c 'import sqlite3; from quantai.config import Config; from decimal import Decimal as D; cfg=Config(); c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); assert cfg.source=="coindcx" and cfg.paper_entries, "Public paper configuration required"; assert c.execute("SELECT value FROM meta WHERE key=?",("paused",)).fetchone()[0]=="true", "Pause paper entries in the website first"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0, "Wait for all existing positions to close"; initial=D(c.execute("SELECT value FROM meta WHERE key=?",("initial",)).fetchone()[0]); cash=sum((D(r[0]) for r in c.execute("SELECT amount FROM ledger")),D(0)); peak=max([initial,cash]+[D(r[0]) for r in c.execute("SELECT value FROM equity")]); assert peak>0 and 1-cash/peak>=D(".05"), "Account has not reached the drawdown limit"; print("Drawdown-stopped, flat, paused public paper account confirmed")'
}
echo '=== PREFLIGHT ==='
preflight
stamp=$(date -u +%Y%m%dT%H%M%SZ)
backup_dir=$(mktemp -d /root/quantai-paper-run.XXXXXX)
cp .env "$backup_dir/env"
chmod 600 "$backup_dir/env"
backup="/app/data/pre-new-run-$stamp.sqlite3"
new_db="/app/data/paper-run-$stamp.sqlite3"
echo '=== BACKUP OLD RUN ==='
compose exec -T api python -m quantai.backup backup "$backup"
echo '=== COINDCX RESEARCH ON STOPPED RUN ==='
if compose exec -T api python - < infra/coindcx_candidate_study.py >"$backup_dir/candidate-study.txt" 2>&1; then
  tail -20 "$backup_dir/candidate-study.txt"
else
  echo 'Candidate study unavailable; do not resume until inspected.'
  tail -8 "$backup_dir/candidate-study.txt"
fi
echo '=== BUILD TESTED CODE ==='
docker compose --parallel 1 -f compose.prod.yaml build api worker intelligence >"$backup_dir/build.log" 2>&1 || { tail -25 "$backup_dir/build.log"; exit 1; }
preflight
# Stop EVERY service with access to the old ledger before making a new run.
# On failure, restore the previous config and leave its stopped account paused.
rollback() {
  rc=$?
  trap - EXIT HUP INT TERM
  if [ "$rc" -ne 0 ]; then
    echo 'Rollover failed; restoring old paused configuration. No database will be deleted.' >&2
    cp "$backup_dir/env" .env
    compose up -d --no-deps --force-recreate api worker intelligence || true
  fi
  exit "$rc"
}
trap rollback EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
compose stop worker intelligence api
echo '=== NEW ISOLATED PAPER RUN ==='
compose run --rm --no-deps -T --entrypoint python api -m quantai.paper_runs --services-stopped --destination "$new_db" --reason 'Post-drawdown isolated paper research; no validated profitable policy yet'
python3 - "$new_db" <<'PY'
from pathlib import Path
import os,re,sys,tempfile
p=Path('.env')
rows=[line for line in p.read_text().splitlines() if not re.match(r'^\s*(?:export\s+)?QUANTAI_DB\s*=',line)]
fd,name=tempfile.mkstemp(prefix='.paper-run-env-',dir='.')
with os.fdopen(fd,'w') as f:
    f.write('\n'.join(rows+['QUANTAI_DB='+sys.argv[1]])+'\n')
os.replace(name,p)
PY
compose config --quiet
compose up -d --no-deps --force-recreate api worker intelligence
# Verify the exact new path, independent ledger and pause before reporting success.
compose exec -T api python -c 'import sqlite3,sys; from quantai.config import Config; from decimal import Decimal as D; cfg=Config(); assert str(cfg.db)==sys.argv[1], "Unexpected active database"; c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); assert c.execute("SELECT value FROM meta WHERE key=?",("paused",)).fetchone()[0]=="true"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0; assert c.execute("SELECT COUNT(*) FROM trades").fetchone()[0]==0; assert D(c.execute("SELECT amount FROM ledger WHERE event_key=?",("initial",)).fetchone()[0])==cfg.initial_inr; assert c.execute("SELECT COUNT(*) FROM completed_paper_runs").fetchone()[0]>=1; print("NEW RUN VERIFIED: fresh virtual capital, prior run summary retained; entries PAUSED")' "$new_db"
trap - EXIT HUP INT TERM
compose ps --format 'table {{.Service}}\t{{.Status}}'
echo "Old database and backup preserved; new database $new_db"
echo 'WAIT FOR FRESH WORKER AND REVIEW THE CANDIDATE STUDY BEFORE RESUMING. No automatic entry enable.'
