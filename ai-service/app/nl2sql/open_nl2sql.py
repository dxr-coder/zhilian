# 功能：开放 NL2SQL——规则认不出时，LLM 按表结构现写 SQL（沙箱前半）
# 数据流向：question → LLM(schema+锚点) → 抠 SQL → validate_sql 白名单 → {ok,sql,explain,metric}
# 数据形状：
#   in: "各地区卖了多少钱"
#   out: {"ok":true,"sql":"SELECT region AS dim, SUM(sale_amt) AS value FROM sale_order_item ...",
#         "explain":"各地区销售额","metric":"sales_amt","mode":"open"}
# 面试三句：给模型表结构和日期锚点 → 只许 SELECT → 白名单校验不过绝不执行

import re
from collections.abc import Callable
from typing import Any

from app.nl2sql.validate_sql import validate_sql
from app.rag.llm import chat

# 与 mock_exec / generate_sql.TIME_PRED 同一演示锚点
SCHEMA_BRIEF = """表 sale_order_item（销售明细，只允许这一张表）：
列：order_no, order_date(YYYY-MM-DD), category, region, customer_name, salesperson, sku_name,
    sale_amt, cost_amt, qty

演示日=2026-12-01，日期谓词只能写成：
today→ order_date = '2026-12-01'
yesterday→ order_date = '2026-11-30'
day_before→ order_date = '2026-11-29' 或 '2026-11-28'
this_month→ order_date >= '2026-12-01'
last_month→ order_date >= '2026-11-01' AND order_date < '2026-12-01'
this_week→ order_date >= '2026-11-25'
last_week→ order_date >= '2026-11-18' AND order_date < '2026-11-25'
last_year→ order_date >= '2025-01-01' AND order_date < '2026-01-01'
all→ 不要日期条件

聚合仅限：SUM(sale_amt) SUM(qty) SUM(cost_amt) COUNT(DISTINCT order_no) AVG(sale_amt)
毛利=SUM(sale_amt - cost_amt)；毛利率=SUM(sale_amt - cost_amt) / NULLIF(SUM(sale_amt), 0)
分组：GROUP BY 单列，SELECT 列 AS dim, 聚合 AS value，可 ORDER BY value ASC LIMIT 20
过滤：等值 region='华东' / category='厨房电器' 等
必须 SELECT；禁止 INSERT/UPDATE/DELETE/DROP；建议 LIMIT ≤100

与销售明细无关（天气/闲聊/制度/库存数量/回款）→ 只输出一行：INVALID
"""

SYSTEM = (
    "你是 NL2SQL 引擎。根据问题写一条可执行 SQL。\n"
    + SCHEMA_BRIEF
    + "\n只输出两行，不要 markdown 代码块：\n"
    "SQL: <语句>\n"
    "EXPLAIN: <中文短语，例如：各地区销售额>"
)


def _looks_non_data(q: str) -> bool:
    """先拦明显非数问题，省得白烧 LLM；制度/库存走 Agent 其它工具。"""
    keys = (
        "天气", "下雨", "温度", "笑话", "你是谁", "介绍一下",
        "审批", "制度", "流程", "规定", "安全库存低于",
        "回款率", "调拨", "发票", "试算", "序列号", "怎么登录",
    )
    return any(k in q for k in keys)


def parse_llm_sql(raw: str) -> dict[str, str] | None:
    if not raw:
        return None
    if re.search(r"\bINVALID\b", raw) and not re.search(r"(?i)SELECT", raw):
        return None
    sql_m = re.search(r"(?is)SQL:\s*(SELECT\b.*?)(?:\n\s*EXPLAIN:|\Z)", raw)
    if not sql_m:
        sql_m = re.search(r"(?is)(SELECT\b[^;]+)", raw)
    if not sql_m:
        return None
    sql = sql_m.group(1).strip().rstrip(";").strip()
    exp_m = re.search(r"(?is)EXPLAIN:\s*(.+)", raw)
    explain = (exp_m.group(1).strip().splitlines()[0] if exp_m else "查询结果").strip()
    return {"sql": sql, "explain": explain[:80] or "查询结果"}


def _metric_hint(sql: str) -> str:
    u = sql.upper().replace(" ", "")
    if "NULLIF" in u:
        return "profit_margin"
    if "SALE_AMT-COST_AMT" in u:
        return "gross_profit"
    if "SUM(QTY)" in u:
        return "sale_qty"
    if "COUNT(DISTINCT" in u.replace("DISTINCT", "DISTINCT"):
        return "order_cnt"
    if "AVG(SALE_AMT)" in u:
        return "avg_order_amt"
    if "SUM(COST_AMT)" in u:
        return "cost_amt"
    if "SUM(SALE_AMT)" in u:
        return "sales_amt"
    return "open"


def generate_open_sql(
    question: str, chat_fn: Callable[..., str] | None = None
) -> dict[str, Any]:
    """开放 NL2SQL：LLM 写 SQL → 白名单校验。失败返回 ok=False，不抛。"""
    q = (question or "").strip()
    if not q:
        return {"ok": False, "reason": "EMPTY"}
    if _looks_non_data(q):
        return {"ok": False, "reason": "NON_DATA"}

    fn = chat_fn or chat
    try:
        raw = fn(SYSTEM, f"问题：{q}", temperature=0)
    except Exception as e:
        return {"ok": False, "reason": "LLM", "error": f"{type(e).__name__}: {e}"}

    parsed = parse_llm_sql(raw or "")
    if not parsed:
        return {"ok": False, "reason": "PARSE", "raw": (raw or "")[:200]}

    v = validate_sql(parsed["sql"])
    if not v["ok"]:
        return {"ok": False, "reason": "VALIDATE", "errors": v["errors"], "sql": parsed["sql"]}

    return {
        "ok": True,
        "sql": v["sql"],
        "explain": parsed["explain"],
        "metric": _metric_hint(v["sql"]),
        "mode": "open",
    }
