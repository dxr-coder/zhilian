# 功能：SQL 执行器——内存假库 mock（接口与真实只读连接对齐）
# 数据流向：{sql:str} → {rows:[dict], columns:[str], elapsed_ms:int, error:str|None}
# 数据形状示例：
#   out: {"rows":[{"dim":"厨房电器","value":12345.6}],"columns":["dim","value"],"elapsed_ms":3,"error":None}
# 日期锚点：DEMO_TODAY=2026-12-01（与 generate_sql.TIME_PRED 一致，改一处需同步）

import re
import time
from collections.abc import Callable
from typing import Any

DEMO_TODAY = "2026-12-01"

# 销售明细（小家电）：order_no, order_date, category, region, customer_name, salesperson, sku_name, sale_amt, cost_amt, qty
MOCK_ROWS: list[dict[str, Any]] = [
    {"order_no": "S001", "order_date": "2026-11-05", "category": "厨房电器", "region": "华东", "customer_name": "苏宁门店", "salesperson": "张三", "sku_name": "电饭煲", "sale_amt": 12000.0, "cost_amt": 7000.0, "qty": 100},
    {"order_no": "S002", "order_date": "2026-11-12", "category": "厨房电器", "region": "华南", "customer_name": "京东自营", "salesperson": "李四", "sku_name": "电水壶", "sale_amt": 8000.0, "cost_amt": 5000.0, "qty": 200},
    {"order_no": "S003", "order_date": "2026-11-20", "category": "生活电器", "region": "华东", "customer_name": "天猫旗舰店", "salesperson": "张三", "sku_name": "电风扇", "sale_amt": 5000.0, "cost_amt": 3000.0, "qty": 300},
    {"order_no": "S004", "order_date": "2026-11-28", "category": "生活电器", "region": "华北", "customer_name": "国美电器", "salesperson": "王五", "sku_name": "加湿器", "sale_amt": 6000.0, "cost_amt": 3600.0, "qty": 150},
    {"order_no": "S005", "order_date": "2026-12-01", "category": "厨房电器", "region": "华东", "customer_name": "苏宁门店", "salesperson": "张三", "sku_name": "微波炉", "sale_amt": 9000.0, "cost_amt": 5400.0, "qty": 120},
    {"order_no": "S006", "order_date": "2026-12-01", "category": "厨房电器", "region": "华南", "customer_name": "京东自营", "salesperson": "李四", "sku_name": "净水器", "sale_amt": 15000.0, "cost_amt": 11000.0, "qty": 50},
    {"order_no": "S007", "order_date": "2026-11-15", "category": "生活电器", "region": "华东", "customer_name": "线下门店", "salesperson": "王五", "sku_name": "空气炸锅", "sale_amt": 4000.0, "cost_amt": 2800.0, "qty": 80},
    {"order_no": "S008", "order_date": "2026-12-01", "category": "个护电器", "region": "华南", "customer_name": "天猫旗舰店", "salesperson": "李四", "sku_name": "剃须刀", "sale_amt": 3000.0, "cost_amt": 1800.0, "qty": 250},
    {"order_no": "S009", "order_date": "2026-11-30", "category": "厨房电器", "region": "华东", "customer_name": "苏宁门店", "salesperson": "张三", "sku_name": "电饭煲", "sale_amt": 7000.0, "cost_amt": 4200.0, "qty": 80},
]

_EQ_COLS = ("region", "category", "customer_name", "salesperson", "sku_name")


def _date_predicate(sql: str) -> Callable[[str], bool] | None:
    """从 SQL 里解析日期谓词；解析不到返回 None（不过滤）。"""
    ge_m = re.search(r"order_date\s*>=\s*'(\d{4}-\d{2}-\d{2})'", sql)
    lt_m = re.search(r"order_date\s*<\s*'(\d{4}-\d{2}-\d{2})'", sql)
    if ge_m and lt_m:
        ge, lt = ge_m.group(1), lt_m.group(1)
        return lambda d: ge <= d < lt
    if ge_m:
        ge = ge_m.group(1)
        return lambda d: d >= ge
    eq_m = re.search(r"order_date\s*=\s*'(\d{4}-\d{2}-\d{2})'", sql)
    if eq_m:
        day = eq_m.group(1)
        return lambda d: d == day
    return None


def _apply_eq_filters(rows: list[dict[str, Any]], sql: str) -> list[dict[str, Any]]:
    out = rows
    for col in _EQ_COLS:
        m = re.search(rf"{col}\s*=\s*'([^']+)'", sql)
        if m:
            val = m.group(1)
            out = [r for r in out if str(r.get(col, "")) == val]
    return out


def _group_key(r: dict[str, Any], col: str) -> str:
    """支持 order_month / order_week 从 order_date 派生。"""
    if col == "order_month":
        return str(r.get("order_date") or "")[:7]
    if col == "order_week":
        d = str(r.get("order_date") or "")
        if len(d) >= 10:
            # ISO-ish: year-Www
            from datetime import date
            try:
                y, m, dd = map(int, d.split("-"))
                iso = date(y, m, dd).isocalendar()
                return f"{iso[0]}-W{iso[1]:02d}"
            except Exception:
                return d[:10]
        return d
    return str(r.get(col, ""))


def _eval_group(rows: list[dict[str, Any]], group_col: str, agg_sql: str,
                desc: bool = False) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(_group_key(r, group_col), []).append(r)

    results = []
    for key, grp in groups.items():
        val = _agg(grp, agg_sql)
        results.append({"dim": key, "value": val})
    # 尊重 SQL ORDER BY DESC/ASC（默认升序）
    results.sort(
        key=lambda x: (x["value"] is None, x["value"]),
        reverse=bool(desc),
    )
    # reverse 会把 None 排最前，修正：None 永远最后
    if desc:
        results = [r for r in results if r["value"] is not None] + [
            r for r in results if r["value"] is None
        ]
    return results


def _agg(rows: list[dict[str, Any]], agg_sql: str) -> Any:
    a = re.sub(r"\s+", "", agg_sql.lower())
    # 毛利率必须先于毛利判断（两者都含 sale_amt-cost_amt）
    if "/" in a and "sale_amt-cost_amt" in a:
        s = sum(r["sale_amt"] for r in rows)
        c = sum(r["sale_amt"] - r["cost_amt"] for r in rows)
        return round(c / s, 4) if s else None
    if a.startswith("count(distinct"):
        if "customer_name" in a:
            return len({r.get("customer_name") for r in rows})
        return len({r["order_no"] for r in rows})
    if a.startswith("count("):
        return len(rows)
    if a.startswith("avg(sale_amt)"):
        return round(sum(r["sale_amt"] for r in rows) / max(len(rows), 1), 2)
    if "sale_amt-cost_amt" in a:
        return round(sum(r["sale_amt"] - r["cost_amt"] for r in rows), 2)
    if a.startswith("sum(cost_amt)"):
        return round(sum(r["cost_amt"] for r in rows), 2)
    if a.startswith("sum(sale_amt)"):
        return round(sum(r["sale_amt"] for r in rows), 2)
    if a.startswith("sum(qty)"):
        return sum(r["qty"] for r in rows)
    raise ValueError(f"MOCK_AGG_UNSUPPORTED: {agg_sql}")


def execute_sql(sql: str) -> dict[str, Any]:
    """mock 执行：白名单表 sale_order_item 的受控查询形态。"""
    t0 = time.time()
    try:
        s = sql.strip().rstrip(";")

        rows = list(MOCK_ROWS)
        date_pred = _date_predicate(s)
        if date_pred:
            rows = [r for r in rows if date_pred(r["order_date"])]
        rows = _apply_eq_filters(rows, s)

        sel = re.search(r"(?is)select\s+(.*?)\s+from\s+sale_order_item", s)
        if not sel:
            return {"rows": [], "columns": [], "elapsed_ms": 0, "error": "PARSE: 无法解析 SELECT"}

        select_list = sel.group(1).strip()
        group_m = re.search(r"(?is)group\s+by\s+([a-zA-Z_][a-zA-Z0-9_]*)", s)

        expr_m = re.search(r"(?is)(.+?)\s+AS\s+value", select_list)
        if not expr_m:
            return {"rows": [], "columns": [], "elapsed_ms": 0, "error": "PARSE: 仅支持聚合查询"}
        agg_expr = expr_m.group(1).strip()
        agg_only = re.search(
            r"(?is)((?:SUM|COUNT|AVG)\s*\(.*(?:\)\s*/\s*(?:NULLIF\s*\()?SUM\s*\([^)]*\)\s*\)?|\)))",
            agg_expr,
        )
        if agg_only:
            agg_expr = agg_only.group(1).strip()
        elif not re.match(r"(?is)^(SUM|COUNT|AVG)\s*\(", agg_expr):
            m2 = re.search(r"(?is)((SUM|COUNT|AVG)\s*\(.*\).*)", agg_expr)
            if not m2:
                return {"rows": [], "columns": [], "elapsed_ms": 0, "error": f"PARSE: 无法解析聚合: {agg_expr[:60]}"}
            agg_expr = m2.group(1).strip()

        if group_m:
            group_col = group_m.group(1)
            if group_col == "dim":
                dim_src = re.search(r"(?is)([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s+dim", select_list)
                group_col = dim_src.group(1) if dim_src else "category"
            desc = bool(re.search(r"(?is)ORDER\s+BY\s+value\s+DESC", s))
            out = _eval_group(rows, group_col, agg_expr, desc=desc)
            lim_m = re.search(r"(?is)LIMIT\s+(\d+)", s)
            if lim_m:
                out = out[: int(lim_m.group(1))]
        else:
            out = [{"dim": None, "value": _agg(rows, agg_expr)}]

        elapsed = int((time.time() - t0) * 1000)
        return {"rows": out, "columns": ["dim", "value"], "elapsed_ms": elapsed, "error": None}
    except Exception as e:
        elapsed = int((time.time() - t0) * 1000)
        return {"rows": [], "columns": [], "elapsed_ms": elapsed, "error": str(e)}
