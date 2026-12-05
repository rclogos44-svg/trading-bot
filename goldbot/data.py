"""Daily price data: from Alpaca (needs keys) or Yahoo Finance (no keys, for backtests)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

COLUMNS = ["open", "high", "low", "close", "volume"]


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=str.lower)[COLUMNS].dropna()
    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_convert("America/New_York").tz_localize(None)
    df.index = idx.normalize()
    return df[~df.index.duplicated(keep="last")].sort_index()


def load_yahoo(symbol: str, start: str = "2005-01-01", end: str | None = None) -> pd.DataFrame:
    import yfinance as yf

    raw = yf.Ticker(symbol).history(start=start, end=end, auto_adjust=False)
    if raw.empty:
        raise RuntimeError(f"No Yahoo data for {symbol}")
    return _normalize(raw)


def load_alpaca(symbol: str, api_key: str, secret_key: str, days: int = 400) -> pd.DataFrame:
    """Completed daily bars from Alpaca.

    The free plan may not query the most recent 15 minutes of consolidated
    (SIP) data, so we end the request 20 minutes ago and fall back to the IEX feed.
    """
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame

    client = StockHistoricalDataClient(api_key, secret_key)
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    last_err: Exception | None = None
    for feed in (DataFeed.SIP, DataFeed.IEX):
        try:
            req = StockBarsRequest(
                symbol_or_symbols=symbol,
                timeframe=TimeFrame.Day,
                start=end - timedelta(days=int(days * 1.5)),
                end=end,
                adjustment=Adjustment.ALL,
                feed=feed,
            )
            bars = client.get_stock_bars(req).df
            if not bars.empty:
                if isinstance(bars.index, pd.MultiIndex):
                    bars = bars.xs(symbol, level="symbol")
                return _normalize(bars)
        except Exception as err:  # noqa: BLE001 - try the next feed
            last_err = err
    raise RuntimeError(f"Could not load Alpaca bars for {symbol}: {last_err}")


def drop_incomplete_today(df: pd.DataFrame, market_open: bool) -> pd.DataFrame:
    """While the market is open, today's bar is still forming: ignore it."""
    if not market_open or df.empty:
        return df
    today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()
    return df[df.index < today]
