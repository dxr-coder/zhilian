# 功能：批次③ 新工具测试——报价/配送/ABC/呆滞/目标 + 种子参数 + 兜底
# 用法：python tests/test_batch3_tools.py（mock _java_get）

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_registry_26_tools():
    from app.agent.tools import list_tools
    names = list_tools()
    assert len(names) == 26, names
    for n in ("quote_price", "delivery_status", "abc_classify",
              "slow_moving", "target_status"):
        assert n in names


def _patch(monkeypatch, payload):
    from app.agent import tools
    monkeypatch.setattr(tools, "_java_get", lambda path: payload)


def test_quote_price(monkeypatch):
    from app.agent import tools
    _patch(monkeypatch, {
        "code": 0,
        "data": {"sku": "SKU-001", "customer_level": "GOLD", "unit_price": 255,
                 "qty": 20, "gross": 5100, "discount_total": 300,
                 "final_amt": 4800, "promos": [{"name": "年末满减"}]},
    })
    r = tools.exec("quote_price", {"sku": "SKU-001", "customer_level": "GOLD", "qty": 20})
    assert r["status"] == "ok" and r["final_amt"] == 4800
    assert tools.exec("quote_price", {})["status"] == "error"


def test_delivery_status(monkeypatch):
    from app.agent import tools
    _patch(monkeypatch, {
        "code": 0,
        "data": {"count": 1, "items": [{"delivery_no": "DL-1",
                                        "sale_order_no": "SO-1",
                                        "status": "IN_TRANSIT"}]},
    })
    r = tools.exec("delivery_status", {"kw": "SO-1"})
    assert r["status"] == "ok" and r["items"][0]["status"] == "IN_TRANSIT"
    assert tools.exec("delivery_status", {})["status"] == "error"


def test_abc_and_slow_and_target(monkeypatch):
    from app.agent import tools
    _patch(monkeypatch, {
        "code": 0,
        "data": [{"sku": "SKU-001", "value": 18000, "cum_share": 0.7, "abc": "A"},
                 {"sku": "SKU-002", "value": 5000, "cum_share": 0.85, "abc": "B"}],
    })
    a = tools.exec("abc_classify", {})
    assert a["status"] == "ok" and a["summary"]["A"] == 1

    _patch(monkeypatch, {"code": 0, "data": [
        {"sku": "SKU-OLD", "qty": 30, "value": 900, "last_move": "2026-06-01"}]})
    s = tools.exec("slow_moving", {})
    assert s["status"] == "ok" and s["count"] == 1

    _patch(monkeypatch, {"code": 0, "data": {
        "period": "2026-12", "target": 50000, "actual": 20000,
        "rate": 0.4, "gap": 30000}})
    t = tools.exec("target_status", {})
    assert t["status"] == "ok" and t["rate"] == 0.4


def test_seeded_and_fallback_batch3():
    from app.agent.react import _fallback_action, _seeded_input
    assert _seeded_input("quote_price", "sku=SKU-001 level=GOLD qty=10") == {
        "sku": "SKU-001", "customer_level": "GOLD", "qty": 10}
    assert _seeded_input("delivery_status", "sale_no=SO-9")["kw"] == "SO-9"
    assert _fallback_action("这批货到哪了 SO-88")["action"] == "delivery_status"
    assert _fallback_action("呆滞库存有哪些")["action"] == "slow_moving"
    assert _fallback_action("这个月目标完成多少了")["action"] == "target_status"
