import numpy as np
import pandas as pd

from goldbot.broker import AccountSnapshot
from goldbot.crypto import CryptoSettings, crypto_weights, decide_coin, run_crypto


def bars(trend, n=300, start=100.0, seed=0):
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(trend + rng.normal(0, 0.02, n)))
    idx = pd.date_range("2025-01-01", periods=n, freq="D")
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1.0}, index=idx)


class FakeBroker:
    def __init__(self, positions=None, cash=100_000.0):
        self.positions, self.cash, self.orders, self.closed = positions or {}, cash, [], []

    def account(self):
        return AccountSnapshot(100_000.0, 100_000.0, 200_000.0)

    def crypto_buying_power(self):
        return self.cash

    def position_qty(self, sym):
        return self.positions.get(sym, 0.0)

    def submit_crypto(self, symbol, notional=None, qty=None):
        self.orders.append((symbol, notional, qty))

    def close_symbol(self, sym):
        self.closed.append(sym)


def test_weights_full_in_uptrend_zero_in_downtrend():
    s = CryptoSettings()
    assert crypto_weights(bars(0.01), s).iloc[-1] > 0.2
    assert crypto_weights(bars(-0.01), s).iloc[-1] == 0.0


def test_weight_capped_at_one():
    s = CryptoSettings(target_vol=10.0)
    assert crypto_weights(bars(0.01), s).max() <= 1.0


def test_downtrend_closes_existing_position():
    d = decide_coin("BTC/USD", bars(-0.01), 10_000, 0.5, CryptoSettings())
    assert d.close_all and d.order_usd < 0


def test_small_drift_does_not_trade():
    b = bars(0.01)
    s = CryptoSettings()
    w = crypto_weights(b, s).iloc[-1]
    qty = w * 10_000 / b["close"].iloc[-1] * 1.03   # 3% off target
    assert decide_coin("BTC/USD", b, 10_000, qty, s).order_usd == 0


def run(broker, submit=True, **kw):
    data = {"BTC/USD": bars(0.01, seed=1), "ETH/USD": bars(-0.01, seed=2)}
    s = CryptoSettings(state_dir=kw.pop("state_dir"), **kw)
    return run_crypto(s, broker, bars_loader=lambda syms: data, submit=submit)


def test_run_buys_uptrend_and_sells_downtrend(tmp_path):
    b = FakeBroker(positions={"ETHUSD": 3.0})
    run(b, state_dir=str(tmp_path))
    assert b.closed == ["ETHUSD"]
    (sym, notional, qty), = b.orders
    assert sym == "BTC/USD" and 0 < notional <= 10_000   # 20% of 100k split over 2 coins


def test_buy_limited_to_cash(tmp_path):
    b = FakeBroker(cash=1_000.0)
    run(b, state_dir=str(tmp_path))
    assert b.orders[0][1] <= 980.0


def test_dry_run_places_nothing(tmp_path):
    b = FakeBroker(positions={"ETHUSD": 3.0})
    run(b, submit=False, state_dir=str(tmp_path))
    assert b.orders == [] and b.closed == []
