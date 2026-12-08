"""Live QQQ day-trading bot (noise-area model) for Alpaca PAPER trading.

Runs as a session loop: sleeps until each :00/:30 decision time between 10:00 and
15:30 ET, decides with the SAME `noise_signal` function the backtest uses, trades, and
flattens everything at 15:50 ET (or 10 minutes before an early close).

Safety:
- a server-side "disaster" stop order protects every open position, in case the bot dies;
- daily loss limit (account down 1.5% vs yesterday's close) -> flatten, no more trades today;
- drawdown kill switch (10% below peak) -> flatten and halt until `reset-halt`;
- stale data (no bar in the last 10 minutes) -> no new entries;
- one position at a time, whole shares, sized on `allocation` x account equity.
"""
from __future__ import annotations

import logging
import math
import time as _time
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pandas as pd

from .intraday import IntradayParams, forced_side, noise_bands, noise_signal
from .risk import RiskManager

log = logging.getLogger("daytrade")
ET = "America/New_York"


@dataclass
class DayTradeSettings:
    symbol: str = "QQQ"
    allocation: float = 0.5          # share of account equity this bot may use
    max_leverage: float = 1.0        # of its allocation
    target_daily_vol: float = 0.02
    lookback_days: int = 14
    daily_loss_limit: float = 0.015
    max_drawdown: float = 0.10
    disaster_stop_min: float = 0.01  # protective stop at least 1% away
    decision_times: tuple = tuple(time(h, m) for h in range(10, 16) for m in (0, 30) if (h, m) <= (15, 30))
    flatten_at: time = time(15, 50)
    bar_delay_s: int = 70            # wait after the bar closes so the bar is published
    force_at: time | None = None     # "must trade daily": if no trade yet by this time, enter
                                     # in the day's direction (above VWAP long, below short)
    state_dir: str = "state"


def now_et() -> pd.Timestamp:
    return pd.Timestamp.now(tz=ET).tz_localize(None)


# ------------------------------------------------------------------ data

def fetch_bars(api_key: str, secret_key: str, symbol: str, days: int = 40) -> pd.DataFrame:
    """5-minute bars: past days from the consolidated SIP feed, today from IEX (the free
    real-time feed). Only COMPLETED bars are returned. Index: bar start, ET-naive."""
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

    client = StockHistoricalDataClient(api_key, secret_key)
    tf = TimeFrame(5, TimeFrameUnit.Minute)
    now = datetime.now(timezone.utc)
    today_et = pd.Timestamp.now(tz=ET).normalize()
    today_start = today_et.tz_convert("UTC").to_pydatetime()

    def get(start, end, feed):
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=tf, start=start, end=end,
                               adjustment=Adjustment.ALL, feed=feed)
        df = client.get_stock_bars(req).df
        if df.empty:
            return df
        if isinstance(df.index, pd.MultiIndex):
            df = df.xs(symbol, level="symbol")
        return df

    hist_end = min(today_start, now - timedelta(minutes=16))
    hist = get(now - timedelta(days=days), hist_end, DataFeed.SIP)
    today = get(today_start, now, DataFeed.IEX)
    df = pd.concat([x for x in (hist, today) if not x.empty])
    df.index = pd.to_datetime(df.index).tz_convert(ET).tz_localize(None)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    t = df.index.time
    df = df[(t >= time(9, 30)) & (t < time(16, 0))]
    complete = df.index + pd.Timedelta(minutes=5) <= now_et()
    return df.loc[complete, ["open", "high", "low", "close", "volume"]]


# ------------------------------------------------------------------ decision

@dataclass
class Decision:
    at: pd.Timestamp
    close: float
    upper: float
    lower: float
    vwap: float
    current: int
    target: int
    shares: int
    disaster_stop: float | None
    note: str = ""


def decide(bars: pd.DataFrame, decision_time: pd.Timestamp, current_side: int, equity: float,
           s: DayTradeSettings, forced: bool = False, traded_today: bool = True) -> Decision | None:
    """Decision for the bar that ENDS at `decision_time` (e.g. the 9:55 bar at 10:00)."""
    bar_start = decision_time - pd.Timedelta(minutes=5)
    if bar_start not in bars.index:
        return None
    nb = noise_bands(bars.loc[:bar_start], s.lookback_days)
    row = nb.loc[bar_start]
    if pd.isna(row["sigma"]) or pd.isna(row["daily_vol"]):
        return None
    p = IntradayParams(lookback_days=s.lookback_days)
    target = noise_signal(row["close"], row["upper"], row["lower"], row["vwap"], current_side, p,
                          forced=forced and current_side != 0)
    note = ""
    if (s.force_at is not None and not traded_today and current_side == 0 and target == 0
            and decision_time.time() >= s.force_at):
        target, note = forced_side(row["close"], row["vwap"]), "forced"
    size = min(s.max_leverage, s.target_daily_vol / max(row["daily_vol"], 1e-6))
    shares = int(math.floor(s.allocation * equity * size / row["close"]))
    # disaster stop: 3x the median 30-minute range of the lookback window, at least 1%
    past = bars.loc[:bar_start].tail(78 * s.lookback_days)
    rng30 = (past["high"].rolling(6).max() - past["low"].rolling(6).min()) / past["close"]
    dist = max(s.disaster_stop_min, 3 * float(rng30.median()))
    stop = None
    if target > 0:
        stop = row["close"] * (1 - dist)
    elif target < 0:
        stop = row["close"] * (1 + dist)
    return Decision(decision_time, float(row["close"]), float(row["upper"]), float(row["lower"]),
                    float(row["vwap"]), current_side, target, shares, stop, note)


# ------------------------------------------------------------------ session

class DayTrader:
    def __init__(self, s: DayTradeSettings, broker, bars_loader, submit: bool = False,
                 sleep=_time.sleep, clock=now_et):
        self.s, self.broker, self.load_bars, self.submit = s, broker, bars_loader, submit
        self.sleep, self.clock = sleep, clock
        self.risk = RiskManager(Path(s.state_dir) / "daytrade_risk.json", s.max_drawdown, s.daily_loss_limit)
        self.stopped_for_day = False
        self.traded_today = False
        self.forced = False

    # -- helpers
    def side_now(self) -> tuple[int, float]:
        qty = self.broker.position_qty(self.s.symbol)
        return (1 if qty > 0 else -1 if qty < 0 else 0), qty

    def flatten(self, why: str) -> None:
        side, qty = self.side_now()
        if side == 0:
            self.broker.cancel_open_orders(self.s.symbol)
            log.info("Flatten (%s): already flat", why)
            return
        if not self.submit:
            log.info("Dry run: would flatten %g %s (%s)", qty, self.s.symbol, why)
            return
        o = self.broker.close_symbol(self.s.symbol)
        if o is not None:
            self.broker.wait_filled(o.id)
        log.info("Flattened %g %s (%s)", qty, self.s.symbol, why)

    def schedule(self, today: pd.Timestamp, close_at: pd.Timestamp | None):
        flatten = today + pd.Timedelta(hours=self.s.flatten_at.hour, minutes=self.s.flatten_at.minute)
        last_entry = flatten - pd.Timedelta(minutes=20)
        if close_at is not None and close_at < today + pd.Timedelta(hours=16):   # early close
            flatten = close_at - pd.Timedelta(minutes=10)
            last_entry = close_at - pd.Timedelta(minutes=30)
        times = [today + pd.Timedelta(hours=t.hour, minutes=t.minute) for t in self.s.decision_times]
        return [t for t in times if t <= last_entry], flatten

    # -- one decision
    def decide_and_trade(self, at: pd.Timestamp) -> Decision | None:
        acct = self.broker.account()
        ok, reason = self.risk.check(acct.equity, acct.last_equity)
        if not ok:
            log.warning("Risk limit hit at %s: %s", at.time(), reason)
            self.flatten(reason)
            self.stopped_for_day = True
            return None
        bars = self.load_bars(self.s.symbol)
        if bars.empty or bars.index[-1] < at - pd.Timedelta(minutes=10):
            log.warning("Stale data at %s (last bar %s): no new trades", at.time(),
                        bars.index[-1] if len(bars) else None)
            return None
        side, qty = self.side_now()
        if side == 0:
            self.forced = False
        d = decide(bars, at, side, acct.equity, self.s, forced=self.forced, traded_today=self.traded_today)
        if d is None:
            log.warning("Not enough data to decide at %s", at.time())
            return None
        log.info(f"{at:%H:%M} {self.s.symbol} close {d.close:.2f} band [{d.lower:.2f}, {d.upper:.2f}] "
                 f"vwap {d.vwap:.2f} | position {side:+d} -> target {d.target:+d} ({d.shares} sh)"
                 f"{' FORCED daily trade' if d.note == 'forced' else ''}")
        if d.target == side:
            self._ensure_stop(side, qty, d)
            return d
        if not self.submit:
            log.info("Dry run: would go from %+d to %+d (%d shares)", side, d.target, d.shares)
            return d
        if side != 0:
            self.flatten("signal exit/reverse")
        if d.target != 0 and d.shares > 0:
            self.broker.cancel_open_orders(self.s.symbol)
            if d.note == "forced":
                o = self.broker.submit_tagged(self.s.symbol, d.target * d.shares,
                                              f"force-{self.s.symbol}-{at:%Y%m%d%H%M}")
            else:
                o = self.broker.submit_market(self.s.symbol, d.target * d.shares)
            self.traded_today = True
            self.forced = d.note == "forced"
            o = self.broker.wait_filled(o.id)
            fill = float(getattr(o, "filled_avg_price", None) or d.close)
            stop = fill * (d.disaster_stop / d.close)
            self.broker.submit_stop(self.s.symbol, d.target * d.shares, stop)
            log.info("Entered %+d %s @ %.2f, protective stop %.2f", d.target * d.shares, self.s.symbol, fill, stop)
        return d

    def _ensure_stop(self, side: int, qty: float, d: Decision) -> None:
        """Reconcile: an open position must always have a protective stop on the server."""
        if side == 0 or not self.submit:
            return
        if not list(self.broker.open_orders(self.s.symbol)):
            stop = d.close * (0.98 if side > 0 else 1.02)
            self.broker.submit_stop(self.s.symbol, int(qty), stop)
            log.warning("Position had no protective stop; placed one at %.2f", stop)

    # -- the session loop
    def run(self, session_end: time) -> None:
        if not self.broker.market_is_open() and self.clock().time() > time(9, 30):
            log.info("Market closed today; nothing to do.")
            return
        today = self.clock().normalize()
        close_at = self.broker.today_close_time()
        if close_at is None or close_at.normalize() != today:
            log.info("Not a trading day; nothing to do.")
            return
        times, flatten_at = self.schedule(today, close_at)
        todays = None
        if self.submit:
            try:
                todays = [o for o in self.broker.recent_orders(self.s.symbol, str(today.date()))
                          if float(getattr(o, "filled_qty", 0) or 0) > 0]
            except Exception:
                log.exception("Could not read today's orders; assuming no trade yet")
        if todays is not None and self.s.force_at is not None:
            self.traded_today = bool(todays)
            self.forced = any(str(getattr(o, "client_order_id", "")).startswith("force-") for o in todays)
        # A day trader must start the day flat: a position with no fill today was
        # left over by a session that failed to flatten.
        if todays is not None and not todays and self.side_now()[0] != 0:
            self.flatten("left over from a previous day")
        end = today + pd.Timedelta(hours=session_end.hour, minutes=session_end.minute)
        log.info("Session %s -> %s ET. Decisions: %s. Flatten at %s. Orders: %s",
                 self.clock().strftime("%H:%M"), end.strftime("%H:%M"),
                 ", ".join(t.strftime("%H:%M") for t in times), flatten_at.strftime("%H:%M"),
                 "PAPER" if self.submit else "dry run")
        events = [(t, "decide") for t in times] + [(flatten_at, "flatten")]
        for at, kind in sorted(events):
            fire = at + (pd.Timedelta(seconds=self.s.bar_delay_s) if kind == "decide" else pd.Timedelta(0))
            if fire > end:
                break
            if fire < self.clock() - pd.Timedelta(minutes=5):
                continue  # missed (late start); skip rather than act on old data
            wait = (fire - self.clock()).total_seconds()
            if wait > 0:
                self.sleep(wait)
            if kind == "flatten":
                self.flatten("end of day")
                break
            if self.stopped_for_day:
                continue
            try:
                self.decide_and_trade(at)
            except Exception:  # keep the session alive; the protective stop is on the server
                log.exception("Decision at %s failed", at.time())
        log.info("Session finished.")
