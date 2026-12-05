"""Thin wrapper around Alpaca's TradingClient, locked to PAPER trading."""
from __future__ import annotations

from dataclasses import dataclass

from .config import LiveTradingRefused, Settings


@dataclass
class AccountSnapshot:
    equity: float
    last_equity: float
    buying_power: float


class AlpacaPaperBroker:
    def __init__(self, settings: Settings, client=None):
        if client is None:
            from alpaca.trading.client import TradingClient

            # paper=True is hard-coded: this class can never place real-money orders.
            client = TradingClient(settings.api_key, settings.secret_key, paper=True)
        self.client = client
        self._verify_paper()

    def _verify_paper(self) -> None:
        base = getattr(self.client, "_base_url", "") or ""
        base = str(getattr(base, "value", base))  # alpaca-py stores a BaseURL enum
        if "paper-api.alpaca.markets" not in base:
            raise LiveTradingRefused(f"Trading client points at {base}, not paper.")

    def account(self) -> AccountSnapshot:
        a = self.client.get_account()
        return AccountSnapshot(float(a.equity), float(a.last_equity), float(a.buying_power))

    def market_is_open(self) -> bool:
        return bool(self.client.get_clock().is_open)

    def position_qty(self, symbol: str) -> float:
        try:
            return float(self.client.get_open_position(symbol).qty)
        except Exception as err:  # Alpaca raises APIError 404 when flat
            if "position does not exist" in str(err).lower() or "404" in str(err):
                return 0.0
            raise

    def cancel_open_orders(self, symbol: str) -> None:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        orders = self.client.get_orders(
            GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol])
        )
        for o in orders:
            self.client.cancel_order_by_id(o.id)

    def submit_market(self, symbol: str, qty: int):
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        side = OrderSide.BUY if qty > 0 else OrderSide.SELL
        # DAY market orders sent outside market hours queue for the next open,
        # matching how the backtest trades (decide at close, fill at next open).
        req = MarketOrderRequest(
            symbol=symbol, qty=abs(qty), side=side, time_in_force=TimeInForce.DAY
        )
        return self.client.submit_order(req)
