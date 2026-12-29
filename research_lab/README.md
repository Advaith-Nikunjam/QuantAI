# QuantAI independent historical ML laboratory

This folder is a research-only experiment. It never opens orders, modifies a
production account, reads the production SQLite ledger, or installs dependencies
inside the Azure worker. The live paper worker does not import this package.

## Reproduce the first pilot

Run from the repository root on a separate machine with Python 3.12:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r research_lab/requirements.txt
python -m unittest research_lab.test_lab -v
python -m research_lab.download --symbols BTCUSDT ETHUSDT SOLUSDT XRPUSDT --first 2025-01 --last 2025-12 --out data/ml-pilot --workers 4
OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 python -m research_lab.train --data data/ml-pilot --out data/ml-pilot-results
```

For an independently predeclared future experiment, additional XGBoost and
LightGBM dependencies can be installed in the separate environment and used via
`train --extended`. They were not used in the first pilot. Never tune using a
reported holdout; freeze settings and choose a new unseen test period before
revising the model or comparison protocol.

The downloader obtains public USD-M perpetual futures kline ZIPs from the
[official Binance archives](https://github.com/binance/binance-public-data).
Each archive is checked against the accompanying SHA-256 file, and rows are
validated for timestamp alignment, order, uniqueness, OHLCV consistency and
coverage. Missing bars are logged, not synthesized. Each normalized CSV is hashed
in the manifest. The source does not certify a profitable strategy.

The first historical pilot comprises four liquid futures symbols, 12 months,
48 verified monthly archives, 420,480 original 5-minute candles and 255,067
candidate outcomes across five signal families. Candidate examples can refer to
the same underlying candle/outcome (not 255,067 independent trades).

## Prediction and evaluation

- Vectorized features include directional strategy agreement, momentum, range
  shape and compression, volatility/ATR, volume, candle body/wicks, RSI, MACD,
  and the observed change between the signal candle and following entry candle.
  No claim of named chart pattern recognition (flags/head and shoulders/etc).
- Model labels simulate entry at the following completed candle's close plus
  adverse slippage, fixed initial SL 0.8%, TP 1.8%, at most 30 minutes. When both
  thresholds are observed in one candle, the stop wins. Target and stop use
  conservative completed-bar exit prices. Both entry/exit fees and slippage are
  applied, with a conservative modeled 8-hour funding charge at crossings.
  This is a fixed-horizon candidate-level proxy, **not** a reproduction of
  deployed v2 with adaptive time, trailing exits, liquidation, risk sizing,
  leverage, freshness windows, venue minimums, order-book depth or funding feeds.
- Separate global chronological train (55%), calibration (15%), threshold/model
  selection (15%) and final holdout (15%) clocks, with at least the full six-bar
  label horizon between windows. All assets share the clock. Probability labels
  refer to positive modeled net return, not a guaranteed profit or actual fill.
- Fixed logistic, random forest and histogram gradient boosting models. Platt
  calibration on the separate calibration window. Select predefined thresholds
  only on the selection window: 0.45 to 0.80, minimum 100 non-overlapping proxy
  trades, positive mean return at baseline and stressed costs, positive
  improvement over unfiltered breakout baseline. The proxy holds a maximum of
  two distinct symbols and reserves the full outcome window. Stress doubles
  slippage/funding and increases modeled fees by 50%. No state from Azure.
- Classifier statistics and expected return are distinct. The output's
  mean_net_bps is net return per equal entry notional (100 bps = 1%), not total
  account return, actual INR P&L, or a leveraged portfolio drawdown.
- A candidate model is saved only if the selection gate is met, always marked
  research-only, even if the final holdout gate fails. A joblib file is for this
  local trusted research pipeline only, not for the trading worker; never load
  an untrusted serialized model. No automatic deployment or model promotion.

## Results, first pilot (Dec 29 2026)

See [source manifest](results/pilot-2025-manifest.json) and
[full report](results/pilot-2025-report.json). The source archives are not copied
into Git. The manifests make the input and report reproducible.

| Measure | Result |
|---|---:|
| Original futures 5m candles | 420,480 |
| Candidate outcomes | 255,067 |
| Train / calibration / selection / holdout candidate rows | 140,567 / 38,201 / 37,320 / 38,924 |
| Unfiltered baseline selection proxy trades | 2,344 |
| Unfiltered baseline holdout proxy trades | 2,338 |
| Baseline holdout modeled win rate | 21.98% |
| Baseline holdout mean net return per entry notional | -26.45 bps |
| Baseline holdout stressed mean return | -46.42 bps |
| Baseline holdout target / stop / time exit | 1.75% / 11.51% / 86.74% |
| Logistic / random forest / hist gradient boosting selection ROC-AUC | 0.600 / 0.624 / 0.617 |

No model/threshold passed predeclared validation: even the lowest 0.45 threshold
selected respectively 50, 1 and 8 nonoverlapping validation proxy trades,
below 100, with negative mean base and stressed returns. Higher thresholds
cannot increase the eligible set of candidates. Model selection was therefore
abstain: **no selected model or deployment**. Holdout baseline was reported,
but no model policy was evaluated on it. Do not reinterpret prediction
accuracy as a win rate, or infer the current CoinDCX v2 paper system is
unprofitable solely from this simplified Binance benchmark.

## Next research phase

Use more markets/periods without selecting by past profitability (include
delisted/low-liquidity controls where source history supports it). Explicitly
define and test chart setups with point-in-time features. Validate realistic
exit horizons and costs using a new holdout, train expected net-return models,
not only directional classifiers, and use multiple chronological walk-forward
splits with uncertainty intervals. Cross-venue CoinDCX testing is required:
the initial historical CoinDCX API request returned HTTP 403 in this
environment; no CoinDCX historical candles were used. Preserve independent
venue data and historical fees/market constraints; test the real v2 logic
against separate historical and future paper data. No model is authorized to
trade real money or change leverage; no profit or frequency guarantees.
