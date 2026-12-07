# Intraday backtest results (Alpaca SIP 5-minute bars, 2016-01-04 → 2026-12-04)

Run with `goldbot/intraday.py`. Fills: signal on a bar's close → next bar's open; stops at the worse
of stop and open; flat at 15:50 ET. Size targets 2% daily vol, max 1x (no leverage).
"bps" = cost per side (spread + slippage). Alpaca has no commission.

| Model | Symbol | Cost/side | CAGR | Sharpe | Max DD |
|---|---|---|---|---|---|
| Noise-area breakout (paper rules) | GLD | 2 bp | −8.1% | −1.67 | −56% |
| Noise-area, random direction (benchmark) | GLD | 2 bp | −10.4% | −2.04 | −69% |
| Noise-area | GLD | 0 bp | +0.5% | 0.14 | −14% |
| Opening-range breakout (5-min) | GLD | 2 bp | −7.6% | −1.41 | −60% |
| Noise-area breakout | GDX | 5 bp | −11.9% | −1.14 | −74% |
| Noise-area breakout | GDX | 2 bp | −0.3% | 0.03 | −36% |
| Noise-area breakout | GDX | 1 bp | +4.0% | 0.43 | −22% |
| Noise-area breakout | GDX | 0 bp | +8.3% | 0.83 | −16% |
| Opening-range breakout | GDX | 5 bp | −21.2% | −1.37 | −94% |
| Late-day momentum (filtered) | GLD | 2 bp | −2.1% | −2.23 | — |
| Late-day momentum (filtered) | GDX | 5 bp | −6.3% | −1.65 | — |

GDX noise-area at 1 bp by period: 2016–2020 +11.2%/yr, 2021–2023 −4.5%/yr, 2024–2026 +1.8%/yr.

**Conclusion:** no intraday model tested here clears the pass criteria (positive after realistic costs
in both halves of the sample). GLD has essentially no intraday edge even before costs. GDX noise-area has
a gross edge that realistic costs (~1.5–2 bp/side at a ~$35 share price) mostly consume.

## Round 2: other strategies (pre-declared rules, every variant reported)

Cost 2 bp/side. "16–20" / "21–26" = Sharpe ratio in each half of the sample.

| Strategy | Symbol | CAGR | Sharpe | Max DD | 16–20 | 21–26 |
|---|---|---|---|---|---|---|
| Gap fade (gap > 80th pct), exit 10:30 or gap fill | GLD | −3.6% | −1.09 | −33% | −1.02 | −1.14 |
| Gap fade, exit 15:50 or gap fill | GLD | −2.7% | −0.49 | −36% | −0.32 | −0.61 |
| VWAP reversion (\|z\| > 1.5, exit at VWAP) | GLD | −3.9% | −1.02 | −32% | −1.09 | −0.98 |
| Gap fade, exit 10:30 | GDX | −2.0% | −0.19 | −30% | 0.05 | −0.41 |
| VWAP reversion | GDX | −3.8% | −0.41 | −36% | −0.67 | −0.15 |
| Pairs: fade GDX vs GLD (\|z\| > 2) | GDX/GLD | −7.2% | −2.07 | −52% | −2.40 | −1.78 |
| Buy open, sell close (reference) | GLD | −11.3% | −1.14 | −76% | | |
| **Overnight hold**: buy 15:50, sell 9:35 next day | GLD | +2.9% | 0.28 | −29% | +3.1%/yr | +2.6%/yr |
| **Overnight hold**: buy 15:50, sell 9:35 next day | GDX | +9.6% | 0.49 | −44% | +17.1%/yr | +3.7%/yr |

The overnight GDX number using the official 9:30 opening print is higher (+11–13%/yr) but partly a data
artefact; selling at 9:35 or later, which a bot can actually do, gives +7–10%/yr, and most of that
came in 2016–2020.

## Round 3: level-based methods (box method, pivots, trend lines) — `goldbot/levels.py`

Risk 0.5% of equity per trade (stop distance), max 1x, max 2 trades/day, entries 9:45–15:00, flat 15:50.
Entry at the next bar's open; stop assumed hit first if stop and target are in the same bar.

| Strategy | Symbol | CAGR @2bp | Sharpe @2bp | Max DD @2bp | CAGR @0bp | Trades | Target hit |
|---|---|---|---|---|---|---|---|
| Box reversal (bounce off yesterday's low/high zone → box middle) | GLD | −10.2% | −2.68 | −69% | +1.7% | 3,508 | 31% |
| Box breakout (close beyond yesterday's high/low) | GLD | −5.2% | −1.34 | −46% | +0.6% | 1,626 | 12% |
| Pivot bounce (S1/R1 → pivot, stop S2/R2) | GLD | −5.9% | −1.91 | −50% | −0.8% | 1,586 | 35% |
| Trend-line break (5-min swing lines) | GLD | −13.4% | −3.16 | −80% | +2.1% | 4,514 | 22% |
| Box reversal | GDX | −7.4% | −0.91 | −64% | +2.3% | 3,787 | 32% |
| Box breakout | GDX | −4.4% | −0.57 | −44% | +0.4% | 1,782 | 9% |
| Pivot bounce | GDX | −1.8% | −0.40 | −28% | +1.0% | 1,653 | 35% |
| Trend-line break | GDX | −14.0% | −1.72 | −84% | −2.3% | 3,970 | 20% |

None is profitable after realistic costs in either half of the sample. Before costs the best (GLD
trend-line, GDX box reversal) earn ~2%/yr, less than the ~3–5%/yr the trade count costs at 2 bp/side.

## Round 4: switching markets

### Multi-market trend (daily, dividend-adjusted Yahoo data, 2007–2026, 5 bp/side)
| Strategy | CAGR | Sharpe | Max DD |
|---|---|---|---|
| 9-ETF trend (SPY QQQ IWM EFA EEM TLT IEF GLD DBC), 12% vol target, max 2x | +7.0% | 0.62 | −26% |
| Trend bot on QQQ only (15% vol target) | +9.1% | 0.73 | −27% |
| Trend bot on SPY only (15% vol target) | +7.1% | 0.68 | −20% |
| Hold SPY | +10.7% | 0.61 | −55% |
| 60/40 SPY/IEF | +8.2% | 0.76 | −31% |

### Day trading SPY / QQQ (Alpaca SIP 5-min bars, 2016-01 → 2026-12)
| Strategy | CAGR | Sharpe | Max DD | 2016–20 | 2021–26 |
|---|---|---|---|---|---|
| **QQQ noise-area, 1 bp/side, max 1x** | **+8.3%** | **1.06** | **−9.3%** | +6.5%/yr | +9.7%/yr |
| QQQ noise-area, 0.5 bp/side | +10.8% | 1.35 | −7.4% | | |
| QQQ noise-area, 1.5 bp/side | +5.9% | 0.77 | −11.7% | | |
| QQQ noise-area, 2 bp/side | +3.6% | 0.49 | −14.1% | | |
| QQQ noise-area, 1 bp, max 2x | +12.2% | 1.03 | −17.5% | | |
| QQQ noise-area, RANDOM direction (20 seeds) | | mean 0.23, max 0.60 | | | |
| QQQ opening-range breakout, 1 bp | +1.4% | 0.19 | −18.5% | | |
| SPY noise-area, 1 bp, max 1x | +2.0% | 0.36 | −12.5% | +0.3%/yr | +3.4%/yr |
| SPY / QQQ pivot bounce, box reversal, 1 bp | negative | | | | |

QQQ noise-area @1 bp by year: 2016 −4.2%, 2017 +5.3%, 2018 +19.3%, 2019 +0.6%, 2020 +7.3%, 2021 +7.3%,
2022 +11.6%, 2023 +15.0%, 2024 +6.6%, 2025 +2.9%, 2026 +10.6%. Long days and short days both contributed.
Robust to lookback (7/14/30/60 days: Sharpe 0.99/1.06/0.86/1.15) and to dropping the VWAP stop (1.09).
2025–2026 are after the paper's sample (ends 2024), so they are genuinely out-of-sample.
QQQ's spread is ~0.2 bp at a ~$500+ price, so 1 bp/side is a conservative cost assumption.

## Round 5 (Dec 2026): more markets, "must trade every day", trending stocks

Noise-area model, 1 bp cost, 2016-2026 (2022+ in brackets). Forced = if no trade by
11:00/12:00/14:00, enter in the day's direction (above VWAP long, below short).

| Market | Normal | Forced (range of the 3 times) |
|---|---|---|
| QQQ | +8.3% (+10.2%) | +5.2..+6.9% (+4.2..+7.3%) |
| XLK | +4.3% (+8.0%) | -0.4..+2.8% (+0.3..+4.9%) |
| SMH | +3.3% (+7.1%) | +2.9..+3.2% (+4.8..+7.3%) |
| SPY | +2.0% (+2.7%) | -0.8..-0.2% |
| IWM, DIA, XLF, XLE, XLV, TLT | -4% to -6%/yr | worse |

Forcing a trade lowers returns in every market; it only stays profitable on tech.
SMH forced at 11:00 is the live "trades every day" bot (25% of equity).

Stocks in play (opening-range breakout on the 5 highest relative-volume stocks of 48 large
caps, 2022-2026, 5-min bars): -40% to -70% per year in every variant (win rate 9-29%).
With 5-minute bars and mega caps only, this does not reproduce the published results
(which use 1-minute bars and thousands of smaller stocks). Not used.

Candlestick patterns (hammer, shooting star, engulfing) on QQQ/SPY 5-min bars: average
move after the pattern -2 to +1 hundredths of a percent, below the ~2 hundredths cost of a
round trip, and the sign flips between periods. Not used.
