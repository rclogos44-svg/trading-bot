import numpy as np
import pandas as pd

from goldbot.altcoins import AltSettings, run_altcoins, signal
from goldbot.broker import AccountSnapshot

S = AltSettings()


def series(vals):
    return pd.Series(vals, index=pd.date_range("2026-01-01", periods=len(vals), freq="D"), dtype=float)


def test_buy_on_new_high_only_when_btc_healthy():
    up = series(list(np.linspace(100, 110, 80)) + [120])
    assert signal(up, False, True, S) == "buy"
    assert signal(up, False, False, S) == "hold"


def test_sell_on_new_low_or_btc_unhealthy():
    down = series([100.0] * 80 + [90])
    assert signal(down, True, True, S) == "sell"
    flat = series([100.0] * 80 + [100.5])
    assert signal(flat, True, True, S) == "hold"
    assert signal(flat, True, False, S) == "sell"


def test_short_history_never_buys():
    assert signal(series(list(range(30))), False, True, S) == "hold"


class FakeBroker:
    def __init__(self, positions=None, cash=100_000.0):
        self.positions, self.cash, self.buys, self.closed = positions or {}, cash, [], []

    def account(self): return AccountSnapshot(100_000.0, 100_000.0, 200_000.0)
    def crypto_buying_power(self): return self.cash
    def position_qty(self, sym): return self.positions.get(sym, 0.0)
    def submit_crypto(self, sym, notional=None, qty=None): self.buys.append((sym, notional))
    def close_symbol(self, sym): self.closed.append(sym)


def bars_for(btc_up=True):
    def df(vals):
        s = series(vals)
        return pd.DataFrame({"open": s, "high": s, "low": s, "close": s, "volume": 1.0})
    btc = list(np.linspace(100, 200 if btc_up else 50, 160))
    data = {"BTC/USD": df(btc), "SOL/USD": df(list(np.linspace(10, 11, 159)) + [13]),
            "XRP/USD": df([1.0] * 159 + [0.8])}
    return lambda syms, days=0: data


def test_run_buys_breakouts_sells_breakdowns(tmp_path):
    b = FakeBroker(positions={"XRPUSD": 500.0})
    out = run_altcoins(AltSettings(coins=("SOL", "XRP", "ADA"), state_dir=str(tmp_path)), b, bars_for(), submit=True)
    assert out["SOL/USD"] == "buy" and out["XRP/USD"] == "sell" and out["ADA/USD"] == "waiting"
    assert b.closed == ["XRPUSD"]
    (sym, usd), = b.buys
    assert sym == "SOL/USD" and abs(usd - 100_000 * 0.15 / 3) < 1


def test_btc_down_sells_everything(tmp_path):
    b = FakeBroker(positions={"SOLUSD": 5.0})
    out = run_altcoins(AltSettings(coins=("SOL",), state_dir=str(tmp_path)), b, bars_for(btc_up=False), submit=True)
    assert out["SOL/USD"] == "sell" and b.buys == []


def test_dry_run(tmp_path):
    b = FakeBroker(positions={"XRPUSD": 500.0})
    run_altcoins(AltSettings(coins=("SOL", "XRP"), state_dir=str(tmp_path)), b, bars_for(), submit=False)
    assert b.buys == [] and b.closed == []
