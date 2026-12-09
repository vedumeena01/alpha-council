# Alpha Council V2 real-market paper bot

The live runtime consumes DhanHQ V2 data and executes virtual NSE equity orders in a local SQLite account. Starting capital defaults to ₹100,000. Synthetic replay remains available through `python -m alphacouncil.paper_runtime` and uses its own database. The live runtime has no broker order routes.

## Local setup and connectivity check

Install the data extra with `python -m pip install -e '.[dhan]'`. Supply `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` to the process from your local secret store or shell session. Keep credentials out of command arguments, JSON config, SQLite, and logs. The JSON parser rejects unknown fields. Use a Dhan account with active Data API entitlement and verify security IDs against Dhan's instrument master. [Dhan historical and live data reference](https://github.com/dhan-oss/dhanhq-skills/blob/main/skills/dhanhq/references/market-data.md)

Save an account config such as `alpha.paper.local.json` in a private local directory:

```json
{
  "security_ids": {"INFY": 1594, "HDFCBANK": 1333},
  "initial_capital": 100000,
  "stale_after_seconds": 30,
  "history_days": 180,
  "slippage_bps": 5,
  "max_exposure_pct": 0.90
}
```

```bash
python -m alphacouncil.live check --config alpha.paper.local.json
python -m alphacouncil.live check --config alpha.paper.local.json --stream --symbol INFY
python -m alphacouncil.live run --config alpha.paper.local.json --db live-paper.sqlite3
python -m alphacouncil.live telemetry --db live-paper.sqlite3
python -m alphacouncil.live telemetry --db live-paper.sqlite3 --candles INFY
```

`check` performs an authenticated historical data request and reports the latest completed candle's session. `--stream` also requires a current-session trade from the authenticated WebSocket during an enabled session. It reports venue and receipt timestamps. The diagnostic uses the same provider as the bot. It opens no account database and makes no order, funds, or position requests. Exit code 2 indicates failure or unavailable session data. To rotate an expired token, update the local secret and restart the process. No credentials were configured for this implementation's authenticated smoke test.

`run` stays active across market boundaries and emits its heartbeat while waiting for the next session. A process supervisor can restart it after a host or process failure. Send Ctrl+C or SIGTERM for a graceful stop. Resume with the same account config and SQLite path. Keep the WAL and SHM sidecars alongside the live database while the process runs. Use SQLite's backup facility for an online backup. The separate `*.writer.sqlite3` file holds the account writer lock and can remain on disk after the OS releases the lock. Readers use `mode=ro` URI access.

## Sessions, strategy and fills

- The scheduler uses the NSE normal cash-equity window of 09:15–15:30 IST, weekdays and published holidays. The built-in calendar covers regular sessions in 2026 with the January 15 amendment. Nonregular sessions require an explicit override. Outside covered dates the runtime keeps its heartbeat and refuses to trade. Maintain a local calendar from current exchange notices. The optional `calendar` config accepts `start`, `end`, `holidays` as ISO dates and `overrides` from ISO date to either `["HH:MM", "HH:MM"]` or `null` for a closure. It replaces the built-in calendar and can be updated when resuming an account. Include the final session of the prior year when extending year-boundary coverage. [NSE timings](https://betanseapi.nseindia.com/static/market-data/market-timings) · [2026 holidays](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) · [January 15 amendment](https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf)
- History loads in a worker once per session, with retries if unavailable. New entries require at least 31 valid completed candles per symbol, the most recent scheduled session, and a known sector in the repository's instrument classification. ATR, ADV and return volatility come from observed historical values. The existing daily demand-zone scan evaluates each eligible symbol once per session after history and live marks are ready. Tick processing continuously handles order entries, stops, targets and portfolio valuation. A trailing stop tightens using the prior completed daily close and the existing 1.5R trigger with a 0.1R buffer. The real-data runtime does not consume the repository's synthetic earnings calendar or estimated price bands.
- The virtual broker uses last-trade prices, an adverse spread allowance and size-dependent impact based on historical volume and volatility. Buy and target limits require a trade deep enough to cover modeled slippage. Stops can fill below the trigger after a gap. Repeated or out-of-order venue seconds cannot fill orders. Each fill requires a later venue second than order placement or the position fill. The simulator models a whole fill up to the risk-approved quantity and caps entry size at 2.5% of trailing average volume. The repository's delivery fee model charges both legs. Slippage is included in executed prices and reported separately from fees. The fee schedule is a simulation assumption, including for same-day exits. It has not been reconciled against a current broker contract note.
- Pending entries reserve limit notional and entry fees, plus a delivery exit-fee buffer. The bot checks cash, 20% single-stock exposure, 30% sector exposure, 3% open risk, gap stress and the configurable gross exposure ceiling on staging and filling. Marks value holdings net of estimated exit fees. A 2% intraday peak-to-current drawdown halts entries for the session. A 6% monthly drawdown freezes entries through the current calendar month. Both cancel pending entries. Protective exits can still execute when the feed is fresh. Existing holdings may exceed a notional ceiling as prices move. In that case the bot blocks additional risk where the limits apply.
- The runner pauses all fills when any subscribed equity is stale. It clears freshness on disconnect and requires a new current-session quote for every symbol before resuming. Transport retries use exponential backoff up to 30 seconds between attempts. Authentication failures require refreshed credentials and a restart. Existing positions and pending orders can carry overnight. Pending orders expire after 15 exchange sessions. Unobserved trades during a gap or outage are not reconstructed. Illiquid symbols can pause the entire account. There is no tick-size, order-book, queue-position, corporate-action adjustment, auction, or settlement simulator.

## Dashboard telemetry v1

`alphacouncil.live.telemetry.read_telemetry(Path(...))` returns one consistent committed snapshot after the first process heartbeat. Pass `candle_limit` to include recent completed candles for each symbol in the same revision. `read_candles(Path(...), symbol, limit=180)` reads the completed candles for one symbol in ascending session order. The journal retains terminal orders and closed trades in SQLite. The snapshot includes up to 100 rows from each journal.

| Field | Meaning |
| --- | --- |
| `contract_version`, `schema_version` | PR #2's runtime contract and the SQLite schema versions, each currently `1` |
| `checkpoint_revision` | Decimal string identifying the committed snapshot |
| `safety` | Read-only consumer, simulated execution, real-money execution disabled, and explicit `REAL_MARKET_PAPER` / `REAL_MARKET_PAPER_RUNTIME` provenance |
| `runtime_instance_id`, `process_heartbeat_status`, `process_heartbeat_utc` | Per-process ID and persisted heartbeat. Status is `ALIVE`, `STALE` after ten seconds, or `OFFLINE` after a graceful stop |
| `market_data_freshness`, `feed_status`, `feed_error` | `LIVE_FEED_FRESH`, `LIVE_FEED_STALE` or `FEED_UNAVAILABLE`, with distinct access and throttle failures in `feed_status` |
| `last_market_tick_utc`, `market_data_received_utc`, `latest_ticks` | Latest accepted venue time, actual receipt time, and both timestamps per symbol |
| `candles_by_symbol` | Optional completed daily candles from the same SQLite revision |
| `history_as_of_session`, `history_received_utc` | Latest admitted completed session and its actual receipt time |
| `session_open`, `entry_enabled`, `last_strategy_evaluation_utc` | Session gate, current entry eligibility and time of the most recent scan |
| `portfolio`, `risk`, `positions`, `pending_orders`, `recent_orders`, `recent_trades` | Account metrics in INR, risk status and virtual execution records |

Timestamps are ISO 8601 UTC. Missing market data timestamps are `null`. `portfolio.marks_fresh` distinguishes current valuations from cached ones shown after disconnect. Determine liveness from `process_heartbeat_utc` and use the quote timestamps for freshness. `last_checked_utc` belongs to the reader.

The payload conforms to PR #2's `RealMarketRuntimeTelemetryContract` and reuses its provenance, heartbeat and feed status values. Additional account details include `portfolio.mark_to_market_equity_inr` and `portfolio.reserved_cash_inr`. PR #2 defines `TelemetrySourceAdapter` for dashboard responses. A UI integration can implement that adapter using this read-only source for the live account and keep replay and mock preview on their existing paths. PR #2's current replay reader still serves `/api/dashboard`.

## Branch integration and verification

PR #1 restores the foundation `.github/workflows/ci.yml` and puts its Dhan-enabled matrix in `paper-backend.yml`. The `dhan` optional dependency follows the existing `dev` array in `pyproject.toml` so PR #2's additions to the standard and development dependencies apply independently. This keeps PR #2's frontend job and avoids duplicate definitions of the shared CI file. The branches share the same PR target. A merge-tree preview can validate their combined tree without merging either branch.

The Phase 2 tests use explicit offline fixtures for session boundaries, the strategy scan, simulated slippage and fees, exposure limits, drawdown, writer locking, atomic rollback, restart, reconnection, heartbeat and read-only diagnostics. The authenticated data check requires locally configured Dhan credentials and an enabled market window for streaming.
