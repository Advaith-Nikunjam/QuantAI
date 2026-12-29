# Ten-phase implementation status

Dec 28, 2026 — built through the paper-research stack. Implementation is not certification of market performance, live execution, or cloud uptime.

| Phase | Implemented | Remaining verification / gap |
|---|---|---|
| 1. Product, UI & foundation | Responsive actual-state terminal, REST API, persistent ledger, source separation, authentication | Real portfolio account balances are not connected |
| 2. Market data and storage | Bounded universe scanner, instrument metadata, public candles and book adapter, deduped archive, conflict log, freshness gate | Real public API responses blocked/unverified in development; historical backfill and true FX/funding feeds not implemented |
| 3. Strategy suite and chart analysis | Five research strategies + cash, concurrent shadow votes on same bar, range/regime/analog analysis, ranked selection | No statistically validated edge; no calibrated confidence or additional derivatives/on-chain data |
| 4. Guardian & paper execution | Decimal ledger, portfolio sizing, modeled costs/funding, near-target trailing and exits, pause, risk circuit breakers | Real exchange reconciliation, exact mark-price liquidation and tick-level partial-fill simulation not implemented |
| 5. Historical replay and stress | Isolated chronological replay, archive manifest, earlier chronological windows, outer holdout, doubled-slippage and resampling scenario | Bounded recent archive; no full historical backfill, independent data-quality or venue-fill certification |
| 6. Machine learning | Purged/embargoed chronological logistic experiment with train-only normalization and baseline comparison | No calibrated production model, model promotion, deep learning or guaranteed accuracy |
| 7. External intelligence | Authorized Telegram bot adapter, configured HTTPS RSS adapter, strict parser, revisions and post-receipt outcomes, headline event tags | Real chat permissions, feed sources and connectivity not configured; no signal orders or automatic news predictions |
| 8. Strategy arena and portfolio selection | Versioned comparison reports, candidate votes, explicit strategy selection, Guardian priority ranking | No automatic winner promotion or continuous independent prospective shadow ledgers per strategy |
| 9. Cloud & operations | Standalone VPS Compose template, TLS proxy, token guard, worker lease, consistent backup/restore | VPS/DNS/TLS not provisioned; runtime Docker and alerts/offsite backup not verified |
| 10. Prospective validation & live-readiness review | Frozen config fingerprint, prospective report, coverage/closed-trade/drawdown research checks; live approval always false | No actual prospective run or real-money integration, independent audit, broker behavior and reconciliation |

## Evidence

- Tests cover source separation, normalization, book validity, archive conflicts, duplicate entries, risk guard, data failure, signal parsing & revision, RSS/Telegram mock adapters, no-lookahead replay, purged ML split, strategy arena isolation, authentication, validation gate, backup and worker lease.
- Live network requests in the initial foundation returned timeout/HTTP 403; not validated. No private exchange order calls.
- Synthetic offline source is explicitly labeled and cannot establish market profitability.
- The project deliberately originally excluded leverage; still excludes zero-to-hero, Claude and real-money execution. No performance claim.
- Final local regression run: 31 tests passed, zero failures; JavaScript syntax, Python compilation, YAML parsing and git diff checks passed.
- Separate-process HTTP integration passed using offline fixture: independent worker + FastAPI, 800 archived observations, actual API state, chart/annotation routes, six candidate reports, pause/resume, source and validation endpoints.
- Browser visual/headless automation blocked by missing Chromium executable; Docker runtime unavailable. Frontend rendering, actual VPS deployment and HTTPS still require staging verification.


## Dec 29, 2026 — Adaptive paper leverage experiment

- User-supplied Azure operational diagnostic: 506 examined instruments, 0 theoretically size-eligible at 1–2x, 494 at 3x and 497 at 5x through 20x. These counts use archived close prices and simplified assumptions, NOT live tier, signal or liquidation verification.
- Added default-off 1–5x simulated cap; independent Decimal risk/margin sizing, lowest leverage for the chosen feasible rounded quantity, documented public leverage/maintenance tiers, funding budget, conservative liquidation-buffer test and completed-candle adverse-extreme liquidation proxy. Full-notional fees and P&L; position history records leverage and reserved collateral. Missing tier data cannot authorize leverage.
- SQLite schema upgrade retains original rows; backup and flat paused preflight required before enabling. Existing 1x archived holdout remains a separate benchmark with explicit manifest. Validation fingerprint includes new leverage settings. No change to candidate strategies or market-data freshness gates.
- Local regression: 37 tests passed (31 original + 6 new leverage/migration tests), JavaScript syntax checked. Synthetic/mocked tests only for leveraged operations. Azure deployment and actual INR-tier response shapes are still unverified for this upgrade.
- Limitations: no real orders, exact mark-price/liquidation execution, actual FX/funding reconciliation, or calibrated AI leverage model. Conservative modeled adverse exits can exceed the isolated collateral. Prior scan timing remains a research bottleneck. Do not equate theoretical eligibility with trade frequency or profitability.

### Public candle revision recovery
- First-seen archive rows are immutable. Distinct revised payloads and repeated conflict observations are journaled separately. Fresh normalized public batches advance the operational snapshot and existing paper exits even if an older archived candle differs. Affected symbols cannot generate entry signals while a known conflict is in the 32 prior bars plus execution bar. Actual missing/stale/malformed feed continues to fail closed for entries.
- Delayed or revision-affected paper exits are explicitly marked degraded; prospective validation blocks on conflicts or degraded exit observations. Such fills are modeled recovery outcomes, not normal forward-test evidence. No live execution, leverage increase, or risk budget changes.
- Hotfix deployment: pause new paper entries and back up the existing database, retain open exposures and all ledger/archive records, rebuild services without deleting the data volume, and verify fresh position observations before resuming.

### Two-speed public scanner (opt-in)
- Public documented bulk futures mark-price snapshot every 10 seconds (target, subject to exchange/network response), freshness checked using both exchange snapshot and per-symbol timestamps. Displayed portfolio marks are observational only; never substituted for completed candles or used as fake executable prices.
- Independent 30-second candle-scan scheduling, bounded three-way network concurrency, held symbols first, configured majors plus up to 30 high-activity instruments (including a small allocation to 24h movers within the more active half), with at least one fair cold slot when budget allows. Up to 12 instruments per cycle. Bulk prices cover the broader universe; full strategy evaluation is still bounded. Volume is an activity proxy, not a guarantee of liquidity; fresh instrument and book requirements remain.
- Held-candle exits processed before the wider scan, even during unrelated per-symbol failures. New entries require fresh candidate quote, complete own candle/instrument/book, valid held observations, and no rate-limit cooldown. Public 429 responses cause a 60-second cooldown. No new exchange keys/orders, no leverage or risk-budget changes.
- Activate only with flat paused paper portfolio, verified backup, no frozen experiment, and successful deployment checks. Target settings: QUANTAI_BULK_SCANNER=true, QUANTAI_QUOTE_POLL_SECONDS=10, QUANTAI_POLL_SECONDS=30, QUANTAI_SCAN_LIMIT=12, QUANTAI_HOT_UNIVERSE=30. Public API response compatibility and actual timing need Azure validation.

### Mobile market header polish
- Azure user screenshot confirmed 507 fresh public marks, 12 scheduled candle instruments, and a current BTC candle at 13:10 IST on Dec 29. Fully sustained throughput remains to be measured.
- Separated the live mark and completed candle time into their own responsive row, constrained instrument and price columns, improved chart footer and narrow watchlist wrapping, and cleared mismatched chart data when switching instrument/timeframe. No strategy, risk, data or worker changes. Apply by rebuilding and recreating only the API service; leave the worker running.
- JavaScript header logic and syntax checks and 50 backend regression tests passed. Local Chromium launcher lacked its executable; rendered mobile verification remains pending on the user's device.

### Active-trade monitoring workspace
- The Positions navigation now opens an Active trades page with a compact position switcher, the existing candle chart restricted to held symbols, entry/stop/target levels, actual paper P&L, mark source/time, margin, size, entry fee and decision evidence where available. Overview includes direct links and an active-position count. The full universe remains available in the trading terminal; the selected market and active position are independent.
- When positions close, the active selection switches to another open position or displays an empty state; when an instrument or frame changes, mismatched chart data is cleared. On API errors the workspace shows the last received snapshot timestamp. Existing strategy execution, ledger, scanner, risk settings and worker are unchanged. UI-only API rebuild/recreation; no worker restart.

- Local verification: 50 backend tests, frontend syntax, header logic, active-only selection/closure/restoration smoke test, and unique DOM IDs passed. Local Chromium executable remains missing, so physical-device visual verification is pending.

### Active-trade scenario projections and recorded setup drawings
- The selected position shows actual reserved paper margin and leverage with modeled net INR outcomes at current TP/SL. Exact Decimal calculation uses full notional, adverse modeled slippage, entry/exit fees, and accrued modeled funding. A trailed stop may project a positive outcome; these are threshold scenarios, not forecasts or guaranteed fills. Actual candle gaps, liquidation, future funding and time exits can differ.
- Draw original 5m entry range boundaries, contributing averages/momentum where applicable, signal candle and modeled entry marker only when the matching versioned decision and signal can be reproduced from the immutable, contiguous, pre-decision archive. Conflicted, missing, or mismatched history produces an explicit unavailable state instead of guessed patterns. Entry, TP and SL horizontal levels remain available across timeframes.
- Read-only snapshot enrichment plus frontend; no execution, risk sizing, ledger or scanner changes. Deploy together with the active workspace by recreating only the API service. Worker stays running.
- 54 Python tests passed (including long/short projections, funding, trailed stop, verified breakout/breakdown/momentum and conflict/missing-archive checks); JavaScript syntax, header, active workspace and draw-logic tests and unique DOM IDs passed. Mobile rendered verification pending.
