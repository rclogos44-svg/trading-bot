from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from goldbot.backtest import run_backtest
from goldbot.bot import decide, run_once
from goldbot.broker import AlpacaPaperBroker
from goldbot.config import LiveTradingRefused, Settings, assert_paper_url, load_settings
from goldbot.risk import RiskManager
from goldbot.strategies import buy_and_hold, donchian_breakout, trend_filter


def make_bars(closes, start="2020-01-01"):
    closes = np.asarray(closes, dtype=float)
    idx = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame(
        {"open": closes, "high": closes * 1.005, "low": closes * 0.995,
         "close": closes, "volume": 1_000},
        index=idx,
    )


def settings(**kw):
    return Settings(api_key="k", secret_key="s", **kw)


# ---------- paper-only guard ----------

def test_live_url_refused():
    with pytest.raises(LiveTradingRefused):
        assert_paper_url("https://api.alpaca.markets")
    assert_paper_url("https://paper-api.alpaca.markets")


def test_load_settings_refuses_live_base_url(monkeypatch):
    monkeypatch.setenv("ALPACA_BASE_URL", "https://api.alpaca.markets")
    monkeypatch.setenv("ALPACA_API_KEY", "k")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "s")
    with pytest.raises(LiveTradingRefused):
        load_settings()


def test_broker_refuses_live_client():
    with pytest.raises(LiveTradingRefused):
        AlpacaPaperBroker(settings(), client=SimpleNamespace(_base_url="https://api.alpaca.markets"))


def test_real_client_is_paper():
    b = AlpacaPaperBroker(settings())
    url = b.client._base_url
    assert "paper-api" in getattr(url, "value", url)


# ---------- strategies ----------

def test_trend_filter_in_uptrend_out_in_downtrend():
    rng = np.random.default_rng(0)
    up = 100 * np.cumprod(1 + 0.001 + rng.normal(0, 0.008, 300))
    down = up[-1] * np.cumprod(1 - 0.004 + rng.normal(0, 0.008, 150))
    w = trend_filter(make_bars(np.concatenate([up, down])))
    assert w.iloc[:199].eq(0).all()          # not enough history yet
    assert w.iloc[250] > 0                    # uptrend -> long
    assert w.iloc[-1] == 0                    # downtrend -> cash
    assert w.max() <= 1.0


def test_trend_filter_shrinks_when_volatile():
    rng = np.random.default_rng(1)
    calm = 100 * np.cumprod(1 + 0.002 + rng.normal(0, 0.003, 300))
    wild = 100 * np.cumprod(1 + 0.002 + rng.normal(0, 0.03, 300))
    assert trend_filter(make_bars(wild)).iloc[-1] < trend_filter(make_bars(calm)).iloc[-1]


def test_no_lookahead():
    """A weight must not change when future bars are appended."""
    rng = np.random.default_rng(2)
    closes = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, 500))
    full = make_bars(closes)
    for fn in (trend_filter, donchian_breakout):
        w_full = fn(full)
        w_cut = fn(full.iloc[:400])
        pd.testing.assert_series_equal(w_full.iloc[:400], w_cut)


def test_donchian_enters_on_breakout_and_exits():
    closes = np.concatenate([
        np.linspace(80, 100, 220),      # steady rise: above 200 SMA
        np.full(30, 100.0),             # flat range
        [104.0],                        # breakout
        np.linspace(104, 110, 20),
        np.linspace(110, 90, 30),       # collapse -> exit
    ])
    w = donchian_breakout(make_bars(closes))
    assert w.iloc[250] > 0
    assert w.iloc[-1] == 0
    assert w.max() <= 1.0


# ---------- backtest ----------

def test_backtest_trades_at_next_open():
    df = make_bars([100, 100, 100, 100])
    df.loc[df.index[2], "open"] = 110.0       # gap up on day 2
    w = pd.Series([1.0, 1.0, 1.0, 1.0], index=df.index)
    res = run_backtest(df, w, initial_cash=1000, cost_bps=0)
    assert res.equity.iloc[0] == 1000         # weight of day 0 acts on day 1 open
    assert res.trades == 1
    assert res.equity.iloc[-1] == pytest.approx(1000)  # bought at 100, still 100


def test_backtest_costs_reduce_returns():
    rng = np.random.default_rng(3)
    df = make_bars(100 * np.cumprod(1 + rng.normal(0, 0.01, 300)))
    w = pd.Series(np.tile([0.0, 1.0], 150), index=df.index)  # churn
    free = run_backtest(df, w, cost_bps=0).equity.iloc[-1]
    costly = run_backtest(df, w, cost_bps=20).equity.iloc[-1]
    assert costly < free


def test_buy_and_hold_matches_price():
    df = make_bars(np.linspace(100, 150, 50))
    res = run_backtest(df, buy_and_hold(df), initial_cash=100, cost_bps=0)
    # buys at day 1's open, then tracks the price to the end
    assert res.equity.iloc[-1] == pytest.approx(100 * 150 / df["open"].iloc[1], rel=1e-9)


# ---------- risk ----------

def test_drawdown_halts_until_reset(tmp_path):
    rm = RiskManager(tmp_path / "r.json", max_drawdown=0.15, daily_loss_limit=0.5)
    assert rm.check(100_000, today=date(2026, 1, 1))[0]
    ok, reason = rm.check(84_000, today=date(2026, 1, 2))
    assert not ok and "HALTED" in reason
    # still halted after recovery, and persisted to disk
    rm2 = RiskManager(tmp_path / "r.json", 0.15, 0.5)
    assert not rm2.check(100_000, today=date(2026, 1, 3))[0]
    rm2.reset_halt(100_000)
    assert rm2.check(100_000, today=date(2026, 1, 4))[0]


def test_daily_loss_limit(tmp_path):
    rm = RiskManager(tmp_path / "r.json", max_drawdown=0.5, daily_loss_limit=0.03)
    ok, reason = rm.check(96_000, last_equity=100_000, today=date(2026, 1, 1))
    assert not ok and "daily loss" in reason
    assert rm.check(99_000, last_equity=100_000, today=date(2026, 1, 2))[0]


def test_decide_sells_even_when_blocked():
    df = make_bars(np.linspace(120, 80, 260))   # downtrend -> target 0
    d = decide(df, "trend", 100_000, 50, settings(), risk_ok=(False, "HALTED"))
    assert d.order_qty == -50 and d.allowed


def test_decide_blocks_buys_when_halted():
    df = make_bars(np.linspace(80, 120, 260))
    d = decide(df, "trend", 100_000, 0, settings(), risk_ok=(False, "HALTED"))
    assert d.order_qty > 0 and not d.allowed


def test_decide_respects_max_order_notional():
    df = make_bars(np.linspace(80, 120, 260))
    d = decide(df, "trend", 1_000_000, 0, settings(max_order_notional=1_000))
    assert not d.allowed and "notional" in d.reason


# ---------- full run with a fake broker ----------

class FakeBroker:
    def __init__(self, qty=0.0):
        self.qty, self.orders, self.cancelled = qty, [], 0

    def account(self):
        return SimpleNamespace(equity=100_000.0, last_equity=100_000.0, buying_power=200_000.0)

    def market_is_open(self):
        return False

    def position_qty(self, symbol):
        return self.qty

    def cancel_open_orders(self, symbol):
        self.cancelled += 1

    def submit_market(self, symbol, qty):
        self.orders.append((symbol, qty))
        return SimpleNamespace(id="fake")


def test_run_once_dry_run_places_nothing(tmp_path):
    bars = make_bars(np.linspace(80, 120, 300))
    b = FakeBroker()
    d = run_once(settings(state_dir=str(tmp_path)), b, lambda s: bars, submit=False)
    assert d.order_qty > 0 and b.orders == []


def test_run_once_submit_places_order(tmp_path):
    bars = make_bars(np.linspace(80, 120, 300))
    b = FakeBroker()
    d = run_once(settings(state_dir=str(tmp_path)), b, lambda s: bars, submit=True)
    assert b.orders == [("GLDM", d.order_qty)] and b.cancelled == 1


def test_rebalance_band_limits_churn():
    from goldbot.backtest import needs_rebalance
    assert needs_rebalance(0.0, 0.5, 0.1)      # entry
    assert needs_rebalance(0.5, 0.0, 0.1)      # exit
    assert not needs_rebalance(0.50, 0.55, 0.1)
    assert needs_rebalance(0.50, 0.70, 0.1)
    assert not needs_rebalance(0.0, 0.0, 0.1)


def test_decide_ignores_small_drift():
    df = make_bars(np.linspace(80, 120, 260))
    w = trend_filter(df).iloc[-1]
    price = df["close"].iloc[-1]
    held = int(w * 100_000 / price) + 2       # tiny difference from target
    d = decide(df, "trend", 100_000, held, settings())
    assert d.order_qty == 0


def test_close_symbol_waits_for_stop_cancel_then_retries(monkeypatch):
    """Regression: Dec 8 the SMH flatten failed because the stop's cancel had not landed."""
    import time as _time

    monkeypatch.setattr(_time, "sleep", lambda s: None)

    class Client:
        _base_url = "https://paper-api.alpaca.markets"

        def __init__(self):
            self.open, self.closes = [SimpleNamespace(id="stop1")], 0
            self.cancel_polls = 0

        def get_orders(self, req):
            # The cancel takes effect only after two polls.
            if self.open == [] or self.cancel_polls < 2:
                self.cancel_polls += 1
                return list(self.open)
            self.open = []
            return []

        def cancel_order_by_id(self, oid):
            pass

        def close_position(self, symbol):
            self.closes += 1
            if self.open or self.closes == 1:
                raise Exception('{"code":40310000,"message":"insufficient qty available for order"}')
            return SimpleNamespace(id="close1")

    c = Client()
    b = AlpacaPaperBroker(settings(), client=c)
    o = b.close_symbol("SMH")
    assert o.id == "close1"
    assert c.closes == 2
