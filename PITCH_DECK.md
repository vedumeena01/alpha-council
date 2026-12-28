# Alpha Council: brief for DhanHQ

**Vedprakash Meena** · [github.com/vedumeena01/alpha-council](https://github.com/vedumeena01/alpha-council)

## In one line

A paper-trading engine for NSE cash equities, built for DhanHQ market data, that shows the reason for every
decision and checks risk before every order.

## What works today

- Reads daily candles and live ticks through DhanHQ V2, within Dhan's rate limits.
- Scans and scores each configured stock once per session, then plans an entry, stop and target.
- Applies stock, sector and total risk limits, and halts itself after a set drawdown.
- Keeps a virtual account with slippage and Indian charges. A restart continues the same account.
- Replays recorded market days through the same engine, clearly marked as recorded.
- Shows every step on a read-only dashboard, with alerts from a separate process.
- Builds the matching Dhan Super Order request for each paper order, without sending it.

## What the results say

Replaying 464 sessions of real prices for 10 large stocks turned ₹1,00,000 into ₹93,483 across 60 trades, with 11
profitable. Holding the same stocks gained 5.8%. **The current rules do not make money.** The engine makes that
visible, and lets a new set of rules be tested the same way.

## What is missing before real orders

| Needed | State |
| --- | --- |
| Rules that are profitable after costs, out of sample | Not found yet |
| Several weeks of live paper record | Not started, needs a Dhan token and the Data API plan |
| Order flow tested in Dhan's sandbox | Code ready, needs a sandbox token |
| Static IP registered with Dhan | Not started |
| Algo tagging, and registration if required | To be confirmed with Dhan |
| Token renewal, order updates, daily reconciliation | Comparison written, the rest not started |
| Hosted server, monitoring and backup | Not started |

## Questions for Dhan

1. For my own account, below 10 orders per second, which algo ID should my orders carry, and does the API add it?
2. If other people use this, which route applies: Dhan partner, or empanelled algo provider?
3. Do the target and stop legs of a delivery Super Order stay active after the entry day?
4. Can the sandbox support Super Orders, or is there a test route for them?
5. What is the recommended way to renew the 24-hour token for an unattended program?
6. Is there partner or developer access to the Data API for a prototype?

## What I am asking for

Technical feedback, sandbox and Data API access, and the correct partner route. I am not asking Dhan to offer this
strategy to its customers.
