# 功能：库存异常与补货建议（规则为主 + LLM 可选解释）
# 数据流向：stock列表 + 安全库存 → [{type,payload,reason,score}] → Java 落 ai_suggest
# 数据形状示例：
#   in: [{"product_id":1,"name":"电饭煲","qty":12,"safety_qty":20,"daily_avg":3.5,"last_move_days":70}]
#   out: {"type":"replenish","product_id":1,"suggest_qty":46,
#         "reason":"库存12低于安全库存20，按日均3.5×补货周期14天≈49","priority":"high"}

from typing import Any


def evaluate_stock(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """生成补货/呆滞/异常建议。调用方（Java 或定时任务）落库后转采购单。"""
    out: list[dict[str, Any]] = []
    for it in items:
        pid = it.get("product_id")
        qty = int(it.get("qty") or 0)
        safety = int(it.get("safety_qty") or 0)
        daily = float(it.get("daily_avg") or 0)
        idle_days = int(it.get("last_move_days") or 0)
        name = it.get("name") or f"SKU-{pid}"

        # 1) 低于安全库存 → 补货
        if safety > 0 and qty < safety:
            lead_days = 14  # 补货周期（配置中心可改）
            suggest = max(safety - qty, int(daily * lead_days) if daily > 0 else safety - qty)
            out.append({
                "type": "replenish",
                "product_id": pid,
                "name": name,
                "suggest_qty": suggest,
                "priority": "high" if qty < safety * 0.5 else "medium",
                "reason": f"库存{qty}低于安全库存{safety}"
                         + (f"，按日均{daily}×补货周期{lead_days}天建议补{suggest}" if daily > 0 else f"，建议补{suggest}"),
            })

        # 2) 呆滞（60 天无动销）
        if idle_days >= 60 and qty > 0:
            out.append({
                "type": "stagnant",
                "product_id": pid,
                "name": name,
                "idle_days": idle_days,
                "qty": qty,
                "priority": "low",
                "reason": f"{idle_days}天无动销且在库{qty}，建议促销/清仓",
            })

        # 3) 异常高库存（远超安全线 5 倍）
        if safety > 0 and qty > safety * 5:
            out.append({
                "type": "overstock",
                "product_id": pid,
                "name": name,
                "qty": qty,
                "priority": "medium",
                "reason": f"库存{qty}超过安全库存{safety}的5倍，占用资金，建议暂停采购",
            })

    # 优先级排序：high > medium > low
    order = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda x: order.get(x.get("priority"), 9))
    return out


def build_demo_items() -> list[dict[str, Any]]:
    """演示数据：覆盖补货/呆滞/正常 三种情况。"""
    return [
        {"product_id": 1, "name": "电饭煲", "qty": 12, "safety_qty": 20, "daily_avg": 3.5, "last_move_days": 5},
        {"product_id": 2, "name": "风扇", "qty": 300, "safety_qty": 20, "daily_avg": 0.5, "last_move_days": 80},
        {"product_id": 3, "name": "纸巾", "qty": 150, "safety_qty": 50, "daily_avg": 10, "last_move_days": 2},
    ]
