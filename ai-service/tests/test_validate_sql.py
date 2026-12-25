# 功能：SQL 安全校验测试（注入/写操作/白名单/LIMIT）
# 用法：python -m pytest tests/test_validate_sql.py -q  （或 python tests/test_validate_sql.py）
# 数据流向：恶意 SQL → validate_sql → 期望 ok=False 且含对应错误码

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.nl2sql.validate_sql import validate_sql  # noqa: E402


def test_reject_update():
    r = validate_sql("UPDATE sale_order SET status='X'")
    assert not r["ok"]
    assert any("ONLY_SELECT" in e or "FORBIDDEN_DML" in e for e in r["errors"])


def test_reject_delete():
    r = validate_sql("DELETE FROM sale_order_item")
    assert not r["ok"]


def test_reject_drop():
    r = validate_sql("DROP TABLE sale_order_item")
    assert not r["ok"]


def test_reject_union_injection_style_write():
    r = validate_sql("SELECT 1; DROP TABLE sale_order_item")
    assert not r["ok"]


def test_reject_table_not_allowlisted():
    r = validate_sql("SELECT * FROM sys_user LIMIT 10")
    assert not r["ok"]
    assert any("TABLE_NOT_ALLOWED" in e for e in r["errors"])


def test_force_limit():
    r = validate_sql("SELECT category FROM sale_order_item")
    assert r["ok"]
    assert "LIMIT" in r["sql"].upper()


def test_limit_cap():
    r = validate_sql("SELECT category FROM sale_order_item LIMIT 99999")
    # 超大 LIMIT：要么报错要么被截断，绝不能原样放行
    assert (not r["ok"]) or ("LIMIT 1000" in r["sql"] or "LIMIT 100" in r["sql"])


def test_allow_select_ok():
    r = validate_sql("SELECT category AS dim, SUM(sale_amt) AS value FROM sale_order_item LIMIT 20")
    assert r["ok"], r["errors"]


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
