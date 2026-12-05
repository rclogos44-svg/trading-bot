from datetime import time

import numpy as np
import pandas as pd

from goldbot.levels import (STRATEGIES, DayContext, LevelParams, _confirmed_swings,
                            backtest_levels)
from tests.test_intraday import make_intraday


def test_pivots_math():
    c = DayContext(prev_high=110, prev_low=90, prev_close=100)
    assert c.pivot == 100 and c.r1 == 110 and c.s1 == 90 and c.r2 == 120 and c.s2 == 80


def test_swings_need_two_bars_after():
    highs = np.array([1, 2, 5, 2, 1, 1, 1], dtype=float)
    lows = highs - 0.5
    assert _confirmed_swings(highs, lows, 3)[0] == []      # bar 2 not yet confirmed
    assert _confirmed_swings(highs, lows, 4)[0] == [2]     # confirmed 2 bars later


def test_signals_do_not_peek_ahead():
    bars = make_intraday(5, seed=3)
    days = [g for _, g in bars.groupby(bars.index.normalize())]
    prev, day = days[0], days[1]
    ctx = DayContext(prev.high.max(), prev.low.min(), prev.close.iat[-1])
    for name, fn in STRATEGIES.items():
        for i in range(10, 70):
            full = fn(day, i, ctx, {})
            cut = fn(day.iloc[: i + 1], i, ctx, {})
            assert full == cut, name


def test_every_strategy_is_flat_by_close():
    bars = make_intraday(40, drift_day={10: 0.001, 20: -0.001}, seed=1)
    for name, fn in STRATEGIES.items():
        daily, tr, s = backtest_levels(bars, fn, LevelParams(cost_bps=0))
        if len(tr):
            assert tr["time"].dt.time.max() <= time(15, 50), name
            assert set(tr["exit"]) <= {"stop", "target", "flatten"}
