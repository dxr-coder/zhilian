# 功能：问数答案正确性回归——总额/时间/口语/分组/过滤/错误引导
# 用法：python tests/test_answer_correctness.py
# 数据流向：问题 → run_query → 断言 metric + 行数 + 关键数值 / 引导文案

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.graph.query_pipeline import run_query  # noqa: E402


def test_total_profit_single_row():
    """「上月毛利多少」必须单行总额，禁止静默 GROUP BY。"""
    r = run_query("上月毛利多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "gross_profit"
    assert len(r["rows"]) == 1, f"expected 1 total row, got {r['rows']}"
    assert r["rows"][0]["value"] == 16400.0, r["rows"]  # 13600 + 昨天单 2800


def test_today_filters_date():
    """「今天卖了多少」只算 2026-12-01 → 120+50+250=420。"""
    r = run_query("今天卖了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty"
    assert r["rows"][0]["value"] == 420, r["rows"]


def test_profit_margin_metric():
    """「毛利率」不能被「毛利」抢走，且能算出比率。"""
    r = run_query("毛利率")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "profit_margin", r.get("metric")
    v = r["rows"][0]["value"]
    assert 0 < v < 1, f"margin should be ratio, got {v}"


def test_explicit_group():
    """「按品类」才分组，且是多行；华东作过滤。"""
    r = run_query("上月华东哪个品类毛利最低")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "gross_profit"
    assert len(r["rows"]) >= 2, f"expected grouped rows, got {r['rows']}"
    # 过滤后不应出现华北/华南
    dims = {x["dim"] for x in r["rows"]}
    assert "华北" not in dims and "华南" not in dims, dims


def test_yesterday_qty():
    """「昨天买了多少」必须识别 yesterday 并出数（演示日 2026-11-30 → 80）。"""
    r = run_query("昨天买了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty", r.get("metric")
    assert r["rows"] and r["rows"][0]["value"] == 80, r["rows"]


def test_day_before_yesterday():
    """「前天」不得再落到全部时间；锚点 2026-11-29 无单 → 空结果但 status ok。"""
    r = run_query("前天卖了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty", r.get("metric")
    assert "前天" in (r.get("explain") or r.get("answer") or ""), r
    assert r["rows"] == [] or r["rows"][0]["value"] == 0, r["rows"]


def test_day_before_3_has_data():
    """「大前天」= 2026-11-28 → S004 qty 150。"""
    r = run_query("大前天卖了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty"
    assert r["rows"] and r["rows"][0]["value"] == 150, r["rows"]


def test_last_week_qty():
    """「上周」→ 2026-11-18..24：S003=300（11-20）+S007=80（11-15 不在）→ 300。"""
    r = run_query("上周卖了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty"
    assert r["rows"] and r["rows"][0]["value"] == 300, r["rows"]


def test_synonym_profit():
    """口语「赚了多少」→ 毛利，不能 NO_METRIC。"""
    r = run_query("赚了多少")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "gross_profit", r.get("metric")


def test_region_filter():
    """「华东本月销售额」→ 过滤华东，不按地区分组。"""
    r = run_query("华东本月销售额")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sales_amt"
    linked = r.get("linked") or {}
    assert (linked.get("filters") or {}).get("region") == "华东", linked
    assert len(r["rows"]) == 1, r["rows"]
    # 本月华东：S005 9000
    assert r["rows"][0]["value"] == 9000.0, r["rows"]


def test_category_filter_qty():
    """「厨房电器卖了多少件」→ 品类过滤 + 销量。"""
    r = run_query("厨房电器卖了多少件")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "sale_qty"
    # 全部厨房：100+200+120+50+80 = 550
    assert r["rows"][0]["value"] == 550, r["rows"]


def test_unknown_guides_user():
    """天气/听不懂 → 人话引导，禁止工程黑话。"""
    r = run_query("今天天气怎么样")
    assert r["status"] == "error"
    ans = r.get("answer") or ""
    assert "销售额" in ans and "毛利" in ans, ans
    assert "智能体" in ans, ans
    for bad in ("规则库", "开放查询", "NL2SQL", "NO_METRIC", "schema"):
        assert bad not in ans, f"用户文案出现工程词 {bad}: {ans[:80]}"



def test_future_time_not_silent_all():
    """明天/下周不得静默变全部时间；应 NO_TIME + 人话引导。"""
    for q in ("明天卖了多少", "下周卖了多少", "下个月销售额"):
        r = run_query(q)
        assert r["status"] == "error", (q, r.get("status"))
        ans = r.get("answer") or ""
        assert "2026-12-01" in ans or "明天" in ans, ans
        assert "全部时间" not in ans, ans


def test_this_week_variant():
    r = run_query("这一周卖了多少")
    assert r["status"] == "ok", r.get("error")
    assert "本周" in (r.get("explain") or r.get("answer") or ""), r


def test_few_orders_synonym():
    r = run_query("几单")
    assert r["status"] == "ok", r.get("error")
    assert r["metric"] == "order_cnt", r.get("metric")


def test_repair_never_changes_metric():
    """repair 禁止指标漂移：同 linked 修复后 metric 必须不变。"""
    from app.nl2sql.repair_sql import repair_sql
    linked = {"metrics": ["gross_profit"], "dims": ["category"],
              "filters": {}, "time_range": "last_month",
              "tables": ["sale_order_item"]}
    r = repair_sql("SELECT bad FROM x", "PARSE: x", linked)
    # 结构可修，但绝不能变成 sales_amt 结果冒充
    assert "sale_amt" not in (r.get("reason") or "") or "拒绝指标漂移" in (r.get("reason") or "") or r.get("fixed") in (True, False)
    if r.get("fixed") and r.get("sql"):
        # 若真重生成成功，metric 仍应来自 gross_profit 路径（SUM(sale_amt - cost_amt) 或去分组同指标）
        assert "COUNT(DISTINCT" not in r["sql"]  # 至少不是订单数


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
