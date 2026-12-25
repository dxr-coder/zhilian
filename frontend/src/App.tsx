// 功能：应用壳——顶部导航（分组下拉，替代侧栏） + 可点击面包屑 + 内容区
// 数据流向：Session → 页面路由 → 各页 api()；子页通过 section/fixedTab 复用同一页面组件
// 导航形态：总览/系统直达，智能/业务点击下拉（业务双栏收纳16子页，无侧栏滚动）
import { useEffect, useRef, useState } from 'react'
import { api, getSession, setSession, type Session } from './lib/api'
import LoginPage from './pages/LoginPage'
import DashboardPage from './pages/DashboardPage'
import AiPage from './pages/AiPage'
import InventoryPage from './pages/InventoryPage'
import PurchasePage from './pages/PurchasePage'
import FinancePage from './pages/FinancePage'
import KnowledgePage from './pages/KnowledgePage'
import AuditPage from './pages/AuditPage'
import SupplyPage from './pages/SupplyPage'
import LedgerPage from './pages/LedgerPage'
import VendorPage from './pages/VendorPage'
import QualityPage from './pages/QualityPage'
import PromoPage from './pages/PromoPage'
import StockStrategyPanel from './components/StockStrategyPanel'
import { PageHead } from './components/ui'

type PageId =
  | 'dashboard'
  | 'ai'
  | 'knowledge-qa'
  | 'knowledge-docs'
  | 'inventory-stock'
  | 'inventory-sale'
  | 'inventory-strategy'
  | 'purchase-create'
  | 'purchase-orders'
  | 'finance'
  | 'supply'
  | 'vendor-suppliers'
  | 'vendor-payables'
  | 'vendor-credit'
  | 'quality-warranty'
  | 'quality-stocktake'
  | 'promo-quote'
  | 'promo-seckill'
  | 'promo-delivery'
  | 'ledger'
  | 'audit'

type NavItem = { id?: PageId; label: string; children?: { id: PageId; label: string }[] }

const NAV: { label: string; items: NavItem[] }[] = [
  { label: '总览', items: [{ id: 'dashboard', label: '经营看板' }] },
  {
    label: '智能',
    items: [
      { id: 'ai', label: 'AI 问数' },
      { id: 'knowledge-qa', label: '制度问答' },
      { id: 'knowledge-docs', label: '知识文档' },
    ],
  },
  {
    label: '业务',
    items: [
      {
        label: '库存销售',
        children: [
          { id: 'inventory-stock', label: '商品与库存' },
          { id: 'inventory-sale', label: '销售开单' },
          { id: 'inventory-strategy', label: '库存策略' },
        ],
      },
      {
        label: '采购审批',
        children: [
          { id: 'purchase-create', label: '采购开单' },
          { id: 'purchase-orders', label: '单据与审批' },
        ],
      },
      { id: 'supply', label: '供应链' },
      {
        label: '供应资金',
        children: [
          { id: 'vendor-suppliers', label: '供应商与合同' },
          { id: 'vendor-payables', label: '应付与付款' },
          { id: 'vendor-credit', label: '授信与催收' },
        ],
      },
      {
        label: '质控盘点',
        children: [
          { id: 'quality-warranty', label: '保修工单' },
          { id: 'quality-stocktake', label: '盘点管理' },
        ],
      },
      {
        label: '营销配送',
        children: [
          { id: 'promo-quote', label: '报价与促销' },
          { id: 'promo-seckill', label: '限时秒杀' },
          { id: 'promo-delivery', label: '配送在途' },
        ],
      },
      { id: 'finance', label: '财务应收' },
      { id: 'ledger', label: '总账发票' },
    ],
  },
  { label: '系统', items: [{ id: 'audit', label: '操作日志' }] },
]

/** 组内第一个叶子页（面包屑/下拉直达用） */
function firstLeaf(items: NavItem[]): PageId {
  for (const it of items) {
    if (it.children?.length) return it.children[0].id
    if (it.id) return it.id
  }
  return 'dashboard'
}

/** 当前面包屑：分组 / 父级(若有) / 当前子页（各段可点击） */
function crumbFor(page: PageId): {
  group: string
  groupId: PageId
  parent?: string
  parentId?: PageId
  label: string
} {
  for (const g of NAV) {
    for (const it of g.items) {
      if (it.children) {
        const c = it.children.find((x) => x.id === page)
        if (c) {
          return {
            group: g.label,
            groupId: firstLeaf(g.items),
            parent: it.label,
            parentId: it.children[0].id,
            label: c.label,
          }
        }
      } else if (it.id === page) {
        return { group: g.label, groupId: it.id, label: it.label }
      }
    }
  }
  return { group: '', groupId: 'dashboard', label: '' }
}

/** 组是否包含当前页（顶栏高亮） */
function groupHasPage(items: NavItem[], page: PageId): boolean {
  return items.some((it) => (it.children ? it.children.some((c) => c.id === page) : it.id === page))
}

export default function App() {
  const [session, setSess] = useState<Session | null>(getSession())
  const [page, setPage] = useState<PageId>('dashboard')
  const [openMenu, setOpenMenu] = useState<string | null>(null)
  const mainRef = useRef<HTMLElement | null>(null)

  // 切页回顶：main 是滚动容器，不重置的话新页面从上次滚动位置开始
  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0 })
  }, [page])

  if (!session) return <LoginPage onLogin={setSess} />

  const crumb = crumbFor(page)
  const go = (id: PageId) => {
    setPage(id)
    setOpenMenu(null)
  }

  return (
    <div className="min-h-screen flex flex-col">
      {/* 下拉展开时的全屏遮罩：点空白处关闭 */}
      {openMenu && <div className="fixed inset-0 z-10" onClick={() => setOpenMenu(null)} />}

      <header className="h-14 shrink-0 bg-white border-b border-[#e5e7eb] flex items-center justify-between px-5 sticky top-0 z-20">
        <div className="flex items-center gap-4 h-full">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-[#4f46e5] text-white flex items-center justify-center text-sm font-bold">
              进
            </div>
            <div>
              <div className="text-[14px] font-semibold text-[#111827] leading-none">
                进销存中台
              </div>
              <div className="text-[11px] text-[#9ca3af] mt-0.5">小家电 · 中心仓</div>
            </div>
          </div>

          {/* 顶部导航：单组直达，多子页下拉 */}
          <nav className="flex items-center gap-1 h-full ml-4">
            {NAV.map((group) => {
              const multi = group.items.length > 1 || group.items.some((i) => i.children)
              const active = groupHasPage(group.items, page)
              const isOpen = openMenu === group.label
              const triggerCls = `inline-flex items-center gap-1 px-3 h-9 rounded-lg text-[13px] transition ${
                active || isOpen
                  ? 'bg-[#eef2ff] text-[#4f46e5] font-medium'
                  : 'text-[#4b5563] hover:bg-[#f3f4f6] hover:text-[#111827]'
              }`
              if (!multi) {
                const leaf = group.items[0].id as PageId
                return (
                  <button key={group.label} className={triggerCls} onClick={() => go(leaf)}>
                    {group.label}
                  </button>
                )
              }
              return (
                <div key={group.label} className="relative h-full flex items-center">
                  <button
                    className={triggerCls}
                    onClick={() => setOpenMenu(isOpen ? null : group.label)}
                  >
                    {group.label}
                    <span className={`text-[10px] transition ${isOpen ? 'rotate-180' : ''}`}>
                      ▾
                    </span>
                  </button>
                  {isOpen && (
                    <div className="absolute left-0 top-full pt-1 z-30">
                      <div
                        className="bg-white border border-[#e5e7eb] rounded-xl shadow-xl p-3 min-w-[480px]"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {group.label === '业务' ? (
                          <>
                            {/* 直达：单页项提为胶囊，与分组子页视觉分离 */}
                            <div className="flex items-center gap-2 pb-2 mb-2 border-b border-[#f3f4f6]">
                              <span className="text-[11px] text-[#9ca3af] shrink-0">直达</span>
                              {group.items
                                .filter((it) => it.id)
                                .map((it) => (
                                  <button
                                    key={it.label}
                                    onClick={() => go(it.id as PageId)}
                                    className={`px-2.5 py-1 rounded-full text-[13px] border transition ${
                                      page === it.id
                                        ? 'border-[#4f46e5] bg-[#eef2ff] text-[#4f46e5] font-medium'
                                        : 'border-[#e5e7eb] text-[#374151] hover:border-[#4f46e5] hover:text-[#4f46e5]'
                                    }`}
                                  >
                                    {it.label}
                                  </button>
                                ))}
                            </div>
                            {/* 分组卡片双栏：手排均衡（左3组7项 / 右2组6项） */}
                            <div className="grid grid-cols-2 gap-x-4 gap-y-2">
                              {[
                                ['库存销售', '采购审批', '质控盘点'],
                                ['供应资金', '营销配送'],
                              ].map((names, ci) => (
                                <div key={ci} className="flex flex-col gap-2">
                                  {names.map((name) => {
                                    const it = group.items.find((x) => x.label === name)
                                    if (!it?.children) return null
                                    return (
                                      <div
                                        key={name}
                                        className="rounded-lg bg-[#f9fafb] border border-[#f3f4f6] px-2.5 py-1.5"
                                      >
                                        <div className="text-[11px] font-semibold text-[#9ca3af] mb-1">
                                          {it.label}
                                        </div>
                                        <div className="flex flex-col gap-0.5">
                                          {it.children.map((c) => (
                                            <button
                                              key={c.id}
                                              onClick={() => go(c.id)}
                                              className={`text-left px-2 py-1.5 rounded-md text-[13px] transition ${
                                                page === c.id
                                                  ? 'bg-[#eef2ff] text-[#4f46e5] font-medium'
                                                  : 'text-[#374151] hover:bg-white hover:shadow-sm'
                                              }`}
                                            >
                                              {c.label}
                                            </button>
                                          ))}
                                        </div>
                                      </div>
                                    )
                                  })}
                                </div>
                              ))}
                            </div>
                          </>
                        ) : (
                          <div className="flex flex-col gap-1 min-w-44">
                            {group.items.map((it) => (
                              <button
                                key={it.label}
                                onClick={() => it.id && go(it.id)}
                                className={`text-left px-2 py-1.5 rounded-md text-[13px] transition ${
                                  page === it.id
                                    ? 'bg-[#eef2ff] text-[#4f46e5] font-medium'
                                    : 'text-[#374151] hover:bg-[#f3f4f6]'
                                }`}
                              >
                                {it.label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <span className="tag tag-mute">{session.role}</span>
          <span className="text-[13px] text-[#4b5563]">{session.username}</span>
          <button
            className="btn btn-ghost"
            onClick={() => {
              // A3 服务端吊销（尽力而为，失败也清本地）
              api('/api/auth/logout', 'POST').catch(() => {})
              setSession(null)
              setSess(null)
            }}
          >
            退出
          </button>
        </div>
      </header>

      <main ref={mainRef} className="flex-1 min-w-0 overflow-y-auto">
        <div className="max-w-7xl mx-auto px-8 py-7">
          {/* 可点击面包屑：各段跳到该层级第一个子页 */}
          <div className="mb-4 flex items-center gap-1.5 text-[12px] text-[#9ca3af]">
            <button
              className="hover:text-[#4f46e5] hover:underline"
              onClick={() => go(crumb.groupId)}
            >
              {crumb.group}
            </button>
            {crumb.parent && (
              <>
                <span className="text-[#d1d5db]">/</span>
                <button
                  className="text-[#6b7280] hover:text-[#4f46e5] hover:underline"
                  onClick={() => crumb.parentId && go(crumb.parentId)}
                >
                  {crumb.parent}
                </button>
              </>
            )}
            <span className="text-[#d1d5db]">/</span>
            <span className="font-semibold text-[#4f46e5]">{crumb.label}</span>
          </div>

          <div key={page} className="rise">
            {page === 'dashboard' && <DashboardPage onNav={setPage} />}
            {page === 'ai' && <AiPage />}
            {page === 'knowledge-qa' && <KnowledgePage section="qa" />}
            {page === 'knowledge-docs' && <KnowledgePage section="docs" />}
            {page === 'inventory-stock' && <InventoryPage section="stock" />}
            {page === 'inventory-sale' && <InventoryPage section="sale" />}
            {page === 'inventory-strategy' && (
              <>
                <PageHead title="库存策略" desc="ABC 分类 · 呆滞库存 · 销量热榜 · 数据交换" />
                <StockStrategyPanel />
              </>
            )}
            {page === 'purchase-create' && <PurchasePage section="create" />}
            {page === 'purchase-orders' && <PurchasePage section="orders" />}
            {page === 'finance' && <FinancePage />}
            {page === 'supply' && <SupplyPage />}
            {page === 'vendor-suppliers' && <VendorPage fixedTab="vendor" />}
            {page === 'vendor-payables' && <VendorPage fixedTab="payable" />}
            {page === 'vendor-credit' && <VendorPage fixedTab="credit" />}
            {page === 'quality-warranty' && <QualityPage fixedTab="warranty" />}
            {page === 'quality-stocktake' && <QualityPage fixedTab="stocktake" />}
            {page === 'promo-quote' && <PromoPage fixedTab="quote" />}
            {page === 'promo-seckill' && <PromoPage fixedTab="seckill" />}
            {page === 'promo-delivery' && <PromoPage fixedTab="delivery" />}
            {page === 'ledger' && <LedgerPage />}
            {page === 'audit' && <AuditPage />}
          </div>
        </div>
      </main>
    </div>
  )
}
