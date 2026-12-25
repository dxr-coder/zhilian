# 功能：把自然语言问题链接到「指标 + 时间 + 分组/过滤」（Schema Linking）
# 数据流向：question(str) + metrics(语义层种子) → {tables,metrics,dims,time_range,filters}
# 数据形状示例：
#   in:  "上月华东按品类毛利最低"
#   out: {"metrics":["gross_profit"],"dims":["category"],"time_range":"last_month",
#         "filters":{"region":"华东"},"tables":["sale_order_item"]}
# 规则：
# - 维度只认问题里显式出现的分组词（按/各/哪个…）
# - 已知维值（华东/厨房电器…）→ filters 等值过滤（与分组可叠加）
# - 长别名优先（毛利率 ⊃ 毛利）
# - 未来时间词（明天/下周…）不得静默落到「全部时间」→ future_unsupported

from typing import Any

# 分组维度词：只收「泛指」；具体值（华东/厨房电器…）走 filters
_DIM_WORDS = {
    "region": ["地区", "区域", "大区"],
    "category": ["品类", "类目", "分类"],
    "customer": ["客户", "渠道"],
    "supplier": ["供应商"],
    "salesperson": ["业务员", "销售员"],
    "sku": ["商品", "sku", "单品"],
}

_GROUP_HINTS = ("按", "各", "分组", "哪个", "哪些", "分别", "对比", "排名", "排行")

# 已知维值白名单；禁止把裸用户输入拼进 SQL
_KNOWN_VALUES: dict[str, list[str]] = {
    "region": ["华东", "华南", "华北"],
    "category": ["厨房电器", "生活电器", "个护电器"],
    "customer": ["苏宁门店", "京东自营", "天猫旗舰店", "国美电器", "线下门店", "线下直营店"],
    "salesperson": ["张三", "李四", "王五"],
    "sku": [
        "电饭煲", "电水壶", "电风扇", "加湿器", "微波炉",
        "净水器", "空气炸锅", "剃须刀", "落地扇", "电动牙刷",
    ],
}

# 时间：更长/更具体的词必须排在前面
_TIME_RULES: list[tuple] = [
    ("day_before_3", ["大前天", "前三天", "第3天前"]),
    ("day_before_yesterday", ["前天", "前一日", "前一天"]),
    ("yesterday", ["昨天", "昨日", "昨儿", "昨个"]),
    ("today", ["今天", "今日", "当天", "本日"]),
    ("last_week", ["上周", "上个星期", "上一周", "上礼拜"]),
    ("this_week", ["本周", "这个星期", "这周", "这一周", "这礼拜", "本周内"]),
    ("last_month", ["上月", "上个月", "上一月"]),
    ("this_month", ["本月", "这个月", "这一个月", "当月", "这个月内"]),
    ("last_year", ["去年", "上年"]),
    ("this_year", ["今年", "本年"]),
    ("last_3d", ["最近3天", "最近三天", "近3天", "近三天", "这三天", "这两天", "最近三天"]),
    ("last_7d", [
        "最近7天", "最近七天", "近7天", "近七天", "最近一周", "近一周",
        "最近7日", "近7日", "这几天", "最近几天", "这一周内",
    ]),
    ("last_30d", [
        "最近30天", "最近三十天", "近30天", "近三十天",
        "最近一个月", "近一个月", "最近30日",
    ]),
    ("last_quarter", ["上季度", "上个季度", "上一季"]),
    ("this_quarter", ["本季度", "这个季度", "当季"]),
]

# 未来/未锚定时间：必须显式拒绝，禁止静默 all（与「前天吞成全部时间」同类 bug）
_FUTURE_TIME_WORDS = [
    "明天", "明日", "后天", "大后天",
    "下周", "下个星期", "下一周", "下礼拜",
    "下个月", "下月", "下一年", "下年",
    "下季度", "下个季度",
]


def _match_time(question: str) -> str:
    for key, words in _TIME_RULES:
        if any(w in question for w in words):
            return key
    if any(w in question for w in _FUTURE_TIME_WORDS):
        return "future_unsupported"
    return "all"


def _match_filters(question: str) -> dict[str, str]:
    """已知维值 → 等值过滤（实体名，不是分组键）。"""
    filters: dict[str, str] = {}
    for dim, values in _KNOWN_VALUES.items():
        for v in values:
            if v in question:
                filters[dim] = v
                break
    return filters


def link_schema(question: str, metrics: list[dict[str, Any]]) -> dict[str, Any]:
    """规则版 Schema Linking（冷启动；接口留 LLM 结构化输出）。"""
    q = question.lower()

    alias_pairs: list[tuple] = []
    tables: list[str] = []
    for m in metrics:
        keys = [m["name"].lower()] + [k.lower() for k in m.get("aliases", [])]
        for k in keys:
            if k:
                alias_pairs.append((k, m["name"]))
    alias_pairs.sort(key=lambda x: -len(x[0]))

    hit_metrics: list[str] = []
    for k, name in alias_pairs:
        if k in q and name not in hit_metrics:
            hit_metrics.append(name)

    name_to_m = {m["name"]: m for m in metrics}
    for name in hit_metrics:
        for t in name_to_m.get(name, {}).get("tables", []):
            if t not in tables:
                tables.append(t)

    explicit_group = any(w in question for w in _GROUP_HINTS)
    hit_dims: list[str] = []
    if explicit_group:
        for dim, words in _DIM_WORDS.items():
            if any(w in question for w in words):
                hit_dims.append(dim)
        if "品类" in question and "category" in hit_dims:
            hit_dims = ["category"] + [d for d in hit_dims if d != "category"]

    filters = _match_filters(question)
    time_range = _match_time(question)

    # 排序方向：最多/最高 → DESC；最低/最少 → ASC（分组问题用）
        # Top N：前3名 / top3
    top_n = 20
    import re as _re
    m_n = _re.search(r"前\s*(\d{1,2})\s*名", question) or _re.search(
        r"top\s*(\d{1,2})", question, _re.I
    )
    if m_n:
        top_n = max(1, min(20, int(m_n.group(1))))

    # 环比/同比：两期对比
    compare = None
    if any(w in question for w in ("环比", "比上月", "较上月", "和上月比", "与上月比")):
        compare = ["this_month", "last_month"]
    elif any(w in question for w in ("同比", "比去年", "较去年", "和去年比")):
        compare = ["this_year", "last_year"]
    elif any(w in question for w in ("本月比上月", "这个月比上月")):
        compare = ["this_month", "last_month"]

    # Top N 必须配合分组：问题里出现维度词就分组
    if top_n < 20 and not hit_dims:
        for _dim, _words in _DIM_WORDS.items():
            if any(w in question for w in _words):
                hit_dims = [_dim]
                break

    order = "asc"
    if any(w in question for w in ("最多", "最高", "最大", "最好", "第一", "top")):
        order = "desc"
    elif any(w in question for w in ("最少", "最低", "最小", "最差", "垫底")):
        order = "asc"

    # 前N名默认从大到小
    if top_n < 20 and not any(w in question for w in ("最低", "最少", "最小")):
        order = "desc"

    # 按天/按日/趋势 → 分组键 order_date
    trend = False
    if any(w in question for w in ("按天", "按日", "每天", "逐日", "趋势", "走势", "按日期")):
        trend = True
        hit_dims = ["order_date"]
        # 趋势默认按时间正序
        order = "asc"
        if not any(k for k, _ in _TIME_RULES if _match_time(question) == k):
            # 无明确时间窗时默认近7天更直观
            if time_range == "all":
                time_range = "last_7d"

    # 占比/比例/贡献 → explain 里算百分比
    share = any(w in question for w in ("占比", "比例", "贡献", "百分", "占多少", "结构"))

    # 按月/按周汇总（趋势的粗粒度）
    if any(w in question for w in ("按月", "每月", "各月", "逐月", "按月份", "月度")):
        hit_dims = ["order_month"]
        if time_range == "all":
            time_range = "this_year"
        order = "asc"
    elif any(w in question for w in ("按周", "每周", "各周", "逐周", "周度")):
        hit_dims = ["order_week"]
        if time_range == "all":
            time_range = "last_30d"
        order = "asc"

    return {
        "question": question,
        "metrics": hit_metrics,
        "dims": hit_dims,
        "filters": filters,
        "tables": tables or ["sale_order_item"],
        "time_range": time_range,
        "order": order,
        "top_n": top_n,
        "compare": compare,
        "trend": trend,
        "share": share,
    }
