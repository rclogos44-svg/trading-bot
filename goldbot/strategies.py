"""Gold strategies from docs/research/gold-paper-trading-strategies.md.

Every strategy takes a daily OHLC DataFrame (columns: open, high, low, close)
and returns a Series of *target weights* (fraction of equity to hold, 0..1).

The weight on day t uses only data up to and including day t's close; the
backtester and the live bot act on it at the NEXT open. Never use .shift(-1)
or any future data in here.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def realized_vol(close: pd.Series, window: int = 60) -> pd.Series:
    """Annualized volatility of daily returns over the trailing window."""
    return close.pct_change().rolling(window).std() * np.sqrt(TRADING_DAYS)


def atr(df: pd.DataFrame, window: int = 20) -> pd.Series:
    prev_close = df["close"].shift(1)
    true_range = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.rolling(window).mean()


def trend_filter(
    df: pd.DataFrame,
    sma_window: int = 200,
    vol_window: int = 60,
    target_vol: float = 0.10,
    max_weight: float = 1.0,
) -> pd.Series:
    """Strategy 1 (core): hold gold only while close > 200-day SMA.

    Position size is scaled so the position's expected volatility is about
    `target_vol` (10%/yr), capped at `max_weight`. That shrinks the position
    automatically when gold gets jumpy, as it did in 2026.
    """
    close = df["close"]
    sma = close.rolling(sma_window).mean()
    vol = realized_vol(close, vol_window)
    in_trend = close > sma
    size = (target_vol / vol).clip(upper=max_weight)
    weight = size.where(in_trend, 0.0)
    return weight.fillna(0.0).rename("weight")


def donchian_breakout(
    df: pd.DataFrame,
    entry_window: int = 20,
    exit_window: int = 10,
    sma_window: int = 200,
    atr_window: int = 20,
    stop_atr: float = 2.5,
    risk_per_trade: float = 0.0075,
    gap_allowance: float = 0.02,
    max_weight: float = 1.0,
) -> pd.Series:
    """Strategy 2: long-only 20/10 Donchian breakout with a 200-day trend filter.

    Enter when the close breaks above the prior 20-day high while above the
    200-day SMA. Exit when the close drops below the prior 10-day low or
    below the ATR stop. Size so that hitting the stop (plus a gap allowance,
    because GLD often opens beyond stops) loses ~`risk_per_trade` of equity.
    Stops are checked on the close and executed at the next open.
    """
    close = df["close"]
    upper = df["high"].rolling(entry_window).max().shift(1)
    lower = df["low"].rolling(exit_window).min().shift(1)
    sma = close.rolling(sma_window).mean()
    a = atr(df, atr_window)

    weights = np.zeros(len(df))
    holding, weight, stop = False, 0.0, 0.0
    for i in range(len(df)):
        c = close.iloc[i]
        if holding:
            if c < lower.iloc[i] or c < stop:
                holding, weight = False, 0.0
        elif (
            not np.isnan(upper.iloc[i])
            and not np.isnan(sma.iloc[i])
            and not np.isnan(a.iloc[i])
            and c > upper.iloc[i]
            and c > sma.iloc[i]
        ):
            stop_dist = stop_atr * a.iloc[i] / c + gap_allowance  # as fraction of price
            weight = min(max_weight, risk_per_trade / stop_dist)
            stop = c - stop_atr * a.iloc[i]
            holding = True
        weights[i] = weight if holding else 0.0
    return pd.Series(weights, index=df.index, name="weight")


def buy_and_hold(df: pd.DataFrame) -> pd.Series:
    return pd.Series(1.0, index=df.index, name="weight")


STRATEGIES = {
    "trend": trend_filter,
    "donchian": donchian_breakout,
    "buy_and_hold": buy_and_hold,
}
