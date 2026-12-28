# Steps from paper trading to real money

The engine is ready for paper trading on recorded prices. It is **not ready for real money**. `python -m alphacouncil.live readiness` shows the current state with evidence.

| Step | Work | State |
| --- | --- | --- |
| 1 | Run unattended: restart, token renewal, emergency stop, daily backup and report | Built, tested locally |
| 2 | Check every stock against Dhan's list before each start | Built, run on Dhan's public list |
| 3 | Follow broker orders through part fills, refusals and lost answers | Built, tested against a simulated broker |
| 3b | Refuse an order that is too large, far from the market price, repeated too often, or sent after the stop sign | Built. The order gate checks it just before sending |
| 4 | Run on live Dhan prices | Needs the owner's token and Data API plan |
| 5 | Pass the order drill in Dhan's sandbox | Needs a sandbox token from Dhan Cloud |
| 6 | Find rules that make a profit after charges | **Open. The current rules lost 6.5% over 464 recorded sessions.** One new rule made a profit on past prices but fell too far to pass its test. It runs in a [separate paper account](MOMENTUM_PAPER_ACCOUNT.md) |
| 7 | Keep a paper record of 60 sessions and 30 closed trades with those rules | Starts after step 6 |
| 8 | Stops held at the broker, order updates over WebSocket, dividends in the account | Not built |
| 9 | A server with a fixed internet address, and monitoring from a second machine | Not started |
| 10 | Compare charges with a real contract note, and confirm the algo trading rules with Dhan | Needs the owner |
| 11 | Real order sending, one share at a time | Not built on purpose. It comes after every step above |

## Safety drills

`scripts\run_safety_drills.cmd` breaks 14 things on purpose and checks the reaction: a lost feed, bad messages, an expired token, a price that halves, a crash, the stop sign, a restart, a lost answer, a crash while sending, a part fill, a share difference, a wrong size, a wrong price and a burst of 100 orders. It runs the real engine code in a temporary folder with a simulated Dhan. It needs no account or internet, and it never opens the paper account.

The recorded demo runs the drills when it starts. The **DhanHQ & Safety** tab shows the result, the exact Super Order request for each virtual order, and Dhan's limits beside the engine's own. A pass shows how this code reacts. It does not test Dhan's systems, so the sandbox drill in step 5 is still needed.

Step 6 decides the rest. Better infrastructure does not turn losing rules into profitable ones. Test new rules on data that was not used to choose them.

The limits in `readiness` (60 sessions, 30 trades, profit factor 1.2, largest fall 10%) are this project's own minimum. They do not come from Dhan, NSE or SEBI.
