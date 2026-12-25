# 功能：问数主编排 LangGraph 状态图——understand→generate→validate→execute→repair(≤2)→explain
# 数据流向：question(str) + user_role → StateGraph 节点流转 → {answer, sql, rows, trace, status}
# 数据形状示例：
#   in: "上月毛利多少"
#   out: {"status":"ok","answer":"上月毛利合计 16,400.00","sql":"SELECT ...",
#         "rows":[{"dim":null,"value":16400.0}],"trace":["understand","generate",...]}

import time
import traceback
from typing import Any, TypedDict

from app.nl2sql.generate_sql import FUTURE_HINT, SUPPORTED_HINT, WEATHER_HINT, generate_sql
from app.nl2sql.open_nl2sql import generate_open_sql
from app.nl2sql.repair_sql import repair_sql
from app.nl2sql.schema_linker import link_schema
from app.nl2sql.validate_sql import validate_sql
from app.sandbox.mock_exec import execute_sql
from app.seed.metrics import METRICS
from langgraph.graph import END, StateGraph

MAX_REPAIR = 2


class QueryState(TypedDict, total=False):
    """图状态：节点间只传这个 dict，方便加字段不改签名。"""
    question: str
    user_role: str
    store_id: int | None  # 行级权限：门店范围（None=不限）
    t0: float
    trace: list[str]
    linked: dict[str, Any]
    sql: str
    explain: str
    metric: str
    v_ok: bool
    v_errors: list[str]
    v_sql: str
    exec_result: dict[str, Any] | None
    attempt: int
    status: str  # ok | error
    error: str | None
    answer: str | None
    rows: list[dict[str, Any]]
    compare_parts: list[dict[str, Any]]
    multi_parts: list[dict[str, Any]]
    columns: list[Any]
    elapsed_ms: int
    tb: str | None


def _fmt_value(metric: str, value: Any) -> str:
    if value is None:
        return "无数据"
    if metric in ("sale_qty", "order_cnt"):
        return f"{int(value)}"
    if metric == "profit_margin":
        return f"{float(value) * 100:.2f}%"
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _node_understand(s: QueryState) -> QueryState:
    s["trace"] = s.get("trace", []) + ["understand"]
    s["linked"] = link_schema(s["question"], METRICS)
    return s


def _exec_one(linked_one: dict):
    """generate -> validate -> execute one rule SQL. Returns (gen, value, sql)."""
    gen = generate_sql(linked_one)
    v = validate_sql(gen["sql"])
    if not v.get("ok"):
        raise ValueError("VALIDATE: " + ";".join(v.get("errors") or []))
    er = execute_sql(v["sql"])
    if er.get("error"):
        raise ValueError(str(er.get("error")))
    rows = er.get("rows") or []
    val = rows[0].get("value") if rows else None
    return gen, val, v.get("sql") or gen["sql"]


def _node_generate(s: QueryState) -> QueryState:
    s["trace"] = s["trace"] + ["generate"]
    try:
        linked = s["linked"]
        metrics = linked.get("metrics") or []
        metric0 = metrics[0] if metrics else "sales_amt"
        compare = linked.get("compare")

        # MoM / YoY compare: two periods
        if compare and len(compare) == 2 and not linked.get("dims"):
            parts = []
            sqls = []
            for tr in compare:
                g, val, sql = _exec_one({**linked, "time_range": tr, "metrics": [metric0]})
                parts.append({
                    "time_range": tr,
                    "metric": metric0,
                    "value": val,
                    "explain": g.get("explain") or tr,
                })
                sqls.append(sql)
            from app.nl2sql.generate_sql import METRIC_CN, TIME_CN
            t1 = TIME_CN.get(compare[0], compare[0])
            t2 = TIME_CN.get(compare[1], compare[1])
            mcn = METRIC_CN.get(metric0, metric0)
            s["compare_parts"] = parts
            s["sql"] = "\n--\n".join(sqls)
            s["explain"] = f"{t1}与{t2}的{mcn}对比"
            s["metric"] = metric0
            s["mode"] = "rule"
            s["attempt"] = 0
            s["trace"] = s["trace"] + ["compare"]
            return s

        # Two metrics one question (no group)
        if len(metrics) >= 2 and not linked.get("dims"):
            parts = []
            sqls = []
            for m in metrics[:3]:
                g, val, sql = _exec_one({**linked, "metrics": [m]})
                parts.append({
                    "metric": m,
                    "value": val,
                    "explain": g.get("explain") or m,
                })
                sqls.append(sql)
            from app.nl2sql.generate_sql import METRIC_CN, TIME_CN
            t_cn = TIME_CN.get(linked.get("time_range") or "all", "")
            names = "、".join(METRIC_CN.get(x.get("metric"), x.get("metric")) for x in parts)
            s["multi_parts"] = parts
            s["sql"] = "\n--\n".join(sqls)
            s["explain"] = f"{t_cn}的{names}"
            s["metric"] = metrics[0]
            s["mode"] = "rule"
            s["attempt"] = 0
            s["trace"] = s["trace"] + ["multi_metric"]
            return s

        gen = generate_sql(s["linked"])
        s["sql"] = gen["sql"]
        s["explain"] = gen["explain"]
        s["metric"] = gen["metric"]
        s["mode"] = "rule"
        s["attempt"] = 0
        return s
    except ValueError as e:
        msg = str(e)
        # 规则认不出指标 → 开放 NL2SQL（LLM 写 SQL + 白名单）；未来时间/空问题不走
        if msg.startswith("NO_METRIC") or msg.startswith("NO_AGG"):
            open_res = generate_open_sql(s.get("question") or "")
            s["trace"] = s["trace"] + [f"open:{open_res.get('reason') or 'ok'}"]
            if open_res.get("ok"):
                s["sql"] = open_res["sql"]
                s["explain"] = open_res["explain"]
                s["metric"] = open_res.get("metric") or "open"
                s["mode"] = "open"
                s["attempt"] = 0
                return s
            # 开放也失败 → 仍抛原规则错误，走 fail 引导
        raise


def _node_validate(s: QueryState) -> QueryState:
    s["trace"] = s["trace"] + ["validate"]
    v = validate_sql(s["sql"])
    s["v_ok"] = v["ok"]
    s["v_errors"] = v["errors"]
    s["v_sql"] = v["sql"]
    return s


def _inject_store(sql: str, store_id: int) -> str:
    """行级权限：SQL 涉及 sale_order 且未带门店条件时，套子查询强制 store_id 过滤。"""
    import re
    if not store_id or "sale_order" not in sql or "store_id" in sql:
        return sql
    sid = int(store_id)
    pat = r"\b(FROM|JOIN)\s+sale_order\b(?!\s*\()"

    def _rep(m):
        return f"{m.group(1)} (SELECT * FROM sale_order WHERE store_id = {sid}) AS sale_order"

    return re.sub(pat, _rep, sql)


def _node_execute(s: QueryState) -> QueryState:
    s["trace"] = s["trace"] + ["execute"]
    sql = s["v_sql"]
    sid = s.get("store_id")
    if sid:
        sql = _inject_store(sql, sid)
        s["trace"] = s["trace"] + [f"store_filter:{sid}"]
    s["exec_result"] = execute_sql(sql)
    return s


def _node_repair(s: QueryState) -> QueryState:
    s["trace"] = s["trace"] + ["repair"]
    # 开放 NL2SQL 的 SQL 不走规则 repair（linked 无指标，降级会漂）→ 直接失败引导
    if s.get("mode") == "open":
        err = ";".join(s.get("v_errors") or []) or (
            (s.get("exec_result") or {}).get("error") or "OPEN_SQL_FAILED"
        )
        s["status"] = "error"
        s["error"] = f"OPEN_REPAIR: {err}"
        return s
    attempt = int(s.get("attempt") or 0)
    if attempt >= MAX_REPAIR:
        err = ";".join(s.get("v_errors") or []) or (
            (s.get("exec_result") or {}).get("error") or "REPAIR_EXHAUSTED"
        )
        s["status"] = "error"
        s["error"] = f"REPAIR_EXHAUSTED: {err}"
        return s
    err = ";".join(s.get("v_errors") or []) or (
        (s.get("exec_result") or {}).get("error") or "unknown"
    )
    r = repair_sql(s["sql"], err, s["linked"])
    if not r["fixed"]:
        s["status"] = "error"
        s["error"] = err
        return s
    s["sql"] = r["sql"]
    s["attempt"] = attempt + 1
    s["status"] = "ok"
    s.pop("error", None)
    return s


def _fmt_val(metric: str, value) -> str:
    if value is None:
        return "无数据"
    if metric in ("sale_qty", "order_cnt", "customer_cnt"):
        try:
            return str(int(value))
        except (TypeError, ValueError):
            pass
    if metric == "profit_margin":
        return f"{float(value) * 100:.2f}%"
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _node_explain(s: QueryState) -> QueryState:
    s["trace"] = s["trace"] + ["explain"]
    if s.get("compare_parts"):
        from app.nl2sql.generate_sql import METRIC_CN, TIME_CN
        parts = s["compare_parts"]
        mcn = METRIC_CN.get(parts[0].get("metric") or "", parts[0].get("metric") or "")
        t1 = TIME_CN.get(parts[0].get("time_range"), parts[0].get("time_range"))
        t2 = TIME_CN.get(parts[1].get("time_range"), parts[1].get("time_range"))
        v1, v2 = parts[0].get("value"), parts[1].get("value")
        m0 = parts[0].get("metric") or ""
        line = f"{t1}{mcn}：{_fmt_val(m0, v1)}；{t2}{mcn}：{_fmt_val(m0, v2)}"
        try:
            if v1 is not None and v2 not in (None, 0):
                diff = float(v1) - float(v2)
                pct = diff / float(v2) * 100
                sign = "+" if diff >= 0 else ""
                line += f"；{t1}比{t2} {sign}{diff:,.2f}（{pct:+.1f}%）"
        except Exception:
            pass
        s["status"] = "ok"
        s["answer"] = line
        s["rows"] = [
            {"dim": t1, "value": v1},
            {"dim": t2, "value": v2},
        ]
        s["columns"] = ["dim", "value"]
        s["error"] = None
        return s
    if s.get("multi_parts"):
        from app.nl2sql.generate_sql import METRIC_CN
        bits = []
        rows = []
        for part in s["multi_parts"]:
            mcn = METRIC_CN.get(part.get("metric"), part.get("metric"))
            bits.append(f"{mcn}：{_fmt_val(part.get('metric'), part.get('value'))}")
            rows.append({"dim": mcn, "value": part.get("value")})
        s["status"] = "ok"
        s["answer"] = (s.get("explain") or "") + "：" + "；".join(bits)
        s["rows"] = rows
        s["columns"] = ["dim", "value"]
        s["error"] = None
        return s
    exec_result = s.get("exec_result") or {}
    rows = exec_result.get("rows") or []
    metric = s.get("metric") or ""
    explain = s.get("explain") or ""
    if not rows:
        answer = f"{explain}：没有查到符合条件的数据（换个月份或去掉地区/品类再试试）"
    elif len(rows) == 1 and rows[0].get("dim") is None:
        answer = f"{explain}：{_fmt_value(metric, rows[0]['value'])}"
    else:
        parts = [f"{r['dim']}: {_fmt_value(metric, r['value'])}" for r in rows[:8]]
        more = f" 等{len(rows)}项" if len(rows) > 8 else ""
        # 占比：组值 / 总值（仅数值且 >0）
        if s.get("linked", {}).get("share"):
            try:
                total = sum(
                    float(r["value"]) for r in rows
                    if r.get("value") is not None
                )
                if total > 0 and len(rows) > 1:
                    parts = [
                        f"{r['dim']}: {_fmt_value(metric, r['value'])}"
                        f"（{float(r['value']) / total * 100:.1f}%）"
                        if r.get("value") is not None
                        else f"{r['dim']}: 无数据"
                        for r in rows[:8]
                    ]
            except Exception:
                pass
        answer = f"{explain}：" + "；".join(parts) + more
    s["status"] = "ok"
    s["answer"] = answer
    s["rows"] = rows
    s["columns"] = exec_result.get("columns") or []
    s["error"] = None
    return s


def _user_answer(question: str, error: str) -> str:
    """失败时给用户的人话；天气优先，禁止工程黑话（规则库/开放查询/NL2SQL）。"""
    q = question or ""
    err = error or ""
    if any(w in q for w in ("天气", "下雨", "温度")):
        return WEATHER_HINT
    if "NO_TIME" in err:
        return FUTURE_HINT
    if "NO_METRIC" in err or "NO_AGG" in err:
        return SUPPORTED_HINT
    return "这个问题我暂时没听懂，可以换个问法试试。\n\n" + SUPPORTED_HINT


def _node_fail(s: QueryState) -> QueryState:
    if s.get("status") != "error":
        s["status"] = "error"
        s["error"] = s.get("error") or "UNKNOWN"
    s["answer"] = _user_answer(s.get("question") or "", s.get("error") or "")
    s["rows"] = []
    s["columns"] = []
    s["sql"] = s.get("sql")
    s["metric"] = None
    return s


def _after_validate(s: QueryState) -> str:
    if s.get("v_ok"):
        return "execute"
    return "repair"


def _after_execute(s: QueryState) -> str:
    er = s.get("exec_result") or {}
    if er.get("error"):
        return "repair"
    return "explain"


def _after_repair(s: QueryState) -> str:
    if s.get("status") == "error":
        return "fail"
    return "validate"


def _build_graph():
    g = StateGraph(QueryState)
    g.add_node("understand", _node_understand)
    g.add_node("generate", _node_generate)
    g.add_node("validate", _node_validate)
    g.add_node("execute", _node_execute)
    g.add_node("repair", _node_repair)
    g.add_node("explain", _node_explain)
    g.add_node("fail", _node_fail)

    g.set_entry_point("understand")
    g.add_edge("understand", "generate")
    g.add_edge("generate", "validate")
    g.add_conditional_edges("validate", _after_validate, {"execute": "execute", "repair": "repair"})
    g.add_conditional_edges("execute", _after_execute, {"repair": "repair", "explain": "explain"})
    g.add_conditional_edges("repair", _after_repair, {"validate": "validate", "fail": "fail"})
    g.add_edge("explain", END)
    g.add_edge("fail", END)
    return g.compile()


_GRAPH = _build_graph()


def run_query(question: str, user_role: str = "viewer",
              store_id: int | None = None) -> dict[str, Any]:
    """跑一次完整问数链路（LangGraph）。store_id=门店行级过滤（None 不限）。"""
    t0 = time.time()
    init: QueryState = {
        "question": question,
        "user_role": user_role,
        "store_id": store_id,
        "t0": t0,
        "trace": [],
        "attempt": 0,
        "status": "ok",
        "error": None,
        "rows": [],
        "columns": [],
        "exec_result": None,
        "v_ok": False,
        "v_errors": [],
        "v_sql": "",
        "sql": "",
        "explain": "",
        "metric": "",
        "linked": {},
        "answer": None,
        "elapsed_ms": 0,
        "tb": None,
    }
    try:
        final = _GRAPH.invoke(init)
    except Exception as e:
        trace = (init.get("trace") or []) + ["exception"]
        return _fail(question, user_role, trace, f"{type(e).__name__}: {e}", t0,
                     tb=traceback.format_exc())

    trace = final.get("trace") or []
    elapsed = int((time.time() - t0) * 1000)
    attempt = int(final.get("attempt") or 0)

    if final.get("status") != "ok":
        return _fail(question, user_role, trace, final.get("error") or "UNKNOWN", t0,
                     attempts=attempt + 1)

    return {
        "status": "ok",
        "question": question,
        "answer": final.get("answer"),
        "sql": final.get("sql"),
        "explain": final.get("explain"),
        "metric": final.get("metric") or None,
        "linked": final.get("linked"),
        "rows": final.get("rows") or [],
        "columns": final.get("columns") or [],
        "elapsed_ms": elapsed,
        "attempts": attempt + 1,
        "user_role": user_role,
        "trace": trace,
        "error": None,
    }


def _fail(question: str, user_role: str, trace: list[str], error: str, t0: float,
          tb: str = "", attempts: int | None = None) -> dict[str, Any]:
    if attempts is None:
        attempts = len([x for x in trace if x == "repair"]) + 1
    # 与 _node_fail 同一套人话（天气优先）
    answer = _user_answer(question, error or "")
    return {
        "status": "error",
        "question": question,
        "answer": answer,
        "sql": None,
        "explain": None,
        "metric": None,
        "linked": None,
        "rows": [],
        "columns": [],
        "elapsed_ms": int((time.time() - t0) * 1000),
        "attempts": attempts,
        "user_role": user_role,
        "trace": trace,
        "error": error,
        "traceback": tb or None,
    }
