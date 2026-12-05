"""Download intraday bars from Alpaca (consolidated SIP feed, free for data >15 min old).

Usage: python scripts/fetch_intraday.py GLD GDX --minutes 5 --start 2016-01-01 --out data_cache
Writes one gzipped CSV per symbol (timestamps in America/New_York, regular hours only).
"""
import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--minutes", type=int, default=5)
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--out", default="data_cache")
    a = ap.parse_args()

    key = os.environ["ALPACA_API_KEY"]
    secret = os.environ["ALPACA_SECRET_KEY"]
    client = StockHistoricalDataClient(key, secret)
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    for sym in a.symbols:
        frames = []
        start = pd.Timestamp(a.start, tz="UTC")
        while start < end:
            chunk_end = min(start + pd.Timedelta(days=180), pd.Timestamp(end))
            req = StockBarsRequest(
                symbol_or_symbols=sym,
                timeframe=TimeFrame(a.minutes, TimeFrameUnit.Minute),
                start=start.to_pydatetime(),
                end=chunk_end.to_pydatetime(),
                adjustment=Adjustment.ALL,
                feed=DataFeed.SIP,
            )
            df = client.get_stock_bars(req).df
            if not df.empty:
                frames.append(df.xs(sym, level="symbol"))
            start = chunk_end
        df = pd.concat(frames)
        df.index = df.index.tz_convert("America/New_York")
        t = df.index.time
        df = df[(t >= pd.Timestamp("09:30").time()) & (t < pd.Timestamp("16:00").time())]
        df = df[~df.index.duplicated()].sort_index()
        path = out / f"{sym}_{a.minutes}min.csv.gz"
        df[["open", "high", "low", "close", "volume", "vwap"]].to_csv(path)
        print(f"{sym}: {len(df)} bars {df.index[0]} -> {df.index[-1]} -> {path}")


if __name__ == "__main__":
    main()
