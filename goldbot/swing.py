"""Hand-picked swing trades, run automatically on Alpaca PAPER.

Each trade in swing_trades.json has: symbol, shares, stop, take_half_at, exit_sma.
Rules, checked by the workflow:
  evening (after the close):
    - never entered yet           -> market BUY `shares` (fills at the next open)
    - close < exit_sma-day average -> SELL everything (next open); trade is done
    - close >= take_half_at        -> SELL half (next open), once
  morning (just after the open) and evening:
    - holding shares -> make sure a GTC stop order at `stop` covers them all
    - entered before but no shares left (stop hit / exited) -> trade is done, cancel leftovers

"Entered before" and "half taken" are read from Alpaca's own order history (orders are
tagged with client_order_id "swing-<SYMBOL>-entry-..." / "-half-..."), so a lost cache can
never make the bot buy a second time.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

log = logging.getLogger("swing")


@dataclass
class SwingTrade:
    symbol: str
    shares: int
    stop: float
    take_half_at: float | None = None
    exit_sma: int = 50                 # 0 = no moving-average exit (e.g. buying a crash)
    take_all_at: float | None = None   # sell everything once a close reaches this
    exit_by: str | None = None         # sell everything on this date (morning run) at the latest
    start: str = "2026-12-01"     # ignore orders older than this when reading history
    active: bool = True


def load_trades(path: str = "swing_trades.json") -> list[SwingTrade]:
    return [SwingTrade(**t) for t in json.loads(Path(path).read_text())]


def tag(symbol: str, kind: str) -> str:
    return f"swing-{symbol}-{kind}-{datetime.now(timezone.utc):%Y%m%d%H%M%S}"


def has_order(orders, symbol: str, kind: str) -> bool:
    """Any order with our tag that was not canceled/rejected/expired."""
    pre = f"swing-{symbol}-{kind}-"
    for o in orders:
        status = str(getattr(o, "status", "")).lower()
        if str(getattr(o, "client_order_id", "")).startswith(pre) and not any(
                x in status for x in ("canceled", "rejected", "expired")):
            return True
    return False


def manage(t: SwingTrade, broker, bars: pd.DataFrame | None, evening: bool, submit: bool) -> str:
    """One check of one trade. Returns a short status string."""
    sym = t.symbol
    qty = int(broker.position_qty(sym))
    history = broker.recent_orders(sym, t.start)
    entered = has_order(history, sym, "entry")
    half_taken = has_order(history, sym, "half")
    open_orders = list(broker.open_orders(sym))

    def act(desc, fn):
        if submit:
            fn()
            log.info("PAPER %s", desc)
        else:
            log.info("Dry run: would %s", desc)

    if not entered:
        if not evening:
            return "waiting for the evening run to enter"
        act(f"BUY {t.shares} {sym} at the next open",
            lambda: broker.submit_tagged(sym, t.shares, tag(sym, "entry")))
        return "entry submitted"

    pending_qty = sum(int(float(o.qty)) for o in open_orders
                      if str(getattr(o, "side", "")).lower().endswith("buy"))
    today = pd.Timestamp.now(tz="America/New_York").date()
    deadline = t.exit_by and today >= pd.Timestamp(t.exit_by).date()
    if deadline and qty > 0:
        act(f"SELL all {qty} {sym} (deadline {t.exit_by})",
            lambda: (broker.cancel_open_orders(sym), broker.submit_tagged(sym, -qty, tag(sym, "exit"))))
        return "deadline exit submitted"
    # size was raised after entering: buy the difference (only before any profit was taken)
    if not deadline and not half_taken and (qty > 0 or pending_qty > 0) and qty + pending_qty < t.shares:
        add = t.shares - qty - pending_qty
        act(f"BUY {add} more {sym} (size raised to {t.shares})",
            lambda: broker.submit_tagged(sym, add, tag(sym, "add")))
        return "add submitted"

    if qty <= 0:
        pending_buy = any(str(getattr(o, "side", "")).lower().endswith("buy") for o in open_orders)
        if pending_buy:
            return "entry order waiting to fill"
        if open_orders:
            act(f"cancel leftover {sym} orders", lambda: broker.cancel_open_orders(sym))
        return "done (no shares left)"

    if evening and bars is not None and len(bars) >= max(t.exit_sma, 1):
        close = float(bars["close"].iloc[-1])
        sma = float(bars["close"].rolling(t.exit_sma).mean().iloc[-1]) if t.exit_sma else float("nan")
        log.info(f"{sym} close {close:.2f} | {t.exit_sma}-day avg {sma:.2f} | stop {t.stop:.2f} | "
                 f"half-target {t.take_half_at} (taken: {half_taken}) | holding {qty}")
        if t.exit_sma and close < sma:
            act(f"SELL all {qty} {sym} at the next open (close below {t.exit_sma}-day average)",
                lambda: (broker.cancel_open_orders(sym), broker.submit_tagged(sym, -qty, tag(sym, "exit"))))
            return "exit submitted"
        if t.take_all_at and close >= t.take_all_at:
            act(f"SELL all {qty} {sym} at the next open (target {t.take_all_at} reached)",
                lambda: (broker.cancel_open_orders(sym), broker.submit_tagged(sym, -qty, tag(sym, "exit"))))
            return "target exit submitted"
        if t.take_half_at and not half_taken and close >= t.take_half_at and qty >= 2:
            half = qty // 2
            act(f"SELL half ({half}) {sym} at the next open (reached {t.take_half_at})",
                lambda: (broker.cancel_open_orders(sym), broker.submit_tagged(sym, -half, tag(sym, "half"))))
            return "half sell submitted"  # the stop is re-placed for the rest on the next run

    # make sure the protective stop covers exactly the shares held
    stops = [o for o in open_orders if "stop" in str(getattr(o, "order_type", getattr(o, "type", ""))).lower()]
    covered = sum(int(float(o.qty)) for o in stops)
    if covered != qty:
        act(f"place GTC stop: sell {qty} {sym} at {t.stop:.2f}",
            lambda: (broker.cancel_open_orders(sym), broker.submit_stop_gtc(sym, qty, t.stop)))
        return "stop placed"
    return "holding, stop in place"


def run_swing(broker, bars_loader, evening: bool, submit: bool, path: str = "swing_trades.json"):
    out = {}
    for t in load_trades(path):
        if not t.active:
            continue
        bars = bars_loader(t.symbol) if evening else None
        out[t.symbol] = manage(t, broker, bars, evening, submit)
        log.info("%s: %s", t.symbol, out[t.symbol])
    return out
