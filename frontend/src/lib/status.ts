// 功能：业务状态/动作中文映射 + 数字格式化（界面统一出口）
// 数据流向：后端枚举/小数 → statusCn/pct/actionCn → 界面
// 数据形状：APPROVED → 已审批；0.3333 → 33%

const SALE: Record<string, string> = {
  DRAFT: '待审批',
  APPROVED: '已审批',
  SHIPPED: '已出库',
  COMPLETED: '已完成',
  CANCELLED: '已取消',
}

const PURCHASE: Record<string, string> = {
  DRAFT: '草稿',
  ORDERED: '已下单',
  PARTIAL_RECEIVED: '部分到货',
  RECEIVED: '已收货',
  STOCKED: '已入库',
  CANCELLED: '已取消',
  RETURNED: '已退货',
  SHIPPED: '已发出',
  COMPLETED: '已完成',
}

const RECEIVABLE: Record<string, string> = {
  OPEN: '待收款',
  PARTIAL: '部分收款',
  PAID: '已结清',
}

const KNOWLEDGE: Record<string, string> = {
  DRAFT: '草稿',
  PUBLISHED: '已发布',
}

const ACTION: Record<string, string> = {
  SALE_CREATE: '创建销售单',
  SALE_TRANSITION: '销售状态变更',
  PURCHASE_CREATE: '创建采购单',
  PURCHASE_TRANSITION: '采购状态变更',
  APPROVAL_APPROVED: '审批通过',
  APPROVAL_REJECTED: '审批驳回',
  APPROVAL_CONFIG: '修改审批配置',
  AR_CREATE: '生成应收',
  PAYMENT: '收款',
  PRODUCT_CREATE: '新建商品',
  PRODUCT_UPDATE: '修改商品',
  KNOWLEDGE_CREATE: '新建文档',
  KNOWLEDGE_PUBLISH: '发布文档',
  KNOWLEDGE_UNPUBLISH: '下线文档',
  DEMO_SEED: '初始化数据',
  TRANSFER_CREATE: '创建调拨单',
  TRANSFER_TRANSITION: '调拨状态变更',
  INVOICE_ISSUE: '开具发票',
  INVOICE_VOID: '作废发票',
  SERIAL_RECEIVE: '序列号入库',
  SERIAL_SOLD: '序列号出库',
  SERIAL_RETURN: '序列号退货',
}

export function saleStatus(s: string) {
  return SALE[s] || s
}
export function purchaseStatus(s: string) {
  return PURCHASE[s] || s
}
export function receivableStatus(s: string) {
  return RECEIVABLE[s] || s
}
export function knowledgeStatus(s: string) {
  return KNOWLEDGE[s] || s
}

const SERIAL: Record<string, string> = {
  IN_STOCK: '在库',
  SOLD: '已售出',
  RETURNED: '已退回',
  TRANSFER: '调拨中',
}

export function serialStatus(s: string) {
  return SERIAL[s] || s
}

const TRANSFER: Record<string, string> = {
  DRAFT: '草稿',
  SHIPPED: '已发出',
  RECEIVED: '已收货',
  COMPLETED: '已完成',
  CANCELLED: '已取消',
}

export function transferStatus(s: string) {
  return TRANSFER[s] || purchaseStatus(s)
}

const INVOICE: Record<string, string> = {
  ISSUED: '已开',
  VOID: '作废',
  DRAFT: '待开',
}

export function invoiceStatus(s: string) {
  return INVOICE[s] || s
}

/** 未知动作原样返回；已知映射中文。 */
export function actionCn(a: string) {
  return ACTION[a] || a
}

/** 审计 after_val：若是单据状态枚举则翻译。 */
export function resultCn(action: string, val: string | null | undefined): string {
  if (val == null || val === '') return '—'
  if (action === 'SALE_TRANSITION') return saleStatus(val)
  if (action === 'PURCHASE_TRANSITION') return purchaseStatus(val)
  if (action === 'TRANSFER_TRANSITION') return transferStatus(val)
  if (action === 'KNOWLEDGE_PUBLISH' || action === 'KNOWLEDGE_UNPUBLISH')
    return knowledgeStatus(val)
  // 审批通过:备注 → 审批通过 · 备注
  if (action === 'APPROVAL_APPROVED' || action === 'APPROVAL_REJECTED') {
    const [, ...rest] = String(val).split(':')
    const cn = action === 'APPROVAL_APPROVED' ? '已通过' : '已驳回'
    const note = rest.join(':')
    return note ? `${cn} · ${note}` : cn
  }
  // amt=8980 → 8,980 元
  if (action === 'AR_CREATE') {
    const m = String(val).match(/amt=([0-9.]+)/)
    if (m) return `${Number(m[1]).toLocaleString('zh-CN')} 元`
  }
  // DRAFT amt=15950 → 草稿 · 15,950 元
  if (action === 'SALE_CREATE' || action === 'PURCHASE_CREATE') {
    const m = String(val).match(/^(\w+)\s+amt=([0-9.]+)/)
    if (m) {
      const st = action === 'SALE_CREATE' ? saleStatus(m[1]) : purchaseStatus(m[1])
      return `${st} · ${Number(m[2]).toLocaleString('zh-CN')} 元`
    }
  }
  // PRODUCT_CREATE: "SKU-001 名称" → 只显示名称
  if (action === 'PRODUCT_CREATE' || action === 'PRODUCT_UPDATE') {
    const parts = String(val).trim().split(/\s+/)
    if (parts.length >= 2) return parts.slice(1).join(' ')
    return val
  }
  return val
}

/** 小数回款率 → 百分比；已是百分数字符串则原样。 */
export function pct(v: unknown): string {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return String(v)
  // 0~1 视为比例；>1 视为已百分数
  const p = n <= 1 ? n * 100 : n
  return `${p.toFixed(1)}%`
}

const OK_SET = new Set([
  'PAID',
  'COMPLETED',
  'STOCKED',
  'RECEIVED',
  'PUBLISHED',
  'ISSUED',
  'SHIPPED',
  'ORDERED',
  'APPROVED',
])
const WARN_SET = new Set(['DRAFT', 'OPEN', 'PARTIAL', 'PARTIAL_RECEIVED'])
const BAD_SET = new Set(['CANCELLED', 'VOID', 'RETURNED', 'REJECTED'])

/** 状态枚举 → Tag 色调。 */
export function statusTone(s: string): 'ok' | 'warn' | 'bad' | 'mute' {
  if (OK_SET.has(s)) return 'ok'
  if (WARN_SET.has(s)) return 'warn'
  if (BAD_SET.has(s)) return 'bad'
  return 'mute'
}
