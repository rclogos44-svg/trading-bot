from datetime import time
from types import SimpleNamespace

import pandas as pd

from goldbot.daytrade import DayTradeSettings, DayTrader
from goldbot.intraday import IntradayParams, backtest_noise_area
from tests.test_intraday import make_intraday


class FakeClock:
    def __init__(self, t):
        self.t = pd.Timestamp(t)

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += pd.Timedelta(seconds=seconds)


class FakeBroker:
    def __init__(self, clock, bars):
        self.clock, self.bars = clock, bars
        self.qty, self.orders, self.stops, self.log = 0, [], [], []

    def price(self):
        done = self.bars[self.bars.index + pd.Timedelta(minutes=5) <= self.clock()]
        return float(done["close"].iloc[-1])

    def account(self):
        return SimpleNamespace(equity=100_000.0, last_equity=100_000.0, buying_power=200_000.0)

    def market_is_open(self):
        return True

    def today_close_time(self):
        return self.clock().normalize() + pd.Timedelta(hours=16)

    def position_qty(self, symbol):
        return self.qty

    def cancel_open_orders(self, symbol):
        self.stops = []

    def open_orders(self, symbol):
        return list(self.stops)

    def close_symbol(self, symbol):
        self.cancel_open_orders(symbol)
        self.log.append((self.clock(), "close", -self.qty))
        self.qty = 0
        return SimpleNamespace(id="c")

    def submit_market(self, symbol, qty):
        self.qty += qty
        self.entry_px = self.price()
        self.log.append((self.clock(), "market", qty))
        return SimpleNamespace(id="m")

    def wait_filled(self, oid, timeout=60):
        return SimpleNamespace(id=oid, filled_avg_price=self.price(), status="filled")

    def submit_tagged(self, symbol, qty, cid):
        self.log.append((self.clock(), "forced", qty))
        self.qty += qty
        self.entry_px = self.price()
        return SimpleNamespace(id="f")

    def recent_orders(self, symbol, since):
        return []

    def submit_stop(self, symbol, qty, stop):
        self.stops.append((qty, stop))
        return SimpleNamespace(id="s")


def run_day(tmp_path, drift_day, submit=True, force_at=None, drift=0.001):
    bars = make_intraday(30, drift_day={drift_day: drift}, seed=4)
    day = bars.index.normalize().unique()[drift_day]
    clock = FakeClock(day + pd.Timedelta(hours=9, minutes=50))
    broker = FakeBroker(clock, bars)
    loader = lambda sym: bars[bars.index + pd.Timedelta(minutes=5) <= clock()]
    s = DayTradeSettings(state_dir=str(tmp_path), allocation=0.5, force_at=force_at)
    DayTrader(s, broker, loader, submit=submit, sleep=clock.sleep, clock=clock).run(time(15, 58))
    return bars, day, broker


def test_full_session_enters_protects_and_flattens(tmp_path):
    bars, day, broker = run_day(tmp_path, 25)
    kinds = [k for _, k, _ in broker.log]
    assert "market" in kinds                      # it traded
    assert broker.qty == 0                        # flat at the end
    last = broker.log[-1]
    assert last[1] == "close" and last[0].time() == time(15, 50)


def test_live_entries_match_backtest(tmp_path):
    bars, day, broker = run_day(tmp_path, 25)
    live = [((t - pd.Timedelta(seconds=70)).time(), 1 if q > 0 else -1)
            for t, k, q in broker.log if k == "market"]
    bt = backtest_noise_area(bars, IntradayParams(cost_bps=0)).trades
    bt_day = bt[(bt["date"] == day) & (bt["kind"] == "entry")]
    expected = [(t.time(), int(sd)) for t, sd in zip(bt_day["time"], bt_day["side"])]
    assert live == expected


def test_dry_run_places_no_orders(tmp_path):
    _, _, broker = run_day(tmp_path, 25, submit=False)
    assert broker.log == []


def test_allocation_limits_size(tmp_path):
    _, _, broker = run_day(tmp_path, 25)
    first = next(q for _, k, q in broker.log if k == "market")
    assert abs(first) * broker.entry_px <= 0.5 * 100_000


def test_forced_trade_on_quiet_day_matches_backtest(tmp_path):
    for day_i in range(16, 30):
        bars, day, broker = run_day(tmp_path / str(day_i), day_i, force_at=time(14, 0), drift=0.0)
        live = [((t - pd.Timedelta(seconds=70)).time(), 1 if q > 0 else -1)
                for t, k, q in broker.log if k in ("market", "forced")]
        bt = backtest_noise_area(bars, IntradayParams(cost_bps=0, force_at=time(14, 0))).trades
        bt_day = bt[(bt["date"] == day) & (bt["kind"] == "entry")]
        expected = [(t.time(), int(sd)) for t, sd in zip(bt_day["time"], bt_day["side"])]
        assert live == expected
        assert len(live) >= 1                      # it never goes a day without trading
        assert broker.qty == 0


def test_cli_auto_session_starts(monkeypatch, tmp_path):
    """Regression: `daytrade --session auto` crashed with UnboundLocalError on pandas."""
    import goldbot.__main__ as cli
    import goldbot.broker, goldbot.config, goldbot.daytrade
    ran = {}
    monkeypatch.setattr(goldbot.config, "load_settings", lambda **k: SimpleNamespace(api_key="k", secret_key="s", state_dir=str(tmp_path)))
    monkeypatch.setattr(goldbot.broker, "AlpacaPaperBroker", lambda s: SimpleNamespace())
    monkeypatch.setattr(goldbot.daytrade.DayTrader, "run", lambda self, end: ran.setdefault("end", end))
    cli.main(["daytrade", "--session", "auto", "--symbol", "SMH", "--force-at", "11:00"])
    assert ran["end"] is not None


def _start_with_position(tmp_path, qty, fills_today):
    bars = make_intraday(30, seed=4)
    day = bars.index.normalize().unique()[25]
    clock = FakeClock(day + pd.Timedelta(hours=9, minutes=50))
    broker = FakeBroker(clock, bars)
    broker.qty = qty
    broker.recent_orders = lambda symbol, since: [SimpleNamespace(filled_qty=19, client_order_id="x")] * fills_today
    loader = lambda sym: bars[bars.index + pd.Timedelta(minutes=5) <= clock()]
    s = DayTradeSettings(state_dir=str(tmp_path), allocation=0.5)
    trader = DayTrader(s, broker, loader, submit=True, sleep=clock.sleep, clock=clock)
    trader.run(time(9, 51))   # end right after start-up
    return broker


def test_leftover_position_from_previous_day_is_flattened_at_start(tmp_path):
    """Regression: Dec 8 the SMH flatten failed, leaving a short overnight."""
    broker = _start_with_position(tmp_path, -19, fills_today=0)
    assert broker.qty == 0
    assert broker.log[0][1] == "close"


def test_position_opened_today_is_kept_at_start(tmp_path):
    """A chained afternoon leg must not dump the morning leg's position."""
    broker = _start_with_position(tmp_path, -19, fills_today=1)
    assert broker.qty == -19
