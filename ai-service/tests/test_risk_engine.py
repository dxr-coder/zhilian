# 功能：审批风险规则回归——定级边界与原因
# 用法：python tests/test_risk_engine.py

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.risk.engine import assess_risk  # noqa: E402


def test_high_spike():
    r = assess_risk({
        "amount": 18000, "threshold": 5000, "avg_amt": 6000,
        "supplier_cnt": 8, "supplier": "美的集团", "need_approval": True,
        "created_by": "operator",
    })
    assert r["level"] == "high", r
    assert r["score"] >= 55
    assert any("倍" in x for x in r["reasons"])


def test_low_normal():
    r = assess_risk({
        "amount": 2000, "threshold": 5000, "avg_amt": 6000,
        "supplier_cnt": 10, "supplier": "美的集团", "need_approval": False,
    })
    assert r["level"] == "low", r
    assert r["score"] < 30


def test_new_supplier_medium():
    r = assess_risk({
        "amount": 6000, "threshold": 5000, "avg_amt": 5000,
        "supplier_cnt": 0, "supplier": "新供应商", "need_approval": True,
    })
    assert r["level"] in ("medium", "high"), r
    assert any("新供应商" in x or "无记录" in x for x in r["reasons"])


def test_llm_optional():
    r = assess_risk(
        {"amount": 18000, "threshold": 5000, "avg_amt": 6000, "supplier_cnt": 8,
         "supplier": "美的", "need_approval": True},
        llm_fn=lambda *a, **k: "建议先核对报价",
    )
    assert "核对报价" in r["summary"]
    assert r["source"] == "rules+llm"


def test_llm_fail_keeps_rules():
    def boom(*a, **k):
        raise RuntimeError("x")

    r = assess_risk(
        {"amount": 18000, "threshold": 5000, "avg_amt": 6000, "supplier_cnt": 8,
         "need_approval": True},
        llm_fn=boom,
    )
    assert r["level"] == "high"
    assert r["source"] == "rules"


def main() -> int:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            fn()
            ok += 1
            print(f"  [PASS] {fn.__name__}")
        except AssertionError as e:
            print(f"  [FAIL] {fn.__name__}: {e}")
        except Exception as e:
            print(f"  [FAIL] {fn.__name__}: {type(e).__name__}: {e}")
    print(f"Result: {ok}/{len(fns)} pass")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    sys.exit(main())
