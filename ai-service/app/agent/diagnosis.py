# 功能：经营诊断报告 Agent——LangGraph 扇出编排 5 工具 → 汇总成报告（压轴⑬）
# 数据流向：run_diagnosis → fan-out(问数/财务/催收/ABC呆滞/目标 并行采集)
#          → synthesize(LLM 润色，失败回退规则报告) → {report, parts, trace}
# 数据形状示例：
#   in: run_diagnosis(user_role="admin")
#   out: {"status":"ok","report":"# 经营诊断报告\\n一、销售与目标…","tools_used":[...],
#         "trace":["fan","collect:metric","...","synthesize:rule"]}

import json
import operator
import time
from typing import Annotated, Any, TypedDict

from app.agent import tools as tool_mod
from langgraph.graph import END, StateGraph

PERIOD_CN = "当期"


class DiagState(TypedDict, total=False):
    user_role: str
    store_id: int | None
    period: str
    # 扇出并行：parts 按 key 合并、trace 追加（reducer 支持多分支同写）
    parts: Annotated[dict[str, Any], operator.or_]
    report: str | None
    source: str
    trace: Annotated[list[str], operator.add]
    status: str
    use_llm: bool


def _collect(name: str, tool: str, args_fn):
    def node(s: DiagState) -> dict[str, Any]:
        args = args_fn(s)
        try:
            obs = tool_mod.exec(tool, args)
        except Exception as e:  # 单点失败不炸整条链
            obs = {"status": "error", "error": f"{type(e).__name__}: {e}"}
        # 只返回增量：parts 里加自己这个 key，trace 追加一行（reducer 合并）
        return {
            "parts": {name: obs},
            "trace": [f"collect:{name}:{obs.get('status')}"],
        }

    return node


def _fan(s: DiagState) -> dict[str, Any]:
    return {"trace": ["fan"]}


def _num(v, d=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _rule_report(s: DiagState) -> str:
    """规则报告：只用 parts 里的真实数字（LLM 不可用时的保底）。"""
    parts = s.get("parts") or {}
    period = s.get("period") or PERIOD_CN
    lines = [f"# 经营诊断报告 · {period}", ""]

    # 一、销售与目标
    t = parts.get("target") or {}
    if t.get("status") == "ok":
        rate = _num(t.get("rate")) * 100
        lines.append("## 一、销售与目标")
        lines.append(f"- 目标 { _num(t.get('target')):.0f} 元，实际 "
                     f"{_num(t.get('actual')):.0f} 元，达成率 {rate:.1f}%")
        if rate < 60:
            lines.append("- ⚠️ 达成率偏低：距目标还差 "
                         f"{_num(t.get('gap')):.0f} 元，建议加大促销与渠道出货")
        elif rate >= 100:
            lines.append("- ✅ 已达标，关注毛利结构是否被促销侵蚀")
        else:
            lines.append(f"- 距目标还差 {_num(t.get('gap')):.0f} 元，节奏基本正常")
        lines.append("")

    # 二、回款与风险
    fin = parts.get("finance") or {}
    od = parts.get("overdue") or {}
    if fin.get("status") == "ok":
        lines.append("## 二、回款与风险")
        rec = _num(fin.get("recovery_rate")) * 100
        lines.append(f"- 应收 {_num(fin.get('total_receivable')):.0f} 元，已收 "
                     f"{_num(fin.get('total_paid')):.0f} 元，回款率 {rec:.1f}%")
        if od.get("status") == "ok":
            cnt = od.get("count") or 0
            left = sum(_num(i.get("left_amt")) for i in (od.get("items") or []))
            if cnt:
                lines.append(f"- ⚠️ 逾期 {cnt} 笔、欠款约 {left:.0f} 元，优先催收")
            else:
                lines.append("- 无逾期应收，回款健康")
        lines.append("")

    # 三、库存健康
    abc = parts.get("abc") or {}
    slow = parts.get("slow") or {}
    if abc.get("status") == "ok":
        lines.append("## 三、库存健康")
        summ = abc.get("summary") or {}
        lines.append(f"- ABC 分布：A 类 {summ.get('A', 0)} 个（重点管）、"
                     f"B 类 {summ.get('B', 0)}、C 类 {summ.get('C', 0)}")
        if slow.get("status") == "ok":
            cnt = slow.get("count") or 0
            if cnt:
                tv = sum(_num(i.get("value")) for i in (slow.get("items") or []))
                lines.append(f"- ⚠️ 呆滞 {cnt} 笔、占资约 {tv:.0f} 元，建议促销清仓或退供")
            else:
                lines.append("- 无呆滞库存，周转健康")
        lines.append("")

    # 四、经营问数（可选，失败跳过）
    metric = parts.get("metric") or {}
    if metric.get("status") == "ok" and metric.get("answer"):
        lines.append("## 四、关键问数")
        lines.append(f"- {str(metric.get('answer'))[:200]}")
        lines.append("")

    lines.append("## 结论与建议")
    warns = []
    if t.get("status") == "ok" and _num(t.get("rate")) < 0.6:
        warns.append("销售目标缺口大，优先冲量")
    if od.get("status") == "ok" and (od.get("count") or 0) > 0:
        warns.append("逾期应收要催收")
    if slow.get("status") == "ok" and (slow.get("count") or 0) > 0:
        warns.append("呆滞库存占资要清理")
    if not warns:
        warns.append("经营指标整体健康，保持节奏并关注毛利")
    for i, w in enumerate(warns, 1):
        lines.append(f"{i}. {w}")
    return "\n".join(lines)


def _llm_report(s: DiagState) -> str | None:
    """LLM 润色报告；失败返回 None（回退规则报告）。数字只来自 parts。"""
    try:
        from app.rag.llm import chat
        payload = {}
        for k, v in (s.get("parts") or {}).items():
            if isinstance(v, dict):
                payload[k] = {kk: v.get(kk) for kk in (
                    "status", "count", "rate", "target", "actual", "gap",
                    "total_receivable", "total_paid", "recovery_rate",
                    "summary", "answer", "items", "left_amt") if kk in v}
        sys = ("你是小家电分销公司的经营分析顾问。基于给定 JSON 数据写《经营诊断报告》，"
               "分「销售与目标/回款与风险/库存健康/结论与建议」四节，"
               "300字内，只用数据里出现的数字，禁止编造，不用 markdown 代码块。")
        user = json.dumps(payload, ensure_ascii=False, default=str)[:3000]
        out = chat(sys, user, temperature=0)
        if out and len(str(out)) > 50:
            return str(out)
    except Exception:
        return None
    return None


def _synthesize(s: DiagState) -> dict[str, Any]:
    report = None
    source = "rule"
    if s.get("use_llm", True):
        report = _llm_report(s)
        if report:
            source = "llm"
    if not report:
        report = _rule_report(s)
    return {
        "report": report,
        "source": source,
        "status": "ok",
        "trace": [f"synthesize:{source}"],
    }


def _build():
    g = StateGraph(DiagState)
    g.add_node("fan", _fan)
    g.add_node("metric", _collect("metric", "nl2query",
                                  lambda s: {"question": "当期销售额和毛利怎么样",
                                             "user_role": s.get("user_role") or "viewer",
                                             **({"store_id": s["store_id"]}
                                                if s.get("store_id") else {})}))
    g.add_node("finance", _collect("finance", "finance_summary", lambda s: {}))
    g.add_node("overdue", _collect("overdue", "overdue_list", lambda s: {}))
    g.add_node("abc", _collect("abc", "abc_classify", lambda s: {}))
    g.add_node("slow", _collect("slow", "slow_moving", lambda s: {}))
    g.add_node("target", _collect("target", "target_status", lambda s: {}))
    g.add_node("synthesize", _synthesize)

    g.set_entry_point("fan")
    for branch in ("metric", "finance", "overdue", "abc", "slow", "target"):
        g.add_edge("fan", branch)
        g.add_edge(branch, "synthesize")
    g.add_edge("synthesize", END)
    return g.compile()


_GRAPH = _build()


def run_diagnosis(user_role: str = "viewer", store_id: int | None = None,
                  use_llm: bool = True) -> dict[str, Any]:
    """经营诊断报告主入口。use_llm=False 时强制规则报告（测试用）。"""
    t0 = time.time()
    init: DiagState = {
        "user_role": user_role,
        "store_id": store_id,
        "period": time.strftime("%Y-%m"),
        "parts": {},
        "trace": [],
        "status": "error",
        "use_llm": use_llm,
    }
    try:
        final = _GRAPH.invoke(init)
    except Exception as e:
        return {
            "status": "error",
            "report": f"诊断失败：{type(e).__name__}: {e}",
            "trace": ["exception"],
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
    parts = final.get("parts") or {}
    return {
        "status": final.get("status") or "ok",
        "period": final.get("period"),
        "report": final.get("report") or "（空报告）",
        "source": final.get("source") or "rule",
        "tools_used": ["nl2query", "finance_summary", "overdue_list",
                       "abc_classify", "slow_moving", "target_status"],
        "parts_status": {k: (v or {}).get("status") for k, v in parts.items()},
        "trace": final.get("trace") or [],
        "elapsed_ms": int((time.time() - t0) * 1000),
    }
