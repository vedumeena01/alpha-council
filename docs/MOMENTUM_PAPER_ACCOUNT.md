# Momentum paper account

A second virtual account of ₹1,00,000 that follows one monthly rule. It runs beside the main paper bot and shares no money, database or rules with it. It cannot send an order to a broker.

**The rule is on trial, not proven.** On past prices from January 2023 to October 2026 it made 29.8% a year after charges, against 7.2% for a Nifty 50 fund. Its largest fall was 36.1% against 15.2%, so it did not pass the test that was set for it in advance. Only new prices can test it further. That is the purpose of this account.

## The rule

On the first session of each month, rank the 200 most traded NSE shares by their return over 252 sessions, leaving out the latest 21, divided by their volatility. Hold 10. Sell a share when it leaves the best 20. There is no stop loss and no market filter. The main bot's stops, daily halt and monthly freeze do not apply here.

## Running it

`scripts/start_real_market_paper.cmd` starts it with the main bot. The dashboard shows it under **Momentum Account**.

```bash
python -m alphacouncil.live supervise --config alpha.paper.local.json --db live_paper.sqlite3 --log alerts.jsonl --momentum-db momentum_paper.sqlite3
python -m alphacouncil.live momentum-status --db momentum_paper.sqlite3
```

| When | Work | Time |
| --- | --- | --- |
| The last sessions of a month | Measure how much every NSE share trades | About 45 minutes, in pieces. A restart continues it |
| After midnight before the first session | Load the 300 most traded shares, rank them and save the orders | About 6 minutes |
| The next morning after a session | Read the completed day, fill the orders at its open and value the account | Under a minute |

The orders must be saved before 09:15 to meet the first open of the month. Otherwise they fill at the next open and the ranking is marked as late. In tests on past prices one day of delay cost 0.4 to 2.7 percentage points a year. Days when the computer was off are added later from Dhan's candles, but only orders saved before an open can fill at it.

It asks Dhan for one candle request a second. The main bot uses up to four, and Dhan allows five.

## Fills and charges

- Orders fill at the official open of the completed day, with whole shares, the project's delivery charges, 0.10% slippage and market impact.
- A share whose whole day has one price is locked. It is not bought, and a sale is tried again in the next session.
- A holding that does not trade for 10 sessions is sold at 20% under its last price.
- `halt` cancels waiting purchases for that month. Sales still run. The main account's stop sign counts here too.

## Splits, bonuses and dividends

Dhan does not document whether its old prices are adjusted for splits. The account asks for a known HDFC Bank bonus day at each start and treats prices accordingly. For a holding it also notices when Dhan restates an old price. An opening gap that matches a common split changes the number of shares and appears under **Please check**.

It can miss a small bonus such as 1 for 4, and it can mistake a real crash for a split. Dividends are not added, so the account shows slightly less than a real one would. Correct these by hand while the paper bot window is closed:

```bash
python -m alphacouncil.live momentum-correct --db momentum_paper.sqlite3 --symbol INFY --shares 25 --cash 0 --note "Bonus 1 for 4"
```

## What was checked

- In 31 months between 2011 and 2026, an average of 19.9 of the engine's best 20 shares equalled those of the research simulator on adjusted prices, and 18.9 on raw prices.
- The full runner on recorded days gave 22.2% a year for 2019 to 2022, equal to the research simulator, on adjusted prices. On raw prices it gave 1 to 4 percentage points a year less. Missing dividends explain part of that.
- The real launcher ran both accounts against made-up Dhan answers. A killed momentum process came back while the main bot kept running.

**Not tested:** real Dhan answers. The first start with a real token is the first real check.
