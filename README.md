<div align="center">

<a href="#-rapid-deployment--cli"><picture><source media="(max-width: 640px)" srcset=".github/assets/banner-mobile.svg"><img src=".github/assets/banner.svg" width="100%" alt="AlphaCouncil: a backtesting lab for Indian stock ideas, with trading costs and strict risk rules"></picture></a>

<a href="#-rapid-deployment--cli"><img src=".github/assets/btn-install.svg" width="160" alt="Install"></a>
<a href="#how-it-works"><img src=".github/assets/btn-how.svg" width="160" alt="How it works"></a>
<a href="#status-and-limitations"><img src=".github/assets/btn-limits.svg" width="160" alt="Limitations"></a>

A Python lab for testing trading ideas on Indian stocks (NSE and BSE).<br>
Signals can only suggest a trade. Fixed rules decide the size, can refuse it, and charge every cost.

<a href="https://github.com/vedumeena01/alpha-council/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/vedumeena01/alpha-council/ci.yml?branch=main&style=flat-square&label=CI&labelColor=161F2D" height="24" alt="CI status"></a> <img src="https://img.shields.io/badge/Python%203.10%2B-161F2D?style=flat-square&logo=python&logoColor=DCE9F7" height="24" alt="Python 3.10+"> <img src="https://img.shields.io/badge/NumPy-161F2D?style=flat-square&logo=numpy&logoColor=DCE9F7" height="24" alt="NumPy"> <img src="https://img.shields.io/badge/Pydantic-161F2D?style=flat-square&logo=pydantic&logoColor=DCE9F7" height="24" alt="Pydantic"> <img src="https://img.shields.io/badge/Ruff-161F2D?style=flat-square&logo=ruff&logoColor=DCE9F7" height="24" alt="Ruff">

</div>

<div align="center">

<img src=".github/assets/numbers-1.svg" width="410" alt="143 tests passing on Python 3.10 to 3.13, covering 83% of the code">

</div>

> [!IMPORTANT]
> This is a research prototype, not investment advice, and it has not shown a profitable edge. See [Status and limitations](#status-and-limitations).

## The paper-trading engine

The newest part of the project. It reads NSE prices from DhanHQ, scans stocks for demand zones, scores each zone, applies risk limits, places **virtual** limit orders and manages every exit. A read-only dashboard shows each step and the reason for each decision. No real order can be sent.

| Step | What happens | Code |
| --- | --- | --- |
| Prices | DhanHQ V2 WebSocket ticks. Stale, repeated and out-of-order ticks are rejected. | [`data/dhan.py`](alphacouncil/data/dhan.py) |
| History | Completed daily candles, checked for gaps, splits and missing sessions. | [`live/runtime.py`](alphacouncil/live/runtime.py) |
| Scan and score | Each demand zone gets a score out of 7. An entry needs 6.5. A rising sector adds 2. | [`execution/entry_rules.py`](alphacouncil/execution/entry_rules.py) |
| Risk check | At most 20% in one stock, 30% in one sector and 3% total open risk. | [`risk/pre_trade.py`](alphacouncil/risk/pre_trade.py) |
| Paper order | Virtual limit order, filled against real prices with slippage and Indian charges. | [`live/ledger.py`](alphacouncil/live/ledger.py) |
| Exit | Stop, target or trailing stop. Entries halt at a 2% daily or 6% monthly drawdown. | [`risk/kill_switch.py`](alphacouncil/risk/kill_switch.py) |

The score measures how well a zone matches the rules. It is not a forecast probability.

### Results on real past prices

The engine replayed real daily prices of 10 large NSE stocks, starting with ₹1,00,000. Charges and slippage are included. The rules were not adjusted to improve the result.

| 7 January 2025 to 20 November 2026 (464 sessions) | |
| --- | ---: |
| Final account value | ₹93,483 (−6.5%) |
| Equal buy and hold of the same stocks, before charges | +5.8% |
| Closed trades | 60 |
| Trades with a profit | 11 (18%) |
| Profit factor | 0.66 |
| Largest drawdown | 12.9% |

The engine sized, limited and exited every trade by its rules. The rules themselves lost money and did worse than holding the stocks, so they still need research. The path of prices inside a day is not known, so the replay assumes the unfavourable extreme came first. Dividends are not modelled. A separate study in [PR 3](https://github.com/vedumeena01/alpha-council/pull/3) also found no profit.

```bash
python -m alphacouncil.live replay --config config/recorded-demo.json --data alphacouncil/data/real_cache --db full.sqlite3 --sessions 464 --seconds 0
```

### Run the engine on Windows

Install with `pip install -e ".[dev,dhan]"`. Node.js is needed once to build the dashboard.

```powershell
# Recorded market: real past prices on a simulated clock. No account needed.
.\scripts\launch_paper_terminal.ps1 -Mode Recorded

# Real market with virtual orders. Asks for a Dhan token without showing or saving it.
.\scripts\launch_paper_terminal.ps1 -Mode RealMarket
```

The engine has not yet run on a live Dhan token. Setup, session rules and known limits are in the [live paper bot guide](docs/V2_LIVE_PAPER_BOT.md). Replay and recovery are in the [paper backend guide](docs/V2_PAPER_MARKET_DATA.md).

The sections below describe the earlier research lab. The engine does not use its backtester, sentiment or meta-labeling code.

## How it works

<div align="center">

<a href="#how-it-works"><picture><source media="(max-width: 640px)" srcset=".github/assets/flow-mobile.svg"><img src=".github/assets/flow.svg" width="100%" alt="A signal is found on a finished bar, checked against risk limits, sized, executed at the next open, then charged with taxes, fees and price impact"></picture></a>

</div>

Three parts, each with one job:

- **Signals** look for setups such as liquidity sweeps and supply or demand zones, plus a news score. They only propose trades.
- **Risk rules** are plain code with the final say. They cap one stock at 20% of equity, stop new trades after a 2% drop from the day's peak, freeze the strategy after a 6% monthly loss, and block trades around earnings.
- **Execution** enters at the next day's open, attaches a stop order, and charges taxes, fees and price impact.

> **One-way valve:** a model can suggest a trade or shrink it. It can never raise a limit, grow a position past its cap or switch off a safety rule.

## Every rupee of cost

Ignoring costs is the easiest way to fool yourself in a backtest. This is what one sample trade of about ₹20 lakh pays in the demo:

<div align="center">

<img src=".github/assets/terminal.svg" width="760" alt="Terminal recording of the demo: taxes, brokerage, exchange fees, stamp duty, GST and price impact add up to ₹5,037.79, or 25.2 basis points">

</div>

## The maths

<details>
<summary><b>Meta-labeling and the triple barrier</b></summary>
<br>

AlphaCouncil decouples **side identification** (Long/Short) from **sizing estimation** using Advances in Financial Machine Learning (AFML) principles:
1. **Primary Model ($M_1$):** Determines direction $y_{M_1} \in \{-1, +1\}$.
2. **Triple Barrier Labeling:** Sets Upper Profit Barrier ($r_u = 2.0 \cdot \sigma_{\text{ATR}}$), Lower Stop Barrier ($r_l = 1.0 \cdot \sigma_{\text{ATR}}$), and Vertical Time Barrier ($T = \max(3, \lceil t_{1/2} \rceil)$).
3. **Meta-Model ($M_2$):** Predicts whether the trade hits the profit barrier before the stop or time barrier:
   $$y^* = \begin{cases} 1 & \text{if trade hits upper profit barrier} \\ 0 & \text{otherwise} \end{cases}$$
4. **Position Sizing Scalar:**
   $$\alpha_{\text{scale}} = P(y^* = 1 \mid X)$$
   Trades with low conviction are scaled down or filtered out.

</details>

<details>
<summary><b>How long to hold: Ornstein-Uhlenbeck half-life</b></summary>
<br>

Asset return spreads and mean-reverting indicators are fitted to a continuous-time Ornstein-Uhlenbeck process:
$$dx_t = \lambda (\mu - x_t)dt + \sigma dW_t$$

The parameter $\lambda$ is estimated via discrete AR(1) OLS regression:
$$x_t = a + b \cdot x_{t-1} + \epsilon_t \implies \lambda = -\frac{\ln(b)}{\Delta t}$$

The **Mean-Reversion Half-Life** is computed analytically:
$$t_{1/2} = \frac{\ln(2)}{\lambda}$$

AlphaCouncil dynamically assigns the trade's **Vertical Expiry Barrier** to $\max(3, \lceil t_{1/2} \rceil)$, preventing capital from being trapped in non-performing stagnant consolidations.

</details>

<details>
<summary><b>Price impact: the square-root model</b></summary>
<br>

Realistic market impact is modeled using the Almgren-Chriss institutional formulation:
$$\Delta P_{\text{impact}} = \gamma \cdot \sigma_{\text{daily}} \cdot \sqrt{\frac{Q}{\text{ADV}}}$$

Where:
- $\gamma = 0.314$ (empirical cross-sectional constant calibrated for NSE Large & Mid-Cap equity book depth)
- $\sigma_{\text{daily}}$ is the 20-day annualized realized volatility normalized to daily scale
- $Q$ is the order quantity (shares)
- $\text{ADV}$ is the 20-day Average Daily Volume

</details>

<details>
<summary><b>Taxes and fees since 1 October 2024</b></summary>
<br>

AlphaCouncil computes statutory transaction friction according to exchange and SEBI tariff schedules (Oct 1, 2024 circular):

| Charge Type | Rate / Specification | Applicable Leg |
| :--- | :--- | :--- |
| **STT (Securities Transaction Tax)** | 0.10% (Delivery) / 0.025% (Intraday) | Both Buy & Sell (Delivery) |
| **Brokerage** | Flat ₹20.00 or 0.05% (whichever is lower) | Per Executed Order |
| **Exchange Transaction Fee (NSE)** | 0.00297% (Direct passthrough) | Turn-around turnover |
| **SEBI Turnover Fee** | ₹10 per crore (0.0001%) | Turn-around turnover |
| **Stamp Duty** | 0.015% (₹1500 per crore) | Buy Leg Only |
| **GST (Goods & Services Tax)** | 18.0% | On (Brokerage + Exchange Fees + SEBI Fees) |

</details>

## 🚀 Rapid Deployment & CLI

For V2 paper replay, SQLite recovery and read-only Dhan market data, see the [paper backend guide](docs/V2_PAPER_MARKET_DATA.md).
For the autonomous real-market paper bot and its dashboard contract, see the [live paper bot guide](docs/V2_LIVE_PAPER_BOT.md).

### 1. Installation

```bash
git clone https://github.com/vedumeena01/alpha-council.git
cd alpha-council

python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

pip install -e .[dev]
```

### 2. Run the tests

```bash
pytest -v
```

### 3. Run the terminal demo

```bash
python -m alphacouncil.cli.demo
```

The demo builds a synthetic market, finds a trade, sizes it, prices every cost and compares seven versions of the system.

## Find your way around the code

<details>
<summary><b>Which file does what</b></summary>
<br>

| Subsystem | Source Code File | What it does |
| :--- | :--- | :--- |
| **Alpha: Microstructure** | [`alphacouncil/alpha/sweep_detector.py`](alphacouncil/alpha/sweep_detector.py) | Hypothesis $H_1$: Structural sell-side sweep, gap-down filter, strict $t+1$ execution |
| **Alpha: Labeling** | [`alphacouncil/alpha/triple_barrier.py`](alphacouncil/alpha/triple_barrier.py) | López de Prado Triple Barrier Method + Ornstein-Uhlenbeck half-life ($t_{1/2} = \frac{-\ln 2}{\ln(1+\beta)}$) |
| **Alpha: NLP** | [`alphacouncil/alpha/sentiment_nlp.py`](alphacouncil/alpha/sentiment_nlp.py) | Hypothesis $H_2$: Keyword-based sentiment (a stand-in for FinBERT) & binomial lookahead contamination test |
| **Risk: Pre-Trade** | [`alphacouncil/risk/pre_trade.py`](alphacouncil/risk/pre_trade.py) | NautilusTrader-style fail-closed gates, rate limiter (10 ops/s), 20% single-stock notional cap |
| **Risk: Sizing Engine** | [`alphacouncil/risk/sizing.py`](alphacouncil/risk/sizing.py) | Volatility targeting + BSS-calibrated 1/4 Kelly fraction with exact share units |
| **Risk: Meta-Labeling** | [`alphacouncil/risk/meta_labeler.py`](alphacouncil/risk/meta_labeler.py) | One-way sizing scalar $\alpha_{\text{scale}} \in [0.0, 1.0]$, SEBI LODR 29 earnings blackout |
| **Risk: Kill Switch** | [`alphacouncil/risk/kill_switch.py`](alphacouncil/risk/kill_switch.py) | 2.0% intraday peak-HWM halt, 6.0% monthly committee freeze, audit-trailed unfreeze |
| **Risk: Circuit Bands** | [`alphacouncil/risk/circuits.py`](alphacouncil/risk/circuits.py) | Upper circuit exhaustion filter & Lower circuit zero-liquidity emergency liquidation |
| **Execution: Friction** | [`alphacouncil/execution/friction.py`](alphacouncil/execution/friction.py) | SEBI Oct 1 2024 True-to-label tariffs + Almgren-Chriss square-root impact ($\gamma=0.314$) |
| **Execution: OMS** | [`alphacouncil/execution/oms.py`](alphacouncil/execution/oms.py) | Idempotent OMS, concurrent broker-side GTT/SL-M orders, 1-sec partial fill sync |
| **Backtesting Engine** | [`alphacouncil/backtest/engine.py`](alphacouncil/backtest/engine.py) | Session-by-session purged walk-forward simulator with point-in-time statutory fees |
| **Ablation Suite** | [`alphacouncil/backtest/ablation.py`](alphacouncil/backtest/ablation.py) | 7-model orthogonal ablation runner isolating alpha from sizing and risk |
| **Metrics & DSR** | [`alphacouncil/backtest/metrics.py`](alphacouncil/backtest/metrics.py) | López de Prado Deflated Sharpe Ratio (DSR) penalizing $N_{\text{trials}}=150$ |
| **Interactive TUI** | [`alphacouncil/run_council.py`](alphacouncil/run_council.py) | Terminal demo of the whole pipeline |
| **Audit Report** | [`CODE_REVIEW_REPORT.md`](CODE_REVIEW_REPORT.md) | Internal Architecture Verification Notes & Checklist |

</details>

<details>
<summary><b>Project layout</b></summary>
<br>

```
alphacouncil/
├── alpha/         signals: sweeps, zones, triple barrier, sentiment
├── risk/          pre-trade checks, sizing, meta-labeler, kill switch, circuits
├── execution/     costs, order management, broker adapter, paper trading
├── data/          price data, earnings calendar
├── backtest/      walk-forward engine, ablation, metrics
├── ui/, cli/      terminal dashboard and demo
└── run_council.py the whole pipeline
tests/             143 tests
test_results/      reports from each experiment
training/          study notes behind the zone rules
```

</details>

You can also press <kbd>.</kbd> on this page to open the code in a browser editor, or read it in one file: [CONSOLIDATED_CODEBASE.md](CONSOLIDATED_CODEBASE.md).

## Status and limitations

- **The paper engine lost money on real past prices.** ₹1,00,000 became ₹93,483 over 464 sessions. See [the results](#results-on-real-past-prices).
- **No proven edge in the research lab.** On two years of daily data for 10 NSE stocks, the full system lost money after costs (Sharpe −1.26 over 61 trades), and also before costs. The [real data report](test_results/REAL_NSE_DATA_ANALYSIS_REPORT.md) has every number.
- **The demo and tests use synthetic prices.** Good results there only show that the machinery works.
- **Sentiment is a stand-in.** The code scores a short list of keywords. FinBERT is not connected yet.
- **Position sizing needs history.** The Kelly fraction is used only after enough closed trades to calibrate it.

[SYSTEM_CONS_AND_LIMITATIONS.md](SYSTEM_CONS_AND_LIMITATIONS.md) goes through the failure modes in detail.

## Reports

- [Technical whitepaper](TRADING_AI_PROPOSAL_REPORT.md)
- [Architecture and strategy deck](PITCH_DECK.md)
- [Internal review notes](CODE_REVIEW_REPORT.md)
- [Experiment results](test_results/README.md)

## References

1. **López de Prado, Marcos.** (2018). *Advances in Financial Machine Learning*. John Wiley & Sons. (Meta-labeling, Triple Barrier Method, Deflated Sharpe Ratio).
2. **Chan, Ernest P.** (2013). *Algorithmic Trading: Winning Strategies and Their Rationale*. John Wiley & Sons. (Ornstein-Uhlenbeck Mean-Reversion & Half-Life modeling).
3. **Almgren, Robert, and Chriss, Neil.** (2000). *Optimal execution of portfolio transactions*. Journal of Risk, 3(2), 5-40. (Square-root market impact & transaction costs).
4. **Securities and Exchange Board of India (SEBI).** (October 1, 2024). *Circular on True to Label Charges in Capital Market Infrastructure*.

## License

Released under the [Apache License 2.0](LICENSE).

<div align="center">

<a href="https://github.com/vedumeena01"><img src=".github/assets/footer.svg" width="100%" alt="More projects by Vedprakash Meena"></a>

Built by [Vedprakash Meena](https://github.com/vedumeena01) &nbsp;·&nbsp; [Portfolio](https://vedumeena01.github.io) &nbsp;·&nbsp; [LinkedIn](https://linkedin.com/in/vedprakash-meena-58a427309)

</div>
