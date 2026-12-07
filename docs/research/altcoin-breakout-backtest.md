# Altcoin breakout bot: backtest

Daily closes from Yahoo, mid-2018 to Dec 2026, for coins Alpaca lists with enough
history. Signal at the daily close, held from the next day, 0.30% cost per trade. A coin
is only traded after 60 days of history (this also removes a bad first-day price for AAVE).

## All variants tested (18 coins incl. BTC/ETH, equal slices)

| Variant | CAGR | Sharpe | Worst drop | 2022 onward |
|---|---|---|---|---|
| Hold all coins equally | +23% | 0.67 | -83% | -24%/yr |
| Hold BTC only | +24% | 0.66 | -77% | +1%/yr |
| Breakout 20-day high / exit 10-day low | +44% | 1.15 | -48% | +7%/yr |
| Breakout 50 / 20 | +41% | 1.11 | -52% | +4%/yr |
| **Breakout 20 / 10 + BTC above 100-day avg** | **+55%** | **1.48** | **-31%** | **+23%/yr** |
| Breakout 50 / 20 + BTC filter | +47% | 1.30 | -38% | +9%/yr |
| Above 50-day avg | +47% | 1.06 | -63% | -3%/yr |
| Above 50-day avg + BTC filter | +63% | 1.36 | -48% | +12%/yr |
| Weekly top-5 "hottest" coins | +39% | 0.82 | -91% | -31%/yr |

Chasing the hottest coins ("buy the hype") was the worst: -91% worst drop.

## Live version: the 16 coins other than BTC/ETH, 1/16 each, 20/10 + BTC filter

**+47.5%/yr, Sharpe 1.42, worst drop -32%; 2022 onward +24%/yr.**
By year: 2018 +3%, 2019 +27%, 2020 +61%, 2021 +356%, 2022 -6%, 2023 +48%, 2024 +106%,
2025 +1%, 2026 -1%. On average only 21% of its budget is invested; about 78 trades a year.
Without the meme coins SHIB and DOGE the 18-coin version still made +51%/yr.

Combined 50/50 with the BTC/ETH trend bot: +36%/yr, Sharpe 1.48, worst drop -24%
(the two are only 0.56 correlated).

## Caveats (important)
- **Survivorship bias:** only coins that still exist and that Alpaca lists today were
  tested. Coins that collapsed (LUNA, FTT, ...) would have hurt. Real results will be worse.
- 2021's altcoin mania (+356%) provides a large part of the long-run return.
- The variant was picked as the best of nine, which flatters it further.
- Paper fills on small coins can differ from real fills (thin order books).
