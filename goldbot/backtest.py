"""Simple, honest daily backtester.

Rules that keep it from flattering a strategy:
- the weight decided at day t's close is traded at day t+1's OPEN
  (so overnight gaps hit you, just like real life);
- every trade pays `cost_bps` on the traded amount (spread + slippage);
- results are always shown next to buy-and-hold of the same ETF.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .strategies import TRADING_DAYS


@dataclass
class BacktestResult:
    equity: pd.Series
    weights: pd.Series
    trades: int
    stats: dict


def run_backtest(
    df: pd.DataFrame,
    weights: pd.Series,
    initial_cash: float = 100_000.0,
    cost_bps: float = 5.0,
    rebalance_band: float = 0.10,
) -> BacktestResult:
    """`rebalance_band`: skip trades that would change the weight by less than
    this (e.g. 0.10 = 10% of equity), unless entering or fully exiting."""
    opens = df["open"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    w = weights.reindex(df.index).fillna(0.0).to_numpy(dtype=float)

    cash, shares, trades = initial_cash, 0.0, 0
    equity = np.empty(len(df))
    for i in range(len(df)):
        if i > 0:
            target = w[i - 1]  # decided at yesterday's close
            px = opens[i]
            value_at_open = cash + shares * px
            current = shares * px / value_at_open if value_at_open > 0 else 0.0
            if not needs_rebalance(current, target, rebalance_band):
                equity[i] = cash + shares * closes[i]
                continue
            target_shares = target * value_at_open / px
            delta = target_shares - shares
            if abs(delta * px) > 1e-6 * max(value_at_open, 1.0):
                cost = abs(delta * px) * cost_bps / 10_000
                cash -= delta * px + cost
                shares = target_shares
                trades += 1
        equity[i] = cash + shares * closes[i]

    eq = pd.Series(equity, index=df.index, name="equity")
    return BacktestResult(eq, weights, trades, compute_stats(eq, weights))


def needs_rebalance(current: float, target: float, band: float) -> bool:
    """Trade on entry, on full exit, or when the weight drifts by more than `band`."""
    if target == 0.0:
        return current != 0.0
    if current == 0.0:
        return True
    return abs(target - current) > band


def compute_stats(equity: pd.Series, weights: pd.Series | None = None) -> dict:
    rets = equity.pct_change().dropna()
    years = max(len(rets) / TRADING_DAYS, 1e-9)
    total = equity.iloc[-1] / equity.iloc[0]
    vol = rets.std() * np.sqrt(TRADING_DAYS)
    drawdown = equity / equity.cummax() - 1
    stats = {
        "total_return": total - 1,
        "cagr": total ** (1 / years) - 1,
        "volatility": vol,
        "sharpe": (rets.mean() * TRADING_DAYS / vol) if vol > 0 else 0.0,
        "max_drawdown": drawdown.min(),
        "years": years,
    }
    if weights is not None:
        stats["time_in_market"] = float((weights > 0).mean())
    return stats


def format_stats(name: str, stats: dict, trades: int | None = None) -> str:
    line = (
        f"{name:<14} CAGR {stats['cagr']:7.2%}  vol {stats['volatility']:6.2%}  "
        f"Sharpe {stats['sharpe']:5.2f}  maxDD {stats['max_drawdown']:7.2%}"
    )
    if "time_in_market" in stats:
        line += f"  in-market {stats['time_in_market']:5.1%}"
    if trades is not None:
        line += f"  trades {trades}"
    return line
