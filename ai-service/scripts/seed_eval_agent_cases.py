# 功能：Agent 工具调用评测用例种子（Tool Call Accuracy）
# 数据流向：本脚本 → eval_agent_cases 表（幂等，重复跑只补缺）
# 数据形状：{question, expected_tool, expected_args} —— args 为子集匹配（逐键全等）
# 用法：python scripts/seed_eval_agent_cases.py
# 规模：26 工具 × 5 类（正常/边界/异常/意图/换说法）≈ 130 条
import os
import sys

from dotenv import load_dotenv
load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.quality.eval import seed_agent_cases  # noqa: E402

CASES = [
    # ========== nl2query 经营数据查询 ==========
    {"question": "上个月销售额多少", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "今天卖了多少", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "毛利率怎么样", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "订单数有多少", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "这个月的营业额", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "上季度的销售情况", "expected_tool": "nl2query", "expected_args": {}},

    # ========== knowledge 知识库查询 ==========
    {"question": "审批门槛是多少", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "安全库存标准是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "采购流程怎么走", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "库存状态机怎么流转", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "报销制度是怎样的", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "供应商管理办法", "expected_tool": "knowledge", "expected_args": {}},

    # ========== stock_snapshot 库存快照 ==========
    {"question": "查一下 SKU-001 的库存", "expected_tool": "stock_snapshot", "expected_args": {}},
    {"question": "当前库存有多少", "expected_tool": "stock_snapshot", "expected_args": {}},
    {"question": "库存快照", "expected_tool": "stock_snapshot", "expected_args": {}},
    {"question": "库存低于安全线的商品", "expected_tool": "nl2query", "expected_args": {}},
    {"question": "SKU-002 还有多少货", "expected_tool": "stock_snapshot", "expected_args": {}},
    {"question": "实时库存", "expected_tool": "stock_snapshot", "expected_args": {}},

    # ========== finance_summary 财务汇总 ==========
    {"question": "应收多少", "expected_tool": "finance_summary", "expected_args": {}},
    {"question": "回款率怎么样", "expected_tool": "finance_summary", "expected_args": {}},
    {"question": "已收多少款", "expected_tool": "finance_summary", "expected_args": {}},
    {"question": "财务状况如何", "expected_tool": "finance_summary", "expected_args": {}},
    {"question": "欠款情况", "expected_tool": "finance_summary", "expected_args": {}},
    {"question": "这个月回款", "expected_tool": "finance_summary", "expected_args": {}},

    # ========== audit_tail 审计日志 ==========
    {"question": "最近的操作日志", "expected_tool": "audit_tail", "expected_args": {}},
    {"question": "查一下审计记录", "expected_tool": "audit_tail", "expected_args": {}},
    {"question": "谁改了数据", "expected_tool": "audit_tail", "expected_args": {}},
    {"question": "操作审计在哪看", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "最近 10 条日志", "expected_tool": "audit_tail", "expected_args": {}},
    {"question": "系统操作记录", "expected_tool": "audit_tail", "expected_args": {}},

    # ========== transfer_list 调拨单 ==========
    {"question": "有哪些调拨单", "expected_tool": "transfer_list", "expected_args": {}},
    {"question": "跨仓调拨记录", "expected_tool": "transfer_list", "expected_args": {}},
    {"question": "调拨单列表", "expected_tool": "transfer_list", "expected_args": {}},
    {"question": "调拨流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "最近的调拨", "expected_tool": "transfer_list", "expected_args": {}},
    {"question": "仓库之间的调拨", "expected_tool": "transfer_list", "expected_args": {}},

    # ========== trial_balance 试算平衡 ==========
    {"question": "总账试算平衡", "expected_tool": "trial_balance", "expected_args": {}},
    {"question": "借贷是否平衡", "expected_tool": "trial_balance", "expected_args": {}},
    {"question": "科目余额表", "expected_tool": "trial_balance", "expected_args": {}},
    {"question": "总账在哪看", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "试算平衡表", "expected_tool": "trial_balance", "expected_args": {}},
    {"question": "账目是否平", "expected_tool": "trial_balance", "expected_args": {}},

    # ========== invoice_list 发票列表 ==========
    {"question": "查一下销售发票", "expected_tool": "invoice_list", "expected_args": {}},
    {"question": "发票列表", "expected_tool": "invoice_list", "expected_args": {}},
    {"question": "最近开的发票", "expected_tool": "invoice_list", "expected_args": {}},
    {"question": "发票怎么开", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "本月发票", "expected_tool": "invoice_list", "expected_args": {}},
    {"question": "销售发票有哪些", "expected_tool": "invoice_list", "expected_args": {}},

    # ========== store_list 门店列表 ==========
    {"question": "有哪些门店", "expected_tool": "store_list", "expected_args": {}},
    {"question": "门店组织架构", "expected_tool": "store_list", "expected_args": {}},
    {"question": "查询门店列表", "expected_tool": "store_list", "expected_args": {}},
    {"question": "门店怎么管理", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "所有门店", "expected_tool": "store_list", "expected_args": {}},
    {"question": "公司有哪些店", "expected_tool": "store_list", "expected_args": {}},

    # ========== risk_assess 采购风险 ==========
    {"question": "这笔采购有风险吗", "expected_tool": "risk_assess", "expected_args": {}},
    {"question": "采购审批风险评估", "expected_tool": "risk_assess", "expected_args": {}},
    {"question": "供应商风险", "expected_tool": "risk_assess", "expected_args": {}},
    {"question": "采购流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "这笔订单风险大吗", "expected_tool": "risk_assess", "expected_args": {}},
    {"question": "风险评估", "expected_tool": "risk_assess", "expected_args": {}},

    # ========== supplier_search 供应商搜索 ==========
    {"question": "搜一下供应商", "expected_tool": "supplier_search", "expected_args": {}},
    {"question": "供应商档案在哪看", "expected_tool": "supplier_search", "expected_args": {}},
    {"question": "找一下华为的供应商信息", "expected_tool": "supplier_search", "expected_args": {}},
    {"question": "供应商管理办法", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "有哪些供应商", "expected_tool": "supplier_search", "expected_args": {}},
    {"question": "供应商联系方式", "expected_tool": "supplier_search", "expected_args": {}},

    # ========== contract_clause 合同条款 ==========
    {"question": "合同条款是什么", "expected_tool": "contract_clause", "expected_args": {}},
    {"question": "采购合同的关键条款", "expected_tool": "contract_clause", "expected_args": {}},
    {"question": "返利合同条款", "expected_tool": "contract_clause", "expected_args": {}},
    {"question": "合同怎么签", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "供应商合同内容", "expected_tool": "contract_clause", "expected_args": {}},
    {"question": "查一下合同条款", "expected_tool": "contract_clause", "expected_args": {}},

    # ========== supplier_quotes 供应商报价 ==========
    {"question": "SKU-001 各供应商报价", "expected_tool": "supplier_quotes", "expected_args": {}},
    {"question": "比价", "expected_tool": "supplier_quotes", "expected_args": {}},
    {"question": "哪个供应商便宜", "expected_tool": "supplier_quotes", "expected_args": {}},
    {"question": "采购价格怎么定", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "供应商报价对比", "expected_tool": "supplier_quotes", "expected_args": {}},
    {"question": "这个 SKU 的价格", "expected_tool": "supplier_quotes", "expected_args": {}},

    # ========== payable_list 应付账单 ==========
    {"question": "应付账单有哪些", "expected_tool": "payable_list", "expected_args": {}},
    {"question": "要付多少钱", "expected_tool": "payable_list", "expected_args": {}},
    {"question": "到期付款计划", "expected_tool": "payable_list", "expected_args": {}},
    {"question": "付款流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "欠供应商多少钱", "expected_tool": "payable_list", "expected_args": {}},
    {"question": "应付账款", "expected_tool": "payable_list", "expected_args": {}},

    # ========== rebate_check 返利对账 ==========
    {"question": "返利对账", "expected_tool": "rebate_check", "expected_args": {}},
    {"question": "返了多少利", "expected_tool": "rebate_check", "expected_args": {}},
    {"question": "返利记录", "expected_tool": "rebate_check", "expected_args": {}},
    {"question": "返利政策是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "返利到账了吗", "expected_tool": "rebate_check", "expected_args": {}},
    {"question": "返利对账单", "expected_tool": "rebate_check", "expected_args": {}},

    # ========== overdue_list 逾期应收 ==========
    {"question": "有哪些逾期应收", "expected_tool": "overdue_list", "expected_args": {}},
    {"question": "催收清单", "expected_tool": "overdue_list", "expected_args": {}},
    {"question": "谁欠钱没还", "expected_tool": "overdue_list", "expected_args": {}},
    {"question": "催收流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "逾期的客户", "expected_tool": "overdue_list", "expected_args": {}},
    {"question": "应收账款逾期", "expected_tool": "overdue_list", "expected_args": {}},

    # ========== warranty_query 保修查询 ==========
    {"question": "查一下保修", "expected_tool": "warranty_query", "expected_args": {}},
    {"question": "这个产品在保吗", "expected_tool": "warranty_query", "expected_args": {}},
    {"question": "保修期到什么时候", "expected_tool": "warranty_query", "expected_args": {}},
    {"question": "保修政策是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "序列号查询保修", "expected_tool": "warranty_query", "expected_args": {}},
    {"question": "设备保修状态", "expected_tool": "warranty_query", "expected_args": {}},

    # ========== stocktake_diff 盘点差异 ==========
    {"question": "盘点差异", "expected_tool": "stocktake_diff", "expected_args": {}},
    {"question": "盘点结果怎么样", "expected_tool": "stocktake_diff", "expected_args": {}},
    {"question": "账实是否相符", "expected_tool": "stocktake_diff", "expected_args": {}},
    {"question": "盘点流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "盘盈盘亏", "expected_tool": "stocktake_diff", "expected_args": {}},
    {"question": "最近的盘点差异", "expected_tool": "stocktake_diff", "expected_args": {}},

    # ========== quote_price 智能报价 ==========
    {"question": "SKU-001 报价多少", "expected_tool": "quote_price", "expected_args": {}},
    {"question": "帮我报个价", "expected_tool": "quote_price", "expected_args": {}},
    {"question": "这个产品多少钱", "expected_tool": "quote_price", "expected_args": {}},
    {"question": "价格怎么定", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "批量采购价格", "expected_tool": "quote_price", "expected_args": {}},
    {"question": "客户报价", "expected_tool": "quote_price", "expected_args": {}},

    # ========== delivery_status 配送状态 ==========
    {"question": "配送到哪了", "expected_tool": "delivery_status", "expected_args": {}},
    {"question": "查一下物流", "expected_tool": "delivery_status", "expected_args": {}},
    {"question": "发货了吗", "expected_tool": "delivery_status", "expected_args": {}},
    {"question": "配送流程是什么", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "订单配送状态", "expected_tool": "delivery_status", "expected_args": {}},
    {"question": "签收了吗", "expected_tool": "delivery_status", "expected_args": {}},

    # ========== abc_classify ABC 分类 ==========
    {"question": "ABC 库存分类", "expected_tool": "abc_classify", "expected_args": {}},
    {"question": "哪些是 A 类商品", "expected_tool": "abc_classify", "expected_args": {}},
    {"question": "库存分类", "expected_tool": "abc_classify", "expected_args": {}},
    {"question": "库存管理方法", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "重点管理哪些商品", "expected_tool": "abc_classify", "expected_args": {}},
    {"question": "库存分类结果", "expected_tool": "abc_classify", "expected_args": {}},

    # ========== slow_moving 呆滞库存 ==========
    {"question": "呆滞库存有哪些", "expected_tool": "slow_moving", "expected_args": {}},
    {"question": "哪些商品卖不动", "expected_tool": "slow_moving", "expected_args": {}},
    {"question": "滞销商品清单", "expected_tool": "slow_moving", "expected_args": {}},
    {"question": "库存周转怎么算", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "90天没动的库存", "expected_tool": "slow_moving", "expected_args": {}},
    {"question": "积压库存", "expected_tool": "slow_moving", "expected_args": {}},

    # ========== target_status 销售目标 ==========
    {"question": "销售目标完成率", "expected_tool": "target_status", "expected_args": {}},
    {"question": "目标完成了多少", "expected_tool": "target_status", "expected_args": {}},
    {"question": "业绩怎么样", "expected_tool": "target_status", "expected_args": {}},
    {"question": "销售目标怎么定", "expected_tool": "knowledge", "expected_args": {}},
    {"question": "本月销售进度", "expected_tool": "target_status", "expected_args": {}},
    {"question": "还差多少达标", "expected_tool": "target_status", "expected_args": {}},
]


def main() -> int:
    n = seed_agent_cases(CASES)
    print(f"seeded {n} new agent cases (total target {len(CASES)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
