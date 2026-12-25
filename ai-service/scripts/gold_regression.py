# 功能：金标问句回归评测（P5）
# 用法：python scripts/gold_regression.py
# 数据流向：GOLD_QA → run_query → 对比 metric/status → 打印 PASS/FAIL + 汇总
# 判定：status==ok 且 metric 与金标一致 = PASS；目标 6/6（P5 扩到 30 后 30/30）

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.graph.query_pipeline import run_query  # noqa: E402
from app.seed.metrics import GOLD_QA  # noqa: E402


def main() -> int:
    ok = 0
    total = len(GOLD_QA)
    print(f"Gold regression: {total} questions\n")
    for g in GOLD_QA:
        r = run_query(g["q"])
        expect = g.get("metric")
        hit = r["status"] == "ok" and (expect is None or r.get("metric") == expect)
        ok += int(hit)
        mark = "PASS" if hit else "FAIL"
        print(f"  [{mark}] {g['q']}")
        print(f"         metric={r.get('metric')} status={r['status']} ms={r.get('elapsed_ms')}")
        if r.get("error"):
            print(f"         error={r['error'][:100]}")
    print(f"\nResult: {ok}/{total} pass")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
