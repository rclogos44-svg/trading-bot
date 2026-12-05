"""Settings, with a hard guarantee that only Alpaca PAPER trading is used."""
from __future__ import annotations

import os
from dataclasses import dataclass

PAPER_URL = "https://paper-api.alpaca.markets"


class LiveTradingRefused(RuntimeError):
    """Raised whenever anything points the bot at a live (real-money) account."""


@dataclass(frozen=True)
class Settings:
    api_key: str
    secret_key: str
    symbol: str = "GLDM"
    strategy: str = "trend"
    allocation: float = 1.0            # share of account equity this bot may use
    # Risk limits (see docs/research report, "Risk management").
    rebalance_band: float = 0.10       # ignore weight changes smaller than 10% of equity
    max_position_weight: float = 1.0   # never more than 100% of equity, no leverage
    daily_loss_limit: float = 0.03     # skip trading after a 3% down day
    max_drawdown: float = 0.15         # halt (manual restart) after 15% peak-to-trough
    max_order_notional: float = 150_000.0  # bug catcher: refuse absurdly large orders
    state_dir: str = "state"


def load_settings(**overrides) -> Settings:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # pragma: no cover
        pass

    base_url = os.getenv("ALPACA_BASE_URL", PAPER_URL)
    assert_paper_url(base_url)

    key = os.getenv("ALPACA_API_KEY") or os.getenv("APCA_API_KEY_ID")
    secret = os.getenv("ALPACA_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    missing = [n for n, v in (("ALPACA_API_KEY", key), ("ALPACA_SECRET_KEY", secret)) if not v]
    if missing:
        raise RuntimeError(
            f"Missing {', '.join(missing)}. Locally: put your PAPER keys in .env "
            "(see .env.example). On GitHub: add them under Settings -> Secrets and "
            "variables -> Actions -> Secrets."
        )
    return Settings(api_key=key, secret_key=secret, **overrides)


def assert_paper_url(url: str) -> None:
    if "paper-api.alpaca.markets" not in url:
        raise LiveTradingRefused(
            f"Refusing to use {url!r}: this bot only trades on Alpaca PAPER "
            f"({PAPER_URL})."
        )
