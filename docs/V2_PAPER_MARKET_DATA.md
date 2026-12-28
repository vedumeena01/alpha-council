# Alpha Council V2 paper replay and market data

## Paper replay and persistence

`PaperReplayRuntime` generates deterministic synthetic daily sessions. It runs the existing paper engine and commits the cursor, equity, pending orders, positions, trade journal and risk state together in SQLite. `BEGIN IMMEDIATE` serializes checkpoint updates from separate runtime instances. A failed step rolls back and the next call reloads the committed checkpoint. Resume using an identical seed, universe, equity and bar count. The fingerprint also checks the generated data.

```bash
python -m alphacouncil.paper_runtime --db replay.sqlite3 --bars 80 --max-sessions 9
python -m alphacouncil.paper_runtime --db replay.sqlite3 --bars 80
python -m pytest tests/test_paper_runtime.py
```

The default `STOP_PAPER_REPLAY` file pauses the CLI at a session boundary. A finished checkpoint returns no more sessions. Keep the SQLite file outside tracked paths if it contains a journal you want to keep locally.

## Read-only market data

Paper applications can type their data dependency as `MarketDataProvider` from `alphacouncil.data.provider`. `history(symbol, start, end)` returns completed `DailyCandle` values with an inclusive start and exclusive end. `stream(symbols)` yields UTC `TradeTick` values and closes its connection when the generator is closed. The synthetic replay has its own deterministic data source and its existing checkpoint format.

`DhanMarketDataProvider` implements daily NSE equity history and real-time last-trade prices using DhanHQ V2. Install the streaming extra with `python -m pip install -e '.[dhan]'`. Supply `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` through the process environment and use a Dhan account with data access. Use the Dhan security master to confirm IDs before configuring the mapping. [Dhan historical request reference](https://dhanhq.co/docs/DhanHQ-py/api/_historical_data/) · [Dhan live-feed reference](https://github.com/dhan-oss/dhanhq-skills/blob/main/skills/dhanhq/references/live-feed.md)

```python
from contextlib import closing
from datetime import date

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import MarketDataProvider

provider: MarketDataProvider = DhanMarketDataProvider({"HDFCBANK": 1333})
candles = provider.history("HDFCBANK", date(2025, 1, 2), date(2025, 1, 4))

# Run the stream during market hours.
with closing(provider.stream(["HDFCBANK"])) as ticks:
    latest_trade = next(ticks)
```

- History excludes the current IST session. The provider rejects corrupt arrays, invalid OHLCV and unordered, duplicate or out-of-range session dates. Session gaps reflect the response. The provider returns the exchange fields without deriving circuits, ATR or average volume for the strategy's legacy `Bar` model.
- History requests are serialized per provider instance and start at most four times per second by default. Dhan throttles at five data requests per second and applies an account-level daily quota. Share an instance across callers and account for traffic from other processes. For HTTP 429 and recognized Dhan throttling responses, `MarketDataRateLimited.retry_after` gives the cooldown. The provider rejects requests locally while the cooldown remains active. [Dhan rate limits](https://dhan.co/support/platforms/dhanhq-api/what-are-the-api-rate-limits-for-dhan/)
- The stream supports one active subscription per instance, with up to 100 configured equity symbols. It checks exchange trade age and tracks one monotonic silence deadline for the subscription. Invalid packets, stale or out-of-order trades and repeated price/time pairs do not extend it. Consumers should check timestamps if they store ticks for later decisions.
- Silence across all symbols or a transport failure closes the socket and triggers resubscription after exponential backoff. By default, four reconnects are allowed after the initial failure and a connection that delivers a fresh tick resets that budget. The default staleness threshold is 30 seconds. Exhausted retries raise `StaleMarketData` or `MarketDataUnavailable`. Authentication and entitlement errors raise `MarketDataAccessError` immediately. Start subscriptions during the intended market session because closed markets exhaust the retry budget.

## Backend and execution adapter audit

The base branch passed all 147 tests, including the four existing persistence cases for restart, configuration mismatch, rollback and two instances sharing a checkpoint. The added persistence test compares a restart with open positions and pending orders against continuous replay. The market data tests use local protocol fixtures for historical requests, packet parsing, staleness, reconnect and rate limits. Authenticated Dhan connectivity requires an entitled account and remains unverified.

The current paper runtime values realized equity at daily session boundaries and uses a simulated 21-session month. Its tests cover SQLite recovery and resumption with the same code and generated data. The strategy engine and legacy bar schema continue to serve those replay paths.

The older Yahoo cache loader can substitute an existing local file after a download failure without checking its age. It derives session labels using the host timezone and estimates circuit bands from the previous close. The legacy backtest indexes all symbols by the first symbol's bar count, so any future connection to provider history needs explicit session alignment before feeding the strategy.

**Update, 28 December 2026:** the legacy adapter described in the next two paragraphs was removed. `alphacouncil/execution/dhan_orders.py` replaces it and has no production address.

The legacy `alphacouncil.execution.dhan_adapter.DhanExecutionAdapter` defaults to in-memory sandbox mode. Its `sandbox_mode=False` branch can submit and cancel real orders. The paper runtime and market data provider have no imports or call paths into that branch. Existing adapter tests exercise the sandbox and explicitly remove broker credentials when checking missing-credential behavior.

The legacy adapter's duplicate check is opt-in, keyed by the supplied symbol spelling and limited to process memory. Live reconciliation counts positions and reports an empty discrepancy list without comparing orders to positions. A failed portfolio response can therefore look like an empty reconciled account. Emergency cancellation iterates only locally tracked IDs and suppresses broker exceptions. Its live bracket submission sends target and stop fields without using the stored entry or entry trigger, and its live code contains no request throttling. These execution paths were reviewed from source. The read-only provider owns data authentication, rate limits and recovery independently.
