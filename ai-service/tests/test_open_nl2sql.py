# 功能：开放 NL2SQL 回归——解析/白名单/非数拦截/规则失败后兜底
# 用法：python tests/test_open_nl2sql.py
# 数据流向：fake chat_fn 或 run_query → 断言 ok/error 不瞎编

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.graph.query_pipeline import run_query  # noqa: E402
from app.nl2sql.open_nl2sql import (  # noqa: E402
    _looks_non_data,
    generate_open_sql,
    parse_llm_sql,
)


def test_parse_sql_and_explain():
    raw = (
        "SQL: SELECT region AS dim, SUM(sale_amt) AS value "
        "FROM sale_order_item WHERE region = '华东' GROUP BY region LIMIT 20\n"
        "EXPLAIN: 华东各地区销售额"
    )
    p = parse_llm_sql(raw)
    assert p and "SELECT" in p["sql"].upper()
    assert "华东" in p["explain"]


def test_parse_rejects_invalid():
    assert parse_llm_sql("INVALID") is None
    assert parse_llm_sql("") is None
    assert parse_llm_sql("DROP TABLE sale_order_item") is None


def test_non_data_blocked_without_llm():
    assert _looks_non_data("今天天气怎么样")
    r = generate_open_sql("今天天气怎么样", chat_fn=lambda *a, **k: "SHOULD_NOT_CALL")
    assert r["ok"] is False and r["reason"] == "NON_DATA"


def test_rejects_dml_via_validate():
    def bad_chat(*a, **k):
        return "SQL: DELETE FROM sale_order_item\nEXPLAIN: x"
    r = generate_open_sql("删掉所有销售", chat_fn=bad_chat)
    # NON_DATA 可能先拦，或 VALIDATE 拦 —— 都必须 ok=False
    assert r["ok"] is False


def test_open_success_with_fake_llm():
    def good_chat(*a, **k):
        return (
            "SQL: SELECT region AS dim, SUM(sale_amt) AS value "
            "FROM sale_order_item GROUP BY region ORDER BY value ASC LIMIT 20\n"
            "EXPLAIN: 各地区销售额"
        )
    r = generate_open_sql("各地区一共卖了多少钱", chat_fn=good_chat)
    assert r["ok"] is True, r
    assert r["mode"] == "open"
    assert "sale_order_item" in r["sql"]
    assert r["metric"] == "sales_amt"


def test_rule_miss_falls_back_to_open():
    """规则认不出的口语 → 开放路径出数（fake LLM 注入）。"""
    import app.graph.query_pipeline as qp

    orig = qp.generate_open_sql

    def fake_open(q, *a, **k):
        return {
            "ok": True,
            "sql": "SELECT COUNT(DISTINCT customer_name) AS value "
                   "FROM sale_order_item LIMIT 1",
            "explain": "不同客户数",
            "metric": "open",
            "mode": "open",
        }

    qp.generate_open_sql = fake_open
    try:
        # 「有多少个客户」无规则指标 → 应走 open
        r = run_query("供应链周转效率如何")
    finally:
        qp.generate_open_sql = orig
    assert r["status"] == "ok", r
    assert r["metric"] == "open"
    assert r["rows"], r
    assert "客户" in (r.get("answer") or "") or r["rows"]


def test_weather_still_error():
    r = run_query("今天天气怎么样")
    assert r["status"] == "error"
    ans = r.get("answer") or ""
    assert "销售额" in ans
    assert "天气" in ans  # 先说人话，再给能查什么
    assert "规则库" not in ans and "开放查询" not in ans


def test_rule_path_unchanged():
    r = run_query("上月毛利多少")
    assert r["status"] == "ok" and r.get("metric") == "gross_profit"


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
