# Crypto trend bot: backtest (BTC + ETH)

Daily bars from Yahoo (BTC from 2016, ETH from 2018-08). Signals at the daily close,
filled at the next day's open, 0.30% cost per trade (Alpaca charges 0.15-0.25%), 10%
rebalance band. Same `trend_filter` code the live bot uses.

## Variants (all reported, none hidden)

| BTC from 2016 | CAGR | Sharpe | Worst drop |
|---|---|---|---|
| Buy and hold | +52.8% | 0.98 | -83% |
| SMA 50, 25% vol target | +42.9% | 1.51 | -40% |
| SMA 100, 25% vol target | +37.1% | 1.32 | -27% |
| SMA 200, 25% vol target | +36.4% | 1.30 | -38% |
| **Average of 50/100/200 (live bot)** | **+39.5%** | **1.46** | **-30%** |

| ETH from 2018-08 | CAGR | Sharpe | Worst drop |
|---|---|---|---|
| Buy and hold | +15.8% | 0.59 | -80% |
| SMA 50 / 100 / 200, 25% vol | +26% / +20% / +24% | 1.06 / 0.84 / 0.98 | -29% / -37% / -30% |
| **Average of 50/100/200 (live bot)** | **+24.6%** | **1.06** | **-29%** |

**50/50 BTC + ETH since 2018-08 (live bot): +26.7%/yr, Sharpe 1.22, worst drop -29%**,
vs holding both: +22.9%/yr, Sharpe 0.65, worst drop -76%.

By period: up to 2020 +56%/yr, 2021 onward +16%/yr (the edge is smaller recently).
By year: 2022 -17% (holding: -66%), 2024 +35%, 2025 +5% (holding: -6%), 2026 +1% (holding: -51%).

The averaged version was chosen in advance rather than the best single window (SMA 50),
to avoid picking the luckiest backtest.

## Caveats
- Yahoo prices are a composite of exchanges; Alpaca fills can differ.
- The strategy is out of the market ~45% of the time and gives back gains in choppy,
  sideways markets. It protects against long crashes, not sudden one-day drops.
- In Dec 2026 both coins are far below all three averages, so the bot starts flat.
