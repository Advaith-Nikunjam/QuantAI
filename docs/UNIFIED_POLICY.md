# One-account QuantAI research and execution plan

**Status: research candidate only.** There is one active, explicitly configured paper
execution policy and one persistent paper ledger. No trained model is approved for
execution, and there is no real-money execution in this build. The prior completed
studies did not establish an after-cost edge. Do not clear the drawdown brake, erase
the losing trades, switch the configured strategy, or weaken data gates to increase
trade frequency.

## User workflow

The normal sidebar exposes Overview, Trading terminal, Active trades, Trade
history, Guardian and Settings. Overview displays all open symbols, modeled P&L,
margin and leverage; tapping a position opens its chart with recorded setup,
entry/target/stop and net outcome estimates. Research reports, scanner diagnostics,
validation and data sources remain accessible through Settings only; they are not
alternative trading accounts or running strategy switches.

## Candidate integrated decision policy

This is a proposed policy, not a demonstrated profitable strategy:

1. **Observe:** CoinDCX public mark prices, complete normalized candles and current
   instrument metadata/order book. Do not infer executable fills from marks or use
   revised/missing bars to generate entries. Keep exits independently prioritized.
2. **Regime:** classify the asset and broader BTC trend on completed 1h/4h windows;
   abstain on conflict, abnormal volatility or low activity. Add timestamped actual
   funding, spread/depth and open interest if independently available; do not insert
   fictional substitutes for missing observations. Align all features to receipt time.
3. **Setup:** one trend-continuation candidate direction, with documented pullback /
   breakout structure, momentum and relative volume features; retain recorded chart
   evidence. Test these feature additions in separate frozen research, not by changing
   the preliminary pilot after inspection.
4. **Prediction:** evaluate Kronos-mini directional forecasts and a compact, calibrated
   expected **net risk-unit return** model. Do not treat an uncalibrated forecast, score,
   agreement or high leverage as a probability of success. Compare the combined
   decision against a simpler cost-aware rule and abstention. Do not require added
   complexity unless it independently improves net outcomes under stressed costs.
5. **Rank:** only candidates with sufficient expected net edge after realistic fees,
   spreads, slippage and funding may be considered; use model uncertainty and
   simultaneous exposure, not raw directional accuracy, to rank. The Guardian retains
   independent loss, drawdown, margin, exchange minimum, concurrency, leverage and
   liquidation-buffer checks. No risk increase because the model appears confident.
6. **Manage:** protective SL/TP, funding-aware sizing, current completed-bar exits and
   timeout/invalidation rules; verify actual venue constraints and ambiguous intrabar
   events conservatively. No new order authority from offline experiments.
7. **Learn:** versioned offline research; no self-promoting model or continuous tuning
   on an already examined holdout. One selected and explicitly validated policy can
   later be promoted to the existing paper account with a logged version, not an
   additional strategy tab.

## Initial frozen Kronos pilot

`research_lab/unified_pilot.py` evaluates a fixed, simple combined rule using
four predetermined liquid Binance USD-M assets, Dec 17–30, 2026, verified daily
archives (not the previous January–November Wave 2 period). It uses 128 observed
5m bars, trend agreement across 1h and 4h including BTC, max two symbols per
four-hour decision cohort, Kronos next-entry-close to 60m horizon forecast,
fixed 45 bps same-side gross forecast floor, and the existing ATR 60m stop/target
label proxy with costs and 50% fee/2x slip and funding stress. No threshold tuning;
no fit or training step. The rule-only comparison uses identical trend eligibility
and a deterministic symbol tie-break. This is a feasibility comparison, not a
validated strategy or exact CoinDCX execution. No historical actual quote amount
column is used; the upstream predictor derives an amount proxy from OHLCV.

Run outside the worker with CPU PyTorch and upstream MIT-licensed Kronos source
(`model/kronos.py`, `model/module.py`, `model/__init__.py`, `LICENSE`) in
`data/kronos/source`, with the official matching `Kronos-mini` and
`Kronos-Tokenizer-2k` configs and safetensors in `data/kronos/`. Pinned weight hashes
are in the script. These large artifacts remain ignored by Git and are never
included in the API/worker image. Offline dependencies only:

```sh
python -m pip install -r research_lab/requirements.txt
# In a separate research environment, install an appropriate CPU torch build,
# huggingface_hub, safetensors, einops and tqdm.
OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 python -m research_lab.unified_pilot
```

## Promotion criteria

The short December pilot alone cannot promote a model. Freeze the next protocol
before fetching new unseen data. Require >=100 nonoverlapping modeled trades per
independent selection window (minimum four symbols, <=40% one symbol), positive
mean net and cost-stressed returns, positive conservative clustered lower bound,
reasonable downside and improvement over the simpler reference. Then test the
single frozen candidate on a separate untouched window. Repeat with CoinDCX-specific
point-in-time data and actual paper observations after manual deployment review.
Do not mistake external market forecasting or a backtest for financial certainty.
The existing account's failed drawdown test remains part of the historical record.

### Completed pilot result (Jan 2, 2027)

56 checksummed daily archives, 16,128 completed 5m candles, 188 aligned
candidates and 188 finite Kronos forecasts. The unfiltered regime reference
selected 110 nonoverlapping proxy trades (24.55% positive, mean -31.57 bps,
stress -51.54 bps). The forecast floor accepted three (33.33% positive, mean
-74.29 bps, stress -94.07 bps), all timed exits. Neither is viable on this sample.
The short model-filtered sample is not sufficient to estimate a success
probability or reject every possible Kronos use. Do not tune the 45 bps floor on
this reported pilot. No strategy is promoted. See
`research_lab/results/unified-kronos-2026-report.json`. The source was fetched
as upstream text for the initial run, then retrieved as exact verified Git blob
bytes; the reproducible script now pins those source blobs as well as weights.
