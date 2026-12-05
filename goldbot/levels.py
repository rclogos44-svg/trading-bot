"""Level-based day-trading experiments: box method, pivot support/resistance, trend lines.

All strategies are intraday and flat by `flatten_at`. A strategy looks at bars up to
and including bar i (never later) and may return an entry: (side, stop, target).
The engine fills entries at the NEXT bar's open, then checks the stop and target on
every later bar. If both are touched in the same bar, the STOP is assumed to hit first
(conservative). A stop gapped through fills at the bar's open.

Bars: 5-minute OHLC, labelled by start time (America/New_York), regular hours only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Callable

import numpy as np
import pandas as pd

from .intraday import intraday_stats


@dataclass
class LevelParams:
    cost_bps: float = 2.0
    risk_per_trade: float = 0.005   # lose ~0.5% of equity if the stop is hit
    max_leverage: float = 1.0
    max_trades_per_day: int = 2
    first_entry: time = time(9, 45)
    last_entry: time = time(15, 0)
    flatten_at: time = time(15, 50)
    allow_short: bool = True
    allow_long: bool = True


@dataclass
class DayContext:
    """Yesterday's levels, known before today's open."""
    prev_high: float
    prev_low: float
    prev_close: float

    @property
    def box(self) -> float:
        return self.prev_high - self.prev_low

    @property
    def pivot(self) -> float:
        return (self.prev_high + self.prev_low + self.prev_close) / 3

    @property
    def r1(self) -> float:
        return 2 * self.pivot - self.prev_low

    @property
    def s1(self) -> float:
        return 2 * self.pivot - self.prev_high

    @property
    def r2(self) -> float:
        return self.pivot + self.box

    @property
    def s2(self) -> float:
        return self.pivot - self.box


Signal = Callable[[pd.DataFrame, int, DayContext, dict], "tuple[int, float, float] | None"]


# ---------------------------------------------------------------- strategies

def box_reversal(day: pd.DataFrame, i: int, ctx: DayContext, state: dict):
    """Buy a bounce in the bottom 25% of yesterday's range, short a rejection in the top
    25%. Target: middle of the box. Stop: 25% of the box beyond yesterday's high/low."""
    if ctx.box <= 0:
        return None
    o, c, lo, hi = day["open"].iat[i], day["close"].iat[i], day["low"].iat[i], day["high"].iat[i]
    mid = (ctx.prev_high + ctx.prev_low) / 2
    lower_zone = ctx.prev_low + 0.25 * ctx.box
    upper_zone = ctx.prev_high - 0.25 * ctx.box
    if lo <= lower_zone and c > o and c < mid:           # dipped into the floor, closed up
        return 1, ctx.prev_low - 0.25 * ctx.box, mid
    if hi >= upper_zone and c < o and c > mid:           # pushed into the ceiling, closed down
        return -1, ctx.prev_high + 0.25 * ctx.box, mid
    return None


def box_breakout(day: pd.DataFrame, i: int, ctx: DayContext, state: dict):
    """Close above yesterday's high -> long; below yesterday's low -> short.
    Stop: 25% of the box back inside. Target: one full box height beyond the breakout."""
    if ctx.box <= 0:
        return None
    c = day["close"].iat[i]
    prev_c = day["close"].iat[i - 1] if i > 0 else ctx.prev_close
    if c > ctx.prev_high >= prev_c:
        return 1, ctx.prev_high - 0.25 * ctx.box, ctx.prev_high + ctx.box
    if c < ctx.prev_low <= prev_c:
        return -1, ctx.prev_low + 0.25 * ctx.box, ctx.prev_low - ctx.box
    return None


def pivot_bounce(day: pd.DataFrame, i: int, ctx: DayContext, state: dict):
    """Classic floor-trader pivots. Buy when a bar touches S1 and closes back above it;
    short when a bar touches R1 and closes back below it. Target: pivot P.
    Stop: S2 / R2."""
    o, c, lo, hi = day["open"].iat[i], day["close"].iat[i], day["low"].iat[i], day["high"].iat[i]
    if lo <= ctx.s1 < c and c > o and c < ctx.pivot:
        return 1, ctx.s2, ctx.pivot
    if hi >= ctx.r1 > c and c < o and c > ctx.pivot:
        return -1, ctx.r2, ctx.pivot
    return None


def _confirmed_swings(highs: np.ndarray, lows: np.ndarray, upto: int, k: int = 2):
    """Swing highs/lows (fractals) that are CONFIRMED by bar `upto`: a swing at j needs
    k bars on each side, so it is only known at bar j + k <= upto."""
    sh, sl = [], []
    for j in range(k, upto - k + 1):
        win_h = highs[j - k: j + k + 1]
        win_l = lows[j - k: j + k + 1]
        if highs[j] == win_h.max() and (win_h == highs[j]).sum() == 1:
            sh.append(j)
        if lows[j] == win_l.min() and (win_l == lows[j]).sum() == 1:
            sl.append(j)
    return sh, sl


def trendline_break(day: pd.DataFrame, i: int, ctx: DayContext, state: dict):
    """Draw today's rising support line through the last two higher swing lows, and the
    falling resistance line through the last two lower swing highs (5-minute fractals,
    2 bars each side). Close below rising support -> short; close above falling
    resistance -> long. Stop: the most recent swing on the other side. Target: 2x risk."""
    if i < 8:
        return None
    h, l, c = day["high"].to_numpy(), day["low"].to_numpy(), day["close"].to_numpy()
    sh, sl = _confirmed_swings(h, l, i)
    # rising support from two higher lows
    if len(sl) >= 2 and l[sl[-1]] > l[sl[-2]]:
        a, b = sl[-2], sl[-1]
        slope = (l[b] - l[a]) / (b - a)
        line_now, line_prev = l[b] + slope * (i - b), l[b] + slope * (i - 1 - b)
        if c[i] < line_now and c[i - 1] >= line_prev and state.get("used_support") != (a, b):
            state["used_support"] = (a, b)
            stop = h[sh[-1]] if sh else h[: i + 1].max()
            if stop > c[i]:
                return -1, stop, c[i] - 2 * (stop - c[i])
    # falling resistance from two lower highs
    if len(sh) >= 2 and h[sh[-1]] < h[sh[-2]]:
        a, b = sh[-2], sh[-1]
        slope = (h[b] - h[a]) / (b - a)
        line_now, line_prev = h[b] + slope * (i - b), h[b] + slope * (i - 1 - b)
        if c[i] > line_now and c[i - 1] <= line_prev and state.get("used_resist") != (a, b):
            state["used_resist"] = (a, b)
            stop = l[sl[-1]] if sl else l[: i + 1].min()
            if stop < c[i]:
                return 1, stop, c[i] + 2 * (c[i] - stop)
    return None


STRATEGIES: dict[str, Signal] = {
    "box_reversal": box_reversal,
    "box_breakout": box_breakout,
    "pivot_bounce": pivot_bounce,
    "trendline_break": trendline_break,
}


# ---------------------------------------------------------------- engine

def backtest_levels(bars: pd.DataFrame, signal: Signal, p: LevelParams | None = None):
    p = p or LevelParams()
    df = bars.copy()
    df["date"] = df.index.normalize()
    df["tod"] = df.index.time
    days = list(df.groupby("date", sort=True))
    daily, trades = {}, []

    for k in range(1, len(days)):
        _, prev = days[k - 1]
        date, day = days[k]
        ctx = DayContext(prev["high"].max(), prev["low"].min(), prev["close"].iat[-1])
        o, h, l = day["open"].to_numpy(), day["high"].to_numpy(), day["low"].to_numpy()
        tod = day["tod"].to_numpy()
        pnl, pos, n_trades, pending, state = 0.0, None, 0, None, {}

        for i in range(len(day)):
            if tod[i] >= p.flatten_at:
                if pos:
                    pnl += pos["side"] * (o[i] / pos["entry"] - 1) * pos["size"] - p.cost_bps / 1e4 * pos["size"]
                    trades.append((date, day.index[i], pos["side"], "flatten", pnl))
                    pos = None
                break
            if pending and pos is None:
                side, stop, target = pending
                pending = None
                entry = o[i]
                risk = (entry - stop) / entry * side
                reward = (target - entry) / entry * side
                if risk > 0 and reward > 0:
                    size = min(p.max_leverage, p.risk_per_trade / risk)
                    pos = {"side": side, "entry": entry, "stop": stop, "target": target, "size": size}
                    pnl -= p.cost_bps / 1e4 * size
                    n_trades += 1
            if pos:
                s = pos["side"]
                hit_stop = l[i] <= pos["stop"] if s > 0 else h[i] >= pos["stop"]
                hit_tgt = h[i] >= pos["target"] if s > 0 else l[i] <= pos["target"]
                exit_px, why = None, None
                if hit_stop:
                    exit_px = min(pos["stop"], o[i]) if s > 0 else max(pos["stop"], o[i])
                    why = "stop"
                elif hit_tgt:
                    exit_px = max(pos["target"], o[i]) if s > 0 else min(pos["target"], o[i])
                    why = "target"
                if exit_px is not None:
                    pnl += s * (exit_px / pos["entry"] - 1) * pos["size"] - p.cost_bps / 1e4 * pos["size"]
                    trades.append((date, day.index[i], s, why, pnl))
                    pos = None
            if (pos is None and pending is None and n_trades < p.max_trades_per_day
                    and p.first_entry <= tod[i] <= p.last_entry):
                sig = signal(day, i, ctx, state)
                if sig and ((sig[0] > 0 and p.allow_long) or (sig[0] < 0 and p.allow_short)):
                    pending = sig
        daily[date] = pnl

    daily = pd.Series(daily, name="ret").sort_index()
    tr = pd.DataFrame(trades, columns=["date", "time", "side", "exit", "day_pnl_after"])
    stats = intraday_stats(daily)
    stats["trades"] = len(tr)
    if len(tr):
        stats["exits"] = tr["exit"].value_counts().to_dict()
    return daily, tr, stats
