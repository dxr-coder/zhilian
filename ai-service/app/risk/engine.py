# 功能：单据审批风险评估（规则定级 + LLM 可选一句话解释）
# 数据流向：Java 汇总 {amount,threshold,supplier,avg_amt,supplier_cnt,created_by} → assess → {level,score,reasons,summary,source}
# 数据形状示例：
#   in: {"biz_type":"PURCHASE","biz_no":"PO...","amount":18000,"threshold":5000,
#        "supplier":"美的集团","avg_amt":6000,"supplier_cnt":8,"created_by":"operator"}
#   out: {"level":"high","score":70,"need_approval":true,
#         "reasons":["金额18000超过审批阈值5000","是近10单均值6000的3倍，疑似异常放大"],
#         "summary":"...","source":"rules"}

from typing import Any


def assess_risk(payload: dict[str, Any], llm_fn=None) -> dict[str, Any]:
    """规则为主定级；llm_fn 可选，失败不影响 level/reasons。"""
    amount = float(payload.get("amount") or 0)
    threshold = float(payload.get("threshold") or 0)
    avg_amt = float(payload.get("avg_amt") or 0)
    supplier_cnt = int(payload.get("supplier_cnt") or 0)
    supplier = str(payload.get("supplier") or "")
    created_by = str(payload.get("created_by") or "")
    need_approval = bool(payload.get("need_approval", threshold > 0 and amount > threshold))

    reasons: list[str] = []
    score = 0

    if need_approval and threshold > 0:
        score += 30
        reasons.append(f"金额 {amount:g} 超过审批阈值 {threshold:g}，必须人工点头")

    if avg_amt > 0:
        ratio = amount / avg_amt
        if ratio >= 3:
            score += 35
            reasons.append(f"是近 10 单均值 {avg_amt:g} 的 {ratio:.1f} 倍，疑似异常放大")
        elif ratio >= 2:
            score += 20
            reasons.append(f"是近 10 单均值 {avg_amt:g} 的 {ratio:.1f} 倍，高于常态")

    if amount > 0 and supplier_cnt == 0:
        score += 15
        reasons.append(f"供应商「{supplier}」近 10 单无记录，疑似新供应商大额单")

    if amount >= 10000 and amount % 1000 == 0:
        score += 5
        reasons.append("金额为整千，审批时建议核对报价单是否被凑整")

    if created_by and created_by.lower() in ("admin", "root"):
        score += 5
        reasons.append("创建人是管理员账号，建议确认是否绕过常规申请流程")

    if score >= 55:
        level = "high"
    elif score >= 30:
        level = "medium"
    else:
        level = "low"

    if not reasons:
        reasons.append("金额未超阈值，且接近历史均值，未见明显异常")

    level_cn = {"high": "高", "medium": "中", "low": "低"}[level]
    rule_summary = f"风险{level_cn}：" + "；".join(reasons)

    summary = rule_summary
    source = "rules"
    if llm_fn is not None:
        try:
            hint = llm_fn(amount, threshold, avg_amt, supplier, supplier_cnt, reasons, level)
            if hint and str(hint).strip():
                summary = str(hint).strip()[:200]
                source = "rules+llm"
        except Exception:
            pass  # 规则结果已完整，LLM 只是润色

    return {
        "level": level,
        "level_cn": level_cn,
        "score": min(score, 100),
        "need_approval": need_approval,
        "reasons": reasons,
        "summary": summary,
        "source": source,
        "biz_type": payload.get("biz_type") or "PURCHASE",
        "biz_no": payload.get("biz_no") or "",
    }
