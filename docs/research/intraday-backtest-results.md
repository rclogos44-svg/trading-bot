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
