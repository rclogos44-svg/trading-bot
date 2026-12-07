"""Snapshot of the PAPER account for the dashboard: equity, positions, today's orders,
each tagged with the bot that owns it. Printed as one JSON line between markers."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .altcoins import ALTS

BOTS = {"GLDM": "Gold trend", "QQQ": "QQQ day trader", "SMH": "Forced day trader", "BTCUSD": "BTC + ETH trend",
        "BTC/USD": "BTC + ETH trend", "ETHUSD": "BTC + ETH trend", "ETH/USD": "BTC + ETH trend"}
for c in ALTS:
    BOTS[f"{c}USD"] = BOTS[f"{c}/USD"] = "Altcoin breakouts"


def bot_for(symbol: str, client_order_id: str = "") -> str:
    if client_order_id.startswith("swing-"):
        return "Swing trade"
    if client_order_id.startswith("force-"):
        return "Forced day trader"
    return BOTS.get(symbol, "Swing trade" if symbol in ("XLV", "NVDA") else "Other")


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _s(x):
    v = getattr(x, "value", x)
    return None if v is None else str(v)


def snapshot(client, days: int = 3) -> dict:
    from alpaca.trading.enums import QueryOrderStatus
    from alpaca.trading.requests import GetOrdersRequest

    a = client.get_account()
    clock = client.get_clock()
    positions = []
    for p in client.get_all_positions():
        positions.append({
            "symbol": p.symbol, "bot": bot_for(p.symbol), "qty": _f(p.qty), "side": _s(p.side),
            "avg_price": _f(p.avg_entry_price), "price": _f(p.current_price),
            "value": _f(p.market_value), "pnl": _f(p.unrealized_pl), "pnl_pct": _f(p.unrealized_plpc),
            "pnl_today": _f(p.unrealized_intraday_pl),
        })
    since = datetime.now(timezone.utc) - timedelta(days=days)
    orders = []
    for o in client.get_orders(GetOrdersRequest(status=QueryOrderStatus.ALL, after=since, limit=500)):
        cid = str(o.client_order_id or "")
        orders.append({
            "time": (o.filled_at or o.submitted_at or o.created_at).isoformat(),
            "symbol": o.symbol, "bot": bot_for(o.symbol, cid), "side": _s(o.side),
            "type": _s(o.order_type), "qty": _f(o.qty), "notional": _f(o.notional),
            "filled_qty": _f(o.filled_qty), "fill_price": _f(o.filled_avg_price),
            "stop_price": _f(o.stop_price), "status": _s(o.status),
        })
    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "market_open": bool(clock.is_open),
        "next_open": clock.next_open.isoformat(), "next_close": clock.next_close.isoformat(),
        "equity": _f(a.equity), "last_equity": _f(a.last_equity), "cash": _f(a.cash),
        "buying_power": _f(a.buying_power), "positions": positions, "orders": orders,
    }


def print_snapshot(client) -> None:
    print("STATUS_JSON_BEGIN")
    print(json.dumps(snapshot(client), separators=(",", ":")))
    print("STATUS_JSON_END")
