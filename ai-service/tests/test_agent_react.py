# 功能：多工具 ReAct Agent 测试——工具注册/JSON解析/兜底路由/端到端（可走真 LLM）
# 用法：python tests/test_agent_react.py
# 数据流向：questions → run_agent → 断言 status/tools/answer 非空

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_tool_registry():
    from app.agent.tools import exec as texec
    from app.agent.tools import list_tools
    names = list_tools()
    expected = {
        "audit_tail", "finance_summary", "invoice_list", "knowledge",
        "metrics_catalog", "nl2query", "ocr", "stock_snapshot", "store_list",
        "suggest", "trial_balance", "transfer_list", "risk_assess",
        # 批次① 供应商/应付/催收
        "supplier_search", "contract_clause", "supplier_quotes",
        "payable_list", "rebate_check", "overdue_list",
        # 批次② 保修/盘点
        "warranty_query", "stocktake_diff",
        # 批次③ 报价/配送/策略
        "quote_price", "delivery_status", "abc_classify",
        "slow_moving", "target_status",
    }
    assert set(names) == expected, names
    assert len(names) == 26, names
    r = texec("nl2query", {"question": "上月毛利多少"})
    assert r["status"] == "ok" and r.get("metric") == "gross_profit"


def test_system_prompt_lists_all_tools():
    """提示词必须动态包含注册表全部工具，禁止只写 8 个。"""
    from app.agent.react import PLAN_SYSTEM, SYSTEM
    from app.agent.tools import list_tools
    for name in list_tools():
        assert name in SYSTEM, f"{name} missing from SYSTEM"
        assert name in PLAN_SYSTEM, f"{name} missing from PLAN_SYSTEM"


def test_parse_action_json():
    from app.agent.react import _parse_action
    a = _parse_action('```json\n{"thought":"查数","action":"nl2query","action_input":{"question":"x"}}\n```')
    assert a["action"] == "nl2query"
    b = _parse_action('{"thought":"t","action":"FINISH","answer":"好"}')
    assert b["action"] == "FINISH"


def test_fallback_router():
    from app.agent.react import _fallback_action
    assert _fallback_action("采购超过多少要审批")["action"] == "knowledge"
    assert _fallback_action("上月毛利多少")["action"] == "nl2query"
    assert _fallback_action("生成补货建议")["action"] == "suggest"
    assert _fallback_action("现在库存还有多少")["action"] == "stock_snapshot"
    assert _fallback_action("回款率怎么样")["action"] == "finance_summary"
    assert _fallback_action("有哪些调拨单")["action"] == "transfer_list"
    assert _fallback_action("总账试算平不平衡")["action"] == "trial_balance"
    assert _fallback_action("开了哪些发票")["action"] == "invoice_list"
    assert _fallback_action("有哪些门店")["action"] == "store_list"


def test_run_agent_nl2query_e2e():
    """端到端：可能走真 LLM；LLM 挂了也有规则兜底，必须 status=ok。"""
    from app.agent.react import run_agent
    r = run_agent("上月毛利多少")
    assert r["status"] == "ok", r
    assert r["answer"], r
    assert r["tools_used"], r
    assert "think" in r["trace"]
    assert "plan" in r["trace"], r["trace"]


def test_stock_snapshot_tool():
    from app.agent.tools import exec as texec
    r = texec("stock_snapshot", {})
    # Java 未起时允许 error，但键必须在
    assert "status" in r


def test_run_agent_policy_e2e():
    from app.agent.react import run_agent
    r = run_agent("采购超过多少钱需要管理员审批")
    assert r["status"] == "ok", r
    assert r["answer"]
    assert r["rounds"] >= 1


def test_run_agent_day_before_yesterday():
    """口语时间词走 agent 也必须给出答案（空数据也算答了）。"""
    from app.agent.react import run_agent
    r = run_agent("前天卖了多少")
    assert r["status"] == "ok", r
    assert r["answer"], r


def main() -> int:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            fn()
            ok += 1
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            print(f"  [FAIL] {fn.__name__}: {type(e).__name__}: {e}")
    print(f"Result: {ok}/{len(fns)} pass")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    sys.exit(main())
