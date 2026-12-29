# Architecture

```
CoinDCX public endpoints -> worker -> archive / instrument rules / books
                                -> all strategy shadow votes
                                -> configured candidate ranking
                                -> Guardian -> transactional paper ledger
Authorized Telegram / RSS -> intelligence process -> signal evidence journal
Archived completed bars -> isolated research replay -> strategy/ML reports
Portfolio database -> FastAPI (authenticated state/control) -> responsive dashboard
Caddy (TLS) -> API; worker and intelligence run independently of dashboard
```

The source mode and initial balance are invariant per ledger. Decimal/fixed-point values are persisted as text; UTC Unix timestamps record candle starts and observation times. Research can only receive past/complete candles per event; the simulation uses a subsequent completed close, not an executable market quote. Archive conflicts are retained without overwriting original data. Prior-window analog outcomes occur wholly before the query. Logistic training is time-split, labels purged at cutoff and an embargo applied to test features. Arena reports are retrospective, including earlier fixed windows and a held-out comparison; the user must not tune against repeated holdout results and claim independent performance.

Portfolio risk uses modeled entry/exit costs, 1% single-trade risk cap, 2% aggregate modeled risk cap, 30% margin cap, 5% drawdown entry brake and 2% daily ledger-loss entry brake. These are configurable-in-code engineering assumptions, not advice or guaranteed realized loss caps. Default 1x; optional paper-only experimental adaptive leverage from 1x to a configured cap of no more than 5x. Position-size tiers and maintenance-margin tiers are parsed from public instrument metadata; absent metadata blocks leveraged entries. Margin is modeled collateral, P&L and costs use full notional. Completed adverse candle extremes are a conservative liquidation proxy, not exchange mark-price liquidation. Long/short position accounting, fees, estimated funding and trailing exits are modeled. All candidate votes are versioned, but only one explicitly selected strategy (which can be an ensemble) opens paper positions and never bypasses the Guardian. Simultaneous positions are allowed when remaining risk/exposure and available margin permit. Incomplete feeds and inactive instruments block entries; exits can be assessed only upon fresh observation. Missing bars, gaps, late fills and exact intra-bar chronology cannot be reconstructed.

Public source and synthetic replay databases remain separate. Public observation uses CoinDCX official docs: https://docs.coindcx.com/. APIs for private trading do not exist here; no keys or order methods. Intelligence is isolated from execution: the strict parser and event tags only assist research, raw content is untrusted and escaped in UI. Source outcome review is limited to the bounded archive and observations after first receipt, not exchange fills or predictive accuracy.

SQLite uses serialized write transactions; worker lease reduces duplicate-process risk on a single host. There is no multi-host consensus, genuine venue reconciliation, automatic trade-failover, or guaranteed stop execution. API serves same-origin assets with restrictive headers, bearer token required for remote controls; production template requires a strong secret and TLS proxy. A dedicated research CLI can be used without blocking the trading worker; database contention and full cloud operations need staging checks.
