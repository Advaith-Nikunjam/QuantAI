# Wave 2 — expected net risk-adjusted return

This experiment is isolated from production. The prior pilot measured
classification power for a fixed 30-minute exit; it did not clear its selection
gate. This experiment targets **modeled net return per initial modeled risk unit**
instead of direction or win rate. Nothing here is a real-money recommendation.

## Reproduce

Run in a separate Python 3.12 environment from the repo root:

```bash
pip install -r research_lab/requirements-wave2.txt
python -m unittest research_lab.test_lab research_lab.test_return_lab -v
python -m research_lab.download --symbols BTCUSDT ETHUSDT SOLUSDT XRPUSDT BNBUSDT ADAUSDT DOGEUSDT LINKUSDT AVAXUSDT DOTUSDT LTCUSDT BCHUSDT --first 2026-01 --last 2026-11 --out data/ml-wave2 --workers 8
OPENBLAS_NUM_THREADS=3 OMP_NUM_THREADS=3 MKL_NUM_THREADS=3 python -m research_lab.return_train --data data/ml-wave2 --out data/ml-wave2-results
```

The 12-symbol cohort was chosen before inspecting outcomes for a diverse liquid
futures proxy, not from past performance; it is not a historical
survivorship-free market universe. The data loader verifies each official ZIP
SHA-256, checks OHLCV, and records gaps without filling them. It does not certify
data provenance beyond the official archive or any strategy's profitability.

## Frozen comparison protocol

- One candidate per instrument, entry timestamp and side; overlapping signal
  families are indicators, not repeated trades. All source features are
  point-in-time. Extra features include comparative range highs/lows,
  volatility change, range overlap and compression, rejection wick, 1h/4h
  trends, double-top/bottom proximity proxies, signed volume and UTC weekend.
  These are quantitative descriptors, not verified annotated named patterns.
- V2 proxy uses the existing .8% SL, 1.8% TP, conditional 30–90m holding period
  and trailing rule. Alternative ATR policies use 2.5× ATR (0.6–2.5% SL,
  60-minute cap) or 3× ATR (0.8–3.0% SL, 180-minute cap), each with 2.2×
  reward-to-stop distance. Stop precedes target if both are crossed in the same
  completed candle; slips and fees are modeled adversely at both ends.
  Funding stress is always a modeled charge at crossed 8h boundaries.
- Risk normalization uses initial stop plus assumed round-trip fee/slippage and
  funding buffer; gaps can exceed that amount. Risk units are not account-level
  equity or actual INR P&L. Stress returns use the same base initial risk
  denominator with higher friction to compare equal notional.
- Ridge regression, Random Forest, Histogram Gradient Boosting, XGBoost and
  LightGBM are fit independently for each of the three exit policies. At most
  150,000 seeded train-window candidate rows per model. Independent June
  calibration corrects predicted mean risk-unit return with a clipped,
  nonnegative affine slope.
- Global boundaries across all symbols: train Jan–May 2026, calibration June,
  selection A July–August, selection B September, final holdout October–
  November. Each adjacent window is purged and embargoed by the full maximum
  180-minute horizon. Final holdout is never used for choosing a model.
- Rank predicted net risk-unit return rather than probability or heuristic
  conviction. Predeclared score thresholds are 0, .025, .05, .10, .20, .30 R.
  Candidate proxy reserves the full policy horizon at entry, up to two
  simultaneous distinct symbols, one direction per held symbol; it does not use
  future exits to select an entry, and does not simulate actual account sizing.
- Promotion to retrospective holdout requires at least 100 proxy trades and at
  least four symbols in **each** selection window, no single symbol over 40%,
  positive mean net R above the unfiltered V2 breakout baseline, and positive
  stressed 95% lower bound by 7-day moving-block bootstrap in both disjoint
  selection segments. Stress increases assumed fee by 50%, doubles slippage
  and modeled funding. The uncertainty proxy does not fully adjust for multiple
  comparisons and cannot establish true statistical or economic certainty.
- Even a passing untouched holdout is research-only. Binance OHLCV is not
  CoinDCX-specific history, actual orderbook, historical instrument rules,
  live scanner availability, liquidation or risk-guardian execution. Exact
  venue validation and prospective paper-trading tests are required.

Do not improve or select configurations using the reported October–November
holdout. If a research outcome fails, future experiments require a new unseen
test window. No model is auto-promoted or authorized for live trading.

## Completed result — Dec 29, 2026

[Verified source manifest](results/wave2-2026-manifest.json) · [full reproducible report](results/wave2-2026-report.json)

- 132 verified monthly archives, 1,154,304 real 5-minute source candles, zero
  missing expected monthly slots; 436,137 unique symbol/time/side candidate
  rows. Rows can still share correlated outcomes. Global purged split counts:
  194,942 training (150,000 selected reproducibly for fitting), 39,825
  calibration, 78,354 and 39,961 selection, 81,761 final test.
- All 15 model-policy regressions fitted; all 90 predeclared model-policy-
  threshold comparisons evaluated in both selection windows.
- No candidate met the two-window validation gate, including the newly fitted
  XGBoost and LightGBM. For the lowest nonnegative expected-R threshold the V2
  ridge produced two July–August proxy entries (mean -35.69 bps), V2 Random
  Forest produced one September proxy entry (-36.84 bps), all other model-policy
  pairs produced none in either window; no higher threshold passed. This does
  **not** mean markets have no trade opportunities; it means these candidates
  and predictors did not establish an adequate net edge under this experiment.
- No model was selected; only the predeclared unfiltered V2 reference was
  evaluated on the final test. 1,590 nonoverlapping proxy entries, 22.39%
  positive outcomes, mean net return -25.97 bps, cost stress -46.27 bps, target
  2.39%, stop 12.01%, timed exit 85.60%. These are equal entry-notional returns
  rather than adaptive allocator, capital-equity or actual CoinDCX P&L.

Unfiltered breakout reference only (same validation windows, net bps per entry
notional):

| Exit policy | July–August | September |
|---|---:|---:|
| V2 OHLCV proxy | -28.42 | -28.38 |
| ATR 60m | -28.62 | -33.01 |
| ATR 180m | -30.58 | -31.89 |

The assumed base fee plus slippage already costs approximately 25.8 bps round
trip before funding. These samples suggest that increased hold duration and
adjusted exit levels alone did not establish sufficient directional edge.
Further research should prioritize independent entry signal families and
multi-timeframe/regime features, with exact CoinDCX fees, actual orderbook and
forward observation. A new untouched dataset must be reserved for any future
model or strategy-selection protocol. Do not weaken gates to create more trades.

The initial run hit a JSON serialization error for an effectively constant
prediction correlation. The diagnostic was corrected (constant predictions
report null correlation), and the full frozen experiment was rerun without
changing any data, model configuration other than parallel worker count, or
threshold. Final run completed in 174.7 seconds; 15 research and 69 original
backend tests passed. No research model artifact, no Azure deployment, no
changes to the live paper account, production engine or risk settings.
