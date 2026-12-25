# 功能：压轴 经营诊断报告 Agent 测试——扇出编排 + 规则报告保底（mock 工具）
# 用法：python tests/test_diagnosis.py

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CANNED = {
    "nl2query": {"status": "ok", "metric": "sales_amt", "answer": "当期销售额 20000 元",
                 "rows": [{"value": 20000}]},
    "finance_summary": {"status": "ok", "total_receivable": 18000, "total_paid": 6000,
                        "recovery_rate": 0.333},
    "overdue_list": {"status": "ok", "count": 1, "items": [
        {"sale_order_no": "SO-1", "customer": "苏宁", "left_amt": 12000,
         "days_overdue": 5}]},
    "abc_classify": {"status": "ok", "count": 2, "summary": {"A": 1, "B": 1, "C": 0},
                     "items": [{"sku": "SKU-001", "abc": "A"}]},
    "slow_moving": {"status": "ok", "count": 1, "items": [
        {"sku": "SKU-OLD", "qty": 30, "value": 900}]},
    "target_status": {"status": "ok", "period": "2026-12", "target": 50000,
                      "actual": 20000, "rate": 0.4, "gap": 30000},
}


def test_diagnosis_rule_report(monkeypatch):
    from app.agent import tools as tm
    monkeypatch.setattr(tm, "exec", lambda name, args: dict(CANNED.get(
        name, {"status": "error", "error": "unknown"})))
    from app.agent.diagnosis import run_diagnosis
    r = run_diagnosis(user_role="admin", use_llm=False)
    assert r["status"] == "ok"
    assert r["source"] == "rule"
    rep = r["report"]
    assert "经营诊断报告" in rep
    assert "40.0%" in rep or "40%" in rep          # 目标达成率 0.4
    assert "回款率" in rep
    assert "逾期" in rep
    assert "呆滞" in rep
    assert "A 类 1" in rep
    assert len(r["tools_used"]) == 6
    # 扇出采集：6 个 collect 节点都执行了
    collects = [t for t in r["trace"] if t.startswith("collect:")]
    assert len(collects) == 6, r["trace"]


def test_diagnosis_survives_tool_failure(monkeypatch):
    """单点工具失败不炸整条链（降级出报告）。"""
    from app.agent import tools as tm

    def boom(name, args):
        if name == "nl2query":
            raise RuntimeError("boom")
        return dict(CANNED.get(name, {"status": "error", "error": "x"}))

    monkeypatch.setattr(tm, "exec", boom)
    from app.agent.diagnosis import run_diagnosis
    r = run_diagnosis(user_role="viewer", use_llm=False)
    assert r["status"] == "ok"
    assert r["parts_status"]["metric"] == "error"
    assert r["parts_status"]["finance"] == "ok"
    assert "经营诊断报告" in r["report"]
