# 功能：批次② 新工具测试——保修/盘点 + 门店行级注入 + 兜底路由
# 用法：python tests/test_batch2_tools.py（mock _java_get / 纯函数）

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _patch(monkeypatch, payload):
    from app.agent import tools
    monkeypatch.setattr(tools, "_java_get", lambda path: payload)


def test_registry_has_21_tools():
    """批次②时 21 个；批次③后总数 26（本文件只校验批次②成员在场）。"""
    from app.agent.tools import list_tools
    names = list_tools()
    assert len(names) >= 21, names
    assert "warranty_query" in names
    assert "stocktake_diff" in names


def test_warranty_query(monkeypatch):
    from app.agent import tools
    _patch(monkeypatch, {
        "code": 0,
        "data": {"serial_no": "SN-1", "found": True, "in_warranty": True,
                 "expire_date": "2027-06-01", "ticket_count": 1,
                 "tickets": [{"ticket_no": "WT-1", "status": "PROCESSING"}]},
    })
    r = tools.exec("warranty_query", {"serial_no": "SN-1"})
    assert r["status"] == "ok" and r["in_warranty"] is True
    assert r["source"] == "java_s2s"
    # 空序列号报错
    assert tools.exec("warranty_query", {})["status"] == "error"


def test_stocktake_diff_latest(monkeypatch):
    from app.agent import tools
    calls = []

    def fake(path):
        calls.append(path)
        if path == "/api/stocktake":
            return {"code": 0, "data": [{"stocktake_no": "ST-1", "status": "DRAFT"}]}
        return {"code": 0, "data": {
            "stocktake_no": "ST-1", "status": "DRAFT",
            "items": [{"sku": "SKU-001", "system_qty": 100, "actual_qty": 98, "diff": -2}],
        }}

    monkeypatch.setattr("app.agent.tools._java_get", fake)
    r = tools.exec("stocktake_diff", {})
    assert r["status"] == "ok" and r["stocktake_no"] == "ST-1"
    assert r["take_status"] == "DRAFT"  # 业务状态不顶掉工具 status
    assert r["items"][0]["diff"] == -2
    assert len(calls) == 2  # 列表 → 详情


def test_store_injection():
    from app.graph.query_pipeline import _inject_store
    out = _inject_store("SELECT SUM(total_amt) FROM sale_order WHERE status='SHIPPED'", 3)
    assert "store_id = 3" in out and "AS sale_order" in out
    # 已带 store_id 不重复注入
    out2 = _inject_store("SELECT 1 FROM sale_order WHERE store_id=5", 3)
    assert out2 == "SELECT 1 FROM sale_order WHERE store_id=5"
    # sale_order_item 不误伤
    out3 = _inject_store("SELECT * FROM sale_order_item", 3)
    assert out3 == "SELECT * FROM sale_order_item"
    # 无范围原样
    assert _inject_store("SELECT 1 FROM sale_order", None) == "SELECT 1 FROM sale_order"


def test_fallback_routes_batch2():
    from app.agent.react import _fallback_action, _seeded_input
    assert _fallback_action("SN-123 在保吗")["action"] == "warranty_query"
    assert _fallback_action("这次盘点差异多少")["action"] == "stocktake_diff"
    assert _seeded_input("warranty_query", "serial=SN-9") == {"serial_no": "SN-9"}
    assert _seeded_input("stocktake_diff", "") == {"stocktake_no": ""}
