# QuantAI

Personal CoinDCX futures portfolio manager — engineering foundation and **paper-research** engine.

The terminal design from CryptoQuant AI is now backed by a real API and persistent accounting. A clean portfolio begins at its declared virtual balance; the interface does not report invented orders, market prices, or returns. The current release has no authenticated exchange order code or real-money mode.

## Start locally (Windows PowerShell)

Python 3.12 is recommended. From the repository:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH="backend"
python -m uvicorn quantai.api:app --host 127.0.0.1 --port 8000
```

In a second PowerShell terminal, activate the same environment, set `$env:PYTHONPATH="backend"` and run:

```powershell
python -m quantai.worker
```

Open http://127.0.0.1:8000. The API and worker share a durable SQLite file; the worker runs independently of browser tabs. Default entries are disabled and the public CoinDCX source is selected. The first connection may take time; errors remain visible.

To run the separate offline fixture mode, stop both processes and set **in both terminals**:

```powershell
$env:QUANTAI_SOURCE="replay"
$env:QUANTAI_DB="data/replay.sqlite3"
```

Offline replay is visibly labeled and cannot share the public feed's database. Tests use temporary databases. The fixture is synthetic, not a historical or prospective market benchmark.

The configured local API token optionally protects read and control endpoints; remote requests without a token are blocked. To configure a token securely, generate a high-entropy token locally and set QUANTAI_TOKEN on the server only. Do not commit real credentials; enter token via Settings in your browser. Never expose the current development HTTP server to the public internet. Docker Compose is a local/staging template (copy .env.example to .env first); it is not a production hosting or TLS configuration. Windows no-Docker mode above does not require .env.

## Implementation

- Public CoinDCX active INR futures instrument discovery, constraints and completed candles using documented endpoints. No fallback to invented live data. Worker polls up to five configured symbols, identifies stale/unavailable feeds and persists the latest observations.
- Separate public vs offline fixture source, persistent transactional paper positions, closed trades, ledger and decision log; Decimal financial accounting.
- One unvalidated, deterministic prior-completed-candle range-breakout baseline. It uses a later observable completed candle for modeled entry. Strategy defaults to shadow/no entry, and no score represents a probability.
- Experimental deterministic Guardian constraints and a safe size check: no modeled leverage, maximum risk/exposure and drawdown bounds, instrument increments/minima, explicit research FX requirement, idempotence and pause.
- Browser UI reads actual API state; chart support for the worker's 5m bars and complete 15m/1h aggregates, prior range levels and volume; source status, position history, decision log, P&L and risk.
- Worker and API separated as processes; Docker Compose template with named persistent volume and restart policy.

## Testing and limitations

```powershell
$env:PYTHONPATH="backend"
python -m unittest discover -s tests -v
node --check frontend/app.js
```

Engineering smoke tests passed locally: 11 tests (accounting and restart, duplicate entry, stale and partial feed rejection, minimum size, mock public endpoint, no data fallback, access token and control endpoint). Real CoinDCX public requests returned timeout/HTTP 403 in the development environment, so connectivity is **not verified**. Mock success is not live API success.

**This is not a validated trading strategy or live deployment.** Public data reception, quote/margin conversion, funding settlement, full order-book and partial-fill simulation, price-gap risk, independent execution/reconciliation, archival data, further strategies, ML, Telegram/news, stress testing, production authentication/TLS, backups, and prospective validation are unfinished. The baseline models completed-candle stop observation and conservative slippage; it cannot reconstruct intrabar order sequence. The short research horizon is not a verified funding model. The configured INR-per-USDT rate is a research assumption, not actual exchange FX. This release does not connect private CoinDCX accounts, trade with real funds or manage a real exchange balance. No performance metrics are yet validated.

The primary goal is a real portfolio manager product, with explicit paper and eventual live infrastructure boundaries, not a visually simulated dashboard. Live order execution is a separate future release requiring verified broker behavior, risk accounting and operational validation, protected credentials, an independently verified risk manager, and explicit separate approval. A few days of paper testing can uncover operational defects but cannot establish persistent trading profitability.

See docs/PHASE_STATUS.md and docs/ARCHITECTURE.md.
