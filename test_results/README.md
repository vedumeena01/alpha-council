> **Historical research notes.** These reports cover older modules that the current engine does not use, and many use generated prices.
> A pass rate here counts software tests, not profitable trades. Current results are in the main README. The Dhan adapter report describes code that was removed.

# 🏛️ AlphaCouncil: Episode Test Results & Comparison Matrix
> **Master Registry:** Automated empirical test results tracking each episode of *Trading in the Zone*.  
> **Purpose:** Compare test coverage, validation accuracy, and rule verification across the training curriculum.

---

## 📈 Episode Comparison Matrix

| Ep # | Episode Title | Tests Count | Pass Rate | Test Latency | Tested Algorithms & Principles | Detailed Report |
| :---: | :--- | :---: | :---: | :---: | :--- | :---: |
| **01** | Best Charting Software & Candlestick Anatomy | 2 | **100%** (2/2) | 0.14s | 375m NSE Session Partition (75m, 125m), Wickless Candles ($O=L, O=H$) | [`EPISODE_01_TEST_RESULTS.md`](EPISODE_01_TEST_RESULTS.md) |
| **02** | Why Does Stock Price Go Up and Down? | 1 | **100%** (1/1) | 0.15s | 50% Body-to-Range Rule, Green/Red Exciting vs. Base Candle Classification | [`EPISODE_02_TEST_RESULTS.md`](EPISODE_02_TEST_RESULTS.md) |
| **03** | Demand & Supply Zone Marking & Freshness | 4 | **100%** (4/4) | 0.14s | Proximal/Distal Line Placement, 4 Patterns (DBR, RBR, RBD, DBD), Fresh vs. Tested, CMP Navigation | [`EPISODE_03_TEST_RESULTS.md`](EPISODE_03_TEST_RESULTS.md) |
| **04** | Entry, Stoploss, Target & Exceptional Marking | 6 | **100%** (6/6) | 0.14s | Proximal Invariance, Reversal 3-Wick Rule, Continuous Leg-in Exclusion, Speeding Bus SL Buffer, 2:1 Target | [`EPISODE_04_TEST_RESULTS.md`](EPISODE_04_TEST_RESULTS.md) |
| **05** | Trading Psychology, Wick-to-Wick & Anti-News Engine | 5 | **100%** (5/5) | 0.14s | Base Candle Count Scorer (1-3 vs 4-5+), Wick-to-Wick Marking, Direct Reversals (0 Base), Timeframe Hierarchy (Monthly 4.0x), News Trap Contrarian Filter | [`EPISODE_05_TEST_RESULTS.md`](EPISODE_05_TEST_RESULTS.md) |
| **06** | Price Action Behind Candles (Closing, Gap-Base, Garbage) | 6 | **100%** (6/6) | 0.15s | The Closing Concept (Proven vs. Unproven), Gap+Base Exciting Equation, LOTL Stacking, Garbage Area Filter, Origin Pivot Isolation | [`EPISODE_06_TEST_RESULTS.md`](EPISODE_06_TEST_RESULTS.md) |
| **07** | Multiple Time Frame Analysis (MTFA, 50 SMA Clock, Boundary Rule) | 5 | **100%** (5/5) | 0.23s | 50 SMA Clock Method (7th Candle Rule), 5 Curve Sections, Curve vs. Trend Matrix, The Boundary Rule, ATH Shorting Prohibition | [`EPISODE_07_TEST_RESULTS.md`](EPISODE_07_TEST_RESULTS.md) |
| **08** | Trade Score, Mahabharata Alignment & Dynamic Target | 5 | **100%** (5/5) | 0.38s | Trade Score (Max 7/7), 4 Characters (Krishna, Bhishma, Arjuna, Duryodhana), Opposing ITF Target Rule, Best Setup Gold Standard | [`EPISODE_08_TEST_RESULTS.md`](EPISODE_08_TEST_RESULTS.md) |
| **09** | Trading Style, Authentic Zones & The Rejection Mindset | 5 | **100%** (5/5) | 0.25s | Entry Types (Set & Forget vs. Type 2 In-Zone), Zone Authenticity & Retest Vulnerability, Rupee-Risk Equality, Mandatory 100-Trade Rule, Rejection Mindset Audit | [`EPISODE_09_TEST_RESULTS.md`](EPISODE_09_TEST_RESULTS.md) |
| **10** | Risk Management, Position Sizing & Anti-Tamper Discipline | 5 | **100%** (5/5) | 0.28s | Exact Position Sizing ($Qty = \lfloor RPT / |Entry - SL| \rfloor$), Monetary Risk Invariance, Anti-Tamper Guards (Widening, Averaging, Chasing), 10 Trades/Month Cap, 40-Mistake Elimination, Excel Growth Model, HTF Overpowering | [`EPISODE_10_TEST_RESULTS.md`](EPISODE_10_TEST_RESULTS.md) |
| **11** | When to be Aggressive vs. Conservative (Execution Stances) | 5 | **100%** (5/5) | 0.28s | Aggressive vs. Conservative Stance Selector, The Matching Timeframe Principle, The Steamroller Effect, Proven Achievement Rule, Anchoring SL to Shri Krishna, TVS Motor Regime Inversion, Dynamic 20 EMA Interaction | [`EPISODE_11_TEST_RESULTS.md`](EPISODE_11_TEST_RESULTS.md) |
| **12** | Moving Averages & Correlation (SMA, EMA, Retail Crossover Traps & Extra Score) | 5 | **100%** (5/5) | 0.31s | SMA Equal Weighting vs. EMA Exponential Weighting, Lagging Indicator Mathematical Proof, Golden & Death Crossover Detectors, Retail Supply & Demand Traps Filter, Extra Trade Score (+1 Bonus Point) for 8/7, Dynamic MA Buffer Stop-Loss | [`EPISODE_12_TEST_RESULTS.md`](EPISODE_12_TEST_RESULTS.md) |
| **13** | Advanced Trend Analysis (Demand/Supply Violation & Algorithmic EMA 20 Footprint) | 5 | **100%** (5/5) | 0.30s | Advanced Trend Violation Matrix, Continuous Patterns Integration (DBD/RBR), Mandatory Candle Close Filter, EMA 20 Algorithmic Confluence (+1 Bonus), Phase 2 Volatility Squeeze Detection | [`EPISODE_13_TEST_RESULTS.md`](EPISODE_13_TEST_RESULTS.md) |
| **14** | Trading Against the Trend (Confirmation Entry & Macro Risk Compression) | 5 | **100%** (5/5) | 0.30s | 5-Step Confirmation Execution Blueprint, Elimination of Falling Knife Blind Trades, The 1-Supply-Zone Rule with HTF Backing, Extreme Risk Compression (up to 30x SL reduction), High RRR (3:1 to 20:1), All-Time Low (ATL) Long Prohibition | [`EPISODE_14_TEST_RESULTS.md`](EPISODE_14_TEST_RESULTS.md) |
| **15** | Revision Class & Master Top-Down Audit Engine (The "1% Club") | 5 | **100%** (5/5) | 0.39s | 2.5h Milestone Synthesis, The Half-Yearly Macro Supply Wall (The Macro Trap), Pristine Origin vs. Shallow Basing, 8:1 to 10:1+ RRR Target Expansion, 14-Point Master Top-Down Auditor | [`EPISODE_15_TEST_RESULTS.md`](EPISODE_15_TEST_RESULTS.md) |
| **16** | Sectoral Analysis & The Confluence Multiplier (+2 Supreme Add-on) | 6 | **100%** (6/6) | 0.38s | +2 Supreme Sector Support Trade Score, Missing Support Filter, Level 3 Triad Alignment (Rocket Move), >50% Heavyweight Concentration Rule, Sector Rotation ("Sectors Cannot Go to Zero"), Portfolio Construction (12-15 Stocks) | [`EPISODE_16_TEST_RESULTS.md`](EPISODE_16_TEST_RESULTS.md) |
| **17** | Candlestick Patterns and their Truth (The Absorption Law & +1 Booster) | 6 | **100%** (6/6) | 0.19s | 50/50 Coin-Toss Reality, The Whipsaw Trap, Institutional Absorption Law (Bearish in Demand Fails / Bear Trap), Rejection Law (Bullish in Supply Fails / Bull Trap), Structural Equivalence (Morning Star == DBR), +1 Post-Entry Confidence Booster | [`EPISODE_17_TEST_RESULTS.md`](EPISODE_17_TEST_RESULTS.md) |
| **18** | Gap Theory (Structural & Behavioral, 4 Applications, Disappearing & Window Gap) | 7 | **100%** (7/7) | 0.41s | Inside vs. Outside Gap, Novice vs. Pro Gap, App 1 (Novice in Zone, +1 Score), App 2 (Novice in Pro Gap, +2 Score), App 3 (Pro Out Confirm), App 4 (Master Setup), Window Gap (Elevated vs. Disciplined Base), Disappearing Gap & Myth Debunking | [`EPISODE_18_TEST_RESULTS.md`](EPISODE_18_TEST_RESULTS.md) |
| **19** | Market Traps & Truth Behind Conventional Patterns (LOTL, Bull/Bear Traps, H&S, Flags, RSI) | 7 | **100%** (7/7) | 0.42s | LOTL Stop-Loss Mandate, Balanced Middle Entry, 3+ Stacking Limit, Cross-Wave LOTL, Bull & Bear Trap Detectors, H&S / Double Bottom / Cup & Handle / Channel Truth, Overbought Uptrend Trap & RSI +1 Bonus | [`EPISODE_19_TEST_RESULTS.md`](EPISODE_19_TEST_RESULTS.md) |
| **20** | Putting It All Together (Dynamic Demand Trailing, 52W High Scanner & Grand Synthesis) | 7 | **100%** (7/7) | 0.41s | Weekly Demand-Anchored Dynamic Trailing, Confirmed Candle Close Exit, 52W High Approaching Shortcut, 30m Daily Stock Scanner, Price Alert Mandate ($PL + 2.0$), 7/7 Baseline Priority Rule & 15-Point Top-Down Synthesis | [`EPISODE_20_TEST_RESULTS.md`](EPISODE_20_TEST_RESULTS.md) |
| **Sim** | **Empirical Forward Paper Testing Engine (127-Trade Walk-Forward)** | **2** | **100%** (2/2) | **0.55s** | **Strict Pre-Trade Risk (30% Sector, 3% Open Risk, 2x Gap Stress), Pending Limit Pullback Execution, Zero Lookahead Bias, LODR 29 Earnings Liquidation, Dynamic Trailing Ratchet, Statutory Friction Drag** | [`FORWARD_PAPER_TESTING_REPORT.md`](FORWARD_PAPER_TESTING_REPORT.md) |
| **Total** | **All Episodes & Forward Simulation (Grand Curriculum Complete!)** | **104** | **100%** (104/104) | **1.50s** | **Full GTF Price Action, Risk, Execution Stances, Confirmation Reversal, 15-Point Master Revision, Sectoral, Candlestick Pattern Truth, Gap Theory, Market Traps, Dynamic Trailing, Scanner & Forward Paper Execution (`zone_engine.py` + `sector_engine.py` + `pattern_engine.py` + `gap_engine.py` + `trap_and_pattern_engine.py` + `scanner_and_trailing_engine.py` + `gtf_risk.py` + `paper_trader.py`)** | - |

---

## 🔬 System Health & Test Coverage Progress

```text
Modules: zone_engine.py + sector_engine.py + pattern_engine.py + gap_engine.py + trap_and_pattern_engine.py + scanner_and_trailing_engine.py + gtf_risk.py + paper_trader.py + dhan_adapter.py
Total Suite Tests: 140 (100% Passed)
Cumulative Zone, Sector, Pattern, Gap, Trap, Trailing & Forward Tests: 104 (100% Passed)
Risk & Execution Guardrail Tests: 36 (100% Passed)
Linter Status: Ruff 0 errors, 0 warnings
CI Status: GitHub Actions 100% Green (Python 3.10, 3.11, 3.12, 3.13)
```

---

## 🗂️ File Directory
- [`DEEP_DHAN_TESTING_FAILURE_REPORT.md`](DEEP_DHAN_TESTING_FAILURE_REPORT.md) - **DhanHQ Deep Integration Testing, Bug Hunting Loops 1 & 2, and Exhaustive Real-World Failure Mode Audit.**
- [`REAL_NSE_DATA_ANALYSIS_REPORT.md`](REAL_NSE_DATA_ANALYSIS_REPORT.md) - **Real NSE Market Data Empirical Audit & 2-Year Historical Validation across 10 liquid Indian equities (4,960 bars).**
- [`ablation_raw_seeds_5symbols.json`](ablation_raw_seeds_5symbols.json) - **Raw per-seed empirical records across 30 seeds for the 5-symbol 250-bar ablation suite (210 evaluations).**
- [`ablation_raw_seeds_25symbols.json`](ablation_raw_seeds_25symbols.json) - **Raw per-seed empirical records across 30 seeds for the 25-symbol 500-bar ablation suite (210 evaluations).**
- [`ablation_raw_seeds_5symbols_zerofriction.json`](ablation_raw_seeds_5symbols_zerofriction.json) - **Raw per-seed empirical records across 30 seeds for the 5-symbol 250-bar ablation suite with zero statutory transaction friction (210 evaluations).**
- [`ablation_raw_seeds_25symbols_zerofriction.json`](ablation_raw_seeds_25symbols_zerofriction.json) - **Raw per-seed empirical records across 30 seeds for the 25-symbol 500-bar ablation suite with zero statutory transaction friction (210 evaluations).**
- [`FORWARD_PAPER_TESTING_REPORT.md`](FORWARD_PAPER_TESTING_REPORT.md) - **Simulated Walk-Forward Paper Testing Audit Report (-7.06% Net PnL, 32.28% Win Rate, 1.66x Asymmetry, ₹62,506 Statutory Drag, ₹57,736 Gap Drag, SIM-D001 to SIM-D500 Day Index).**
- [`paper_trading_journal.json`](paper_trading_journal.json) - **Machine-readable trade journal with granular tick-by-tick logs for all 127 closed trades.**
- [`EPISODE_01_TEST_RESULTS.md`](EPISODE_01_TEST_RESULTS.md) - Session partitions & candle anatomy.
- [`EPISODE_02_TEST_RESULTS.md`](EPISODE_02_TEST_RESULTS.md) - 50% candle classification.
- [`EPISODE_03_TEST_RESULTS.md`](EPISODE_03_TEST_RESULTS.md) - Zone marking & freshness.
- [`EPISODE_04_TEST_RESULTS.md`](EPISODE_04_TEST_RESULTS.md) - Exceptional marking & buffers.
- [`EPISODE_05_TEST_RESULTS.md`](EPISODE_05_TEST_RESULTS.md) - Psychology & base candle scoring.
- [`EPISODE_06_TEST_RESULTS.md`](EPISODE_06_TEST_RESULTS.md) - Closing concept, LOTL & garbage areas.
- [`EPISODE_07_TEST_RESULTS.md`](EPISODE_07_TEST_RESULTS.md) - MTFA, 50 SMA clock & boundary rule.
- [`EPISODE_08_TEST_RESULTS.md`](EPISODE_08_TEST_RESULTS.md) - Trade score & Mahabharata characters.
- [`EPISODE_09_TEST_RESULTS.md`](EPISODE_09_TEST_RESULTS.md) - Trading styles, entry types & rejection mindset.
- [`EPISODE_10_TEST_RESULTS.md`](EPISODE_10_TEST_RESULTS.md) - Position sizing, capital protection & error elimination.
- [`EPISODE_11_TEST_RESULTS.md`](EPISODE_11_TEST_RESULTS.md) - Aggressive vs. conservative & matching timeframe.
- [`EPISODE_12_TEST_RESULTS.md`](EPISODE_12_TEST_RESULTS.md) - Moving averages, lagging proof & +1 bonus score.
- [`EPISODE_13_TEST_RESULTS.md`](EPISODE_13_TEST_RESULTS.md) - Advanced trend violation matrix & 20 EMA squeeze.
- [`EPISODE_14_TEST_RESULTS.md`](EPISODE_14_TEST_RESULTS.md) - Trading against trend, confirmation entry & risk compression.
- [`EPISODE_15_TEST_RESULTS.md`](EPISODE_15_TEST_RESULTS.md) - Milestone revision class & 14-point master top-down auditor.
- [`EPISODE_16_TEST_RESULTS.md`](EPISODE_16_TEST_RESULTS.md) - Sectoral analysis, +2 sector score & heavyweight concentration.
- [`EPISODE_17_TEST_RESULTS.md`](EPISODE_17_TEST_RESULTS.md) - Candlestick patterns truth, absorption law & +1 confidence booster.
- [`EPISODE_18_TEST_RESULTS.md`](EPISODE_18_TEST_RESULTS.md) - Gap theory, 4 core applications, disappearing gaps & window gap mechanics.
- [`EPISODE_19_TEST_RESULTS.md`](EPISODE_19_TEST_RESULTS.md) - Market traps, LOTL merging, conventional patterns truth & indicator reality check.
- [`EPISODE_20_TEST_RESULTS.md`](EPISODE_20_TEST_RESULTS.md) - Putting it all together, dynamic demand-anchored trailing, 52W high scanner & 15-point master top-down synthesis.
