# 功能：根据 Schema 链接结果 + 语义层指标，生成可执行 SQL
# 数据流向：linked(schema_linker输出) + metrics(语义层) → {sql:str, explain:str}
# 数据形状示例：
#   in: {"metrics":["gross_profit"],"dims":["category"],"time_range":"last_month",
#        "filters":{"region":"华东"},"tables":["sale_order_item"]}
#   out: {"sql":"SELECT category AS dim, SUM(sale_amt-cost_amt) AS value FROM sale_order_item WHERE ...",
#         "explain":"上月华东各品类的毛利"}

from typing import Any

DIM_COL = {
    "region": "region",
    "category": "category",
    "customer": "customer_name",
    "supplier": "supplier_name",
    "salesperson": "salesperson",
    "sku": "sku_name",
    "order_date": "order_date",
    "order_month": "order_month",
    "order_week": "order_week",
}

# 时间 → 谓词（与 mock_exec.DEMO_TODAY=2026-12-01 同源）
TIME_PRED = {
    "all": "1=1",
    "today": "order_date = '2026-12-01'",
    "yesterday": "order_date = '2026-11-30'",
    "day_before_yesterday": "order_date = '2026-11-29'",
    "day_before_3": "order_date = '2026-11-28'",
    "this_week": "order_date >= '2026-11-25'",
    "last_week": "order_date >= '2026-11-18' AND order_date < '2026-11-25'",
    "this_month": "order_date >= '2026-12-01'",
    "last_month": "order_date >= '2026-11-01' AND order_date < '2026-12-01'",
    "this_year": "order_date >= '2026-01-01'",
    "last_year": "order_date >= '2025-01-01' AND order_date < '2026-01-01'",
    "last_3d": "order_date >= '2026-11-29'",
    "last_7d": "order_date >= '2026-11-25'",
    "last_30d": "order_date >= '2026-11-01'",
    "this_quarter": "order_date >= '2026-10-01'",
    "last_quarter": "order_date >= '2026-07-01' AND order_date < '2026-10-01'",
}

METRIC_CN = {
    "gross_profit": "毛利",
    "sales_amt": "销售额",
    "sale_qty": "销量",
    "order_cnt": "订单数",
    "avg_order_amt": "客单价",
    "profit_margin": "毛利率",
    "cost_amt": "成本",
    "customer_cnt": "客户数",
}
DIM_CN = {
    "region": "地区",
    "category": "品类",
    "customer": "客户",
    "supplier": "供应商",
    "salesperson": "业务员",
    "sku": "商品",
    "order_date": "日期",
    "order_month": "月份",
    "order_week": "周",
}
TIME_CN = {
    "all": "全部时间",
    "today": "今天",
    "yesterday": "昨天",
    "day_before_yesterday": "前天",
    "day_before_3": "大前天",
    "this_week": "本周",
    "last_week": "上周",
    "this_month": "本月",
    "last_month": "上月",
    "this_year": "今年",
    "last_year": "去年",
    "last_3d": "最近3天",
    "last_7d": "最近7天",
    "last_30d": "最近30天",
    "this_quarter": "本季度",
    "last_quarter": "上季度",
}

AGG = {
    "gross_profit": "SUM(sale_amt - cost_amt)",
    "sales_amt": "SUM(sale_amt)",
    "sale_qty": "SUM(qty)",
    "order_cnt": "COUNT(DISTINCT order_no)",
    "avg_order_amt": "AVG(sale_amt)",
    "profit_margin": "SUM(sale_amt - cost_amt) / NULLIF(SUM(sale_amt), 0)",
    "cost_amt": "SUM(cost_amt)",
    "customer_cnt": "COUNT(DISTINCT customer_name)",
}

# 给最终用户看的引导（禁止出现「规则库 / 开放查询 / NL2SQL」等工程词）
_CAPABLE = (
    "能查这些：\n"
    "· 数字：销售额、毛利、毛利率、销量、订单数、客单价、成本、客户数\n"
    "· 时间：今天、昨天、前天、本周、上周、本月、上月、今年、去年、最近3天/7天\n"
    "· 范围：华东/华南/华北、厨房电器等品类、门店、商品\n"
    "\n"
    "例如：「上月毛利多少」「前天卖了多少」「华东本月销售额」\n"
    "制度、库存、回款、调拨，点上方「智能体」再问。"
)

SUPPORTED_HINT = "这个问题我暂时没听懂，可以换个问法试试。\n\n" + _CAPABLE

WEATHER_HINT = (
    "我这边只管进销存的经营数据和公司制度，天气帮不上忙。\n\n" + _CAPABLE
)

FUTURE_HINT = (
    "数据只更新到 2026-12-01，还查不了明天、下周、下个月。\n"
    "可以改问：今天、昨天、前天、本周、上周、本月、上月，"
    "或直接问「上月毛利多少」「今天卖了多少」。"
)


def generate_sql(linked: dict[str, Any]) -> dict[str, str]:
    """规则生成器：单指标 + 可选维度 + 时间 + 等值过滤。"""
    metrics = linked.get("metrics") or []
    dims = linked.get("dims") or []
    filters = linked.get("filters") or {}
    time_range = linked.get("time_range") or "all"
    top_n = int(linked.get("top_n") or 20)

    if time_range == "future_unsupported":
        raise ValueError("NO_TIME")

    if not metrics:
        raise ValueError("NO_METRIC")

    metric = metrics[0]
    if metric not in AGG:
        raise ValueError(f"NO_AGG: {metric}")

    agg = AGG[metric]
    time_pred = TIME_PRED.get(time_range, "1=1")

    where_parts = [time_pred]
    filter_labels = []
    for dim, val in filters.items():
        col = DIM_COL.get(dim)
        if not col:
            continue
        safe = "".join(ch for ch in str(val) if ch.isalnum() or "一" <= ch <= "鿿")
        if not safe:
            continue
        where_parts.append(f"{col} = '{safe}'")
        filter_labels.append(f"{DIM_CN.get(dim, dim)}={safe}")
    where = " AND ".join(where_parts)

    group_col = DIM_COL.get(dims[0]) if dims else None
    m_cn = METRIC_CN.get(metric, metric)
    t_cn = TIME_CN.get(time_range, time_range)
    f_cn = ("·".join(filter_labels)) if filter_labels else ""

    if group_col:
        order_dir = "DESC" if str(linked.get("order") or "").lower() == "desc" else "ASC"
        sql = (
            f"SELECT {group_col} AS dim, {agg} AS value "
            f"FROM sale_order_item "
            f"WHERE {where} "
            f"GROUP BY {group_col} "
            f"ORDER BY value {order_dir} "
            f"LIMIT {top_n}"
        )
        d_cn = DIM_CN.get(dims[0], dims[0])
        explain = f"{t_cn}{f_cn}各{d_cn}的{m_cn}" if f_cn else f"{t_cn}各{d_cn}的{m_cn}"
        if linked.get("share"):
            explain = explain + "（含占比）"
    else:
        sql = (
            f"SELECT {agg} AS value "
            f"FROM sale_order_item "
            f"WHERE {where} "
            f"LIMIT 1"
        )
        explain = f"{t_cn}{f_cn}的{m_cn}" if f_cn else f"{t_cn}{m_cn}"

    return {"sql": sql, "explain": explain, "metric": metric}
