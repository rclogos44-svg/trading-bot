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
        if orders:
            self._wait_no_open_orders(symbol)

    def _wait_no_open_orders(self, symbol: str, timeout: float = 15.0) -> None:
        """Cancels are asynchronous: until they land, the shares stay 'held_for_orders'."""
        import time as _t
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        deadline = _t.monotonic() + timeout
        while _t.monotonic() < deadline:
            if not self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol])):
                return
            _t.sleep(0.5)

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

    # ---- extras used by the day-trading bot ----

    def clock(self):
        return self.client.get_clock()

    def today_close_time(self):
        """Today's market close as an ET-naive datetime (handles 1pm early closes)."""
        from alpaca.trading.requests import GetCalendarRequest
        import pandas as pd

        today = pd.Timestamp.now(tz="America/New_York").date()
        cal = self.client.get_calendar(GetCalendarRequest(start=today, end=today))
        if not cal:
            return None
        close = pd.Timestamp(cal[0].close)
        if close.tzinfo is not None:
            close = close.tz_convert("America/New_York").tz_localize(None)
        return close

    def close_symbol(self, symbol: str):
        """Cancel the symbol's open orders, then close its position. Returns the close order or None."""
        import time as _t

        self.cancel_open_orders(symbol)
        for attempt in range(6):
            try:
                return self.client.close_position(symbol)
            except Exception as err:
                msg = str(err).lower()
                if "position does not exist" in msg or "404" in msg:
                    return None
                # A stop being cancelled can still hold the shares for a moment.
                if "insufficient qty" in msg and attempt < 5:
                    self.cancel_open_orders(symbol)
                    _t.sleep(2)
                    continue
                raise

    def wait_filled(self, order_id, timeout: float = 60.0):
        import time as _t

        deadline = _t.time() + timeout
        while _t.time() < deadline:
            o = self.client.get_order_by_id(order_id)
            status = str(getattr(o, "status", "")).lower()
            if "filled" in status and "partially" not in status:
                return o
            if any(x in status for x in ("canceled", "rejected", "expired")):
                return o
            _t.sleep(1.5)
        return self.client.get_order_by_id(order_id)

    def submit_stop(self, symbol: str, qty: int, stop_price: float):
        """Server-side protective stop. qty > 0 sells (protects a long), < 0 buys (protects a short)."""
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import StopOrderRequest

        side = OrderSide.SELL if qty > 0 else OrderSide.BUY
        req = StopOrderRequest(symbol=symbol, qty=abs(qty), side=side,
                               time_in_force=TimeInForce.DAY, stop_price=round(stop_price, 2))
        return self.client.submit_order(req)

    def open_orders(self, symbol: str):
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        return self.client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol]))

    # ---- extras used by the crypto bot ----

    def crypto_buying_power(self) -> float:
        """Cash usable for crypto (crypto cannot be bought on margin)."""
        a = self.client.get_account()
        nm = getattr(a, "non_marginable_buying_power", None)
        return float(nm if nm is not None else a.cash)

    def submit_crypto(self, symbol: str, notional: float | None = None, qty: float | None = None):
        """Crypto market order, good-til-canceled. notional>0 buys dollars; qty<0 sells coins."""
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        if notional is not None:
            req = MarketOrderRequest(symbol=symbol, notional=notional, side=OrderSide.BUY,
                                     time_in_force=TimeInForce.GTC)
        else:
            side = OrderSide.BUY if qty > 0 else OrderSide.SELL
            req = MarketOrderRequest(symbol=symbol, qty=abs(qty), side=side, time_in_force=TimeInForce.GTC)
        return self.client.submit_order(req)

    # ---- extras used by the swing-trade bot ----

    def recent_orders(self, symbol: str, since: str):
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest
        import pandas as pd

        return self.client.get_orders(GetOrdersRequest(
            status=QueryOrderStatus.ALL, symbols=[symbol], limit=500,
            after=pd.Timestamp(since, tz="UTC").to_pydatetime()))

    def submit_tagged(self, symbol: str, qty: int, client_order_id: str):
        """DAY market order with our own id (queues for the next open when the market is closed)."""
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        side = OrderSide.BUY if qty > 0 else OrderSide.SELL
        return self.client.submit_order(MarketOrderRequest(
            symbol=symbol, qty=abs(qty), side=side, time_in_force=TimeInForce.DAY,
            client_order_id=client_order_id))

    def submit_stop_gtc(self, symbol: str, qty: int, stop_price: float):
        """Good-til-canceled protective stop that sells `qty` shares."""
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import StopOrderRequest

        return self.client.submit_order(StopOrderRequest(
            symbol=symbol, qty=abs(qty), side=OrderSide.SELL, time_in_force=TimeInForce.GTC,
            stop_price=round(stop_price, 2)))
