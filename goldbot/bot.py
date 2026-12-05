"""One run of the paper-trading bot: look at the data, decide, (maybe) place an order.

Meant to be run once per trading day, after the 4pm ET close (e.g. 4:30pm ET).
Orders placed then fill at the next morning's open, exactly like the backtest.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .backtest import needs_rebalance
from .config import Settings
from .risk import RiskManager
from .strategies import STRATEGIES

log = logging.getLogger("goldbot")


@dataclass
class Decision:
    target_weight: float
    current_qty: float
    target_qty: int
    order_qty: int
    allowed: bool
    reason: str


def decide(
    bars: pd.DataFrame,
    strategy: str,
    equity: float,
    current_qty: float,
    settings: Settings,
    risk_ok: tuple[bool, str] = (True, "ok"),
) -> Decision:
    weights = STRATEGIES[strategy](bars)
    weight = float(min(max(weights.iloc[-1], 0.0), settings.max_position_weight))
    price = float(bars["close"].iloc[-1])
    budget = equity * settings.allocation
    current_weight = current_qty * price / budget if budget > 0 else 0.0
    if needs_rebalance(current_weight, weight, settings.rebalance_band):
        target_qty = int(math.floor(weight * budget / price))
    else:
        target_qty = int(round(current_qty))  # small drift: leave it alone
    order_qty = target_qty - int(round(current_qty))

    allowed, reason = risk_ok
    if allowed and abs(order_qty) * price > settings.max_order_notional:
        allowed, reason = False, (
            f"order notional ${abs(order_qty) * price:,.0f} exceeds "
            f"max_order_notional ${settings.max_order_notional:,.0f}"
        )
    # Selling to reduce risk is always allowed, even when risk limits block buys.
    if not allowed and order_qty < 0 and "notional" not in reason:
        allowed, reason = True, f"{reason}; reducing position is still allowed"
    return Decision(weight, current_qty, target_qty, order_qty, allowed, reason)


def run_once(settings: Settings, broker, bars_loader, submit: bool = False) -> Decision:
    acct = broker.account()
    market_open = broker.market_is_open()
    from .data import drop_incomplete_today

    bars = drop_incomplete_today(bars_loader(settings.symbol), market_open)
    if len(bars) < 210:
        raise RuntimeError(f"Need >=210 daily bars, got {len(bars)}")

    risk = RiskManager(
        Path(settings.state_dir) / "risk_state.json",
        settings.max_drawdown,
        settings.daily_loss_limit,
    )
    risk_ok = risk.check(acct.equity, acct.last_equity)
    qty = broker.position_qty(settings.symbol)
    d = decide(bars, settings.strategy, acct.equity, qty, settings, risk_ok)

    log.info(
        f"PAPER {settings.symbol} | equity ${acct.equity:,.2f} | last close "
        f"{bars.index[-1].date()} {bars['close'].iloc[-1]:.2f} | strategy={settings.strategy} "
        f"target weight {d.target_weight:.1%} | hold {qty:g} -> target {d.target_qty} "
        f"(order {d.order_qty:+d}) | risk: {d.reason}"
    )

    if d.order_qty == 0:
        log.info("No trade needed.")
    elif not d.allowed:
        log.warning("Trade blocked: %s", d.reason)
    elif not submit:
        log.info("Dry run: would %s %d %s. Re-run with --submit to place the PAPER order.",
                 "BUY" if d.order_qty > 0 else "SELL", abs(d.order_qty), settings.symbol)
    else:
        broker.cancel_open_orders(settings.symbol)
        order = broker.submit_market(settings.symbol, d.order_qty)
        log.info("Submitted PAPER order %s: %+d %s", getattr(order, "id", "?"),
                 d.order_qty, settings.symbol)
    return d
