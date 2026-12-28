# Alpha Council

A paper-trading engine for NSE cash equities. It reads market data from DhanHQ, scans stocks for demand
zones, scores each zone, applies risk limits, places **virtual** limit orders and manages every exit. A
read-only dashboard shows each step and the reason for each decision.

[![CI](https://github.com/vedumeena01/alpha-council/actions/workflows/ci.yml/badge.svg)](https://github.com/vedumeena01/alpha-council/actions)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)

> **Status: prototype, paper trading only.** No real order can be sent. The trading rules have **not** shown a
> profit on real prices. See [Results](#results).

## How it works

| Step | What happens | Code |
| --- | --- | --- |
| Prices | DhanHQ V2 WebSocket ticks. Stale, repeated and out-of-order ticks are rejected. | [`data/dhan.py`](alphacouncil/data/dhan.py) |
| History | Completed daily candles, checked for gaps, splits and missing sessions. | [`live/runtime.py`](alphacouncil/live/runtime.py) |
| Scan and score | Each demand zone gets a score out of 7. An entry needs 6.5. A rising sector adds 2. | [`execution/entry_rules.py`](alphacouncil/execution/entry_rules.py) |
| Risk check | At most 20% in one stock, 30% in one sector and 3% total open risk. | [`risk/pre_trade.py`](alphacouncil/risk/pre_trade.py) |
| Paper order | Virtual limit order, filled against real prices with slippage and Indian charges. | [`live/ledger.py`](alphacouncil/live/ledger.py) |
| Exit | Stop, target or trailing stop. Entries halt at a 2% daily or 6% monthly drawdown. | [`risk/kill_switch.py`](alphacouncil/risk/kill_switch.py) |

The score measures how well a zone matches the rules. It is not a forecast probability and it does not promise a
price move.

The account is stored in SQLite. Every change is one transaction, so a restart continues the same account.
Alerts run in a separate process.

## Results

These come from the live engine replaying real daily prices of 10 large NSE stocks, starting with ₹1,00,000.
Charges and slippage are included. The rules were not adjusted to improve them.

| 7 January 2025 to 20 November 2026 (464 sessions) | |
| --- | ---: |
| Final account value | ₹93,483 (−6.5%) |
| Equal buy and hold of the same stocks, before charges | +5.8% |
| Closed trades | 60 |
| Trades with a profit | 11 (18%) |
| Profit factor | 0.66 |
| Largest drawdown | 12.9% |

The engine did what it was told: it sized, limited and exited every trade by its rules. The rules themselves lost
money and did worse than holding the stocks. The strategy is therefore a replaceable part that still needs
research. Do not trade real money with it.

Reproduce the table's account and trades:

```powershell
python -m alphacouncil.live replay --config config/recorded-demo.json --data alphacouncil/data/real_cache --db full.sqlite3 --sessions 464 --seconds 0
```

Limits of this test: the price path inside a day is not known, so the replay assumes the unfavourable extreme came
first. The 10 stocks are today's large companies. Dividends are not modelled. A separate study on official NSE
files is in [PR 3](https://github.com/vedumeena01/alpha-council/pull/3). It also found no profit.

## Run it

Python 3.10 or later, and Node.js to build the dashboard once.

```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\python -m pip install -e ".[dev,dhan]"
```

**Recorded market.** Real past prices on a simulated clock. It needs no account and works when the market is closed.

```powershell
.\scripts\launch_paper_terminal.ps1 -Mode Recorded
```

**Real market, virtual orders.** Needs a Dhan access token and an active Data API plan. The script asks for the
token without showing or saving it.

```powershell
.\scripts\launch_paper_terminal.ps1 -Mode RealMarket
```

**Save real minute candles** from Dhan for a later replay:

```powershell
.\scripts\launch_paper_terminal.ps1 -Mode Record
```

**See the exact Dhan request** for each waiting paper order. Nothing is sent.

```powershell
python -m alphacouncil.execution.dhan_orders preview --db live_paper.sqlite3
```

Setup details, session rules and known limits: [docs/V2_LIVE_PAPER_BOT.md](docs/V2_LIVE_PAPER_BOT.md).

## What is not done

- The engine has not yet run on a live Dhan token. The Dhan connection is tested with local copies of Dhan's
  documented messages.
- There is no path for real orders. `dhan_orders.py` builds Dhan Super Order requests and can send only to
  Dhan's sandbox, which has not yet been tried with a real sandbox token.
- Before real orders it needs a registered static IP, the broker's algo tagging, daily token renewal, order
  updates from the broker, a daily comparison with the broker's holdings, hosting and monitoring.
- Order books, queue position, the closing auction, dividends and rights issues are not modelled.

## Tests

```powershell
ruff check .
```
```powershell
pytest -q
```
```powershell
npm --prefix frontend test
```

## Older research code

`alphacouncil/backtest`, `run_council.py`, `ui/`, the sentiment and meta-labelling modules and the reports in
`test_results/` belong to an earlier research phase. The engine above does not use them. Several of those reports
use generated prices, so their numbers say nothing about real profit.

## License

[Apache 2.0](LICENSE). Not investment advice.
