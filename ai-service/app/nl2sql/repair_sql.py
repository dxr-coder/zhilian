# 功能：SQL 失败后的修复循环（只做结构修复，绝不偷改用户指标）
# 数据流向：{sql, error} + {linked} → {sql, fixed:bool, reason:str}
# 红线：禁止把毛利/毛利率等静默降级成销售额返回——宁可 fail 也不给错数

import re
from typing import Any

from app.nl2sql.generate_sql import generate_sql


def repair_sql(sql: str, error: str, linked: dict[str, Any]) -> dict[str, Any]:
    """结构向修复；指标语义保持不变。修不好 fixed=False。"""
    err = (error or "").upper()
    original = sql
    original_metric = (linked.get("metrics") or [None])[0]

    if "LIMIT_TOO_BIG" in err or ("LIMIT" in err and "TOO" in err):
        fixed = re.sub(r"(?is)\blimit\s+\d+", "LIMIT 100", sql)
        if fixed != original:
            return {"sql": fixed, "fixed": True, "reason": "LIMIT 截断为 100"}

    # 聚合/解析失败：同指标去掉分组重生成；指标绝不替换
    if any(k in err for k in ("MOCK_AGG", "PARSE", "NO_AGG", "UNSUPPORTED", "NULLIF")):
        try:
            regen = dict(linked)
            regen["dims"] = []
            regen["metrics"] = [original_metric] if original_metric else linked.get("metrics")
            flat = generate_sql(regen)
            if flat["metric"] != original_metric:
                return {"sql": original, "fixed": False,
                        "reason": f"拒绝指标漂移 {original_metric}→{flat['metric']}"}
            if flat["sql"] != original:
                return {"sql": flat["sql"], "fixed": True,
                        "reason": f"同指标去分组重生成规避: {error[:60]}"}
        except Exception as e:
            return {"sql": original, "fixed": False, "reason": f"重生成失败: {e}"}

    # 表/结构错误 → 同 linked 重新生成（metric 来自 linked，不会漂）
    if any(k in err for k in ("TABLE_NOT_ALLOWED", "NO_FROM", "NO_METRIC", "NO_TIME", "REPAIR")):
        try:
            regen = generate_sql(linked)
            if regen["metric"] != original_metric:
                return {"sql": original, "fixed": False,
                        "reason": f"拒绝指标漂移 {original_metric}→{regen['metric']}"}
            if regen["sql"] != original:
                return {"sql": regen["sql"], "fixed": True,
                        "reason": f"重新生成规避: {error[:60]}"}
        except Exception as e:
            return {"sql": original, "fixed": False, "reason": f"重新生成失败: {e}"}

    # 去掉 GROUP BY（同指标总额形态）
    if "GROUP BY" in original.upper():
        try:
            regen = dict(linked)
            regen["dims"] = []
            regen["metrics"] = [original_metric] if original_metric else linked.get("metrics")
            flat = generate_sql(regen)
            if flat["metric"] != original_metric:
                return {"sql": original, "fixed": False,
                        "reason": f"拒绝指标漂移 {original_metric}→{flat['metric']}"}
            return {"sql": flat["sql"], "fixed": True,
                    "reason": f"去掉分组改为总额规避: {error[:60]}"}
        except Exception as e:
            return {"sql": original, "fixed": False, "reason": f"降维失败: {e}"}

    return {"sql": original, "fixed": False, "reason": f"无可执行修复: {error[:80]}"}
