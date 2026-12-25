# 功能：批次① 新工具测试——供应商/合同/报价/应付/返利/逾期 + 种子参数 + 兜底路由
# 用法：python tests/test_batch1_tools.py（mock _java_get，不依赖 Java 在线）
# 数据流向：canned Java 响应 → 工具函数 → 断言 status/count/items 形状

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _patch_java(monkeypatch, payload):
    from app.agent import tools
    monkeypatch.setattr(tools, "_java_get", lambda path: payload)


def test_supplier_search_and_contract(monkeypatch):
    from app.agent import tools
    _patch_java(monkeypatch, {
        "code": 0,
        "data": [{"id": 1, "code": "SUP-MIDEA", "name": "美的小家电华东经销",
                  "settlement_mode": "BUY", "credit_days": 30}],
    })
    r = tools.exec("supplier_search", {"kw": "美的"})
    assert r["status"] == "ok" and r["count"] == 1
    assert r["items"][0]["code"] == "SUP-MIDEA"

    _patch_java(monkeypatch, {
        "code": 0,
        "data": [{"contract_no": "CT-2026-001", "title": "美的年度采购框架协议",
                  "terms": "违约方按合同总额 5% 支付违约金",
                  "rebate_clause": "满100万返3%"}],
    })
    c = tools.exec("contract_clause", {"kw": "违约"})
    assert c["status"] == "ok" and c["count"] == 1
    assert "违约金" in c["items"][0]["terms"]


def test_supplier_quotes_sorted_source(monkeypatch):
    from app.agent import tools
    _patch_java(monkeypatch, {
        "code": 0,
        "data": [
            {"supplier": "苏泊尔炊具供应", "price": 258.00, "lead_days": 7},
            {"supplier": "美的小家电华东经销", "price": 265.00, "lead_days": 5},
            {"supplier": "京东POP代销合作", "price": 272.00, "lead_days": 3},
        ],
    })
    r = tools.exec("supplier_quotes", {"sku": "SKU-001"})
    assert r["status"] == "ok" and r["count"] == 3
    assert r["items"][0]["price"] <= r["items"][-1]["price"]
    assert r["source"] == "java_s2s"


def test_payable_list_plan_and_rebate(monkeypatch):
    from app.agent import tools
    _patch_java(monkeypatch, {
        "code": 0,
        "data": [{"purchase_order_no": "PO-2026-0002", "supplier": "苏泊尔炊具供应",
                  "total_amt": 9500, "paid_amt": 0, "status": "OPEN",
                  "due_date": "2026-12-10", "days_to_due": -3, "left_amt": 9500}],
    })
    r = tools.exec("payable_list", {"due_within_days": 7})
    assert r["status"] == "ok" and r["count"] == 1
    assert r["items"][0]["days_to_due"] == -3

    _patch_java(monkeypatch, {
        "code": 0,
        "data": [
            {"supplier": "苏泊尔炊具供应", "period": "2026Q4", "status": "PENDING",
             "expected_amt": 20000, "received_amt": 0},
            {"supplier": "美的小家电华东经销", "period": "2026Q3", "status": "RECEIVED",
             "expected_amt": 30000, "received_amt": 30000},
        ],
    })
    rb = tools.exec("rebate_check", {"supplier": "苏泊尔"})
    assert rb["status"] == "ok" and rb["count"] == 1  # kw 过滤生效
    assert rb["items"][0]["period"] == "2026Q4"


def test_overdue_list(monkeypatch):
    from app.agent import tools
    _patch_java(monkeypatch, {
        "code": 0,
        "data": [{"sale_order_no": "SO-X", "customer": "苏宁杭州店",
                  "total_amt": 18000, "paid_amt": 6000, "status": "PARTIAL",
                  "due_date": "2026-12-01", "days_overdue": 7, "left_amt": 12000}],
    })
    r = tools.exec("overdue_list", {})
    assert r["status"] == "ok" and r["count"] == 1
    assert r["items"][0]["days_overdue"] == 7


def test_seeded_inputs():
    from app.agent.react import _seeded_input
    assert _seeded_input("supplier_quotes", "sku=SKU-001") == {"sku": "SKU-001"}
    assert _seeded_input("payable_list", "days=14") == {"due_within_days": 14}
    assert _seeded_input("payable_list", "") == {"due_within_days": 7}
    assert _seeded_input("contract_clause", "supplier=美的") == {"kw": "美的"}
    assert _seeded_input("overdue_list", "随便什么") == {}


def test_fallback_routes_batch1():
    from app.agent.react import _fallback_action
    assert _fallback_action("帮我对苏宁的逾期货款催收")["action"] == "overdue_list"
    assert _fallback_action("这个季度返利到了吗")["action"] == "rebate_check"
    assert _fallback_action("本周该付哪些供应商款项")["action"] == "payable_list"
    assert _fallback_action("给SKU-001比价哪家便宜")["action"] == "supplier_quotes"
    assert _fallback_action("看一下采购合同违约条款")["action"] == "contract_clause"
    assert _fallback_action("美的供应商的账期是多少")["action"] == "supplier_search"


def test_agent_endpoints_seed_plan(monkeypatch):
    """种子计划链路（不依赖真 LLM）：compare 端点工具链正确执行。"""
    from app.agent import tools as tool_mod

    def fake_java(path):
        if "quotes" in path:
            return {"code": 0, "data": [
                {"supplier": "苏泊尔炊具供应", "price": 258.0, "lead_days": 7,
                 "settlement_mode": "BUY", "credit_days": 45}]}
        if "contracts" in path:
            return {"code": 0, "data": [
                {"contract_no": "CT-2026-001", "terms": "违约金5%",
                 "rebate_clause": "满100万返3%"}]}
        return {"code": 0, "data": [
            {"code": "SUP-SUPOR", "name": "苏泊尔炊具供应",
             "settlement_mode": "BUY", "credit_days": 45}]}

    monkeypatch.setattr(tool_mod, "_java_get", fake_java)
    from app.api.routes import AgentCompareIn, agent_compare
    out = agent_compare(AgentCompareIn(sku="SKU-001", kw="", user_role="viewer"))
    assert out["status"] in ("ok", "error")  # LLM 不可用时兜底也允许
    assert "supplier_quotes" in (out.get("tools_used") or [])
    assert out.get("quote_count") == 1
    assert "苏泊尔" in str(out.get("best") or "")
