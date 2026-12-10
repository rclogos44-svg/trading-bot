# goldbot: gold paper-trading bot for Alpaca

A small Python bot that trades a gold ETF (GLDM by default) on an
**Alpaca PAPER trading account. Fake money only.** It cannot place real-money orders:

- the Alpaca client is created with `paper=True`, hard-coded;
- the bot refuses to start if anything points it at the live API (`api.alpaca.markets`);
- tests check both of these.

To watch the bot on TradingView, see [`docs/tradingview/`](docs/tradingview/README.md) (step-by-step with screenshots).

The research behind the strategy choices is in
[`docs/research/gold-paper-trading-strategies.md`](docs/research/gold-paper-trading-strategies.md).

## Strategies

| Name | Rules | Role |
|---|---|---|
| `trend` (default) | Hold gold while the close is above its 200-day average, otherwise hold cash. Size the position to about 10%/yr volatility (60-day), never more than 100% of the account. | Core strategy |
| `donchian` | Long-only 20/10-day breakout, only when above the 200-day average. Stop at 2.5×ATR, sized to risk 0.75% of the account plus a 2% gap allowance. | Experimental |

Both decide on the daily close and trade at the **next open**. The backtest
works the same way, so overnight gaps count against the strategy.

### Backtest results (Yahoo daily data to 2026-12-04, 5 bps cost per trade)

| Period | Strategy | CAGR | Volatility | Sharpe | Max drawdown |
|---|---|---|---|---|---|
| GLDM 2019-04 → 2026-12 | trend | 9.4% | 9.8% | 0.97 | −19.9% |
| | buy & hold | 15.2% | 18.3% | 0.87 | −34.7% |
| GLD 2005-11 → 2026-12 | trend | 6.0% | 9.0% | 0.69 | −25.3% |
| | buy & hold | 10.1% | 18.6% | 0.61 | −45.6% |
| GLD 2026 only | trend | −0.6% | 9.8% | — | −9.9% |
| | buy & hold | −15.9% | 30.3% | — | −34.9% |

In plain terms, the trend strategy **earns less than simply holding gold in good
years and loses much less in bad ones**. The breakout strategy barely does
anything at its current risk settings. Past results are not a forecast, and these
rules were chosen with knowledge of gold's history, so expect live results to be worse.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env     # then paste your Alpaca PAPER keys into .env
```

Get paper keys at <https://app.alpaca.markets>: switch to **Paper Trading**, then
**API Keys**. Never put live-account keys here.

## Use

```bash
python -m pytest                                    # run the tests
python -m goldbot backtest --symbol GLDM            # backtest (no keys needed)
python -m goldbot backtest --symbol GLD --report-start 2026-01-01 --cost-bps 15
python -m goldbot run                               # dry run: shows what it would do
python -m goldbot run --submit                      # place the PAPER order
python -m goldbot reset-halt                        # clear the kill switch, after reviewing
```

Run `run` once per trading day **after the 4pm ET close**. The order waits
and fills at the next morning's open.

## Safety limits (`goldbot/config.py`)

- **Drawdown kill switch:** at 15% below the account's peak, the bot halts and
  stays halted until you run `reset-halt`.
- **Daily loss limit:** after a 3% losing day, no new buys that day.
- While blocked, the bot may still **sell** to reduce risk, but never buys.
- **Max order size:** $150k; anything larger is refused as a probable bug.
- **No leverage:** at most 100% of equity in gold.
- **Rebalance band:** size changes under 10% of equity are skipped, to avoid paying costs for tiny trades.

## Deploy (GitHub Actions, free)

`.github/workflows/paper-trade.yml` runs the bot every weekday after the close.

1. In the GitHub repo go to **Settings → Secrets and variables → Actions**, and add
   the secrets `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` (your **paper** keys).
2. It starts in **dry-run** mode and only logs what it would do. To let it place
   paper orders, add a repository **variable** `SUBMIT_ORDERS` = `true`.
3. **Actions → Daily paper trade → Run workflow** runs it immediately.

The kill-switch state is kept between runs with the Actions cache.

## Recommended path

1. Paper trade for at least about 3 months (or 30+ trades). Compare the fills
   and results to the backtest.
2. Paper results test the *plumbing*: orders, fills and risk limits. They cannot
   prove a strategy has an edge in that time; the research report explains why.

## Crypto bot (BTC + ETH, trades 24/7)

`.github/workflows/crypto-trade.yml` runs every day around 01:47 UTC (with backups at 05:47 and 11:47), including weekends,
after the daily crypto bar closes. For each coin it holds one third of a position
for each of the 50-, 100- and 200-day averages the price is above, sized so the position
swings about 25%/yr. Long only, cash only (crypto can't use margin), PAPER only.
Backtest: docs/research/crypto-trend-backtest.md.

```bash
python -m goldbot crypto            # dry run: shows the decision
python -m goldbot crypto --submit   # places PAPER orders
```

### How the account is split
| Bot | Share of equity | When |
|---|---|---|
| Gold trend (GLDM) | 30% | weekdays after the close |
| QQQ day trading | 55% | market hours (flat overnight) |
| SMH day trading (one forced trade a day) | 35% | market hours (flat overnight) |
| Crypto trend (BTC + ETH) | 15% | every day, ~01:47 UTC |
| Altcoin breakouts (16 coins) | 15% | every day, same run as BTC + ETH |

## Swing trades (hand-picked, managed automatically)

`swing_trades.json` lists individual trades; `.github/workflows/swing-trade.yml` runs each
weekday morning (place/repair the stop) and evening (enter, take half at the target, exit
when the close falls below the 50-day average). It never buys a symbol twice: it reads its
own tagged orders from Alpaca. To add a trade, add a line to the file; to stop managing
one, set `"active": false`.

Current: XLV one-week trade: 135 shares, stop 176, sell all at a close >= 193.80 (about +$1,000), below the 50-day average, or on Fri 2026-12-11 morning at the latest.

## Altcoin breakout bot (16 coins)

Runs in the same daily workflow as the BTC + ETH bot. Buys a coin (SOL, XRP, DOGE, LTC,
BCH, LINK, AVAX, DOT, AAVE, SHIB, ADA, SUSHI, CRV, BAT, YFI, XTZ) when it closes at a new
20-day high while Bitcoin is above its 100-day average; sells it at a new 10-day low or
when Bitcoin drops below that average. Equal 1/16 slices. Backtest:
docs/research/altcoin-breakout-backtest.md.

Also: NVDA "buy the crash" experiment: 38 shares (~$5,000), stop 115, sell all at a close
>= 160, no moving-average exit, sells by 2027-03-05 at the latest.
