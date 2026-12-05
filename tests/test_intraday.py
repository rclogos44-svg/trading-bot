from datetime import time

import numpy as np
import pandas as pd

from goldbot.intraday import IntradayParams, backtest_noise_area, backtest_orb, noise_bands


def make_intraday(days=30, drift_day=None, seed=0):
    """Synthetic 5-minute bars, 78 per day. drift_day: {day_index: per-bar drift}."""
    rng = np.random.default_rng(seed)
    rows, px = [], 100.0
    for d, day in enumerate(pd.bdate_range("2026-01-05", periods=days)):
        drift = (drift_day or {}).get(d, 0.0)
        for k in range(78):
            ts = day + pd.Timedelta(hours=9, minutes=30 + 5 * k)
            o = px
            c = o * (1 + drift + rng.normal(0, 0.0005))
            rows.append((ts, o, max(o, c) * 1.0002, min(o, c) * 0.9998, c, 1000))
            px = c
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).set_index("ts")
    return df


def test_bands_use_only_past_days():
    bars = make_intraday(30)
    a = noise_bands(bars, 14)
    b = noise_bands(bars.iloc[: 78 * 25], 14)
    common = b.index
    pd.testing.assert_series_equal(a.loc[common, "upper"], b["upper"])


def test_no_trades_before_lookback():
    bars = make_intraday(20)
    r = backtest_noise_area(bars)
    assert r.daily.index.min() >= bars.index.normalize().unique()[15]


def test_strong_up_day_goes_long_and_is_flat_by_close():
    bars = make_intraday(30, drift_day={25: 0.001})
    r = backtest_noise_area(bars, IntradayParams(cost_bps=0))
    day = pd.Timestamp(bars.index.normalize().unique()[25])
    t = r.trades[r.trades["date"] == day]
    assert (t[t["kind"] == "entry"]["side"] == 1).any()
    assert r.daily.loc[day] > 0
    # flat by close: every entry has a matching exit that day
    for d, g in r.trades.groupby("date"):
        assert (g["kind"] == "entry").sum() == (g["kind"] != "entry").sum()
        assert g["time"].dt.time.max() <= time(15, 50)


def test_costs_reduce_results():
    bars = make_intraday(60, drift_day={30: 0.001, 40: -0.001, 50: 0.001})
    free = backtest_noise_area(bars, IntradayParams(cost_bps=0)).daily.sum()
    paid = backtest_noise_area(bars, IntradayParams(cost_bps=10)).daily.sum()
    assert paid < free


def test_orb_stop_and_flatten():
    bars = make_intraday(10)
    r = backtest_orb(bars, IntradayParams(cost_bps=0))
    assert set(r.trades["kind"]) <= {"stop", "target", "flatten"}
    assert len(r.daily) == 10
