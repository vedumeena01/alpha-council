<div align="center">

<picture><source media="(max-width: 640px)" srcset=".github/assets/banner-mobile.svg"><img src=".github/assets/banner.svg" width="100%" alt="Alpha Council: a paper-trading engine for Indian stocks, with real costs and strict risk rules"></picture>

<a href="https://github.com/vedumeena01/alpha-council/actions/workflows/ci.yml"><img src="https://github.com/vedumeena01/alpha-council/actions/workflows/ci.yml/badge.svg?branch=main" alt="Tests"></a>
<a href="https://github.com/vedumeena01/alpha-council/actions/workflows/security.yml"><img src="https://github.com/vedumeena01/alpha-council/actions/workflows/security.yml/badge.svg?branch=main" alt="Security checks"></a>

</div>

Alpha Council reads NSE prices, looks for trades with fixed rules, checks the risk, places **virtual** orders and manages every exit. A dashboard shows each step and the reason for it. It is built for DhanHQ.

> [!IMPORTANT]
> This is a working prototype, not investment advice. No real order can be sent. The current trading rules **lost money** on past prices, and the engine has not yet run with a real Dhan token.

## Start

**Windows:** download the repository, extract the ZIP and double-click **`START_HERE.cmd`**. The first start needs Python 3.10 to 3.13 and the internet once. After that it works offline and without an account.

It replays 60 real market days in about five minutes and opens the dashboard at http://127.0.0.1:8000.

<details>
<summary>Linux and macOS</summary>

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m alphacouncil.live drills
python -m alphacouncil.live replay --config config/recorded-demo.json --data alphacouncil/data/real_cache --db demo.sqlite3 --rehearsal paper_records/rehearsal.json &
python -m alphacouncil.api --live-db demo.sqlite3
```

Then open http://127.0.0.1:8000/?source=live. Use a new `--db` name for each replay.

</details>

## How it works

```mermaid
flowchart LR
    A[Prices] --> B[Scan and score] --> C[Risk check] --> D[Virtual order] --> E[Exit]
    D -.same order.-> F[Order gate] -.-> G[Local copy of Dhan]
```

| Step | What happens | Code |
| --- | --- | --- |
| Prices | DhanHQ V2 candles and live ticks. Old, repeated and broken ones are refused. | [`data/dhan.py`](alphacouncil/data/dhan.py) |
| Scan and score | Each price zone gets up to 7 points. An entry needs 6.5. Nothing is trained, and the score is not a forecast. | [`execution/entry_rules.py`](alphacouncil/execution/entry_rules.py) |
| Risk check | At most 20% in one stock, 30% in one sector and 3% total planned loss. | [`risk/pre_trade.py`](alphacouncil/risk/pre_trade.py) |
| Virtual order | A limit order filled against real prices, with slippage and Indian charges. | [`live/ledger.py`](alphacouncil/live/ledger.py) |
| Exit | Target, stop or trailing stop. New entries halt after a fall of 2% in a day or 6% in a month. | [`risk/kill_switch.py`](alphacouncil/risk/kill_switch.py) |
| Order gate | The last check before an order would leave: size, price, rate, daily total and the stop sign. | [`execution/order_gate.py`](alphacouncil/execution/order_gate.py) |

In the demo, prices and matching orders travel over real network connections to a [local copy of Dhan](alphacouncil/execution/local_dhan.py), written from Dhan's public documents. It tests this side of the connection, not Dhan's systems.

## What is ready

| Part | State |
| --- | --- |
| Demo on recorded prices, dashboard, 14 safety drills | Works |
| Restart after a crash, emergency stop, daily backup | Works, tested on one computer |
| Live Dhan prices | Built. Needs a token and the Data API plan |
| Test orders in Dhan's sandbox | Built. Needs a sandbox token |
| Trading rules that make a profit after charges | **Not found yet** |
| Real orders | Left out on purpose |

### Result on past prices

₹1,00,000 became **₹93,483 (−6.5%)** in 464 sessions, 7 January 2025 to 20 November 2026, after charges. 11 of 60 trades made a profit. Holding the same ten stocks gained 5.8% before charges. The rules were not changed to improve this. The engine runs other rules in the same way.

```bash
python -m alphacouncil.live replay --config config/recorded-demo.json --data alphacouncil/data/real_cache --db full.sqlite3 --sessions 464 --seconds 0
```

## Documents

| Document | For |
| --- | --- |
| [For Dhan](docs/FOR_DHAN.md) | What to look at, what is needed from Dhan, open questions |
| [Steps to real money](docs/PRODUCTION_STEPS.md) | What is done and what is missing |
| [Operating guide](docs/OPERATING_GUIDE.md) | Running it on live prices, fills, sessions, alerts |
| [Dashboard](docs/DASHBOARD.md), [market data](docs/MARKET_DATA.md), [momentum account](docs/MOMENTUM_PAPER_ACCOUNT.md) | Details of each part |
| [Security](SECURITY.md) | Tokens, network and how to report a problem |

## Where things are

```
START_HERE.cmd   the demo
alphacouncil/    the engine
  data/ alpha/   prices, and the rules that find trades
  risk/          limits and halts
  execution/     orders, costs, order gate, Dhan's order requests, local copy of Dhan
  live/          the running bot: account, restart, alerts, replay, drills
  api/           read-only server for the dashboard
frontend/        the dashboard, already built in dist/
config/          stock lists for the demo and for live prices
scripts/         start, stop and drill files for Windows
tests/           checks for all of the above
research/        earlier experiments. The engine does not use them
```

## Check it yourself

```bash
pip install -e ".[dev,dhan]"
pytest
```

[`tests/test_known_failures.py`](tests/test_known_failures.py) repeats failures that other trading projects reported in public, each with a link.

Licensed under the [Apache License 2.0](LICENSE). Built by [Vedprakash Meena](https://github.com/vedumeena01).
