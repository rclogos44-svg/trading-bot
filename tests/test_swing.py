import json
from types import SimpleNamespace

import pandas as pd

from goldbot.swing import run_swing


class FakeBroker:
    def __init__(self, qty=0, history=None, open_orders=None):
        self.qty, self.history, self.oo, self.calls = qty, history or [], open_orders or [], []

    def position_qty(self, s): return self.qty
    def recent_orders(self, s, since): return self.history
    def open_orders(self, s): return self.oo
    def cancel_open_orders(self, s): self.calls.append(("cancel",))
    def submit_tagged(self, s, q, cid): self.calls.append(("market", q, cid.split("-")[2]))
    def submit_stop_gtc(self, s, q, p): self.calls.append(("stop", q, p))


def order(kind, status="filled", side="buy", typ="market", qty=50):
    return SimpleNamespace(client_order_id=f"swing-XLV-{kind}-1", status=status, side=side,
                           order_type=typ, qty=qty)


def bars(last, sma_level=179.0):
    c = [sma_level] * 59 + [last]
    return pd.DataFrame({"close": c}, index=pd.date_range("2026-09-01", periods=60, freq="B"))


def go(tmp_path, b, last=185.0, evening=True):
    f = tmp_path / "t.json"
    f.write_text(json.dumps([{"symbol": "XLV", "shares": 50, "stop": 176.0, "take_half_at": 204.0}]))
    return run_swing(b, lambda s: bars(last), evening, submit=True, path=str(f))["XLV"]


def test_enters_once(tmp_path):
    b = FakeBroker()
    assert go(tmp_path, b) == "entry submitted" and b.calls == [("market", 50, "entry")]
    b = FakeBroker(qty=0, history=[order("entry", status="new")], open_orders=[order("entry", status="new")])
    assert go(tmp_path, b) == "entry order waiting to fill" and b.calls == []


def test_morning_places_stop_after_fill(tmp_path):
    b = FakeBroker(qty=50, history=[order("entry")])
    assert go(tmp_path, b, evening=False) == "stop placed"
    assert ("stop", 50, 176.0) in b.calls


def test_holding_with_stop_does_nothing(tmp_path):
    stop = SimpleNamespace(client_order_id="x", status="new", side="sell", order_type="stop", qty="50")
    b = FakeBroker(qty=50, history=[order("entry")], open_orders=[stop])
    assert go(tmp_path, b) == "holding, stop in place" and b.calls == []


def test_exit_below_sma(tmp_path):
    b = FakeBroker(qty=50, history=[order("entry")])
    assert go(tmp_path, b, last=170.0) == "exit submitted"
    assert ("market", -50, "exit") in b.calls


def test_take_half_once(tmp_path):
    b = FakeBroker(qty=50, history=[order("entry")])
    assert go(tmp_path, b, last=205.0) == "half sell submitted" and ("market", -25, "half") in b.calls
    b = FakeBroker(qty=25, history=[order("entry"), order("half", side="sell")])
    assert go(tmp_path, b, last=206.0) == "stop placed" and ("stop", 25, 176.0) in b.calls


def test_done_after_stop_hit_never_rebuys(tmp_path):
    b = FakeBroker(qty=0, history=[order("entry")])
    assert go(tmp_path, b) == "done (no shares left)"
    assert not any(c[0] == "market" for c in b.calls)


def go2(tmp_path, b, last=185.0, evening=True, **kw):
    f = tmp_path / "t.json"
    f.write_text(json.dumps([{"symbol": "XLV", "shares": 135, "stop": 176.0, **kw}]))
    return run_swing(b, lambda s: bars(last), evening, submit=True, path=str(f))["XLV"]


def test_adds_to_pending_entry(tmp_path):
    pend = order("entry", status="new", qty="50")
    b = FakeBroker(qty=0, history=[pend], open_orders=[pend])
    assert go2(tmp_path, b) == "add submitted" and ("market", 85, "add") in b.calls


def test_target_and_deadline(tmp_path):
    b = FakeBroker(qty=135, history=[order("entry")])
    assert go2(tmp_path, b, last=193.0, take_all_at=192.8) == "target exit submitted"
    b = FakeBroker(qty=135, history=[order("entry")])
    assert go2(tmp_path, b, evening=False, exit_by="2026-01-01") == "deadline exit submitted"
    assert ("market", -135, "exit") in b.calls


def test_no_sma_exit_when_disabled(tmp_path):
    b = FakeBroker(qty=38, history=[order("entry")])
    f = tmp_path / "t.json"
    f.write_text(json.dumps([{"symbol": "XLV", "shares": 38, "stop": 115.0, "take_all_at": 160.0, "exit_sma": 0}]))
    out = run_swing(b, lambda s: bars(130.0, sma_level=190.0), True, submit=True, path=str(f))["XLV"]
    assert out == "stop placed" and not any(c[0] == "market" for c in b.calls)
