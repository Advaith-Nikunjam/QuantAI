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

### Opt-in two-position paper allocation, adaptive horizon, freshness-aware waves
- Production observations (Dec 29, 13:55 IST): AZTEC closed after 30 minutes with net INR -1.57 by the fixed research horizon; LINEA subsequently opened at 4x. In the preceding mixed 3-hour period, 470 rejections included 412 stale/outside-window candles, 43 exchange minimum/risk constraints, 9 incomplete observations, 6 revisions. This includes pre-scanner time and pauses; it does not isolate post-upgrade performance.
- New `QUANTAI_PAPER_POLICY_V2=true` is an opt-in paper-only policy. Two different instruments may be held concurrently, each targeting up to 15% of current portfolio equity in margin (including entry-fee allowance at sizing). When the target slot cannot meet venue minimum, a minimum-size-only exception can use spare aggregate margin if every original risk and venue gate permits it. The preexisting 30% aggregate margin, 1% modeled per-position stop risk, 2% aggregated modeled stop risk, daily-loss and drawdown rules, 5x modeled leverage cap, tier and minimum-notional constraints remain in force. If the exchange minimum cannot fit, reject rather than force orders; no promise of two simultaneous trades.
- New positions persist their holding-policy version. Existing positions and historical trades default to their original fixed 30m policy. For adaptive positions, TP/SL/liquidation still take precedence. At 30 minutes and each following completed candle, extension needs positive modeled net exit value, progress of at least 25% of the target distance, aligned last-three-candle directional momentum and no degraded observation evidence. Otherwise close using the time-exit rule; at 90 minutes of observed candle time, close under the maximum horizon. Extensions are auditable `hold` decisions. This experimental rule has not demonstrated higher profitability; archive arena remains the original fixed 30m unleveraged benchmark, with a labeled manifest.
- Scanner retains the 120s entry gate and 30s bulk-mark freshness, 3-way concurrency, held-first processing, 12-instrument cap, fair cold rotation and 429 backoff. Under policy v2 it skips unnecessary new-symbol metadata/book calls for no-signal, already-decided, noncontiguous or out-of-window bars; completes candidate decisions after each bounded wave, rather than the entire batch. Ranking is now per wave (not across the full batch). Fresh-at-cycle-end, outside-window, fully prepared instruments, metadata skips and cycle duration plus 30-minute rejection breakdown are displayed in the Opportunity scanner. A current completed candle outside the 120s entry window is distinguished from delay of an entire candle or more. No stale candle substitutes, no weaker data gates.
- Trade history cards surface actual recorded exit reason, net paper P&L, duration, policy, margin, leverage, fee, entry/exit and close time. Active trades show slots and spare allocation; Guardian shows policy limits. Entry pattern labels use separated locations on narrow charts.
- Activation requires paused entries, flat account and no existing frozen prospective validation. `infra/enable_paper_policy_v2.sh` preflights, securely backs up DB and environment, builds and recreates API/worker/intelligence without deleting volumes. Old worker lease must expire naturally if still held; keep paper entries paused until new worker's fresh feed/quote cycle verified. No real orders, no changes to credentials, no ledger/history reset. Prospective configuration fingerprint includes v2.

- Local verification: 63 backend tests passed, including two concurrent positions (same-wave and existing-position paths), third-position rejection, exchange minimum preservation and minimum-size-only fallback, adaptive stop/time/cap cases and public-scanner request skipping; frontend header/workspace/history checks and deployment-script syntax passed. Actual Azure request latency, opportunity rates and mobile rendering remain unverified.

### Adaptive portfolio allocation v1 (pending combined paper deployment)
- Opt-in `QUANTAI_ADAPTIVE_ALLOCATOR=true` requires the public two-speed scanner and paper policy v2. It ranks point-in-time candidate cohorts (up to the scheduled 12 instruments; not the 507 bulk-mark universe) on seven explicit components: signal strength normalized by ATR (25), strategy agreement (20), aligned trend/momentum (15), relative observed volume (10), fresh book spread/depth (10), modeled cost-adjusted reward/risk (10), volatility (10). Scores are heuristics, not calibrated winning probabilities, and no learned model or guaranteed trade is claimed. Floor 50/100 and modeled net reward/risk >=1 are experimental paper eligibility thresholds.
- Process the strongest eligible score first (ties by original strategy score and symbol). At flat allocation, compare the strongest remaining qualifying peer; quality adjusts risk target from 0.6% to 1% of equity and the margin target from a nominal 9% to 18%, constrained by relative share, available slots and portfolio risk/margin. Observed signed return correlation >=0.75 to a held position reduces both targets by 25%; unavailable correlation never grants a diversification credit. No reallocation or forced resize of existing positions. Minimum-size-only margin exceptions preserve the new per-trade risk target and existing safety gates. The absolute 30% portfolio margin, 1% single/2% aggregate modeled stop risk, maximum two positions, loss/drawdown, venue limits and liquidation checks are unchanged. A higher score may receive greater notional, not necessarily higher leverage; choose the lowest leverage delivering the largest feasible risk-constrained size. ATR-dependent ceilings of 5x/4x/3x/2x can reduce but never exceed the configured cap. Order size is additionally bounded by existing 1% displayed book depth.
- Ranking requires current, complete score inputs; no stale data or synthetic liquidity. The scanner keeps held-first exit handling and prefilters unnecessary metadata/book calls. Rather than open mid-wave before later candidates have been seen, it ranks the bounded completed cohort, deferring additional waves near the 120s entry deadline when prepared candidates exist. Freshness/quote gates are rechecked at decision time; if network delays exhaust the window, reject instead of entering on stale data. Deferred symbols remain eligible for rotation (only scheduled requests update attempts). This trades some wave latency for fair cohort ranking; actual Azure throughput and rejection rates need measurement.
- Immutable opportunity score records keyed by symbol/entry candle preserve original strategy score separately. Persist seven contributions, rank/cohort size, adjusted risk/margin targets, correlation, volatility leverage ceiling, actual position size/margin/leverage, and final decision/reason. Authenticated state enriches exact matching active and closed positions. Mobile workspace shows full score rationale, and scanner shows recent ranked opportunities; prior positions/trades without rank evidence remain unlabeled. Archived arena remains the separate fixed-horizon unleveraged benchmark, not performance evidence for allocation v1.
- The combined deployment script enables both policy and allocator flags, with paused/flat/no-frozen-experiment preflight, DB/config backup and safe worker restart. The prospective configuration hash includes ranking version. No live order endpoints or keys.
- Verification: 69 backend tests passed, including weighted score evidence, correlation adjustment, volatility leverage ceiling, quality-risk sizing and minimum-order rejection, later-wave top-rank selection, no duplicate entry, stale-quote/deferred-scan safety, and opt-in config gating. Frontend syntax, active workspace/score/closed-history and header checks plus deployment-script syntax passed. Actual Azure performance, profitability and rendered mobile verification remain pending.

### Independent historical ML lab — first real-data pilot (research branch)
- Isolated code in `research_lab/`; no runtime imports, Azure config, trading DB,
  risk policy or order pathway changes. Official Binance USD-M futures monthly
  ZIP SHA-256 verification; 48 archives across BTC/ETH/SOL/XRP, calendar 2025,
  420,480 actual five-minute observations, no missing monthly slots.
- 255,067 overlapping candidate-level outcome labels, point-in-time features,
  fixed-30m OHLCV return proxy with adverse fees/slippage/funding, same-bar stop
  precedence, independent global chronological train/calibration/selection/test.
  Logistic, Random Forest and histogram gradient boosting fitted on the training
  window; optional XGBoost/LightGBM not yet run. Selection ROC-AUC 0.600/0.624/0.617.
- No model met the predefined validation sample/positive-return/cost-stress gate;
  no selected paper policy or model artifact. Independent unfiltered baseline
  holdout 2,338 nonoverlapping proxy entries, 21.98% modeled wins, mean net
  -26.45 bps of equal notional per entry, -46.42 bps under cost stress.
  Not a v2 policy replay or portfolio P&L. Binance does not verify exact CoinDCX
  execution; CoinDCX historical request in this environment returned 403.
- Manifests, exact report and reproducibility instructions under
  `research_lab/`. Seven new research tests passed; phase remains research only.

### Independent historical ML lab — wave 2 expanded expected-net-R experiment
- Isolated research only, 12 predetermined symbols, 2026 Jan–Nov official
  Binance USD-M futures 5m data, 132 checksummed archives, 1,154,304 candles
  with no missing monthly slots, 436,137 symbol/time/side candidate outcomes.
- Three exit proxies (V2 adaptive/trailing approximation and ATR 60/180m),
  five fitted expected-net-R regressors (Ridge, RF, HGB, XGBoost, LightGBM),
  six thresholds each. Jan–May train, June calibration, July–Aug and Sept
  independent selection, October–November final test with 180-minute purge/
  embargo. Selection requires >=100 nonoverlapping candidates, breadth and
  positive mean and stressed bootstrap lower bound in both windows.
- No model-policy-threshold passed. Unfiltered V2 baseline final test:
  1,590 proxy trades, 22.39% wins, -25.97 bps mean net per entry notional,
  -46.27 bps under stress; target 2.39%, stop 12.01%, timed 85.60%. Alternative
  ATR exits also negative in both selection windows. These proxies do not
  simulate exact CoinDCX execution, account equity, risk sizing, leverage or
  liquidation, and cannot prove current deployment returns.
- First attempt's constant-prediction correlation serialization issue fixed
  and identical frozen experiment rerun; 15 research + 69 backend tests passed.
  No selected model artifact, no promotion or production edits. Results and
  reproducibility steps in `research_lab/WAVE2.md` and `research_lab/results/`.

### Integrated ML research dashboard (read-only)
- Both completed lab studies now ship in the main application, with an authenticated
  ML Research page, source coverage, baseline-only holdout metrics, selection
  breakdowns and limitations. No model is approved or active.
- Packaged reports are read on demand with source-manifest digest and source/version
  checks. Missing or invalid reports are explicitly unavailable. Offline training
  dependencies, historical raw data and fitted models are not deployed.
- No execution, worker, allocation, risk limits, paper account or strategy changes.
  Only the API container needs rebuilding/recreating for this update.

### Production paper incident audit (read-only)
- Added `infra/paper_diagnostic.py` to distinguish stale/missing observations,
  strategy abstention, rejection gates, loss circuit breakers, drawdown, and
  realized paper-trade outcomes including fees, exit reasons and quality scores.
  Reads the existing worker configuration and SQLite database in read-only mode.
- Can be executed from the verified Git revision without updating the checkout
  or rebuilding a service. No entry, exit, leverage, data or risk changes.
- Production findings require the actual VM report; historical proxy research alone
  cannot identify the live paper incident's root cause.

### Paper incident follow-up — Guardian transparency and candle forensics
- Jan 2 user-provided VM audit: 14 closed simulated trades, 3 wins, 11 losses,
  net INR -46.69; equity 953.31 vs peak 1004.55, current drawdown 5.10%.
  Drawdown brake is active. Recorded 7d rejections predominantly occurred
  after the 120-second entry window or during candle revision quarantine.
- Added actual execution drawdown and UTC-day ledger status to the API/Guardian
  view, separate from display-only live mark P&L. The time gate can now show the
  ordinary closed portion of a five-minute candle's entry window.
- Added read-only forensic audit for age categories, revision field differences,
  and observed first-seen archived trade excursions. This is not a model
  validation or reconstruction of uncertain intrabar fills.
- No worker/strategy, leverage, stop/target, limits, archive, or ledger changes.
  Do not reset equity or disable protection to create more paper trades.

### CoinDCX incident follow-up — recorded-signal comparative study
- User's 24h report: 17,135 recorded decisions, 11,910 within 0–120s,
  5,222 after that ordinary window and 3 older bars. Among 163 distinct revised
  bars, 77 had OHLC changes and 86 only volume changes; all originals were
  first seen within 30s of close, but the denominator by age was unknown.
  Revision receipt time is not necessarily the exchange's revision time.
- Archived excursions showed eight of eleven losing simulated trades had
  at most 0.12% favorable price movement. Do not infer wider stops or
  higher leverage would improve results from this small sample.
- Added `infra/coindcx_candidate_study.py`: age-band revision denominators and
  six fixed rules (recorded baseline, close confirmation, trend agreement,
  combined confirmation, ensemble, trend), each compared with fixed and
  ATR-based exits using point-in-time logged votes and first-seen candles.
  Early/later chronological comparisons use a 30m embargo, no overlapping
  per-symbol candidate outcomes, modeled current fees and funding, doubled
  slippage stress. Future-revised outcomes flagged rather than removed using
  hindsight. This is retrospective research, not an exact portfolio backtest.
- Read-only short per-symbol queries, no model promotion, changes to live worker,
  risk protections, or resetting P&L. The VM's results are still required.

### Jan 2, 2027 — Single-account workspace and unified Kronos research pilot
- Main navigation retains normal paper trading, active positions, history,
  risk and settings; research/validation/source/scanner reports are optional
  Settings diagnostics. Overview directly exposes open symbols, margin, leverage
  and unrealized P&L with one-tap access to the held-symbol chart and levels.
- Downloaded official Kronos-mini and matching tokenizer (31 MiB), safetensors
  and configs hash-pinned; upstream MIT source fetched; CPU inference smoke
  test passed. Artifacts stay in ignored local `data/kronos`, outside Azure.
- New frozen Dec 17–30 feasibility pilot: 56 fully checksummed Binance daily
  archives, 16,128 candles from four predetermined symbols, 188 aligned
  candidates and finite model forecasts; 110 trend-only proxy trades, mean
  -31.57 bps and stress -51.54 bps. The one combined decision policy produced
  3 trades, mean -74.29 bps and stress -94.07 bps. No valid or proven model;
  no tuning on the reported sample, no promotion. This is not CoinDCX P&L.
- Read-only evidence is shipped under optional model diagnostics; see
  `docs/UNIFIED_POLICY.md`, `research_lab/unified_pilot.py` and packaged report.
  Current execution policy, all safety limits, account and actual trading state
  unchanged. No Azure deployment or GitHub push in this workspace phase.

### Jan 2, 2027 — Drawdown-stopped experiment rollover
- User's last report showed equity INR 953.31 vs peak INR 1004.55, drawdown
  5.10%, zero positions; waiting or resuming cannot open orders at the same
  drawdown. The API now rejects resume on blocked accounts; UI explains it.
- Added explicit operator-only rollover (`infra/start_fresh_paper_run.sh` and
  `quantai.paper_runs`), requiring flat, paused, drawdown-stopped CoinDCX paper
  account and exclusive new sibling DB. Prior database/ledger/validation stay
  intact, archive and revision evidence copied, no feed/lease/position reuse,
  current test starts paused at configured virtual capital. Prior summaries
  visible in Trade history. Old configuration is backed up before switching.
- Script captures retrospective CoinDCX candidate-study output on the stopped
  account before new-run creation. No automatic model selection, no strategy
  change, no relaxation of the 5% drawdown or daily loss cap. New test is not a
  reset of the prior run and is not evidence of profitability.
- Docker runtime unavailable locally; Azure deployment/recovery still needs
  actual VM verification. Tests use isolated fixtures, not production data.

### Jan 2, 2027 — Expanded Kronos evaluation and learning-feedback prototype
- Frozen, wider 2026 audit: 6 Binance USDM futures symbols, 4 fixed ten-day
  calendar windows (Feb/May/Aug/Nov), 960 forecasts at 6h cadence, 1,920 paired
  long/short proxy outcomes, 480 forecasts in the later evaluation windows.
  Official Kronos-mini weights/source hash checked; 15/30/60m forecasts tested
  against zero-return and momentum baselines. Not a fresh final holdout: the
  archive was used for earlier experiments and pretraining overlap is unknown.
- In later windows, raw Kronos selected 38 proxy trades with mean net -21.19
  bps, stress -40.73 bps, 36.84% profitable and profit factor 0.49. Raw
  momentum selected 102, mean -25.62 bps, stress -46.89 bps, profit factor
  0.37. All 4 return-prediction policies (context/Kronos plus context,
  fixed/daily expanding) abstained at the predeclared positive-net threshold;
  these were not profitable trades nor evidence of profitable self-learning.
  No promotion; no threshold tuning on this sample.
- Prototype feedback replay trains only on outcomes with label horizons matured
  before its daily cutoff, and never same-day future outcomes. Actual paper
  ledger feedback and modeled counterfactuals for rejected signals are
  exported separately by the new read-only offline journal; entry features
  use first-seen data known at decision time. Degraded, missing or revised
  evidence is flagged; training eligibility respects export-time quality
  checks. No live-model authority, scheduler, auto-promotion or risk changes.
- Full protocol and evidence: docs/LEARNING_LOOP.md and
  research_lab/results/kronos-feedback-audit-2026-report.json.

### Jan 2, 2027 — Continuous-learning workspace integration
- Immutable candidate feature vectors, exact cost assumptions and versioned
  prospective predictions captured from fresh public-paper worker observations.
  Closed trades record the actual ledger outcomes separately from matured
  30min modeled counterfactuals; no mixing targets, synthetic performance,
  automatic promotion, or relaxation of risk controls.
- CPU-only daily training of separate return models, bounded sample windows,
  frozen prospective trial and monitored review; explicit paper-veto approval
  only after documented positive forward screening criteria, with fail-closed
  expiry/error/revocation. Default shadow-only; no validated model active.
- Portfolio overview learning status; authenticated detailed feedback report.
  The wider Kronos audit is packaged but weights are NOT deployed.
- Single audited deployment script with database/environment backup, optional
  isolated drawdown-stopped run rollover, history preservation, verification
  and paused entries. Read-only follow-up status script. See LEARNING_LOOP.md.

### Jan 2, 2027 — Explicit exploratory paper loss-limit switch
- Protected mode remains the default. Authenticated Guardian control can
  bypass only the 5% peak-to-equity and 2% UTC-day account loss circuit
  breakers on a paused, flat public paper account with shadow learning and
  no frozen validation. No virtual capital reset or deletion of losses.
- Per-trade SL, liquidation modeling, available capital, margin/exposure,
  risk-based sizing, parallel slot, leverage and data freshness safeguards
  remain unchanged. The dashboard displays a prominent exploratory warning
  and both observed threshold breaches; disabling limits does not imply more
  signals or profitability. Mode transitions are timestamped and auditable.
- Formal validation and model approval require restored limits. Exploratory
  outcomes can inform training but are excluded from frozen forward model
  promotion evidence. A new run defaults to protected mode.
- Expanded current-run audit includes recent decision/rejection counts, net
  results after modeled costs and learning health, without changing the
  ledger or resuming entries. No live order authority exists.

### Jan 2, 2027 — Adaptive post-trade research
- Immutable delayed 60-minute post-exit follow-up; explicit missing/revised
  evidence exclusions and matched fixed-plan alternative simulations.
- Recency-weighted, sample-triggered proxy and actual net/stop-risk ridge learners, separate
  from daily reference and frozen approval trial; paired prospective
  comparison, no auto-promotion and no change to order execution.
- Single dashboard learning progress, compact read-only Azure audit,
  preserved exit-review history across paper rollovers.
- Thresholds are research defaults, not verified improvements. Deployment
  requires operator pause/flat preflight and fresh heartbeat verification.

### Jan 2, 2027 — Guardian browser request fix
- Fixed loss-mode switch posting JSON as browser-default text/plain, which
  was rejected with HTTP 422. Both paper controls now use an explicit JSON
  request helper; structured validation errors display field/message rather
  than an object placeholder. No risk, data, model, or execution policy changed.
- The frontend is served by the API image, so only that service needs rebuilding
  for this patch. No worker/intelligence restart or database rollover needed.
