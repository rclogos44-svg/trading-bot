# Connecting TradingView to goldbot

TradingView is for **watching** the bot. The bot does the trading on its own;
TradingView doesn't send it orders.

Screenshots taken December 2026. TradingView changes its layout from time to time.

## Part A: put the bot's rule on your chart

You need a free TradingView account for step 3.

**1. Open GLDM on the daily chart.** Type `GLDM` in the symbol box (1) and set the
timeframe to `D` (daily) (2).

![Open GLDM daily](1-open-gldm-daily.jpg)

**2. Open the Pine Editor.** It's the icon on the right-hand sidebar (3).

![Open Pine Editor](2-open-pine-editor.jpg)

**3. Paste the script and add it.** Select all the text in the editor, delete it,
paste the contents of [`goldbot.pine`](goldbot.pine) (4), then click the ▷ **Add to chart**
button (5). TradingView asks you to log in at this point if you haven't already.

![Paste and add to chart](3-paste-and-add.jpg)

What you'll see on the chart:
- **Orange line:** the 200-day average.
- **Green background:** the bot holds GLDM.
- **Red background:** the bot is in cash.
- **Label on the latest bar:** how much of the account the bot is aiming to hold.

## Part B: see your Alpaca paper account inside TradingView

**4. Click `Trade`** at the top right (6).

![Click Trade](4-click-trade.jpg)

**5. Pick Alpaca** under "Trade with your broker" (7), log in to Alpaca in the popup,
and **choose your PAPER account** when asked.

Don't click "Paper Trading" at the top of that window. That is TradingView's own
practice account, which is separate from Alpaca and the bot.

![Pick Alpaca](5-pick-alpaca.jpg)

After connecting, your Alpaca paper cash, positions and orders appear in a panel under the chart.

**Don't place trades by hand in the bot's account.** On its next run the bot buys
or sells to get back to its own target. To practise manually, create a second Alpaca
paper account.
