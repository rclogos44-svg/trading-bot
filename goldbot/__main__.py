"""Command line:

  python -m goldbot backtest [--symbol GLD] [--start 2005-01-01] [--cost-bps 5]
  python -m goldbot run [--strategy trend] [--symbol GLDM] [--submit]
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

    settings = load_settings(symbol=args.symbol, strategy=args.strategy)
    broker = AlpacaPaperBroker(settings)
    run_once(
        settings,
        broker,
        lambda sym: load_alpaca(sym, settings.api_key, settings.secret_key),
        submit=args.submit,
    )


def cmd_reset_halt(args) -> None:
    from .broker import AlpacaPaperBroker
    from .config import load_settings
    from .risk import RiskManager

    settings = load_settings()
    equity = AlpacaPaperBroker(settings).account().equity
    RiskManager(Path(settings.state_dir) / "risk_state.json",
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
    r.set_defaults(func=cmd_run)

    h = sub.add_parser("reset-halt", help="clear the drawdown kill switch after reviewing")
    h.set_defaults(func=cmd_reset_halt)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
