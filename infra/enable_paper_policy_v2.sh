#!/bin/sh
# Upgrade only the existing, flat, paused public-paper account. No live execution.
set -eu
umask 077
cd "$(dirname "$0")/.."
test -f .env
preflight() {
    docker compose -f compose.prod.yaml exec -T api python -c 'import sqlite3; from quantai.config import Config; cfg=Config(); c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); assert cfg.source=="coindcx" and cfg.bulk_scanner and cfg.paper_entries, "Public bulk paper scanner required"; assert c.execute("SELECT value FROM meta WHERE key=?",("paused",)).fetchone()[0]=="true", "Pause paper entries first"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0, "Wait until all existing paper positions close"; assert c.execute("SELECT COUNT(*) FROM validation").fetchone()[0]==0, "Frozen experiment exists; stop and review"; print("Flat, paused public paper account confirmed")'
}
echo "=== PREFLIGHT ==="
preflight

echo "=== BACKUP ==="
backup_dir=$(mktemp -d /root/quantai-policy-backup.XXXXXX)
cp .env "$backup_dir/env"
chmod 600 "$backup_dir/env"
backup="/app/data/pre-policy-v2-$(date -u +%Y%m%d-%H%M%S).sqlite3"
docker compose -f compose.prod.yaml exec -T api python -m quantai.backup backup "$backup"
echo "Environment backup: $backup_dir/env"

echo "=== BUILD ==="
docker compose --parallel 1 -f compose.prod.yaml build api worker intelligence >"$backup_dir/build.log" 2>&1 || { tail -40 "$backup_dir/build.log"; exit 1; }
preflight

echo "=== ENABLE POLICY ==="
python3 -c 'import os,re,tempfile; from pathlib import Path; p=Path(".env"); rows=[line for line in p.read_text().splitlines() if not re.match(r"^\s*(?:export\s+)?(?:QUANTAI_PAPER_POLICY_V2|QUANTAI_ADAPTIVE_ALLOCATOR)\s*=",line)]; fd,name=tempfile.mkstemp(prefix=".policy-env-",dir="."); f=os.fdopen(fd,"w"); f.write("\n".join(rows+["QUANTAI_PAPER_POLICY_V2=true","QUANTAI_ADAPTIVE_ALLOCATOR=true"])+"\n"); f.close(); os.replace(name,p)'
docker compose -f compose.prod.yaml config --quiet || { cp "$backup_dir/env" .env; exit 1; }

echo "=== RECREATE SERVICES ==="
docker compose -f compose.prod.yaml up -d --no-deps --force-recreate api worker intelligence
git log -1 --oneline
docker compose -f compose.prod.yaml ps --format 'table {{.Service}}\t{{.Status}}'
echo "POLICY V2 UPDATE COMPLETE — leave entries paused until fresh worker verified"
echo "The previous worker lease may take up to 15 minutes to expire. Do not delete the lease."
