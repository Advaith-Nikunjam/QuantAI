# Architecture decisions

- Begin with Python FastAPI, Python standard SQLite + Decimal, a separate worker, and the existing static prototype design. Static assets keep the initial setup reproducible without adding Node dependencies; the frontend can later migrate to React/TypeScript. SQLite serializes write transactions in the single-host foundation; PostgreSQL migration and worker lease/failover are future work.
- The API is a state/control surface, not an order executor. The independent worker owns the public feed; source selection is fixed per database. Actual order submission is not implemented.
- Public feed endpoints: https://docs.coindcx.com/ (Futures Get active instruments, Get instrument details, Get instrument candlesticks). HTTP status, completed candles, monotonically advancing timestamps, active instrument constraints, no automatic replay fallback.
- Financial and quantity values use Decimal and persist as text. Ledger includes deposit, entry fee, settled close. Risk guard constrains paper notional, rejects minimum-size conflicts and stale/incomplete observations. Fresh completed bars only; no fabricated fills as exchange fills.
- User control pauses entries. Existing simulated positions continue protective exit assessment on available data. The engine does not force trades. Label decisions, simulation, and offline sources.
- Public feed failure or missing instrumentation prevents new paper entries. Explicit researcher-supplied FX is required and not an exchange conversion.
- Current worker is single-instance only; never deploy multiple workers against one account. Multiple process startup and production orchestration remain incomplete.
- Next gate: verify actual public response metadata/polling from authorised environment, add verified FX and funding data, complete the replay/book-based fill and risk engine, independently audit numerical assumptions, and set up a full integration test matrix before any live account work.
