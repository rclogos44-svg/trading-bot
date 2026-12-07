"""Crypto trend bot (BTC + ETH) for Alpaca PAPER trading. Crypto trades 24/7.

Once a day, just after 00:00 UTC (when the daily bar closes), for each coin:
  1. Trend vote: is the close above its 50-, 100- and 200-day average? Each "yes" is
     one third of a full position (all three yes = full, none = flat/cash).
  2. Size: scaled so the position swings about 25%/yr (crypto normally swings 60-80%),
     never more than the coin's budget.
  3. Trade only if the target differs from what we hold by more than 10% of the budget.

Backtest (docs/research/crypto-trend-backtest.md), 50/50 BTC+ETH since 2018-08, 0.30%
cost per trade: +26.7%/yr, worst drop -29%, vs holding +22.9%/yr with a -76% drop.

Safety: PAPER only; long only (Alpaca has no crypto shorting); spends only cash
(crypto cannot use margin); drawdown kill switch shared with `reset-halt`.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .backtest import needs_rebalance
from .risk import RiskManager
from .strategies import trend_filter

log = logging.getLogger("crypto")


@dataclass
class CryptoSettings:
    symbols: tuple = ("BTC/USD", "ETH/USD")
    allocation: float = 0.2            # share of account equity for crypto, split evenly
    sma_windows: tuple = (50, 100, 200)
    target_vol: float = 0.25
    vol_window: int = 30
    rebalance_band: float = 0.10
    min_order_usd: float = 10.0
    max_drawdown: float = 0.15
    daily_loss_limit: float = 0.05     # blocks buys (not sells) after a 5% down day
    state_dir: str = "state"


def crypto_weights(df: pd.DataFrame, s: CryptoSettings) -> pd.Series:
    """Target weight per day: average of the trend votes, vol-targeted. Same function as the backtest."""
    ws = [trend_filter(df, sma_window=k, target_vol=s.target_vol, vol_window=s.vol_window)
          for k in s.sma_windows]
    return (sum(ws) / len(ws)).rename("weight")


def position_symbol(symbol: str) -> str:
    return symbol.replace("/", "")  # Alpaca lists crypto positions as BTCUSD


def fetch_daily(symbols, days: int = 400, now: datetime | None = None) -> dict[str, pd.DataFrame]:
    """Completed UTC daily bars from Alpaca (crypto data needs no keys)."""
    from alpaca.data.historical import CryptoHistoricalDataClient
    from alpaca.data.requests import CryptoBarsRequest
    from alpaca.data.timeframe import TimeFrame

    now = now or datetime.now(timezone.utc)
    df = CryptoHistoricalDataClient().get_crypto_bars(CryptoBarsRequest(
        symbol_or_symbols=list(symbols), timeframe=TimeFrame.Day, start=now - timedelta(days=days))).df
    out = {}
    have = set(df.index.get_level_values("symbol")) if len(df) else set()
    for sym in symbols:
        if sym not in have:
            continue
        d = df.xs(sym, level="symbol")[["open", "high", "low", "close", "volume"]].copy()
        d.index = pd.to_datetime(d.index)
        d = d[d.index + pd.Timedelta(days=1) <= pd.Timestamp(now)]   # drop today's unfinished bar
        d.index = d.index.tz_localize(None)
        out[sym] = d
    return out


@dataclass
class CoinDecision:
    symbol: str
    price: float
    target_weight: float
    current_value: float
    target_value: float
    order_usd: float          # >0 buy this many dollars, <0 sell, 0 nothing
    close_all: bool = False
    notes: list = field(default_factory=list)


def decide_coin(symbol: str, bars: pd.DataFrame, budget: float, current_qty: float,
                s: CryptoSettings) -> CoinDecision:
    w = float(crypto_weights(bars, s).iloc[-1])
    price = float(bars["close"].iloc[-1])
    cur_val = current_qty * price
    cur_w = cur_val / budget if budget > 0 else 0.0
    if not needs_rebalance(cur_w, w, s.rebalance_band):
        return CoinDecision(symbol, price, w, cur_val, cur_val, 0.0)
    tgt_val = w * budget
    if w == 0.0 and current_qty > 0:
        return CoinDecision(symbol, price, w, cur_val, 0.0, -cur_val, close_all=True)
    order = tgt_val - cur_val
    if abs(order) < s.min_order_usd:
        order = 0.0
    return CoinDecision(symbol, price, w, cur_val, tgt_val, order)


def run_crypto(s: CryptoSettings, broker, bars_loader=fetch_daily, submit: bool = False) -> list[CoinDecision]:
    acct = broker.account()
    risk = RiskManager(Path(s.state_dir) / "crypto_risk.json", s.max_drawdown, s.daily_loss_limit)
    risk_ok, reason = risk.check(acct.equity, acct.last_equity)
    bars = bars_loader(s.symbols)
    budget = acct.equity * s.allocation / len(s.symbols)
    cash_left = broker.crypto_buying_power() * 0.98
    decisions = []
    # sells first, so freed cash can fund buys
    raw = []
    for sym in s.symbols:
        b = bars[sym]
        if len(b) < max(s.sma_windows) + 10:
            raise RuntimeError(f"{sym}: need {max(s.sma_windows) + 10} daily bars, got {len(b)}")
        qty = broker.position_qty(position_symbol(sym))
        raw.append(decide_coin(sym, b, budget, qty, s))
    for d in sorted(raw, key=lambda d: d.order_usd):
        if d.order_usd > 0 and not risk_ok:
            d.notes.append(f"buy blocked: {reason}")
            d.order_usd = 0.0
        if d.order_usd > 0 and d.order_usd > cash_left:
            d.notes.append(f"buy cut to available cash ${cash_left:,.0f}")
            d.order_usd = max(0.0, cash_left)
            if d.order_usd < s.min_order_usd:
                d.order_usd = 0.0
        log.info(f"PAPER {d.symbol} | last daily close {d.price:,.2f} | target weight {d.target_weight:.0%} "
                 f"of ${budget:,.0f} budget | hold ${d.current_value:,.0f} -> ${d.target_value:,.0f} | "
                 f"order {'CLOSE ALL' if d.close_all else f'${d.order_usd:+,.0f}'} "
                 f"{'; '.join(d.notes)}")
        if d.order_usd == 0:
            log.info("%s: no trade needed.", d.symbol)
        elif not submit:
            log.info("Dry run: would %s %s. Add --submit to place the PAPER order.",
                     "BUY" if d.order_usd > 0 else "SELL", d.symbol)
        elif d.close_all:
            broker.close_symbol(position_symbol(d.symbol))
            log.info("Closed %s position (PAPER).", d.symbol)
        elif d.order_usd > 0:
            o = broker.submit_crypto(d.symbol, notional=round(d.order_usd, 2))
            cash_left -= d.order_usd
            log.info("Submitted PAPER buy %s $%.2f (order %s)", d.symbol, d.order_usd, getattr(o, "id", "?"))
        else:
            qty = math.floor(-d.order_usd / d.price * 1e6) / 1e6
            o = broker.submit_crypto(d.symbol, qty=-qty)
            log.info("Submitted PAPER sell %s %.6f (order %s)", d.symbol, qty, getattr(o, "id", "?"))
        decisions.append(d)
    return decisions
