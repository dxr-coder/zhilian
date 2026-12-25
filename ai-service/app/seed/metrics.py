# 功能：语义层指标种子（问数的口径唯一来源，P4 可改为 Java 下发/DB 加载）
# 数据流向：METRICS(list) → schema_linker / generate_sql / RAG 口径检索
# 数据形状示例：
#   {"name":"gross_profit","aliases":["毛利","利润额","赚了多少"],"tables":["sale_order_item"],
#    "dims":["category","region"],"doc":"毛利=销售额-成本，按出库明细汇总"}

from typing import Any

METRICS: list[dict[str, Any]] = [
    {
        "name": "sales_amt",
        "aliases": [
            "销售额", "销售金额", "销售总额", "营收", "GMV", "gmv",
            "收入", "进账", "流水", "卖了多少钱", "做了多少业绩", "业绩", "营业额", "卖货收入",
            "总金额", "卖了多钱", "销售量金额",
        ],
        "tables": ["sale_order_item"],
        "dims": ["category", "region", "customer", "salesperson", "sku"],
        "doc": "销售额=销售明细 sale_amt 汇总，按订单日期过滤。",
    },
    {
        "name": "cost_amt",
        "aliases": [
            "成本", "销售成本", "总成本", "进货成本", "货款成本",
            "花了多少钱", "成本多少", "成本金额",
        ],
        "tables": ["sale_order_item"],
        "dims": ["category", "region", "supplier", "sku"],
        "doc": "销售成本=SUM(cost_amt)，按出库明细汇总。",
    },
    {
        "name": "gross_profit",
        "aliases": [
            "毛利", "利润额", "毛利润", "利润", "赚了多少", "赚了多少钱", "挣了多少", "盈利额",
            "挣了多少", "挣了多少钱", "盈利", "赚多少", "利润多少",
        ],
        "tables": ["sale_order_item"],
        "dims": ["category", "region", "salesperson", "sku"],
        "doc": "毛利=销售额-成本，公式 SUM(sale_amt-cost_amt)，按出库明细汇总。",
    },
    {
        "name": "profit_margin",
        "aliases": ["毛利率", "利润率", "毛利润率", "利润比例", "赚的比率"],
        "tables": ["sale_order_item"],
        "dims": ["category", "region"],
        "doc": "毛利率=(销售额-成本)/销售额，注意与毛利额区分。",
    },
    {
        "name": "sale_qty",
        "aliases": [
            "销量", "销售数量", "卖了多少", "卖得最多", "卖最多", "销量最高", "买了多少", "买了多少件",
            "出了多少", "出库多少", "出了多少货", "多少件", "几件",
            "卖了多少件", "走了多少货", "走量",
        ],
        "tables": ["sale_order_item"],
        "dims": ["category", "sku", "region"],
        "doc": "销量=SUM(qty)。",
    },
    {
        "name": "order_cnt",
        "aliases": [
            "订单数", "单量", "多少单", "多少笔", "笔订单", "成交单数", "开了多少单", "有几单",
            "几单", "几个单", "多少个订单", "接了多少单", "成交单数",
            "有没有单", "有单吗", "出了几单", "成了几单",
        ],
        "tables": ["sale_order_item"],
        "dims": ["region", "salesperson", "customer"],
        "doc": "订单数=COUNT(DISTINCT order_no)。",
    },
    {
        "name": "avg_order_amt",
        "aliases": [
            "客单价", "平均订单金额", "均价", "平均每单", "单均金额",
            "平均一单", "每单多少钱",
        ],
        "tables": ["sale_order_item"],
        "dims": ["customer", "region"],
        "doc": "客单价=AVG(sale_amt)。",
    },
    {
        "name": "customer_cnt",
        "aliases": ["客户数", "多少客户", "多少个客户", "买过的客户", "客户数量", "有几个客户", "不同客户", "多少个不同客户"],
        "tables": ["sale_order_item"],
        "dims": ["region", "category", "salesperson"],
        "doc": "客户数=COUNT(DISTINCT customer_name)。",
    },
]

# 金标问句（回归用；覆盖时间/分组/过滤/口语同义）
GOLD_QA = [
    {"q": "上月毛利多少", "metric": "gross_profit", "time": "last_month"},
    {"q": "这个月销售额", "metric": "sales_amt", "time": "this_month"},
    {"q": "上月华东哪个品类毛利最低", "metric": "gross_profit", "time": "last_month"},
    {"q": "本月有多少笔订单", "metric": "order_cnt", "time": "this_month"},
    {"q": "去年销售额", "metric": "sales_amt", "time": "last_year"},
    {"q": "今天卖了多少", "metric": "sale_qty", "time": "today"},
    {"q": "昨天买了多少", "metric": "sale_qty", "time": "yesterday"},
    {"q": "前天卖了多少", "metric": "sale_qty", "time": "day_before_yesterday"},
    {"q": "上周卖了多少", "metric": "sale_qty", "time": "last_week"},
    {"q": "赚了多少", "metric": "gross_profit", "time": "all"},
    {"q": "华东本月销售额", "metric": "sales_amt", "time": "this_month"},
    {"q": "厨房电器卖了多少件", "metric": "sale_qty", "time": "all"},
]
