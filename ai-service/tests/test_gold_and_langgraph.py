# 功能：LangGraph 问数回归——金标 6 条不回退 + 图 trace 含节点名
# 用法：python tests/test_gold_and_langgraph.py
# 数据流向：GOLD_QA → run_query → 断言 status=ok 且 metric 一致

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.graph.query_pipeline import run_query  # noqa: E402
from app.seed.metrics import GOLD_QA  # noqa: E402


def test_gold_all_pass():
    fails = []
    for g in GOLD_QA:
        r = run_query(g["q"])
        expect = g.get("metric")
        hit = r["status"] == "ok" and (expect is None or r.get("metric") == expect)
        if not hit:
            fails.append((g["q"], r.get("metric"), r["status"], r.get("error")))
    assert not fails, fails


def test_trace_contains_langgraph_nodes():
    r = run_query("上月毛利多少")
    assert r["status"] == "ok", r.get("error")
    for node in ("understand", "generate", "validate", "execute", "explain"):
        assert node in r["trace"], f"missing {node} in {r['trace']}"


def test_viewer_role_passthrough():
    r = run_query("今天卖了多少", user_role="viewer")
    assert r["user_role"] == "viewer"
    assert r["status"] == "ok"


def test_unknown_question_error_status():
    r = run_query("今天天气怎么样")
    # 没识别到指标 → error 状态（不瞎编数）
    assert r["status"] == "error"
    assert r.get("error")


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
    print(f"Result: {ok}/{len(fns)} pass")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    sys.exit(main())
