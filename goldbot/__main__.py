"""Command line:

  python -m goldbot backtest [--symbol GLD] [--start 2005-01-01] [--cost-bps 5]
  python -m goldbot run [--strategy trend] [--symbol GLDM] [--submit]
  python -m goldbot crypto [--allocation 0.2] [--submit]
  python -m goldbot altcoins [--allocation 0.15] [--submit]
  python -m goldbot reset-halt
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd

from .backtest import format_stats, run_backtest
from .strategies import STRATEGIES


def cmd_backtest(args) -> None:
    from .data import load_yahoo

    df = load_yahoo(args.symbol, start=args.start, end=args.end)
    # Strategies need ~200 days of warm-up, so compute on the full history and
    # report only from --report-start onward.
    report_start = pd.Timestamp(args.report_start) if args.report_start else df.index[210]
    print(f"{args.symbol}: data {df.index[0].date()} -> {df.index[-1].date()}, reporting "
          f"{report_start.date()} onward, cost {args.cost_bps} bps/trade, trades at next open\n")
    for name, fn in STRATEGIES.items():
        w = fn(df)
        window = df.index >= report_start
        res = run_backtest(df[window], w[window], cost_bps=args.cost_bps)
        print(format_stats(name, res.stats, res.trades))
    print("\nPast results are not a forecast. See docs/research for caveats.")


def cmd_run(args) -> None:
    from .broker import AlpacaPaperBroker
    from .bot import run_once
    from .config import load_settings
    from .data import load_alpaca

    settings = load_settings(symbol=args.symbol, strategy=args.strategy, allocation=args.allocation)
    broker = AlpacaPaperBroker(settings)
    run_once(
        settings,
        broker,
        lambda sym: load_alpaca(sym, settings.api_key, settings.secret_key),
        submit=args.submit,
    )


def cmd_daytrade(args) -> None:
    from datetime import time

    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .daytrade import DayTradeSettings, DayTrader, fetch_bars

    settings = load_settings()
    force_at = time.fromisoformat(args.force_at) if args.force_at else None
    s = DayTradeSettings(symbol=args.symbol, allocation=args.allocation, state_dir=settings.state_dir,
                         force_at=force_at)
    broker = AlpacaPaperBroker(settings)
    loader = lambda sym: fetch_bars(settings.api_key, settings.secret_key, sym)
    if args.check:
        import pandas as pd
        from .daytrade import decide
        bars = loader(args.symbol)
        last_day = bars.index.normalize().max()
        print(f"Loaded {len(bars)} bars {bars.index[0]} -> {bars.index[-1]}")
        side = 0
        for t in s.decision_times:
            at = last_day + pd.Timedelta(hours=t.hour, minutes=t.minute)
            d = decide(bars, at, side, broker.account().equity, s)
            if d is None:
                print(f"{t}: no decision (missing data)")
                continue
            print(f"{t:%H:%M} close {d.close:.2f} band [{d.lower:.2f}, {d.upper:.2f}] vwap {d.vwap:.2f} "
                  f"position {side:+d} -> {d.target:+d} ({d.shares} sh)")
            side = d.target
        return
    trader = DayTrader(s, broker, loader, submit=args.submit)
    if args.session == "auto":
        # run as long as a GitHub job may (6h limit), at most until the close;
        # a later scheduled run picks up the rest of the day
        from .daytrade import now_et
        end = min(now_et() + pd.Timedelta(minutes=340), now_et().normalize() + pd.Timedelta(hours=15, minutes=58))
        session_end = end.time()
    else:
        session_end = time(12, 45) if args.session == "am" else time(15, 58)
    trader.run(session_end)


def cmd_crypto(args) -> None:
    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .crypto import CryptoSettings, run_crypto

    settings = load_settings()
    s = CryptoSettings(allocation=args.allocation, state_dir=settings.state_dir)
    run_crypto(s, AlpacaPaperBroker(settings), submit=args.submit)


def cmd_swing(args) -> None:
    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .data import drop_incomplete_today, load_alpaca
    from .swing import run_swing

    settings = load_settings()
    broker = AlpacaPaperBroker(settings)
    is_open = broker.market_is_open()
    loader = lambda sym: drop_incomplete_today(load_alpaca(sym, settings.api_key, settings.secret_key), is_open)
    run_swing(broker, loader, evening=args.when == "evening", submit=args.submit, path=args.file)


def cmd_altcoins(args) -> None:
    from .altcoins import AltSettings, run_altcoins
    from .broker import AlpacaPaperBroker
    from .config import load_settings

    settings = load_settings()
    s = AltSettings(allocation=args.allocation, state_dir=settings.state_dir)
    run_altcoins(s, AlpacaPaperBroker(settings), submit=args.submit)


def cmd_status(args) -> None:
    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .status import print_snapshot

    print_snapshot(AlpacaPaperBroker(load_settings()).client)


def cmd_reset_halt(args) -> None:
    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .risk import RiskManager

    settings = load_settings()
    equity = AlpacaPaperBroker(settings).account().equity
    for name in ("risk_state.json", "daytrade_risk.json", "crypto_risk.json", "altcoin_risk.json"):
        RiskManager(Path(settings.state_dir) / name,
                    settings.max_drawdown, settings.daily_loss_limit).reset_halt(equity)
    print(f"Kill switch reset; new peak equity ${equity:,.2f}")


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="goldbot", description="Gold PAPER-trading bot for Alpaca")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backtest", help="test all strategies on historical data (no keys needed)")
    b.add_argument("--symbol", default="GLD")
    b.add_argument("--start", default="2005-01-01")
    b.add_argument("--end", default=None)
    b.add_argument("--report-start", default=None, help="report results from this date (after warm-up)")
    b.add_argument("--cost-bps", type=float, default=5.0)
    b.set_defaults(func=cmd_backtest)

    r = sub.add_parser("run", help="one daily decision on the Alpaca PAPER account")
    r.add_argument("--symbol", default="GLDM")
    r.add_argument("--strategy", default="trend", choices=[k for k in STRATEGIES if k != "buy_and_hold"])
    r.add_argument("--submit", action="store_true", help="actually place the PAPER order")
    r.add_argument("--allocation", type=float, default=1.0, help="share of account equity to use")
    r.set_defaults(func=cmd_run)

    d = sub.add_parser("daytrade", help="QQQ noise-area day-trading session on Alpaca PAPER")
    d.add_argument("--symbol", default="QQQ")
    d.add_argument("--session", choices=["am", "pm", "full", "auto"], default="full",
                   help="am: until 12:45 ET, pm/full: until the close, auto: as long as one GitHub job may")
    d.add_argument("--allocation", type=float, default=0.5)
    d.add_argument("--submit", action="store_true", help="actually place PAPER orders")
    d.add_argument("--force-at", default=None, help="HH:MM: if no trade yet today by then, trade anyway")
    d.add_argument("--check", action="store_true",
                   help="no trading: load data and show the decisions of the last trading day")
    d.set_defaults(func=cmd_daytrade)

    c = sub.add_parser("crypto", help="daily BTC+ETH trend decision on Alpaca PAPER (runs 24/7)")
    c.add_argument("--allocation", type=float, default=0.2, help="share of account equity for crypto")
    c.add_argument("--submit", action="store_true", help="actually place PAPER orders")
    c.set_defaults(func=cmd_crypto)

    a = sub.add_parser("altcoins", help="daily altcoin breakout decisions on Alpaca PAPER")
    a.add_argument("--allocation", type=float, default=0.15, help="share of account equity")
    a.add_argument("--submit", action="store_true", help="actually place PAPER orders")
    a.set_defaults(func=cmd_altcoins)

    w = sub.add_parser("swing", help="manage the hand-picked trades in swing_trades.json (PAPER)")
    w.add_argument("--when", choices=["morning", "evening"], default="evening")
    w.add_argument("--file", default="swing_trades.json")
    w.add_argument("--submit", action="store_true", help="actually place PAPER orders")
    w.set_defaults(func=cmd_swing)

    st = sub.add_parser("status", help="print a JSON snapshot of the PAPER account for the dashboard")
    st.set_defaults(func=cmd_status)

    h = sub.add_parser("reset-halt", help="clear the drawdown kill switch after reviewing")
    h.set_defaults(func=cmd_reset_halt)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
