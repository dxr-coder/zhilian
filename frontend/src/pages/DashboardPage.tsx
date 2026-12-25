// 功能：经营看板——指标带 + 预警/动态双栏
// 数据流向：挂载 → stock/finance/suggest/audit/low
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { actionCn, pct, resultCn } from '../lib/status'
import { Empty, PageHead, Panel, Stat, Tag, Toast } from '../components/ui'

type LowItem = { name: string; qty: number; safety_qty: number }

type PageId =
  | 'dashboard'
  | 'ai'
  | 'knowledge-qa'
  | 'knowledge-docs'
  | 'inventory-stock'
  | 'inventory-sale'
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

/** 待办磁贴 → 对应子页（磁贴可点击直达） */
const TODO_PAGE: Record<string, PageId> = {
  APPROVAL: 'purchase-orders',
  OVERDUE: 'vendor-credit',
  STOCK: 'inventory-stock',
  WARRANTY: 'quality-warranty',
  STOCKTAKE: 'quality-stocktake',
  PAYABLE: 'vendor-payables',
}

export default function DashboardPage({ onNav }: { onNav?: (p: PageId) => void }) {
  const [qty, setQty] = useState<number | string>('—')
  const [recovery, setRecovery] = useState<number | string>('—')
  const [suggest, setSuggest] = useState<number | string>('—')
  const [sugList, setSugList] = useState<any[]>([])
  const [sugBusy, setSugBusy] = useState(false)
  const [suggestDemo, setSuggestDemo] = useState(false)
  const [audit, setAudit] = useState<any[]>([])
  const [lowStock, setLowStock] = useState<LowItem[]>([])
  const [todo, setTodo] = useState<any[]>([])
  const [target, setTarget] = useState<any>(null)
  const [diag, setDiag] = useState<any>(null)
  const [diagBusy, setDiagBusy] = useState(false)
  const [wsAlert, setWsAlert] = useState('')
  const [comm, setComm] = useState<any>(null)
  const [notis, setNotis] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [msg2, setMsg2] = useState('')

  // C：WebSocket 低库存预警推送
  useEffect(() => {
    let closed = false
    let sock: WebSocket | null = null
    let timer: number | undefined
    const connect = () => {
      try {
        const proto = location.protocol === 'https:' ? 'wss' : 'ws'
        sock = new WebSocket(`${proto}://${location.host}/ws/stock-alerts`)
        sock.onmessage = (ev) => {
          try {
            const d = JSON.parse(ev.data)
            if (d.type === 'LOW_STOCK') {
              setWsAlert(`低库存：${d.product} 仅剩 ${d.qty}（安全线 ${d.safety}）`)
              setLowStock((prev) =>
                prev.some((x) => x.name === d.product)
                  ? prev
                  : [...prev, { name: d.product, qty: d.qty, safety_qty: d.safety }],
              )
            }
          } catch {
            /* 非 JSON 忽略 */
          }
        }
        sock.onclose = () => {
          if (!closed) timer = window.setTimeout(connect, 5000) // 断线 5s 重连
        }
      } catch {
        /* ws 不可用忽略（业务不受影响） */
      }
    }
    connect()
    return () => {
      closed = true
      if (timer) window.clearTimeout(timer)
      sock?.close()
    }
  }, [])

  useEffect(() => {
    ;(async () => {
      setLoading(true)
      setLoadErr('')
      const [st, fin, sug, au, low, td, tg, cm, nt] = await Promise.allSettled([
        api<any>('/api/stock/1'),
        api<any>('/api/finance/summary'),
        api<any>('/api/ai/suggest', 'POST', {}),
        api<any[]>('/api/audit?limit=5'),
        api<any[]>('/api/stock/alerts/low').catch(() => []),
        api<any[]>('/api/todo').catch(() => []),
        api<any>('/api/target').catch(() => null),
        api<any>('/api/commission').catch(() => null),
        api<any[]>('/api/notification').catch(() => []),
      ])
      if (st.status === 'fulfilled') setQty(st.value?.qty ?? '—')
      if (fin.status === 'fulfilled') setRecovery(pct(fin.value?.recovery_rate))
      if (sug.status === 'fulfilled') {
        const items = (sug.value?.suggestions || []) as any[]
        setSugList(items)
        setSuggest(items.length)
        setSuggestDemo(!!sug.value?.demo)
      }
      if (au.status === 'fulfilled') setAudit(au.value || [])
      if (low.status === 'fulfilled') setLowStock((low.value || []) as LowItem[])
      if (td.status === 'fulfilled') setTodo((td.value || []) as any[])
      if (tg.status === 'fulfilled' && tg.value) setTarget(tg.value)
      if (cm.status === 'fulfilled' && cm.value) setComm(cm.value)
      if (nt.status === 'fulfilled') setNotis((nt.value || []) as any[])
      const fails = [st, fin, sug, au].filter((x) => x.status === 'rejected')
      if (fails.length === 4) setLoadErr('数据加载失败，请检查后端是否已启动')
      else if (fails.length) setLoadErr('部分数据未加载')
      setLoading(false)
    })()
  }, [])

  async function createFromSuggest(item: any) {
    if (!item?.product_id) return
    setSugBusy(true)
    try {
      const r = await api<any>('/api/purchase/from-suggest', 'POST', {
        productId: item.product_id,
        qty: item.suggest_qty || 1,
      })
      // 轻提示：跳到采购页由用户继续；这里用 alert 不好，改简单状态
      setMsg2(`已生成采购草稿 ${r.orderNo}（${item.name} × ${item.suggest_qty}）`)
    } catch (e: any) {
      setMsg2(e.message || '生成失败')
    } finally {
      setSugBusy(false)
    }
  }

  async function runDiagnosis() {
    setDiagBusy(true)
    try {
      setDiag(await api<any>('/api/ai/agent/diagnosis', 'POST', {}))
    } catch (e: any) {
      setMsg2(e.message || '诊断失败')
    } finally {
      setDiagBusy(false)
    }
  }

  const today = new Date().toLocaleDateString('zh-CN', {
    month: 'long',
    day: 'numeric',
    weekday: 'long',
  })

  if (loading) {
    return (
      <div>
        <PageHead title="经营看板" desc="库存、回款与预警" />
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="panel h-24 animate-pulse bg-[#f3f4f6]" />
          ))}
        </div>
      </div>
    )
  }

  return (
    <div>
      <PageHead
        title="经营看板"
        desc={today}
        actions={
          lowStock.length > 0 ? (
            <Tag tone="warn">{lowStock.length} 项低库存</Tag>
          ) : (
            <Tag tone="ok">库存正常</Tag>
          )
        }
      />

      {loadErr && (
        <div className="mb-4">
          <Toast ok={false} text={loadErr} />
        </div>
      )}
      {wsAlert && (
        <div className="mb-4">
          <Toast ok={false} text={wsAlert} />
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        <div className="rise rise-1">
          <Stat label="中心仓库存" value={qty} unit="件" hint="电饭煲 · 主仓" accent />
        </div>
        <div className="rise rise-2">
          <Stat label="应收回款率" value={recovery} hint="已收款占比" />
        </div>
        <div className="rise rise-3">
          <Stat
            label="待处理建议"
            value={suggest}
            unit="条"
            hint={suggestDemo ? '演示规则 · 补货/呆滞' : '补货 / 呆滞'}
          />
        </div>
        <div className="rise rise-4">
          <Stat label="低库存商品" value={lowStock.length} unit="个" hint="低于安全线" />
        </div>
        <div className="rise rise-4">
          <Stat
            label="目标达成率"
            value={target ? pct(target.rate) : '—'}
            hint={
              comm
                ? `目标 ${Number(comm.target).toFixed(0)} · 提成预估 ¥${Number(comm.commission).toFixed(2)}（${comm.matched_note}）`
                : target
                  ? `${target.period} · 目标 ${Number(target.target).toFixed(0)} 元`
                  : '当期销售目标'
            }
            accent
          />
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-4 mb-3">
        <div className="lg:col-span-2">
          <Panel
            title="待办工作台"
            className="mb-4"
            actions={
              <button className="btn btn-ok" disabled={diagBusy} onClick={runDiagnosis}>
                {diagBusy ? '诊断中…' : 'AI 经营诊断报告'}
              </button>
            }
            bleed
          >
            {todo.length === 0 ? (
              <Empty text="暂无待办" />
            ) : (
              <div className="grid grid-cols-2 lg:grid-cols-6 gap-2 px-4 py-3">
                {todo.map((t) => (
                  <button
                    key={t.type}
                    onClick={() => TODO_PAGE[t.type] && onNav?.(TODO_PAGE[t.type])}
                    className="rounded-lg border border-[#e5e7eb] px-2.5 py-2 bg-[#f9fafb] text-left transition hover:border-[#4f46e5] hover:bg-white cursor-pointer"
                  >
                    <div className="text-[11px] text-[#9ca3af] truncate">{t.title}</div>
                    <div
                      className={`text-[18px] font-semibold tnum mt-0.5 ${
                        t.tone === 'bad'
                          ? 'text-red-600'
                          : t.tone === 'warn'
                            ? 'text-amber-600'
                            : 'text-[#047857]'
                      }`}
                    >
                      {t.count}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Panel>
        </div>
        <div>
          <Panel
            title="快捷操作"
            actions={<span className="text-[11px] text-[#9ca3af]">点击跳转</span>}
          >
            <div className="grid grid-cols-3 gap-2">
              {[
                ['问数', '上月毛利多少', 'ai'],
                ['制度', '超多少要审批', 'knowledge-qa'],
                ['出库', '选商品发门店', 'inventory-sale'],
                ['收款', '点选应收核销', 'finance'],
                ['比价', '供应商谁便宜', 'vendor-suppliers'],
                ['质控', '工单与盘点', 'quality-warranty'],
              ].map(([k, v, page]) => (
                <button
                  key={k}
                  onClick={() => onNav?.(page as PageId)}
                  className="rounded-lg bg-[#f6f7fb] px-3 py-2.5 border border-[#e5e7eb] text-left hover:border-[#4f46e5] hover:bg-[#eef2ff] transition"
                >
                  <div className="text-[11px] text-[#9ca3af]">{k}</div>
                  <div className="text-[13px] text-[#111827] mt-0.5">{v}</div>
                </button>
              ))}
            </div>
          </Panel>
        </div>
      </div>

      {diag && (
        <Panel
          title={`经营诊断报告 · ${diag.period || ''}（${diag.source === 'llm' ? 'LLM' : '规则'}生成）`}
          className="mb-5"
        >
          <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
            {diag.report}
          </div>
          <div className="mt-2 text-[11px] text-[#9ca3af]">
            编排工具：{diag.tools_used?.join(' → ')} · 耗时 {diag.elapsed_ms}ms
          </div>
        </Panel>
      )}

      <div className="grid lg:grid-cols-5 gap-4">
        <div className="lg:col-span-2 space-y-4 rise rise-2">
          <Panel title="低库存预警">
            {lowStock.length === 0 ? (
              <Empty text="全部库存健康" />
            ) : (
              <>
                <ul className="space-y-2.5">
                  {lowStock.slice(0, 5).map((s) => {
                    const pctW = Math.min(
                      100,
                      Math.round((s.qty / Math.max(s.safety_qty, 1)) * 100),
                    )
                    return (
                      <li key={s.name}>
                        <div className="flex justify-between text-[13px] mb-1">
                          <span className="text-[#111827]">{s.name}</span>
                          <span className="tnum text-[#6b7280]">
                            {s.qty} / {s.safety_qty}
                          </span>
                        </div>
                        <div className="h-1.5 bg-[#f3f4f6] rounded-full overflow-hidden">
                          <div
                            className="h-full rounded-full bg-gradient-to-r from-amber-400 to-orange-500"
                            style={{ width: `${Math.max(pctW, 4)}%` }}
                          />
                        </div>
                      </li>
                    )
                  })}
                </ul>
                {lowStock.length > 5 && (
                  <button
                    onClick={() => onNav?.('inventory-stock')}
                    className="mt-3 text-[12px] text-[#4f46e5] hover:underline cursor-pointer"
                  >
                    查看全部 {lowStock.length} 项低库存 →
                  </button>
                )}
              </>
            )}
          </Panel>

          <Panel
            title="AI 补货建议"
            actions={<span className="text-[11px] text-[#9ca3af]">一键转采购草稿</span>}
          >
            {msg2 && (
              <div className="mb-2 text-[12px] text-[#047857] bg-[#ecfdf5] rounded px-2 py-1.5">
                {msg2}
              </div>
            )}
            {sugList.filter((x) => x.type === 'replenish').length === 0 ? (
              <Empty text="暂无补货建议" />
            ) : (
              <ul className="space-y-2">
                {sugList
                  .filter((x) => x.type === 'replenish')
                  .slice(0, 3)
                  .map((x) => (
                    <li
                      key={x.product_id}
                      className="flex items-center justify-between gap-2 text-[13px] border border-[#f3f4f6] rounded-lg px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="font-medium text-[#111827] truncate">
                          {x.name} · 建议补 {x.suggest_qty}
                        </div>
                        <div className="text-[11px] text-[#9ca3af] truncate">{x.reason}</div>
                      </div>
                      <button
                        disabled={sugBusy}
                        onClick={() => createFromSuggest(x)}
                        className="btn btn-primary btn-sm shrink-0 disabled:opacity-50"
                      >
                        {sugBusy ? '…' : '建采购草稿'}
                      </button>
                    </li>
                  ))}
              </ul>
            )}
          </Panel>

          <Panel
            title="站内通知"
            actions={
              notis.filter((n) => !n.is_read).length > 0 ? (
                <Tag tone="warn">{notis.filter((n) => !n.is_read).length} 条未读</Tag>
              ) : (
                <Tag tone="ok">已读完</Tag>
              )
            }
          >
            {notis.length === 0 ? (
              <Empty text="暂无通知" />
            ) : (
              <ul className="divide-y divide-[#f3f4f6] -mx-[18px] -my-2">
                {notis.slice(0, 6).map((n) => (
                  <li key={n.id} className="flex items-start gap-3 px-[18px] py-2.5">
                    <span className={`dot mt-1.5 ${n.is_read ? 'bg-[#d1d5db]' : 'bg-[#4f46e5]'}`} />
                    <div className="min-w-0 flex-1">
                      <div
                        className={`text-[13px] ${n.is_read ? 'text-[#9ca3af]' : 'text-[#111827]'}`}
                      >
                        {n.title}
                      </div>
                      <div className="text-[11px] text-[#9ca3af] truncate">{n.content}</div>
                    </div>
                    {!n.is_read && (
                      <button
                        className="text-[11px] text-[#4f46e5] hover:underline shrink-0"
                        onClick={async () => {
                          try {
                            await api(`/api/notification/${n.id}/read`, 'POST', {})
                            setNotis((prev) =>
                              prev.map((x) => (x.id === n.id ? { ...x, is_read: 1 } : x)),
                            )
                          } catch {
                            /* ignore */
                          }
                        }}
                      >
                        标已读
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>

        <div className="lg:col-span-3 rise rise-3">
          <Panel
            title="提成阶梯规则"
            actions={<span className="text-[11px] text-[#9ca3af]">达成率 ≥ 下限 → 对应比例</span>}
          >
            {!comm?.tiers?.length ? (
              <Empty text="暂无规则" />
            ) : (
              <ul className="space-y-2">
                {comm.tiers.map((t: any) => (
                  <li key={t.min_achv} className="flex items-center gap-2 text-[13px]">
                    <span className="w-28 text-[#6b7280]">
                      ≥ {(Number(t.min_achv) * 100).toFixed(0)}%
                    </span>
                    <input
                      className="input w-24 tnum"
                      defaultValue={(Number(t.rate) * 100).toFixed(2)}
                      onBlur={async (e) => {
                        const pct = Number(e.target.value)
                        if (!pct || pct < 0) return
                        try {
                          await api('/api/commission/rule', 'POST', {
                            min_achv: t.min_achv,
                            rate: pct / 100,
                            note: t.note,
                          })
                          const cm = await api<any>('/api/commission')
                          setComm(cm)
                          setMsg2(
                            `提成比例已改：≥${(Number(t.min_achv) * 100).toFixed(0)}% → ${pct}%`,
                          )
                        } catch (err: any) {
                          setMsg2(err.message)
                        }
                      }}
                    />
                    <span className="text-[#9ca3af]">% · {t.note}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel title="最近动态" actions={<Tag tone="mute">日志</Tag>}>
            {audit.length === 0 ? (
              <Empty text="暂无动态" />
            ) : (
              <ul className="divide-y divide-[#f3f4f6] -mx-[18px] -my-2">
                {audit.slice(0, 5).map((a, i) => (
                  <li key={a.id ?? i} className="flex items-start gap-3 px-[18px] py-3">
                    <span className="dot mt-1.5 bg-[#4f46e5]" />
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] text-[#111827]">{actionCn(a.action)}</div>
                      <div className="text-[11px] text-[#9ca3af] font-mono mt-0.5 truncate">
                        {a.target_id}
                      </div>
                    </div>
                    <div className="text-[12px] text-[#6b7280] text-right max-w-[40%] truncate">
                      {resultCn(a.action, a.after_val)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}
