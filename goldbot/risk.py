"""Risk limits and the kill switch for the live (paper) bot."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path


@dataclass
class RiskState:
    peak_equity: float = 0.0
    day: str = ""
    day_start_equity: float = 0.0
    halted: bool = False
    halt_reason: str = ""


class RiskManager:
    """Decides whether the bot may trade right now.

    - Max drawdown: if equity falls `max_drawdown` below its peak, the bot
      HALTS and stays halted until a human runs `python -m goldbot reset-halt`.
    - Daily loss limit: after losing `daily_loss_limit` in a day, no new
      trades until tomorrow.
    """

    def __init__(self, state_path: Path, max_drawdown: float, daily_loss_limit: float):
        self.path = Path(state_path)
        self.max_drawdown = max_drawdown
        self.daily_loss_limit = daily_loss_limit
        self.state = self._load()

    def _load(self) -> RiskState:
        if self.path.exists():
            return RiskState(**json.loads(self.path.read_text()))
        return RiskState()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(asdict(self.state), indent=2))

    def check(
        self, equity: float, last_equity: float | None = None, today: date | None = None
    ) -> tuple[bool, str]:
        """Update state with current equity; return (allowed_to_trade, reason).

        `last_equity` is the account value at the previous close (Alpaca's
        account.last_equity); it is the reference for the daily loss limit.
        """
        s = self.state
        today_s = (today or date.today()).isoformat()
        if s.day != today_s:
            s.day, s.day_start_equity = today_s, (last_equity or equity)
        s.peak_equity = max(s.peak_equity, equity)

        if not s.halted and s.peak_equity > 0:
            dd = 1 - equity / s.peak_equity
            if dd >= self.max_drawdown:
                s.halted = True
                s.halt_reason = f"drawdown {dd:.1%} >= limit {self.max_drawdown:.0%}"
        self.save()

        if s.halted:
            return False, f"HALTED ({s.halt_reason}); run `python -m goldbot reset-halt` to resume"
        if s.day_start_equity > 0:
            day_loss = 1 - equity / s.day_start_equity
            if day_loss >= self.daily_loss_limit:
                return False, f"daily loss {day_loss:.1%} >= limit {self.daily_loss_limit:.0%}"
        return True, "ok"

    def reset_halt(self, equity: float) -> None:
        self.state = RiskState(peak_equity=equity)
        self.save()
