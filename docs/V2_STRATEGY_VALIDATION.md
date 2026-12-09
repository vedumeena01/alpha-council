# Alpha Council V2 strategy and risk validation

The validation CLI replays Alpha Council's existing daily demand-zone strategy and virtual ledger on timestamped NSE cash equity OHLCV. Daily bar execution is a scenario model. It has no broker order routes or live data inputs.

## Reproduce the study

The following universe comes from the repository's existing liquid NSE symbols with known strategy sectors. It is a static, non-random convenience sample. The sample and 60-session warmup, 25-session evaluation blocks, 40-session final holdout and cost grid were fixed before running the evaluation.

```bash
python -m alphacouncil.validation fetch --data-dir nse-archives --start 2026-01-05 --end 2026-12-04
python -m alphacouncil.validation run --data-dir nse-archives --start 2026-01-05 --end 2026-12-04 --symbols AXISBANK HDFCBANK ICICIBANK INFY ITC RELIANCE SBIN TCS --output validation-report
python -m alphacouncil.validation audit-live
```

- **Provenance.** `fetch` retrieves the official CM-UDiFF Common Bhavcopy Final archives from NSE. It records the exact URL, retrieval timestamp and SHA-256 for every scheduled session. `run` verifies ZIP digests, archive names, source and segment identifiers, session dates, security identity and candle fields. It reads the traded `EQ` series for the specified symbols. Only the local archives are used during the study. A missing scheduled archive blocks the run. A missing symbol inside a valid archive is reported and halts that session's strategy fills while preserving the last observed mark for that holding. [NSE archives and reports](https://www.nseindia.in/all-reports/)
- **Calendar.** The default calendar covers regular NSE sessions in 2026, including the January 15 closure. The study uses inclusive exchange-local dates. For other dates or special sessions, provide `--calendar` with the local NSE calendar JSON defined in the live bot guide. The official archive dates confirm coverage for the study's scheduled sessions. They do not establish that every exceptional or special session was included. [NSE 2026 holidays](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) · [January 15 amendment](https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf)
- **Reports.** A new output directory receives `report.json`, `windows.csv`, `daily_equity.csv`, `trades.csv`, `symbols.csv` and `regimes.csv`. JSON contains input hashes, parameters, package hash, Git revision, dependency versions and audits. Every CSV row carries the dataset fingerprint and data mode. Blank CSV fields and JSON `null` represent undefined metrics. Raw archives stay local.

## Causal replay and benchmarks

Each walk-forward evaluation starts at ₹100,000 with flat inventory and advances chronologically. Prior bars provide warmup with the live runtime's 180-calendar-day history limit. The final holdout follows the walk-forward blocks and supplies no data for parameter selection. There is no fitting or optimization in this strategy study. The linked walk-forward return compounds daily segment returns after resetting the account per window, so it describes repeated out-of-sample deployments with fresh inventory.

The existing scanner sees completed prior sessions only. The lookahead audit reruns a truncated copy of each baseline evaluation, with later bars absent, and compares the earlier decisions, equity and trades. The signal model assumes historical dates and values were available as represented by the final exchanges files. It lacks as-published revision or publication-latency histories.

The daily model uses the observed open for opening gaps. Intraday buys require limit penetration after modeled slippage. Stops take priority when both stop and target appear in the same daily bar. A same-session entry can suffer a stop and cannot earn an inferred same-session target. The model values and risk-checks the account at the open, at modeled fill events and at the close. Daily candles cannot determine event order, intraday peak drawdown, queue position, fresh quote coverage, venue liquidity or whether a stop traded after a price-band lock.

Buy-and-hold allocates equally across the same symbols at the evaluation's first observed open, buys whole shares, holds unused cash and never rebalances. A missing first-session bar leaves that sleeve uninvested. The cash comparator earns zero. Holdings use observed closing marks and estimated delivery exit fees. There is no assumed end-of-window market execution. Open holdings stay in ending equity and are excluded from closed-trade expectancy and profit factor.

## Statistics, costs and stress

| Measure | Assumption |
| --- | --- |
| Drawdown | Largest loss from prior peak NAV, including starting cash |
| Sharpe | Mean daily return divided by sample standard deviation, annualized with √252 and a zero cash rate |
| Sortino | Mean daily return over the root mean square of `min(return, 0)` across all days, annualized with √252 |
| Expectancy and profit factor | Average closed net P&L in INR and gross winning net P&L divided by absolute gross losing net P&L |
| Market regime | Lagged equal-weight 20-session price trend with ±2% thresholds and 20% annualized volatility threshold. A regime return compounds its sampled days, which can be non-contiguous |
| Monte Carlo | Seeded circular five-trade blocks sampled from observed closed-trade net P&L divided by entry portfolio equity. A separate permutation tests order sensitivity without replacement |
| Risk of ruin | Share of 5,000 bootstrap paths crossing 50% of starting equity during 100 trades. Fewer than 20 observed closed trades suppress the estimate |

The baseline uses the runtime's delivery fee model and 5 bps adverse price allowance, plus size-dependent impact from observed trailing volume and volatility. The fixed cost sensitivity grid uses 2 bps and 0.75× fees, 10 bps and 1.25× fees, and 20 bps and 1.50× fees. Each scenario reruns fills and sizing from the start. These are transaction-cost assumptions and do not represent broker contract notes. The stress model compounds trade-level returns and does not recreate concurrent positions, live liquidity, settlement, regime transitions or future shocks. A zero simulated breach count gives no guarantee about tail risk.

## Bias and operational risk audits

The symbol list can contain survivorship bias. The source archive can include historical listings outside the study, but the current sampler does not reconstruct dated universe membership, delisted securities or renames. Selecting familiar stocks can affect results even without tuning the strategy. Benchmark comparisons apply only to these selected symbols. These results are descriptive and do not establish a prospective edge.

The native prices are unadjusted. The audit flags ISIN changes, differences between observed prior close and the exchange reference, and absolute opening gaps of at least 20%. A clean audit does not rule out splits, dividends, rights, delistings or other corporate actions. The study does not reconcile those events. Treat the strategy and benchmark as price-only scenarios, especially across flagged sessions.

`audit-live` uses explicitly labeled offline fixtures against the actual live runtime and SQLite store. It checks that a stop survives a stale symbol or outage, executes on a later fresh recovery quote at a worse price when applicable, and is neither dropped nor duplicated after reopening the account. It also checks a below-stop opening quote. The check does not measure Dhan outage frequency or reconstruct transactions during downtime. Historical opening gap stops and ambiguous intraday stop-first exits are reported separately from these fixtures.
