# 24/7 VPS deployment runbook

Status: template only; not deployed or independently verified on an actual cloud host. One host, one trading worker, persistent volume, TLS proxy. Staging public data must be checked before any prospective paper experiment.

## Provision and configure

1. Obtain a Linux VPS and a domain name. Configure DNS to the VPS. Install Docker Engine and Compose plugin from their official documentation for the server's distribution.
2. Restrict SSH to your own access; allow inbound TCP 80 and 443 for Caddy. Do not publish FastAPI port 8000. Clone this repo.
3. Copy `.env.example` to `.env`, set `QUANTAI_DOMAIN`, generate a random token (e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`), assign `QUANTAI_TOKEN` in the local file, run `chmod 600 .env`. Keep real secrets out of shell history, screenshots, public repos, and chats. Leave paper entry disabled. Optional authorized Telegram and RSS configuration stays server-side.
4. Run `docker compose -f compose.prod.yaml config --quiet`, then `docker compose -f compose.prod.yaml up -d --build`. The production file is standalone, not an overlay for the development file.
5. Check `docker compose -f compose.prod.yaml ps`, inspect logs, confirm HTTPS and no exposed API port. Browse the domain from the phone and laptop. Use Settings to enter the private server token. Unauthenticated state/control requests must fail.
6. Verify production DNS/TLS, container restart, API health, worker freshness, data timestamps, archive continuity, actual CoinDCX public schema, cost assumptions, and authorized source connectivity. A health endpoint proves API liveness only, not market readiness.
7. Verify simulated positions, stop/target behavior, duplicate prevention and restart accounting. For prospective paper validation use explicit documented modeled FX/funding, enable paper entries in configuration only after these checks, and freeze from the Validation page while flat.

## Backup and recovery

Use `docker compose -f compose.prod.yaml exec -T api python -m quantai.backup backup /app/data/backup-YYYYMMDD.sqlite3`. Copy it out using `docker compose -f compose.prod.yaml cp api:/app/data/backup-YYYYMMDD.sqlite3 ./backup-YYYYMMDD.sqlite3`. Retain encrypted off-host copies of private data; restrict permissions. Backup uses SQLite's online backup API with integrity check and refuses overwrite. Restore only to a new database path: `python -m quantai.backup restore BACKUP --destination NEW_DB`. Test restoration in a staging environment with the matching source and initial balance; do not overwrite the original.

Restart policy is not a guarantee of uptime. Set up independent host, TLS, disk, worker freshness and feed failure alerts; automatic offsite backups, disaster recovery and multi-host failover are not provisioned by this template. An unavailable worker cannot observe or act on stops. No live execution exists. Do not add exchange keys to this version.

## Upgrade / incident

Pause paper entries in the UI, record current positions and backup before updating. Review migration notes, configuration and frozen experiment status. Run tests and restart. If feed is unreliable, pause and inspect. Never clear or recycle the ledger to hide losses. Reverting code does not reverse a database schema migration; restore to a separate staging path first. Rotating the private token requires updating the server environment and recreating the API.


### Experimental adaptive leverage upgrade

Keep the paper account flat and paused, and confirm no prospective validation experiment is frozen. Take a consistent protected SQLite backup of the existing volume before rebuilding. Keep the original capital/source/FX/funding/token and database path unchanged. Opt in using `QUANTAI_PAPER_MAX_LEVERAGE=5`; leave `QUANTAI_PAPER_MAX_LEVERAGE=1` for unleveraged paper entries. Rebuild the API, worker and intelligence images from the same verified revision; do not remove the named data volume. Wait for the prior worker lease (up to 15 minutes) and a fresh connected cycle, verify cap and tier metadata, then explicitly resume paper entries if appropriate. Do not downgrade while leveraged positions are open. Never restore over the current data file; use a new unused database path and keep subsequent records.

### Optional two-speed scanner
With a flat, paused public-paper account and no frozen validation experiment, run `sh infra/enable_bulk_scanner.sh` after fetching the verified upgrade commit. It backs up SQLite and the private environment (root-only), builds the revised services, enables ten-second bulk mark polling and bounded twelve-symbol candle scans on a thirty-second schedule, then recreates the existing services without deleting the data volume. Allow the old worker lease to expire, check fresh bulk quotes, correct paper-only mode, recent completed candle coverage and stable memory before resuming. See the public CoinDCX futures current-prices endpoint in https://docs.coindcx.com/. The configured intervals are scheduling targets, not guaranteed exchange response times or execution latency.

**Opt-in paper policy v2:** Pause paper entries in the UI and wait for existing positions to close normally. From the production repository after fast-forwarding to the release, run `sh infra/enable_paper_policy_v2.sh`. It refuses if positions remain or a prospective experiment is frozen. It backs up and rebuilds API, worker and intelligence while preserving the shared data volume. A prior worker lease can delay new scans for up to 15 minutes; do not delete it. Verify API health, fresh worker/cycle timestamps, connected quote feed, `paper_policy_v2=true`, two-position limit and paused state before manually resuming paper entries. No live trading.

The current combined policy-v2 script also enables `QUANTAI_ADAPTIVE_ALLOCATOR=true`. After restart and a fresh worker cycle, verify the Guardian shows dynamic allocation (up to 18% target), the Opportunity scanner shows cohort rankings when eligible signals arrive, and the two-slot limit remains active. Compare only post-upgrade results when assessing this new experimental policy; archived strategy-lab reports are not allocator validation.

### ML Research page
The ML Research page displays the two completed offline experiments. It requires
the normal server token, and never runs training on the VM. Update from the main
branch and rebuild/recreate **only** the API service:
```sh
cd /opt/QuantAI
git pull --ff-only origin main
docker compose -f compose.prod.yaml build api
docker compose -f compose.prod.yaml up -d --no-deps api
docker compose -f compose.prod.yaml ps api worker
```
No changes to paper entries, portfolio data or worker leases are required.

### Drawdown-stopped paper account: independent next experiment

A flat account at or above the 5% peak-to-equity drawdown limit cannot recover
through new entries. It is not a daily reset. Keep the failed account intact;
never clear its trades, peak or ledger, and do not increase Guardian's limit.

1. Pause entries explicitly from the website; verify no positions are open.
2. On the VM from `/opt/QuantAI`, `git pull --ff-only origin main` and run
   `sh infra/start_fresh_paper_run.sh`. It requires a drawdown-stopped public
   paper account, creates a consistent old-run backup, audits the recorded
   CoinDCX signals, builds the tested images, stops all database users and
   creates an exclusive sibling database in the named data volume. It retains
   the same configured **virtual** capital, copies first-seen market data and
   conflict evidence, preserves prior-run summaries, and switches the service
   configuration only after successful creation. The old database stays intact.
   The environment backup and full read-only study are in the protected
   `/root/quantai-paper-run.*` directory. No old data volume deletion.
3. The new account starts **paused**, with no positions or historical trades
   mixed into its current P&L. Prior-run summaries remain in Trade history.
   Fresh worker/quote/candle observations are required. The strategy and all
   risk limits are unchanged; the rollover is operational research, not a
   demonstrated policy improvement. Review the candidate-study output before
   choosing whether to start a new diagnostic paper run. Do not auto-resume.
4. A new test is not permission to repeat resets until a lucky profitable run.
   Compare every stopped run, and promote only independently validated policies.
   Full old run trades, decisions, validation and equity remain in its original
   database. No automated reset or user-facing reset endpoint exists.

The script does not require or request a CoinDCX private API key. If rollback
occurs, it restores the previous paused environment and retains all databases.
Docker/Azure execution requires verification on the actual VM.

## Consolidated continuous-learning upgrade
From the existing VM QuantAI checkout, with the website's paper entries paused
and no open positions:
```sh
cd /opt/QuantAI
git pull --ff-only origin main
sh infra/deploy_learning_workspace.sh --new-run-if-stopped
```
The explicit flag creates a separate virtual account only if the existing run
is Guardian drawdown-stopped; all past losses and original DBs remain preserved.
Omit the flag to retain a stopped account without starting a new run. Never
delete the worker lease or manually reset drawdown. Wait for the worker lease
to expire (up to 15 minutes), then:
```sh
cd /opt/QuantAI
sh infra/check_learning_workspace.sh
```
Verify worker/quote/learning timestamps and feed before resuming through the UI.
Shadow mode learns even while entries are paused; unvalidated models do not
control orders. No keys, live trade endpoints, arbitrary leverage, or risk
relaxation are introduced.

## Temporary exploratory paper loss limits
Pause entries and wait for zero open positions. Upgrade without the rollover
flag to retain the current account, including all earlier losses:
```sh
cd /opt/QuantAI
git pull --ff-only origin main
sh infra/deploy_learning_workspace.sh
```
After fresh worker/learning verification, open Guardian and choose
"Disable account loss limits for paper research". The explicitly confirmed
action remains paused, logs the mode transition, preserves equity and disables
only the 5% drawdown/2% UTC-day account stops. Resume separately when ready.
Restore both limits using Guardian with paused, flat account before any final
prospective evaluation; restoring does not waive a drawdown already incurred.
If the protected drawdown stop is then reached, keep the historical ledger
and use a separately documented paper-run rollover for the next experiment.

The current status command is compatible with the previous learning release
as well (git pull alone updates this host-side diagnostic):
```sh
sh infra/check_learning_workspace.sh
```
