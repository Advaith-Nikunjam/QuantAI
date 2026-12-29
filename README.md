# QuantAI

Personal CoinDCX futures portfolio manager — autonomous **paper execution** and quantitative research, with a responsive portfolio terminal. Public market data is explicitly distinguished from deterministic offline fixtures. No authenticated CoinDCX order submission, real balances, or live execution is implemented.

## Quick start (Windows PowerShell)

Python 3.12 recommended. Clone this repository and open two terminals:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH="backend"
python -m uvicorn quantai.api:app --host 127.0.0.1 --port 8000
```

In terminal 2, activate the same environment and run:

```powershell
$env:PYTHONPATH="backend"
python -m quantai.worker
```

Open http://127.0.0.1:8000. The worker runs independently of the browser. Default new entries are disabled; public-market observation is selected. A clean ledger starts at the chosen virtual balance, not an exchange balance.

### Offline functional test

Stop both processes and set the following in **both** terminals before restarting:

```powershell
$env:QUANTAI_SOURCE="replay"
$env:QUANTAI_DB="data/replay.sqlite3"
$env:QUANTAI_PAPER_ENTRIES="true"
$env:QUANTAI_RESEARCH_INR_PER_USDT="85"
$env:QUANTAI_RESEARCH_FUNDING_8H="0.0001"
```

The numeric values above are **arbitrary synthetic test inputs**, not current FX or funding quotations. Offline replay is visibly labeled, isolated from market-data observations, and not a market benchmark. Use the Resume paper entries control to permit paper entries. Strategy selection is server configuration, not an automatic promotion.

### Public-data paper research

Set `QUANTAI_SOURCE=coindcx` and use a different database. Inspect feed state; an unavailable or partial feed blocks new positions. Set an explicit documented research FX and funding assumption; the defaults block entries. This cannot be interpreted as exchange-account reconciliation. Leave `QUANTAI_PAPER_ENTRIES=false` until the feed, metadata, cost assumptions and instrument rules have been verified. Do not reuse a ledger with a different starting capital or source.

Run local tests:

```powershell
$env:PYTHONPATH="backend"
python -m unittest discover -s tests -v
node --check frontend/app.js
```

## Implemented architecture

- Public active INR futures discovery, bounded rotating scan, instrument rules, completed 5-minute candles, and order-book freshness/spread/depth checks. Archived candles are deduplicated; conflicts remain separately recorded. Open paper positions receive scan priority.
- Six versioned candidates: range breakout, trend, momentum, mean reversion, ensemble and cash. All produce shadow votes from a common prior completed snapshot; only the configured candidate can open a paper position. No score claims calibrated win probability. Candidate ranking is subject to the Guardian, so zero positions is a valid result.
- Decimal durable paper ledger, risk-size and aggregate risk limits, modeled spread/cost checks, simulated fees and funding, conservative stop/target logic, near-target trailing, horizon exits, daily-loss and drawdown entry brakes, pause/resume, process lease and audit journal. Unleveraged by default; optional experimental adaptive paper leverage up to a 5x cap. No broker orders.
- Historical range/regime annotations and causal historical analogs, responsive portfolio overview, positions, order journal, strategy votes/arena, source observation and validation pages. Chart annotations are research indicators, not predictions.
- Isolated historical research lab with timestamp-ordered event replay, fixed candidates, chronological held-out comparison, earlier chronological windows, doubled-cost scenario, block-resampling stress experiment, hashed candle and instrument manifests, and train-only preprocessed, embargoed logistic classifier. Results are logged; no model promotion. Research uses a bounded archive and current instrument definitions, so it is not a comprehensive market-history or survivorship-free backtest.
- Authorized Telegram Bot API listener and configured HTTPS RSS headline feeds, deduplicated/revision-aware journal, strict structured call parser, simple headline event tags and post-reception observational call evaluation. Text does not trigger orders. Bot access must be granted by authorized chat/channel administrators; no scraping private groups.
- Prospective configuration freeze, ledger evaluation and research-review gates. Real-money approval is always false.
- Local and production Compose templates; Caddy TLS reverse proxy, authenticated controls, separate worker/intelligence services, consistent backup/restore utility. Requires external VPS/DNS/TLS configuration and verification.

## Experimental adaptive paper leverage

The default `QUANTAI_PAPER_MAX_LEVERAGE=1` preserves the unleveraged engine. A flat, paused test account may opt into a 2–5x **simulation cap**, after backing up its ledger. The engine selects the lowest feasible integer leverage for its largest risk-constrained rounded size (subject to venue tiers, quantity, margin, costs and a maintenance-margin stress buffer). Strategy scores are not calibrated probabilities and cannot override risk limits. Missing or unusable leverage metadata blocks leveraged entries. This is an engineering experiment, not a recommendation to trade with leverage.

Fees, funding and market P&L use full notional, not collateral. The model uses completed candle extremes as a conservative proxy for liquidation, with a liquidation fee and maintenance tiers captured at entry. It does not observe mark-price transitions or actual position settlement, and modeled gap losses may exceed reserved margin. The fixed FX and funding assumptions remain hypothetical. The archived holdout lab stays at 1x; do not compare it directly to prospective leveraged performance as if execution assumptions were identical. The prior decision history stays in the existing ledger; report the new trial interval separately.

## Research and external inputs

Strategy arena: open **Strategy research** and select Run archived holdout, or use `python -m quantai.research` on the same configured server. It requires enough archived completed bars and explicit modeled FX. No separate historical download is performed. The report is bounded to the latest 1,500 bars across instruments. During production research, use a separate process or staging copy to limit resource contention.

External sources: set `QUANTAI_TELEGRAM_BOT_TOKEN`, comma-separated `QUANTAI_TELEGRAM_CHAT_IDS`, and `QUANTAI_RSS_URLS` in the server environment as needed. Run `python -m quantai.intelligence` separately. Only a bot's permitted messages can be received; use a dedicated bot, not one with an existing webhook or polling consumer. Never commit credentials. RSS URLs are trusted administrator configuration; do not enter untrusted or internal network URLs. See [official Telegram Bot API](https://core.telegram.org/bots/api#getupdates).

## Hosting and operations

See [the deployment runbook](docs/DEPLOYMENT.md). Cloud runtime is not provisioned. There are no real-money execution credentials to configure. Do not expose the unauthenticated development HTTP service to the internet.

## Important limitations

The system is engineering-tested, not financially validated. Actual CoinDCX public-network access was unsuccessful in this development environment (timeout/HTTP 403); mocked response handling is not live verification. Actual order fills, exchange fee tier, FX, funding, liquidation, partial fills, venue rules and account reconciliation are not certified. The paper engine uses completed candles rather than a tick-level order simulator; stops can be exceeded and cannot assure loss limits. A research score, directional accuracy, or high win rate is not proof of profitable trade execution. No guaranteed return or forced profit target. No Claude, zero-to-hero execution, private CoinDCX order endpoint, or real-funds toggle.

Use short paper testing as an operational smoke test, not proof of profitability. The prospective review thresholds in the code are research requirements, not a guarantee or authorization to trade. Review the independently documented gaps before any future live release.

See [phase status](docs/PHASE_STATUS.md) and [architecture](docs/ARCHITECTURE.md).
