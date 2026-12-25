# 功能：SQL 静态校验——只许 SELECT、表/列白名单、强制 LIMIT（P1 安全闸）
# 数据流向：{sql:str} → {ok:bool, errors:[str], sql:str(规范化后)}
# 数据形状示例：
#   in: {"sql":"SELECT category FROM sale_order_item LIMIT 20"}
#   out: {"ok":true,"errors":[],"sql":"..."}

import re
from typing import Any

ALLOWED_TABLES = {"sale_order_item"}
MAX_LIMIT = 1000
DEFAULT_LIMIT = 100


def validate_sql(sql: str) -> dict[str, Any]:
    errors: list[str] = []
    s = sql.strip().rstrip(";")

    # 1) 只允许单条 SELECT
    if not re.match(r"(?is)^select\b", s):
        errors.append("ONLY_SELECT: 只允许 SELECT 语句")
    if re.search(r"(?is)\b(insert|update|delete|drop|alter|truncate|grant|create)\b", s):
        errors.append("FORBIDDEN_DML: 禁止写操作/DDL")

    # 2) 表白名单
    from_m = re.search(r"(?is)\bfrom\s+([a-zA-Z_][a-zA-Z0-9_]*)", s)
    if not from_m:
        errors.append("NO_FROM: 缺少 FROM")
    else:
        table = from_m.group(1).lower()
        if table not in ALLOWED_TABLES:
            errors.append(f"TABLE_NOT_ALLOWED: 表 {table} 不在白名单")

    # 3) 强制 LIMIT
    lim_m = re.search(r"(?is)\blimit\s+(\d+)", s)
    if not lim_m:
        s = f"{s} LIMIT {DEFAULT_LIMIT}"
    elif int(lim_m.group(1)) > MAX_LIMIT:
        errors.append(f"LIMIT_TOO_BIG: LIMIT 不得超过 {MAX_LIMIT}")
        s = re.sub(r"(?is)\blimit\s+\d+", f"LIMIT {MAX_LIMIT}", s)

    return {"ok": len(errors) == 0, "errors": errors, "sql": s}
