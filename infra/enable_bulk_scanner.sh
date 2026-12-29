#!/bin/sh
# Run from the checked-out repository on the existing Azure production VM.
set -eu
umask 077
cd "$(dirname "$0")/.."

echo "=== PREFLIGHT ==="
test -f .env
docker compose -f compose.prod.yaml exec -T api python -c 'import sqlite3; from quantai.config import Config; cfg=Config(); c=sqlite3.connect(cfg.db.resolve().as_uri()+"?mode=ro",uri=True); assert cfg.source=="coindcx", "Public paper source required"; assert c.execute("SELECT value FROM meta WHERE key=?",("paused",)).fetchone()[0]=="true", "Pause paper entries first"; assert c.execute("SELECT COUNT(*) FROM positions").fetchone()[0]==0, "Require flat paper portfolio"; assert c.execute("SELECT COUNT(*) FROM validation").fetchone()[0]==0, "Frozen experiment exists; stop and review"; print("Flat, paused paper account confirmed")'

echo "=== BACKUP ==="
backup_dir=$(mktemp -d /root/quantai-bulk-backup.XXXXXX)
cp .env "$backup_dir/env"
chmod 600 "$backup_dir/env"
backup="/app/data/pre-bulk-$(date -u +%Y%m%d-%H%M%S).sqlite3"
docker compose -f compose.prod.yaml exec -T api python -m quantai.backup backup "$backup"

echo "=== BUILD ==="
docker compose --parallel 1 -f compose.prod.yaml build api worker intelligence >"$backup_dir/build.log" 2>&1 || { tail -50 "$backup_dir/build.log"; exit 1; }

echo "=== ENABLE SCANNER ==="
python3 - <<'PY'
import os,re,tempfile
from pathlib import Path
path=Path(".env")
settings={
    "QUANTAI_BULK_SCANNER":"true",
    "QUANTAI_QUOTE_POLL_SECONDS":"10",
    "QUANTAI_HOT_UNIVERSE":"30",
    "QUANTAI_POLL_SECONDS":"30",
    "QUANTAI_SCAN_LIMIT":"12",
}
rows=path.read_text().splitlines()
rows=[line for line in rows if not any(re.match(r"^\s*(?:export\s+)?"+re.escape(key)+r"\s*=",line) for key in settings)]
rows.extend(key+"="+value for key,value in settings.items())
fd,name=tempfile.mkstemp(prefix=".scanner-env-",dir=".")
with os.fdopen(fd,"w") as f:
    f.write("\n".join(rows)+"\n")
os.replace(name,path)
print("Bulk quotes: 10s; candle scheduling: 30s; batch: 12; hot universe: 30")
PY

echo "=== RECREATE SERVICES ==="
docker compose -f compose.prod.yaml up -d --no-deps --force-recreate api worker intelligence
git log -1 --oneline
docker compose -f compose.prod.yaml ps --format 'table {{.Service}}\t{{.Status}}'
echo "SCANNER UPDATE COMPLETE — leave entries paused until verified"
