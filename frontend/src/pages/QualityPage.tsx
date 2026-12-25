// 功能：质控——保修工单（SN/状态机/在保Agent） + 库存盘点（快照/实盘/差异调账）
// 数据流向：GET/POST /api/warranty · /{no}/transition · /check；GET/POST /api/stocktake · /item · /confirm
//          AI: POST /api/ai/agent/warranty
// 数据形状：ticket {ticket_no,serial_no,status} · stocktake item {sku,system_qty,actual_qty,diff}
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

type Tab = 'warranty' | 'stocktake'

const WT_CN: Record<string, string> = {
  OPEN: '新建',
  PROCESSING: '处理中',
  RESOLVED: '已解决',
  CLOSED: '已关闭',
  CANCELLED: '已取消',
  DRAFT: '盘点中',
  CONFIRMED: '已确认',
}

// fixedTab：二级导航子页模式——保修工单 / 库存盘点 各自成页（原页内 Tab）
export default function QualityPage({ fixedTab }: { fixedTab?: Tab } = {}) {
  const [tab, setTab] = useState<Tab>(fixedTab ?? 'warranty')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  // 保修
  const [tickets, setTickets] = useState<any[]>([])
  const [kw, setKw] = useState('')
  const [form, setForm] = useState({ serial_no: '', customer: '', purchase_date: '', issue: '' })
  const [checkSerial, setCheckSerial] = useState('')
  const [warrantyAns, setWarrantyAns] = useState<any>(null)

  // 盘点
  const [takes, setTakes] = useState<any[]>([])
  const [detail, setDetail] = useState<any>(null)

  const loadWarranty = useCallback(async () => {
    try {
      setTickets((await api<any[]>('/api/warranty')) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  const loadStocktake = useCallback(async () => {
    try {
      setTakes((await api<any[]>('/api/stocktake')) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  useEffect(() => {
    if (tab === 'warranty') loadWarranty()
    else loadStocktake()
  }, [tab, loadWarranty, loadStocktake])

  async function searchKw() {
    try {
      setTickets((await api<any[]>(`/api/warranty?kw=${encodeURIComponent(kw)}`)) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function createTicket() {
    if (!form.serial_no || !form.issue) {
      setMsg({ ok: false, text: '序列号和问题描述必填' })
      return
    }
    setBusy(true)
    try {
      const r = await api<any>('/api/warranty', 'POST', form)
      setMsg({ ok: true, text: `已建工单 ${r.ticket_no}` })
      setForm({ serial_no: '', customer: '', purchase_date: '', issue: '' })
      loadWarranty()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function transition(ticketNo: string, to: string) {
    setBusy(true)
    try {
      await api(`/api/warranty/${ticketNo}/transition`, 'POST', { to })
      setMsg({ ok: true, text: `${ticketNo} → ${WT_CN[to] || to}` })
      loadWarranty()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runWarrantyAgent() {
    if (!checkSerial) {
      setMsg({ ok: false, text: '输入要查的序列号' })
      return
    }
    setBusy(true)
    try {
      setWarrantyAns(await api<any>('/api/ai/agent/warranty', 'POST', { serial_no: checkSerial }))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function openDetail(no: string) {
    try {
      setDetail(await api<any>(`/api/stocktake/${no}`))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function createStocktake() {
    setBusy(true)
    try {
      const r = await api<any>('/api/stocktake', 'POST', { warehouse: 'MAIN' })
      setMsg({ ok: true, text: `已建盘点单 ${r.stocktake_no}（${r.line_count} 行）` })
      loadStocktake()
      openDetail(r.stocktake_no)
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function setActual(productId: number, value: string) {
    if (!detail) return
    try {
      await api(`/api/stocktake/${detail.stocktake_no}/item`, 'POST', {
        product_id: productId,
        actual_qty: Number(value),
      })
      openDetail(detail.stocktake_no)
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function confirmStocktake() {
    if (!detail) return
    setBusy(true)
    try {
      const r = await api<any>(`/api/stocktake/${detail.stocktake_no}/confirm`, 'POST', {})
      setMsg({ ok: true, text: `盘点已确认，调账 ${r.adjusted_lines} 行` })
      setDetail(null)
      loadStocktake()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  const TABS: { id: Tab; label: string }[] = [
    { id: 'warranty', label: '保修工单' },
    { id: 'stocktake', label: '库存盘点' },
  ]

  return (
    <div className="space-y-5">
      <PageHead
        title={fixedTab ? (TABS.find((t) => t.id === fixedTab)?.label ?? '质控') : '质控'}
        desc={fixedTab ? '质控盘点 · 二级子页' : '序列号保修工单与在保判断 · 库存盘点差异调账'}
      />
      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <div className="flex gap-2 hidden">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`btn ${tab === t.id ? 'btn-primary' : 'btn-ghost'}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'warranty' && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <Panel
              title="新建工单"
              actions={
                <div className="flex gap-2">
                  <input
                    className="input w-44"
                    placeholder="序列号查在保"
                    value={checkSerial}
                    onChange={(e) => setCheckSerial(e.target.value)}
                  />
                  <button className="btn btn-ok" disabled={busy} onClick={runWarrantyAgent}>
                    AI 在保判断
                  </button>
                </div>
              }
            >
              <div className="grid grid-cols-2 gap-2">
                <input
                  className="input"
                  placeholder="序列号（必填）"
                  value={form.serial_no}
                  onChange={(e) => setForm({ ...form, serial_no: e.target.value })}
                />
                <input
                  className="input"
                  placeholder="客户"
                  value={form.customer}
                  onChange={(e) => setForm({ ...form, customer: e.target.value })}
                />
                <input
                  className="input"
                  type="date"
                  value={form.purchase_date}
                  onChange={(e) => setForm({ ...form, purchase_date: e.target.value })}
                />
                <input
                  className="input"
                  placeholder="问题描述（必填）"
                  value={form.issue}
                  onChange={(e) => setForm({ ...form, issue: e.target.value })}
                />
              </div>
              <div className="mt-3 flex justify-end">
                <button className="btn btn-ok" disabled={busy} onClick={createTicket}>
                  建单
                </button>
              </div>
            </Panel>

            <Panel title="AI 在保判断">
              {warrantyAns ? (
                <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                  {warrantyAns.answer}
                  <div className="mt-2 text-[12px] text-[#9ca3af]">
                    工具链：{warrantyAns.tools_used?.join(' → ')}
                  </div>
                </div>
              ) : (
                <Empty text="输入序列号，点「AI 在保判断」" />
              )}
            </Panel>
          </div>

          <Panel
            title="工单列表"
            actions={
              <div className="flex gap-2">
                <input
                  className="input w-40"
                  placeholder="序列号/客户/单号"
                  value={kw}
                  onChange={(e) => setKw(e.target.value)}
                />
                <button className="btn btn-ghost" onClick={searchKw}>
                  搜索
                </button>
              </div>
            }
            bleed
          >
            {tickets.length === 0 ? (
              <Empty text="暂无数据" />
            ) : (
              <div className="max-h-[280px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>工单</th>
                      <th>序列号</th>
                      <th>商品</th>
                      <th>客户</th>
                      <th>问题</th>
                      <th>状态</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tickets.map((t) => (
                      <tr key={t.ticket_no}>
                        <td>{t.ticket_no}</td>
                        <td>{t.serial_no}</td>
                        <td>
                          {t.sku} {t.product_name}
                        </td>
                        <td>{t.customer || '—'}</td>
                        <td className="max-w-[200px] truncate">{t.issue}</td>
                        <td>
                          <Tag tone={statusTone(t.status)}>{WT_CN[t.status] || t.status}</Tag>
                        </td>
                        <td>
                          <div className="flex gap-1">
                            {t.status === 'OPEN' && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2"
                                disabled={busy}
                                onClick={() => transition(t.ticket_no, 'PROCESSING')}
                              >
                                接单
                              </button>
                            )}
                            {t.status === 'PROCESSING' && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2"
                                disabled={busy}
                                onClick={() => transition(t.ticket_no, 'RESOLVED')}
                              >
                                修好
                              </button>
                            )}
                            {t.status === 'RESOLVED' && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2"
                                disabled={busy}
                                onClick={() => transition(t.ticket_no, 'CLOSED')}
                              >
                                关闭
                              </button>
                            )}
                            {(t.status === 'OPEN' || t.status === 'PROCESSING') && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2 text-red-600"
                                disabled={busy}
                                onClick={() => transition(t.ticket_no, 'CANCELLED')}
                              >
                                取消
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}

      {tab === 'stocktake' && (
        <>
          <Panel
            title="盘点单"
            actions={
              <button className="btn btn-ok" disabled={busy} onClick={createStocktake}>
                新建盘点（MAIN 仓快照）
              </button>
            }
            bleed
          >
            {takes.length === 0 ? (
              <Empty text="还没有盘点单，点右上新建" />
            ) : (
              <div className="max-h-[280px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>单号</th>
                      <th>状态</th>
                      <th>仓库</th>
                      <th>创建人</th>
                      <th>时间</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {takes.map((t) => (
                      <tr
                        key={t.stocktake_no}
                        className={`cursor-pointer ${detail?.stocktake_no === t.stocktake_no ? 'bg-[#eef2ff]' : ''}`}
                        onClick={() => openDetail(t.stocktake_no)}
                      >
                        <td>{t.stocktake_no}</td>
                        <td>
                          <Tag tone={statusTone(t.status)}>{WT_CN[t.status] || t.status}</Tag>
                        </td>
                        <td>{t.warehouse}</td>
                        <td>{t.created_by}</td>
                        <td>{String(t.created_at).slice(0, 19)}</td>
                        <td className="text-[12px] text-[#4f46e5]">查看</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          {detail && (
            <Panel
              title={`盘点明细 · ${detail.stocktake_no}`}
              actions={
                detail.status === 'DRAFT' ? (
                  <button className="btn btn-ok" disabled={busy} onClick={confirmStocktake}>
                    确认盘点（差异调账）
                  </button>
                ) : (
                  <span className="text-[12px] text-[#9ca3af]">已结束</span>
                )
              }
              bleed
            >
              <div className="max-h-[280px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>SKU</th>
                      <th>商品</th>
                      <th>账面</th>
                      <th>实盘</th>
                      <th>差异</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(detail.items || []).map((it: any) => (
                      <tr key={it.id}>
                        <td>{it.sku}</td>
                        <td>{it.name}</td>
                        <td>{it.system_qty}</td>
                        <td>
                          {detail.status === 'DRAFT' ? (
                            <input
                              className="input w-24"
                              defaultValue={it.actual_qty ?? ''}
                              placeholder="实盘数"
                              onBlur={(e) =>
                                e.target.value && setActual(it.product_id ?? it.id, e.target.value)
                              }
                            />
                          ) : (
                            (it.actual_qty ?? '—')
                          )}
                        </td>
                        <td>
                          {it.actual_qty == null ? (
                            '—'
                          ) : (
                            <Tag tone={it.diff === 0 ? 'ok' : it.diff < 0 ? 'bad' : 'warn'}>
                              {it.diff > 0 ? `+${it.diff}` : it.diff}
                            </Tag>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}
        </>
      )}
    </div>
  )
}
