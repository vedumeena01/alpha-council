# For Dhan

**Vedprakash Meena** · [github.com/vedumeena01/alpha-council](https://github.com/vedumeena01/alpha-council)

A paper-trading engine for NSE cash shares, built for DhanHQ. It shows the reason for every decision and checks the risk before every order. Everything is in this one repository.

## See it in ten minutes

1. Double-click `START_HERE.cmd`. It breaks 14 things on purpose, then replays 60 real market days.
2. **Overview** shows the account. Watch a price reach an order and the order fill.
3. **Performance** shows profit and loss by month, day, sector, stock and exit. Select any bar and every chart follows.
4. **DhanHQ & Safety** shows the exact Super Order request for each virtual order, Dhan's limits beside the engine's own, and the count of shares on both sides.
5. **Rules & Data** shows how it decides, and that the current rules lost money.

## How it would connect

| Dhan service | Used for | Code | State |
| --- | --- | --- | --- |
| `POST /v2/charts/historical` | Daily candles, once per session | `data/dhan.py` | Built, not yet run with a real token |
| `wss://api-feed.dhan.co` | Ticker packets, up to 100 stocks | `data/dhan.py` | Built, not yet run with a real token |
| `RenewToken` | A new token every 12 hours, outside market hours | `live/supervisor.py` | Built, not yet run with a real token |
| `sandbox.dhan.co/v2/orders`, holdings, positions | Test orders and the daily share comparison | `execution/dhan_orders.py`, `execution/broker_book.py` | Built, needs a sandbox token |
| Order updates over WebSocket | A signal to read the order book again | `execution/order_updates.py` | Works with the local copy only |
| `POST /v2/super/orders` | Entry, target and stop in one request | `execution/dhan_orders.py` | Prepared and shown, never sent |

The engine sends at most 5 orders a second and 50 a day, against Dhan's 10 and 7,000. It reads history at 4 requests a second, against 5.

## To start on live prices

| Needed | From |
| --- | --- |
| A Dhan account with the Data API plan, and an access token | Dhan |
| A Windows computer that stays on in market hours | Owner |
| Double-click `scripts/start_real_market_paper.cmd` and type the token into the hidden prompt | Owner |

Orders stay virtual. For test orders, get a sandbox token from Dhan Cloud and run `scripts/dhan_sandbox_drill.cmd`.

## What is missing before real orders

| Needed | State |
| --- | --- |
| Rules that make a profit after charges on prices they were not chosen on | Not found |
| 60 sessions of paper record on live Dhan prices | Not started |
| Stops held at the broker, approval to sell holdings (T-PIN or DDPI), dividends | Not built |
| A server with a registered static IP, and monitoring from a second machine | Not started |
| Algo ID, and registration if other people use it | To be agreed with Dhan |

Better software does not turn losing rules into profitable ones. What is offered here is the engine around the rules: prices, risk checks, order handling, and proof of what happened.

## Questions for Dhan

1. For my own account, below 10 orders a second, which algo ID should orders carry, and does the API add it?
2. If other people use this, which route applies: Dhan partner, or empanelled algo provider?
3. Do the target and stop legs of a delivery Super Order stay active after the entry day?
4. Can the sandbox accept Super Orders, or is there another way to test them?
5. What is the recommended way to renew the 24-hour token for an unattended program?
6. Is there partner or developer access to the Data API for a prototype?

I ask for technical feedback, sandbox and Data API access, and the correct partner route. I do not ask Dhan to offer this strategy to its customers.
