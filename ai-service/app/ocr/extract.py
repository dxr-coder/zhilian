# 功能：单据 OCR 字段抽取（P4 规则版：解析结构化文本/发票样式文本）
# 数据流向：{raw_text or image_hint} → {fields:{...}, confidence, target_ref}
# 数据形状示例：
#   in: "发票号: 04412  供应商: 美的集团  金额: 18000.00  日期: 2026-11-20  税号: 91440300MA5"
#   out: {"fields":{"invoice_no":"04412","supplier":"美的集团","amount":18000.0,
#          "tax_no":"91440300MA5","date":"2026-11-20"},"confidence":0.92,"target":"purchase"}

import re
from typing import Any

# 常见字段别名（中英混排都能吃）
PATTERNS = {
    "invoice_no": [r"发票号[:：]?\s*([0-9A-Za-z\-]{6,})", r"(?:Invoice\s*(?:No\.?|Number|#))[:：]?\s*([0-9A-Za-z\-]{4,})"],
    "supplier": [r"供应商[:：]?\s*([^\s,，;；]{2,40})", r"(?:Supplier|Vendor)[:：]?\s*([^\s,，;；]{2,40})"],
    "amount": [r"金额[:：]?\s*([0-9,]+\.?[0-9]*)", r"(?:Amount|Total|Price)[:：]?\s*([0-9,]+\.?[0-9]*)"],
    "tax_no": [r"税号[:：]?\s*([0-9A-Za-z]{10,20})"],
    "date": [r"日期[:：]?\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2})", r"(?:Date)\s*[:：]?\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2})"],
    "product": [r"品名[:：]?\s*([^\s,，;；]{2,40})"],
    "qty": [r"数量[:：]?\s*(\d+)"],
}


def extract_fields(raw_text: str, target: str = "purchase") -> dict[str, Any]:
    """从单据文本抽字段。P4 后续可换视觉模型；接口形状保持不变。"""
    if not raw_text or not raw_text.strip():
        return {"fields": {}, "confidence": 0.0, "target": target, "error": "EMPTY"}

    fields: dict[str, str | None] = {}
    hits = 0
    for key, pats in PATTERNS.items():
        for pat in pats:
            m = re.search(pat, raw_text)
            if m:
                val = m.group(1).strip()
                if key == "amount":
                    try:
                        val = float(val.replace(",", ""))
                    except ValueError:
                        continue
                if key == "qty":
                    val = int(val)
                fields[key] = val
                hits += 1
                break

    # 必填校验：金额 + 供应商/发票号 至少一个
    has_amount = "amount" in fields
    has_id = "invoice_no" in fields or "supplier" in fields
    ok = has_amount and has_id

    return {
        "fields": fields,
        "confidence": round(hits / len(PATTERNS), 2),
        "target": target,
        "required_ok": ok,
        "error": None if ok else "MISSING_REQUIRED: 缺少金额或供应商/发票号",
        "note": "规则抽取；P4 可升级视觉模型，接口不变",
    }
