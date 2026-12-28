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
python -m alphacouncil.live alerts --config alpha.paper.local.json --db live-paper.sqlite3 --log alerts.jsonl
python -m alphacouncil.live telemetry --db live-paper.sqlite3
python -m alphacouncil.live telemetry --db live-paper.sqlite3 --candles INFY
```

On Windows, `.\scripts\launch_paper_terminal.ps1 -Mode RealMarket` does this in one step. It asks for the client ID and token without saving them, runs `check` and `instruments`, then starts the supervisor and the dashboard. Dhan access tokens last 24 hours. The supervisor renews the token while the window stays open. After closing the window, start again with a new token. Take security IDs from Dhan's public instrument list and match on the current NSE symbol, since companies are renamed. The symbols and capital of an account cannot change after its database is created.

`check` performs an authenticated historical data request and reports the latest completed candle's session. `--stream` also requires a current-session trade from the authenticated WebSocket during an enabled session. It reports venue and receipt timestamps. The diagnostic uses the same provider as the bot. It opens no account database and makes no order, funds, or position requests. Exit code 2 indicates failure or unavailable session data. To rotate an expired token, update the local secret and restart the process. No credentials were configured for this implementation's authenticated smoke test.

`run` stays active across market boundaries and emits its heartbeat while waiting for the next session. `supervise` restarts it after a failure, see [Unattended running](#unattended-running). Send Ctrl+C or SIGTERM for a graceful stop. Resume with the same account config and SQLite path. Keep the WAL and SHM sidecars alongside the live database while the process runs. Use SQLite's backup facility for an online backup. The separate `*.writer.sqlite3` file holds the account writer lock and can remain on disk after the OS releases the lock. Readers use `mode=ro` URI access.

## Unattended running

```bash
python -m alphacouncil.live supervise --config alpha.paper.local.json --db live-paper.sqlite3 --log alerts.jsonl
python -m alphacouncil.live halt --db live-paper.sqlite3
python -m alphacouncil.live resume --db live-paper.sqlite3
python -m alphacouncil.live instruments --config alpha.paper.local.json
python -m alphacouncil.live readiness --config alpha.paper.local.json --db live-paper.sqlite3
```

- **Restart.** `supervise` runs the bot and the alerts as child processes. It restarts a bot that stops, or that writes no heartbeat for 90 seconds, and waits 5 seconds, then 10, 20, 40 and 80. After six failures in a row it stops and reports. It does not retry rejected settings. The children end when the supervisor ends.
- **Token.** It asks Dhan for a renewed token at the start, then every 12 hours outside market hours, and restarts the bot with it. The token stays in memory. Dhan renews only a working token made in Dhan Web, so a computer that was off for a day needs a new one. Dhan does not say whether the old token keeps working, so do not use the same token in another program. Renewal has been tested with local responses only.
- **Emergency stop.** `halt` creates `<db>.stop`. The bot then cancels waiting orders and takes no new entry until `resume`. Holdings keep their stops and targets. A stop file that cannot be checked counts as set. On Windows, use `scripts/stop_new_entries.cmd` and `scripts/allow_new_entries.cmd`.
- **Backup and report.** Five minutes after the close it writes `paper_records/<db>-<date>.sqlite3` and a `.md` report beside it. Each backup is opened and checked before it is kept. The newest 30 backups stay. To restore, stop the bot and copy a backup to the account's path, without the old `-wal` and `-shm` files. All copies are on the same disk, so also copy the folder elsewhere.
- **Sleep.** It asks Windows to stay awake. A closed lid, an update restart or a power cut still stops it.
- **Stock list.** `instruments` compares every configured security ID with Dhan's public list and reports a renamed, missing or restricted stock. It needs no token.
- **Readiness.** `readiness` lists what still separates the account from real money, with the evidence for each point. It always exits with 1, because real order sending does not exist.

## Recorded market replay

`replay` runs the same scan, risk checks, fills and account on recorded prices with a simulated clock. Only the clock and the price source differ from `run`.

```bash
python -m alphacouncil.live replay --config config/recorded-demo.json --data alphacouncil/data/real_cache --db replay.sqlite3 --sessions 60 --seconds 5
python -m alphacouncil.live record --config alpha.paper.local.json --out days.recording.json --sessions 20 --minutes 5
```

`--data` takes a file written by `record`, or the repository's folder of cached daily candles. `record` needs the same Dhan token and Data API plan as `run`, and saves completed sessions only. Each session's scan sees only candles from earlier sessions.

Prices between two recorded points are unknown. The replay assumes the price passed through every level between them. Within one candle it visits the high first for a stock with no holding, and the low first for a holding, so a stop is hit before a target. With daily candles all stocks reach their extremes together, which overstates the drawdown. Minute candles reduce both effects.

A replay database is marked for life. `run` refuses it, `replay` refuses a database that was already used, and telemetry reports `RECORDED_MARKET_REPLAY` with `RECORDED_PRICES` or `REPLAY_COMPLETED`, never a live value. The `recording` field names the price source and dates.

`telemetry.engine` reports the count at each step and the decision for each stock in the current session.

## Dhan order requests

`python -m alphacouncil.execution.dhan_orders preview --db live-paper.sqlite3` prints a DhanHQ Super Order request for each waiting paper order and sends nothing. Prices are rounded to NSE price steps in the direction that lowers risk. The step comes from the price band, while the exchange resets each stock monthly, so check it against Dhan's instrument list.

`execution/broker_book.py` follows each order from the first send to its last fill. It saves an order before sending it, so a crash or a lost answer cannot cause a second send. Only the broker's order book changes a status or a fill count. New orders are blocked while an answer is missing, a broker row cannot be true, the book is older than a minute, or the share counts differ. Shares held before the first order are recorded once and left alone. It handles limit entries and sales. It does not place or move broker-side stops yet.

`python -m alphacouncil.execution.broker_drill --config alpha.paper.local.json --symbol INFY --price 1500` runs that path against Dhan's sandbox with two one-share orders and saves the result for `readiness`. On Windows, use `scripts/dhan_sandbox_drill.cmd`.

The `sandbox` command sends plain limit entries to `https://sandbox.dhan.co/v2` through the same book. It needs `DHAN_SANDBOX_CLIENT_ID` and `DHAN_SANDBOX_TOKEN` from Dhan Cloud. Dhan does not list Super Orders among its sandbox endpoints. This has been tested only with local responses. The file contains no production address.

## Sessions, strategy and fills

- The scheduler uses the NSE normal cash-equity window of 09:15–15:30 IST, weekdays and published holidays. The built-in calendar covers regular sessions in 2026, with the January 15 amendment, and 2027. The 2027 dates agree across two published copies of the exchange list of 22 December 2026. The NSE PDF itself was unreachable when they were added, so check them against it. October 29, 2027 stays closed until NSE announces the Muhurat timings. Add each new year before December ends. Nonregular sessions require an explicit override. Outside covered dates the runtime keeps its heartbeat and refuses to trade. Maintain a local calendar from current exchange notices. The optional `calendar` config accepts `start`, `end`, `holidays` as ISO dates and `overrides` from ISO date to either `["HH:MM", "HH:MM"]` or `null` for a closure. It replaces the built-in calendar and can be updated when resuming an account. Include the final session of the prior year when extending year-boundary coverage. [NSE timings](https://betanseapi.nseindia.com/static/market-data/market-timings) · [2026 holidays](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) · [January 15 amendment](https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf) · [2027 holidays](https://nsearchives.nseindia.com/content/circulars/CMTR78111.pdf)
- History loads in a worker once per session, with retries if unavailable. New entries require at least 31 valid completed candles per symbol and the most recent scheduled session. Stocks missing from the repository's sector list trade as one `UNCLASSIFIED` group under a single 30% exposure limit. ATR, ADV and return volatility come from observed historical values. `execution/entry_rules.py` scores each unbroken demand zone out of 7. An entry needs 6.5, and a rising sector adds 2 points to that decision. A perfect zone therefore passes alone. A weaker or once-tested zone needs sector support, and a zone tested twice never passes. A sector is rising when its other subscribed stocks have a nonnegative average move from the open five sessions ago to the last close. This needs at least two other subscribed stocks from the sector, otherwise support is absent. The stored `trade_score` stays out of 7. The daily demand-zone scan evaluates each eligible symbol once per session after history and live marks are ready. Tick processing continuously handles order entries, stops, targets and portfolio valuation. A trailing stop tightens using the prior completed daily close and the existing 1.5R trigger with a 0.1R buffer. The real-data runtime does not consume the repository's synthetic earnings calendar or estimated price bands.
- The virtual broker uses last-trade prices, an adverse spread allowance and size-dependent impact based on historical volume and volatility. Buy and target limits require a trade deep enough to cover modeled slippage. Stops can fill below the trigger after a gap. Repeated or out-of-order venue seconds cannot fill orders. Each fill requires a later venue second than order placement or the position fill. The simulator models a whole fill up to the risk-approved quantity and caps entry size at 2.5% of trailing average volume. The repository's delivery fee model charges both legs. Slippage is included in executed prices and reported separately from fees. The fee schedule is a simulation assumption, including for same-day exits. It has not been reconciled against a current broker contract note.
- Pending entries reserve limit notional and entry fees, plus a delivery exit-fee buffer. The bot checks cash, 20% single-stock exposure, 30% sector exposure, 3% open risk, gap stress and the configurable gross exposure ceiling on staging and filling. Marks value holdings net of estimated exit fees. A 2% intraday peak-to-current drawdown halts entries for the session. A 6% monthly drawdown freezes entries through the current calendar month. Both cancel pending entries. Protective exits can still execute when the feed is fresh. Existing holdings may exceed a notional ceiling as prices move. In that case the bot blocks additional risk where the limits apply.
- Each stock trades on its own fresh price. A quiet stock, a new listing with under 31 candles or a failed history request affects only that stock, and history is retried in the background. While a stock is missing, others in its sector may lack sector support for that day's scan. New entries and drawdown checks also need a fresh price for every holding, because total risk is unknown without it. Protective exits need only their own price. On disconnect the runner clears freshness and requires new current-session quotes. After the feed becomes ready, stocks without a trade yet get one freshness window before entries start, so config order decides who uses the cash first. Transport retries use exponential backoff up to 30 seconds between attempts. Authentication failures require refreshed credentials and a restart. Existing positions and pending orders can carry overnight. Pending orders expire after 15 exchange sessions. Unobserved trades during a gap or outage are not reconstructed. There is no tick-size, order-book, queue-position, auction, or settlement simulator. Dividends, rights and demergers are not modeled.

## Bonus issues and share splits

The bot has no corporate action feed. Record each bonus or split in the account config, before the ex-date when possible, and restart:

```json
"corporate_actions": {"INFY": {"2026-12-10": 2}}
```

The number is the share multiplier: 2 for a 1:1 bonus, 1.5 for a 1:2 bonus, 5 for a ₹10 to ₹2 split. On the ex-date the bot scales the holding, stop and target once, cancels older pending orders and takes no new entry in that stock. It also rebases older candles if Dhan has not. A fractional share is paid out at its purchase cost, so account value can move by the gain or loss on less than one share. Changing an entry after it was applied has no effect on the holding.

If a held stock opens more than 15% from its last recorded price with nothing recorded, the bot pauses it. It keeps the holding at the last known price, marks the day's account value as estimated and places no exit. Add the action and restart. If the move is real, record a multiplier of `1` and the normal stop applies at the current price. **Resolve this the same day. Until then a real crash is missing from the paper results.** Actions that move the price by less than 15%, such as a 1:10 bonus, are not detected and must be recorded in advance. A stock with no holding is only skipped, and appears in `paused_symbols`. Recording `1` and restarting lets it be scanned again.

## Paper record

`live_equity` keeps one row per session with the latest account value, the lowest value observed, cash, exposure and the strategy version. A session with no usable prices has no row. Each order also stores the strategy version, a hash of the source files that decide trades. Any edit to those files changes it, so results from different rules can be separated.

## Alerts

`alerts` runs as a separate process beside the bot and reads the account every 15 seconds. It reports a stopped or frozen bot, rejected credentials, a silent feed, missing history, a risk halt, a paused stock, a held stock without a price, closed trades and an expiring calendar. Critical problems repeat every hour until they clear. Each alert goes to the terminal and the log file. To receive them on Telegram as well, set `ALPHACOUNCIL_TELEGRAM_BOT_TOKEN` and `ALPHACOUNCIL_TELEGRAM_CHAT_ID` in the local environment. This sends stock names and trade results to Telegram. Alerts from the same computer cannot report that the computer itself is off.

## Dashboard telemetry v1

`alphacouncil.live.telemetry.read_telemetry(Path(...))` returns one consistent committed snapshot after the first process heartbeat. Pass `candle_limit` to include recent completed candles for each symbol in the same revision. `read_candles(Path(...), symbol, limit=180)` reads the completed candles for one symbol in ascending session order. The journal retains terminal orders and closed trades in SQLite. The snapshot includes every closed trade and the latest 100 terminal orders.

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
| `paused_symbols`, `stale_symbols` | Reason per stock that needs a check or has no usable history, and stocks without a recent trade |
| `daily_equity`, `strategy_version` | Account value rows by session and the version of the running rules |
| `portfolio`, `risk`, `positions`, `pending_orders`, `recent_orders`, `recent_trades` | Account metrics in INR, risk status and virtual execution records |

Timestamps are ISO 8601 UTC. Missing market data timestamps are `null`. `portfolio.marks_fresh` is true only when every holding has a current price. Determine liveness from `process_heartbeat_utc` and use the quote timestamps for freshness. `last_checked_utc` belongs to the reader.

The payload conforms to PR #2's `RealMarketRuntimeTelemetryContract` and reuses its provenance, heartbeat and feed status values. Additional account details include `portfolio.mark_to_market_equity_inr` and `portfolio.reserved_cash_inr`. PR #2 defines `TelemetrySourceAdapter` for dashboard responses. A UI integration can implement that adapter using this read-only source for the live account and keep replay and mock preview on their existing paths. PR #2's current replay reader still serves `/api/dashboard`.

## Branch integration and verification

PR #1 restores the foundation `.github/workflows/ci.yml` and puts its Dhan-enabled matrix in `paper-backend.yml`. The `dhan` optional dependency follows the existing `dev` array in `pyproject.toml` so PR #2's additions to the standard and development dependencies apply independently. This keeps PR #2's frontend job and avoids duplicate definitions of the shared CI file. The branches share the same PR target. A merge-tree preview can validate their combined tree without merging either branch.

The Phase 2 tests use explicit offline fixtures for session boundaries, the strategy scan, simulated slippage and fees, exposure limits, drawdown, writer locking, atomic rollback, restart, reconnection, heartbeat and read-only diagnostics. The authenticated data check requires locally configured Dhan credentials and an enabled market window for streaming.
