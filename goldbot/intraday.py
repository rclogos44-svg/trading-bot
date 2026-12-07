"""Intraday (day-trading) models for gold ETFs, plus an honest bar-by-bar backtester.

Every model is flat by the end of the day. Bars are 5-minute OHLC bars labelled by
their START time in America/New_York, regular hours only (09:30-15:55 starts).

Fill rules (conservative):
- a signal seen on a bar's CLOSE is filled at the NEXT bar's open;
- stops are checked on bar highs/lows and fill at the worse of the stop price and
  the bar open (gaps through stops hurt you);
- every fill pays `cost_bps` (spread + slippage) on the traded value;
- any open position is closed at the open of the FLATTEN bar (15:50 by default).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

import numpy as np
import pandas as pd

TRADING_DAYS = 252


@dataclass
class IntradayParams:
    lookback_days: int = 14        # days used for the noise band and volatility
    target_daily_vol: float = 0.02  # size so the position's daily vol is ~2%
    max_leverage: float = 1.0      # 1.0 = never more than 100% of equity
    cost_bps: float = 2.0          # per side
    flatten_at: time = time(15, 50)
    first_decision: time = time(10, 0)
    last_entry: time = time(15, 30)
    decision_minutes: tuple = (0, 30)  # check signals only at :00 and :30
    use_vwap_stop: bool = True
    force_at: time | None = None   # if no trade yet today by this decision time, enter anyway
    stop_mode: str = "decision"    # "decision": check stop on :00/:30 closes (as in the paper); "intrabar": every bar
    allow_short: bool = True
    direction: str = "follow"      # "follow" = the real model; "random" = coin-flip benchmark
    seed: int = 0


@dataclass
class IntradayResult:
    daily: pd.Series               # daily return on equity
    trades: pd.DataFrame
    stats: dict = field(default_factory=dict)


def _sessions(bars: pd.DataFrame) -> pd.DataFrame:
    df = bars.copy()
    df["date"] = df.index.normalize()
    df["tod"] = df.index.time
    return df


def noise_bands(bars: pd.DataFrame, lookback: int = 14) -> pd.DataFrame:
    """Per-bar upper/lower 'noise area' boundaries (Zarattini, Aziz & Barbon 2024).

    sigma(d, t) = average over the previous `lookback` days of |close(t)/open(day) - 1|
    at the same time of day t. Bands are anchored on the day's open, widened to
    include yesterday's close when the day gapped.
    """
    df = _sessions(bars)
    day_open = df.groupby("date")["open"].transform("first")
    df["move"] = (df["close"] / day_open - 1).abs()
    pivot = df.pivot_table(index="date", columns="tod", values="move")
    sigma = pivot.shift(1).rolling(lookback, min_periods=lookback).mean()  # previous days only
    sig = sigma.stack().rename("sigma")
    df = df.join(sig, on=["date", "tod"])

    day_close = df.groupby("date")["close"].last()
    prev_close = day_close.shift(1)
    df["prev_close"] = df["date"].map(prev_close)
    df["day_open"] = day_open
    hi_anchor = np.maximum(df["day_open"], df["prev_close"].fillna(df["day_open"]))
    lo_anchor = np.minimum(df["day_open"], df["prev_close"].fillna(df["day_open"]))
    df["upper"] = hi_anchor * (1 + df["sigma"])
    df["lower"] = lo_anchor * (1 - df["sigma"])
    pv = df["close"] * df["volume"]
    df["vwap"] = pv.groupby(df["date"]).cumsum() / df["volume"].groupby(df["date"]).cumsum()
    # daily close-to-close vol for sizing, known before today's open
    rets = day_close.pct_change()
    vol = rets.rolling(lookback).std().shift(1)
    df["daily_vol"] = df["date"].map(vol)
    return df


def forced_side(close: float, vwap: float) -> int:
    """Forced daily trade: go with the day's direction so far (above VWAP long, below short)."""
    return 1 if close >= vwap else -1


def noise_signal(close: float, upper: float, lower: float, vwap: float, pos: int,
                 p: IntradayParams, forced: bool = False) -> int:
    """The noise-area decision, shared by the backtest and the live bot.

    Returns the wanted position: 1 long, -1 short, 0 flat.
    - close above the upper band -> long; below the lower band -> short (or flat if
      shorting is off);
    - otherwise keep the position, unless the trailing stop is crossed: a long exits
      when the close drops below max(upper band, VWAP), a short when it rises above
      min(lower band, VWAP).
    """
    if close > upper:
        want = 1
    elif close < lower:
        want = -1 if p.allow_short else 0
    else:
        want = pos
    if p.stop_mode == "decision" and want == pos and pos != 0:
        stop = upper if pos > 0 else lower
        if forced and lower <= close <= upper:
            stop = vwap  # a forced trade starts inside the band: only the VWAP stop applies
        elif p.use_vwap_stop:
            stop = max(stop, vwap) if pos > 0 else min(stop, vwap)
        if (pos > 0 and close < stop) or (pos < 0 and close > stop):
            want = 0
    return want


def _bar_end_minute(ts: pd.Timestamp, bar_minutes: int) -> int:
    return (ts + pd.Timedelta(minutes=bar_minutes)).minute


def backtest_noise_area(bars: pd.DataFrame, p: IntradayParams | None = None,
                        bar_minutes: int = 5) -> IntradayResult:
    """Long above the upper band, short below the lower band, trailing stop at the
    band (or VWAP, whichever is tighter), flat by `flatten_at`."""
    p = p or IntradayParams()
    df = noise_bands(bars, p.lookback_days)
    rng = np.random.default_rng(p.seed)
    daily, trades = {}, []

    for date, day in df.groupby("date", sort=True):
        if day["sigma"].isna().any() or np.isnan(day["daily_vol"].iloc[0]) or len(day) < 20:
            continue
        size = min(p.max_leverage, p.target_daily_vol / max(day["daily_vol"].iloc[0], 1e-6))
        o, h, l, c = (day[k].to_numpy() for k in ("open", "high", "low", "close"))
        up, lo, vw = day["upper"].to_numpy(), day["lower"].to_numpy(), day["vwap"].to_numpy()
        tods = day["tod"].to_numpy()
        idx = day.index

        pos, entry_px, pnl, pending = 0, 0.0, 0.0, None
        traded, forced = False, False
        for i in range(len(day)):
            # 1) execute order decided on the previous bar
            if pending is not None and tods[i] < p.flatten_at:
                new = pending
                pending = None
                if new != pos:
                    if pos != 0:
                        pnl += pos * (o[i] / entry_px - 1) * size
                        pnl -= p.cost_bps / 1e4 * size
                        trades.append((date, "exit", idx[i], pos, o[i]))
                    if new != 0:
                        traded = True
                        entry_px = o[i]
                        pnl -= p.cost_bps / 1e4 * size
                        trades.append((date, "entry", idx[i], new, o[i]))
                    pos = new
            # 2) flatten time
            if tods[i] >= p.flatten_at:
                if pos != 0:
                    pnl += pos * (o[i] / entry_px - 1) * size - p.cost_bps / 1e4 * size
                    trades.append((date, "flatten", idx[i], pos, o[i]))
                    pos = 0
                break
            # 3) intrabar trailing stop (stop level from the previous bar's close)
            if pos != 0 and i > 0 and p.stop_mode == "intrabar":
                stop = up[i - 1] if pos > 0 else lo[i - 1]
                if p.use_vwap_stop:
                    stop = max(stop, vw[i - 1]) if pos > 0 else min(stop, vw[i - 1])
                hit = (pos > 0 and l[i] <= stop) or (pos < 0 and h[i] >= stop)
                if hit:
                    fill = min(stop, o[i]) if pos > 0 else max(stop, o[i])
                    pnl += pos * (fill / entry_px - 1) * size - p.cost_bps / 1e4 * size
                    trades.append((date, "stop", idx[i], pos, fill))
                    pos = 0
            # 4) decisions only at :00 / :30 bar closes, within the entry window
            end_min = _bar_end_minute(idx[i], bar_minutes)
            end_t = (idx[i] + pd.Timedelta(minutes=bar_minutes)).time()
            if end_min in p.decision_minutes and p.first_decision <= end_t <= p.last_entry:
                want = noise_signal(c[i], up[i], lo[i], vw[i], pos, p, forced=forced and pos != 0)
                if p.direction == "random" and want != pos and want != 0:
                    want = rng.choice([-1, 1]) if p.allow_short else 1
                if (p.force_at is not None and not traded and pending is None and pos == 0
                        and want == 0 and end_t >= p.force_at):
                    want, forced = forced_side(c[i], vw[i]), True
                elif want != pos and want != 0 and (c[i] > up[i] or c[i] < lo[i]):
                    forced = False
                if want != pos:
                    pending = want
        daily[date] = pnl

    daily = pd.Series(daily, name="ret").sort_index()
    tr = pd.DataFrame(trades, columns=["date", "kind", "time", "side", "price"])
    return IntradayResult(daily, tr, intraday_stats(daily, tr))


def backtest_orb(bars: pd.DataFrame, p: IntradayParams | None = None,
                 risk_per_trade: float = 0.01, target_r: float = 10.0) -> IntradayResult:
    """5-minute opening range breakout (Zarattini & Aziz 2023): trade in the direction
    of the first 5-minute bar from 09:35, stop at its opposite extreme, take profit at
    `target_r` x risk, else flat by `flatten_at`. Doji first bars are skipped."""
    p = p or IntradayParams()
    df = _sessions(bars)
    daily, trades = {}, []
    for date, day in df.groupby("date", sort=True):
        if len(day) < 20 or day["tod"].iloc[0] != time(9, 30):
            continue
        first = day.iloc[0]
        if first["close"] == first["open"]:
            daily[date] = 0.0
            continue
        side = 1 if first["close"] > first["open"] else -1
        if side < 0 and not p.allow_short:
            daily[date] = 0.0
            continue
        rest = day.iloc[1:]
        entry = rest["open"].iloc[0]
        stop = first["low"] if side > 0 else first["high"]
        risk = abs(entry - stop) / entry
        if risk <= 0:
            daily[date] = 0.0
            continue
        size = min(p.max_leverage, risk_per_trade / risk)
        target = entry * (1 + side * target_r * risk)
        pnl, exit_px, kind = -p.cost_bps / 1e4 * size, None, "flatten"
        for ts, b in rest.iterrows():
            if b["tod"] >= p.flatten_at:
                exit_px = b["open"]
                break
            if (side > 0 and b["low"] <= stop) or (side < 0 and b["high"] >= stop):
                exit_px = min(stop, b["open"]) if side > 0 else max(stop, b["open"])
                kind = "stop"
                break
            if (side > 0 and b["high"] >= target) or (side < 0 and b["low"] <= target):
                exit_px = max(target, b["open"]) if side > 0 else min(target, b["open"])
                kind = "target"
                break
        if exit_px is None:
            exit_px = rest["close"].iloc[-1]
        pnl += side * (exit_px / entry - 1) * size - p.cost_bps / 1e4 * size
        trades.append((date, kind, rest.index[0], side, entry))
        daily[date] = pnl
    daily = pd.Series(daily, name="ret").sort_index()
    tr = pd.DataFrame(trades, columns=["date", "kind", "time", "side", "price"])
    return IntradayResult(daily, tr, intraday_stats(daily, tr))


def intraday_stats(daily: pd.Series, trades: pd.DataFrame | None = None) -> dict:
    if daily.empty:
        return {}
    equity = (1 + daily).cumprod()
    years = len(daily) / TRADING_DAYS
    vol = daily.std() * np.sqrt(TRADING_DAYS)
    dd = equity / equity.cummax() - 1
    active = daily[daily != 0]
    out = {
        "cagr": equity.iloc[-1] ** (1 / years) - 1 if years > 0 else 0.0,
        "volatility": vol,
        "sharpe": daily.mean() * TRADING_DAYS / vol if vol > 0 else 0.0,
        "max_drawdown": dd.min(),
        "days": len(daily),
        "days_traded": int((daily != 0).sum()),
        "win_rate": float((active > 0).mean()) if len(active) else 0.0,
    }
    if trades is not None and len(trades):
        out["entries"] = int((trades["kind"] == "entry").sum()) or len(trades)
    return out


def yearly(daily: pd.Series) -> pd.Series:
    return (1 + daily).groupby(daily.index.year).prod() - 1


def format_intraday(name: str, s: dict) -> str:
    return (f"{name:<22} CAGR {s['cagr']:7.2%}  vol {s['volatility']:6.2%}  Sharpe {s['sharpe']:5.2f}  "
            f"maxDD {s['max_drawdown']:7.2%}  win {s['win_rate']:5.1%}  days traded {s['days_traded']}")
