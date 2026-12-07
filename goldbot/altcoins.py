"""Altcoin breakout bot: catches coins as a new trend starts, sells when it fades.

Once a day after the daily crypto bar closes (00:00 UTC), for 16 coins (not BTC/ETH,
which the trend bot in crypto.py handles):
  - BUY a coin when it closes at a new 20-day high ("a trend is starting")
    AND Bitcoin is above its 100-day average (the crypto market overall is healthy).
  - SELL it when it closes at a new 10-day low ("the hype is fading"),
    OR when Bitcoin falls below its 100-day average (sell everything).
  - Each coin gets an equal slice (1/16) of the bot's budget. No adding, no averaging down.

Backtest (docs/research/altcoin-breakout-backtest.md): +47.5%/yr since mid-2018, worst
drop -32%, vs holding the same coins: worst drop -83%. Flattered by survivorship (coins
that died, e.g. LUNA or FTT, are not in the test because Alpaca does not list them).

Holdings come from Alpaca's positions, so a repeated run never buys twice.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .crypto import fetch_daily, position_symbol
from .risk import RiskManager

log = logging.getLogger("altcoins")

ALTS = ("SOL", "XRP", "DOGE", "LTC", "BCH", "LINK", "AVAX", "DOT",
        "AAVE", "SHIB", "ADA", "SUSHI", "CRV", "BAT", "YFI", "XTZ")


@dataclass
class AltSettings:
    coins: tuple = ALTS
    allocation: float = 0.15          # share of account equity for this bot
    entry_days: int = 20
    exit_days: int = 10
    btc_sma: int = 100
    min_history: int = 60             # skip coins with less history than this
    min_order_usd: float = 10.0
    max_drawdown: float = 0.15
    daily_loss_limit: float = 0.05
    state_dir: str = "state"


def signal(close: pd.Series, holding: bool, btc_ok: bool, s: AltSettings) -> str:
    """'buy', 'sell' or 'hold' from completed daily closes (last value = latest close)."""
    if len(close) < max(s.min_history, s.entry_days + 1):
        return "sell" if holding else "hold"
    last = close.iloc[-1]
    if holding:
        if not btc_ok or last < close.iloc[-(s.exit_days + 1):-1].min():
            return "sell"
        return "hold"
    if btc_ok and last > close.iloc[-(s.entry_days + 1):-1].max():
        return "buy"
    return "hold"


def btc_healthy(btc_close: pd.Series, s: AltSettings) -> bool:
    return bool(btc_close.iloc[-1] > btc_close.tail(s.btc_sma).mean())


def run_altcoins(s: AltSettings, broker, bars_loader=fetch_daily, submit: bool = False) -> dict:
    acct = broker.account()
    risk = RiskManager(Path(s.state_dir) / "altcoin_risk.json", s.max_drawdown, s.daily_loss_limit)
    risk_ok, reason = risk.check(acct.equity, acct.last_equity)
    symbols = ["BTC/USD"] + [f"{c}/USD" for c in s.coins]
    bars = bars_loader(symbols, days=max(s.btc_sma, s.min_history) + 60)
    btc = bars["BTC/USD"]["close"]
    if len(btc) < s.btc_sma:
        raise RuntimeError(f"BTC: need {s.btc_sma} daily bars, got {len(btc)}")
    btc_ok = btc_healthy(btc, s)
    log.info(f"BTC close {btc.iloc[-1]:,.0f} vs {s.btc_sma}-day avg {btc.tail(s.btc_sma).mean():,.0f}: "
             f"{'healthy, new buys allowed' if btc_ok else 'below average: no buys, sell everything'}")
    slot = acct.equity * s.allocation / len(s.coins)
    cash_left = broker.crypto_buying_power() * 0.98

    out, plans = {}, []
    for c in s.coins:
        sym = f"{c}/USD"
        try:
            qty = broker.position_qty(position_symbol(sym))
            close = bars.get(sym, pd.DataFrame()).get("close", pd.Series(dtype=float))
            plans.append((sym, qty, signal(close, qty > 0, btc_ok, s), close))
        except Exception as err:  # one bad coin must not stop the others
            log.warning("%s: skipped (%s)", sym, err)
    # sells first so freed cash can fund buys
    for sym, qty, sig, close in sorted(plans, key=lambda p: p[2] != "sell"):
        last = f"{close.iloc[-1]:,.6g}" if len(close) else "n/a"
        try:
            if sig == "sell":
                desc = f"SELL all {sym} (close {last})"
                if submit:
                    broker.close_symbol(position_symbol(sym))
            elif sig == "buy":
                usd = min(slot, cash_left)
                if not risk_ok:
                    log.info("%s: breakout (close %s) but buys blocked: %s", sym, last, reason)
                    out[sym] = "blocked"
                    continue
                if usd < s.min_order_usd:
                    log.info("%s: breakout but not enough cash ($%.0f)", sym, cash_left)
                    out[sym] = "no cash"
                    continue
                desc = f"BUY ${usd:,.0f} of {sym} (close {last}, new {s.entry_days}-day high)"
                if submit:
                    broker.submit_crypto(sym, notional=round(usd, 2))
                cash_left -= usd
            else:
                out[sym] = "holding" if qty > 0 else "waiting"
                continue
            log.info("%s%s", "PAPER " if submit else "Dry run: would ", desc)
            out[sym] = sig
        except Exception as err:
            log.warning("%s: order failed (%s)", sym, err)
            out[sym] = "error"
    held = [k for k, v in out.items() if v in ("holding", "buy")]
    log.info("Holding/buying: %s", ", ".join(held) or "nothing")
    return out
