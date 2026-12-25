# 功能：Agent 工具注册表——AI 能力 + Java 只读 S2S + 审批风险（13 工具）
# 数据流向：exec(name, args) → 本地 graph/rag/ocr/suggest 或 GET Java(X-Service-Token) → dict
# 数据形状示例：
#   in: ("stock_snapshot", {})
#   out: {"status":"ok","sku":"SKU-001","qty":100,"version":3}

import os
from collections.abc import Callable
from typing import Any

import httpx
from app.graph.query_pipeline import run_query
from app.ocr.extract import extract_fields
from app.rag.service import ask as rag_ask
from app.seed.metrics import METRICS
from app.suggest.engine import build_demo_items, evaluate_stock

JAVA_BASE = os.getenv("JAVA_BASE_URL", "http://localhost:8081").rstrip("/")
SERVICE_TOKEN = os.getenv(
    "JAVA_SERVICE_TOKEN",
    "jxc-s2s-ai-read-2026",  # 与 application.yml jxc.service-token 一致（演示）
)


def _nl2query(args: dict[str, Any]) -> dict[str, Any]:
    q = str(args.get("question") or "").strip()
    if not q:
        return {"status": "error", "error": "question 为空"}
    sid = args.get("store_id")
    return run_query(q, user_role=str(args.get("user_role") or "viewer"),
                     store_id=int(sid) if sid not in (None, "", 0) else None)


def _knowledge(args: dict[str, Any]) -> dict[str, Any]:
    q = str(args.get("question") or "").strip()
    if not q:
        return {"status": "error", "error": "question 为空"}
    return rag_ask(q, top_k=int(args.get("top_k") or 4))


def _ocr(args: dict[str, Any]) -> dict[str, Any]:
    raw = str(args.get("raw_text") or "")
    return extract_fields(raw, target=str(args.get("target") or "purchase"))


def _suggest(args: dict[str, Any]) -> dict[str, Any]:
    items = args.get("items") or build_demo_items()
    demo = not args.get("items")
    return {
        "suggestions": evaluate_stock(items),
        "count": len(items),
        "demo": demo,
        "source": "demo_seed" if demo else "caller_items",
    }


def _java_get(path: str) -> dict[str, Any]:
    """S2S 只读回 Java（X-Service-Token → VIEWER）。失败返回 error dict，不抛。"""
    try:
        with httpx.Client(timeout=8.0) as client:
            r = client.get(JAVA_BASE + path, headers={"X-Service-Token": SERVICE_TOKEN})
            if r.status_code >= 400:
                return {"status": "error", "error": f"JAVA_{r.status_code}", "path": path}
            return r.json()
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}", "path": path}


def _stock_snapshot(args: dict[str, Any]) -> dict[str, Any]:
    """当前库存快照（真业务读，非假库）。"""
    raw = _java_get("/api/stock/1")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "stock read fail"}
    d = raw.get("data") or {}
    return {
        "status": "ok",
        "sku": "SKU-001",
        "qty": d.get("qty"),
        "version": d.get("version"),
        "source": "java_s2s",
    }


def _finance_summary(args: dict[str, Any]) -> dict[str, Any]:
    raw = _java_get("/api/finance/summary")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "finance read fail"}
    return {"status": "ok", **(raw.get("data") or {}), "source": "java_s2s"}


def _audit_tail(args: dict[str, Any]) -> dict[str, Any]:
    try:
        limit = int(args.get("limit") or 5)
    except (TypeError, ValueError):
        limit = 5
    raw = _java_get(f"/api/audit?limit={limit}")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "audit read fail"}
    rows = raw.get("data") or []
    return {
        "status": "ok",
        "count": len(rows),
        "recent": [
            {"action": r.get("action"), "target": r.get("target_id")}
            for r in rows[:limit]
        ],
        "source": "java_s2s",
    }


def _metrics_catalog(args: dict[str, Any]) -> dict[str, Any]:
    """问数语义层目录：能查哪些指标/别名（演示「工具自描述」）。"""
    cat = [
        {
            "metric": m["name"],
            "aliases": m.get("aliases") or [],
            "dims": m.get("dims") or [],
        }
        for m in METRICS
    ]
    return {"status": "ok", "metrics": cat, "count": len(cat)}




def _transfer_list(args: dict[str, Any]) -> dict[str, Any]:
    """跨仓调拨单列表（Java S2S）。"""
    raw = _java_get("/api/transfer")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "transfer read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:20], "source": "java_s2s"}


def _trial_balance(args: dict[str, Any]) -> dict[str, Any]:
    """总账试算平衡（Java S2S）。"""
    raw = _java_get("/api/gl/trial-balance")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "gl read fail"}
    return {"status": "ok", "accounts": raw.get("data") or [], "source": "java_s2s"}


def _invoice_list(args: dict[str, Any]) -> dict[str, Any]:
    """销售发票列表（Java S2S）。"""
    raw = _java_get("/api/invoice")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "invoice read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:20], "source": "java_s2s"}


def _store_list(args: dict[str, Any]) -> dict[str, Any]:
    """门店列表（Java S2S）。"""
    raw = _java_get("/api/store")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "store read fail"}
    return {"status": "ok", "stores": raw.get("data") or [], "source": "java_s2s"}




def _risk_assess(args: dict[str, Any]) -> dict[str, Any]:
    """采购审批风险：规则定级（可带 LLM 润色，失败不影响等级）。"""
    from app.risk.engine import assess_risk
    payload = {
        "biz_type": str(args.get("biz_type") or "PURCHASE"),
        "biz_no": str(args.get("biz_no") or ""),
        "amount": float(args.get("amount") or 0),
        "threshold": float(args.get("threshold") or 0),
        "supplier": str(args.get("supplier") or ""),
        "avg_amt": float(args.get("avg_amt") or 0),
        "supplier_cnt": int(args.get("supplier_cnt") or 0),
        "created_by": str(args.get("created_by") or ""),
        "need_approval": bool(args.get("need_approval", False)),
    }
    from app.rag.llm import chat

    def _llm(amount, threshold, avg_amt, supplier, supplier_cnt, reasons, level):
        sys = "你是采购审批助手。根据风险原因用一句中文给审批人，≤60字，不编造数字，不用markdown。"
        user = (f"级别={level} 金额={amount:g} 阈值={threshold:g} 均值={avg_amt:g} "
                f"供应商={supplier} 历史单数={supplier_cnt}。原因：{'；'.join(reasons)}")
        return chat(sys, user, temperature=0)

    r = assess_risk(payload, llm_fn=_llm)
    r["status"] = "ok"
    return r


def _supplier_search(args: dict[str, Any]) -> dict[str, Any]:
    """供应商档案搜索（Java S2S）。"""
    kw = str(args.get("kw") or args.get("keyword") or args.get("supplier") or "").strip()
    from urllib.parse import quote
    path = "/api/supplier" + (f"?kw={quote(kw)}" if kw else "")
    raw = _java_get(path)
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "supplier read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:20], "source": "java_s2s"}


def _contract_clause(args: dict[str, Any]) -> dict[str, Any]:
    """合同条款检索：按供应商名/关键词搜条款（Java S2S）。"""
    kw = str(args.get("kw") or args.get("supplier") or args.get("keyword") or "").strip()
    from urllib.parse import quote
    path = "/api/supplier/contracts" + (f"?kw={quote(kw)}" if kw else "")
    raw = _java_get(path)
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "contract read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:10], "source": "java_s2s"}


def _supplier_quotes(args: dict[str, Any]) -> dict[str, Any]:
    """某 SKU 各供应商报价（比价，Java S2S）。"""
    kw = str(args.get("sku") or args.get("kw") or "").strip()
    from urllib.parse import quote
    path = "/api/supplier/quotes" + (f"?sku={quote(kw)}" if kw else "")
    raw = _java_get(path)
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "quote read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:20], "source": "java_s2s"}


def _payable_list(args: dict[str, Any]) -> dict[str, Any]:
    """应付账单：due_within_days 给付款计划（到期未付），否则全量（Java S2S）。"""
    days = args.get("due_within_days")
    if days is None:
        path = "/api/payable"
        status = str(args.get("status") or "").strip()
        if status:
            from urllib.parse import quote
            path += f"?status={quote(status)}"
    else:
        path = f"/api/payable/plan?days={int(days)}"
    raw = _java_get(path)
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "payable read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:30], "source": "java_s2s"}


def _rebate_check(args: dict[str, Any]) -> dict[str, Any]:
    """返利记录对账（Java S2S）。"""
    raw = _java_get("/api/payable/rebate")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "rebate read fail"}
    rows = raw.get("data") or []
    kw = str(args.get("kw") or args.get("supplier") or "").strip()
    if kw:
        rows = [r for r in rows if kw in str(r.get("supplier") or "")]
    return {"status": "ok", "count": len(rows), "items": rows[:20], "source": "java_s2s"}


def _overdue_list(args: dict[str, Any]) -> dict[str, Any]:
    """逾期应收（催收清单，Java S2S）。"""
    raw = _java_get("/api/credit/overdue")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "overdue read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:30], "source": "java_s2s"}


def _warranty_query(args: dict[str, Any]) -> dict[str, Any]:
    """按序列号查保修：在保判断 + 工单（Java S2S）。"""
    serial = str(args.get("serial_no") or args.get("kw") or "").strip()
    if not serial:
        return {"status": "error", "error": "serial_no 为空"}
    from urllib.parse import quote
    raw = _java_get(f"/api/warranty/check?serial_no={quote(serial)}")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "warranty read fail"}
    return {"status": "ok", **(raw.get("data") or {}), "source": "java_s2s"}


def _stocktake_diff(args: dict[str, Any]) -> dict[str, Any]:
    """盘点差异：指定单号或最近一单（Java S2S）。"""
    no = str(args.get("stocktake_no") or "").strip()
    if no:
        raw = _java_get(f"/api/stocktake/{no}")
        if raw.get("status") == "error":
            return raw
        if raw.get("code") != 0:
            return {"status": "error", "error": raw.get("msg") or "stocktake read fail"}
        return _pack_take(raw.get("data") or {})
    raw = _java_get("/api/stocktake")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "stocktake read fail"}
    rows = raw.get("data") or []
    if not rows:
        return {"status": "ok", "found": False, "note": "还没有盘点单"}
    latest = rows[0]
    detail = _java_get(f"/api/stocktake/{latest.get('stocktake_no')}")
    if detail.get("code") != 0:
        return {"status": "ok", "found": True, **latest, "source": "java_s2s"}
    return _pack_take(detail.get("data") or {})


def _pack_take(data: dict[str, Any]) -> dict[str, Any]:
    """打包盘点详情：业务状态放 take_status，避免顶掉工具的 status=ok。"""
    out: dict[str, Any] = {"status": "ok", "found": True, "source": "java_s2s"}
    for k, v in data.items():
        if k == "status":
            out["take_status"] = v
        else:
            out[k] = v
    return out


def _quote_price(args: dict[str, Any]) -> dict[str, Any]:
    """智能报价：sku + customer_level + qty → 等级价+促销最终价（Java S2S GET）。"""
    sku = str(args.get("sku") or "").strip()
    if not sku:
        return {"status": "error", "error": "sku 为空"}
    level = str(args.get("customer_level") or args.get("level") or "NORMAL").strip().upper()
    try:
        qty = int(args.get("qty") or 1)
    except (TypeError, ValueError):
        qty = 1
    from urllib.parse import quote
    raw = _java_get(f"/api/quote?sku={quote(sku)}&customer_level={quote(level)}&qty={qty}")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "quote fail"}
    return {"status": "ok", **(raw.get("data") or {}), "source": "java_s2s"}


def _delivery_status(args: dict[str, Any]) -> dict[str, Any]:
    """在途查询：kw=配送单号或销售单号（Java S2S）。"""
    kw = str(args.get("kw") or args.get("sale_order_no") or args.get("delivery_no") or "").strip()
    if not kw:
        return {"status": "error", "error": "kw（配送单/销售单号）为空"}
    from urllib.parse import quote
    raw = _java_get(f"/api/delivery/search?kw={quote(kw)}")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "delivery read fail"}
    return {"status": "ok", **(raw.get("data") or {}), "source": "java_s2s"}


def _abc_classify(args: dict[str, Any]) -> dict[str, Any]:
    """ABC 库存分类（Java S2S）。"""
    raw = _java_get("/api/stock/abc")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "abc read fail"}
    rows = raw.get("data") or []
    counts = {"A": 0, "B": 0, "C": 0}
    for r in rows:
        counts[str(r.get("abc"))] = counts.get(str(r.get("abc")), 0) + 1
    return {"status": "ok", "count": len(rows), "summary": counts,
            "items": rows[:30], "source": "java_s2s"}


def _slow_moving(args: dict[str, Any]) -> dict[str, Any]:
    """呆滞库存：90 天无流水（Java S2S）。"""
    raw = _java_get("/api/stock/slow-moving")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "slow read fail"}
    rows = raw.get("data") or []
    return {"status": "ok", "count": len(rows), "items": rows[:30], "source": "java_s2s"}


def _target_status(args: dict[str, Any]) -> dict[str, Any]:
    """销售目标完成率（Java S2S）。"""
    raw = _java_get("/api/target")
    if raw.get("status") == "error":
        return raw
    if raw.get("code") != 0:
        return {"status": "error", "error": raw.get("msg") or "target read fail"}
    return {"status": "ok", **(raw.get("data") or {}), "source": "java_s2s"}


REGISTRY: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "nl2query": _nl2query,
    "knowledge": _knowledge,
    "ocr": _ocr,
    "suggest": _suggest,
    "stock_snapshot": _stock_snapshot,
    "finance_summary": _finance_summary,
    "audit_tail": _audit_tail,
    "metrics_catalog": _metrics_catalog,
    "transfer_list": _transfer_list,
    "trial_balance": _trial_balance,
    "invoice_list": _invoice_list,
    "store_list": _store_list,
    "risk_assess": _risk_assess,
    "supplier_search": _supplier_search,
    "contract_clause": _contract_clause,
    "supplier_quotes": _supplier_quotes,
    "payable_list": _payable_list,
    "rebate_check": _rebate_check,
    "overdue_list": _overdue_list,
    "warranty_query": _warranty_query,
    "stocktake_diff": _stocktake_diff,
    "quote_price": _quote_price,
    "delivery_status": _delivery_status,
    "abc_classify": _abc_classify,
    "slow_moving": _slow_moving,
    "target_status": _target_status,
}

TOOL_DESCRIPTIONS: dict[str, str] = {
    "nl2query": "查经营数据：毛利/销售额/订单数/今天卖了多少（NL2SQL+沙箱）",
    "knowledge": "查制度/流程/口径：审批门槛、安全库存、状态机（RAG）",
    "ocr": "抽取发票/单据字段（需要 raw_text）",
    "suggest": "补货/呆滞/高库存建议（演示库存规则）",
    "stock_snapshot": "读当前真实库存 SKU-001 qty/version（Java S2S）",
    "finance_summary": "读应收/已收/回款率汇总（Java S2S）",
    "audit_tail": "读最近审计日志（Java S2S，limit 可选）",
    "metrics_catalog": "列出问数支持的指标与别名（语义层自省）",
    "transfer_list": "查询跨仓调拨单列表",
    "trial_balance": "总账试算平衡（借贷科目余额）",
    "invoice_list": "查询销售发票列表",
    "store_list": "查询门店组织列表",
    "risk_assess": "采购审批风险打分：amount/threshold/avg_amt/supplier_cnt → 高中低+原因",
    "supplier_search": "搜供应商档案：kw 可选（名称/编码/联系人）→ 结算方式与账期",
    "contract_clause": "检索采购/返利合同条款：kw=供应商名或关键词 → 条款原文",
    "supplier_quotes": "某 SKU 各供应商报价比价：sku 可选 → 价格升序+账期+货期",
    "payable_list": "应付账单：due_within_days=N 给到期付款计划，否则全量",
    "rebate_check": "返利记录对账：预计/已返/状态",
    "overdue_list": "逾期应收催收清单：sale_no/客户/逾期天数/欠款",
    "warranty_query": "按序列号查保修：serial_no → 是否在保+到期日+工单状态",
    "stocktake_diff": "盘点差异：stocktake_no 可选 → 账面数/实盘数/差异行",
    "quote_price": "智能报价：sku+customer_level+qty → 等级价+促销后最终价",
    "delivery_status": "配送在途查询：kw=配送单号或销售单号 → 状态/承运/签收时间",
    "abc_classify": "ABC 库存分类：A 类重点管（按库存金额累计占比）",
    "slow_moving": "呆滞库存清单：90 天无出入库流水且有库存",
    "target_status": "销售目标完成率：当期 target/actual/rate/gap",
}


def list_tools() -> list:
    return sorted(REGISTRY.keys())


def get(name: str):
    return REGISTRY.get(name)


def exec(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """统一执行入口。未知工具抛 KeyError（由 React 节点转 error observation）。"""
    fn = REGISTRY[name]
    return fn(args or {})
