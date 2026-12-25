// 功能：供应商与资金——供应商合同/比价 · 应付付款/计划 · 授信逾期催收（批次①）
// 数据流向：GET /api/supplier · /contracts · /quotes · /api/payable(+plan/rebate) · /api/credit(+overdue)
//          POST /api/payable/{id}/pay · /api/credit · /api/ai/agent/{compare,payplan,collect}
// 数据形状：supplier {code,name,settlement_mode,credit_days} · payable {purchase_order_no,status,due_date}
//          overdue {sale_order_no,customer,days_overdue,left_amt}
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

type Tab = 'vendor' | 'payable' | 'credit'

// fixedTab：二级导航子页模式——固定显示某个 Tab 并隐藏 Tab 栏（供应资金拆三个子页）
export default function VendorPage({ fixedTab }: { fixedTab?: Tab } = {}) {
  const [tab, setTab] = useState<Tab>(fixedTab ?? 'vendor')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  // 供应商
  const [suppliers, setSuppliers] = useState<any[]>([])
  const [kw, setKw] = useState('')
  const [quotes, setQuotes] = useState<any[]>([])
  const [contracts, setContracts] = useState<any[]>([])
  const [compareAns, setCompareAns] = useState<any>(null)
  const [followMap, setFollowMap] = useState<Record<number, boolean>>({})
  const [feedList, setFeedList] = useState<any[]>([])

  // 应付
  const [payables, setPayables] = useState<any[]>([])
  const [plan, setPlan] = useState<any[]>([])
  const [rebates, setRebates] = useState<any[]>([])
  const [payPlanAns, setPayPlanAns] = useState<any>(null)
  const [paySel, setPaySel] = useState<any>(null)
  const [payAmt, setPayAmt] = useState('')

  // 信用催收
  const [credits, setCredits] = useState<any[]>([])
  const [overdue, setOverdue] = useState<any[]>([])
  const [collectAns, setCollectAns] = useState<any>(null)
  const [creditForm, setCreditForm] = useState({
    customer: '',
    credit_limit: '',
    payment_days: '30',
  })

  const loadVendor = useCallback(async () => {
    try {
      const [s, q, c] = await Promise.all([
        api<any[]>('/api/supplier'),
        api<any[]>('/api/supplier/quotes'),
        api<any[]>('/api/supplier/contracts'),
      ])
      setSuppliers(s || [])
      setQuotes(q || [])
      setContracts(c || [])
      // 关注状态
      const fm: Record<number, boolean> = {}
      for (const sup of s || []) {
        try {
          const f = await api<any>(`/api/supplier/${sup.id}/followed`)
          fm[sup.id] = !!f.following
        } catch {
          /* ignore */
        }
      }
      setFollowMap(fm)
      try {
        setFeedList((await api<any[]>('/api/feed?limit=15')) || [])
      } catch {
        setFeedList([])
      }
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  const loadPayable = useCallback(async () => {
    try {
      const [p, pl, rb] = await Promise.all([
        api<any[]>('/api/payable'),
        api<any[]>('/api/payable/plan?days=7'),
        api<any[]>('/api/payable/rebate'),
      ])
      setPayables(p || [])
      setPlan(pl || [])
      setRebates(rb || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  const loadCredit = useCallback(async () => {
    try {
      const [c, o] = await Promise.all([
        api<any[]>('/api/credit'),
        api<any[]>('/api/credit/overdue'),
      ])
      setCredits(c || [])
      setOverdue(o || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  useEffect(() => {
    if (tab === 'vendor') loadVendor()
    else if (tab === 'payable') loadPayable()
    else loadCredit()
  }, [tab, loadVendor, loadPayable, loadCredit])

  async function searchSupplier() {
    try {
      setSuppliers((await api<any[]>(`/api/supplier?kw=${encodeURIComponent(kw)}`)) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function toggleFollow(id: number) {
    try {
      const next = !followMap[id]
      await api(`/api/supplier/${id}/follow`, 'POST', { follow: next })
      setFollowMap({ ...followMap, [id]: next })
      setFeedList((await api<any[]>('/api/feed?limit=15')) || [])
      setMsg({ ok: true, text: next ? '已关注，到货会推送给你' : '已取消关注' })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function runCompare() {
    setBusy(true)
    setMsg(null)
    try {
      setCompareAns(await api<any>('/api/ai/agent/compare', 'POST', { sku: 'SKU-001', kw }))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  function selectPayable(r: any) {
    if (r.status === 'PAID') {
      setMsg({ ok: false, text: '该单已付清' })
      return
    }
    setPaySel(r)
    const left = Number(r.total_amt) - Number(r.paid_amt)
    setPayAmt(String(left > 0 ? left : 0))
  }

  async function payPayable() {
    if (!paySel) {
      setMsg({ ok: false, text: '先点选一笔应付' })
      return
    }
    const amount = Number(payAmt)
    if (!amount || amount <= 0) {
      setMsg({ ok: false, text: '付款金额必须大于 0' })
      return
    }
    setBusy(true)
    try {
      await api(`/api/payable/${paySel.id}/pay`, 'POST', { amount, method: 'TRANSFER' })
      setMsg({ ok: true, text: `已付 ${paySel.purchase_order_no}：${amount} 元` })
      setPaySel(null)
      setPayAmt('')
      loadPayable()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runPayplan() {
    setBusy(true)
    setMsg(null)
    try {
      setPayPlanAns(await api<any>('/api/ai/agent/payplan', 'POST', { days: 7 }))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runCollect() {
    setBusy(true)
    setMsg(null)
    try {
      setCollectAns(await api<any>('/api/ai/agent/collect', 'POST', {}))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function saveCredit() {
    if (!creditForm.customer.trim()) {
      setMsg({ ok: false, text: '客户名必填' })
      return
    }
    setBusy(true)
    try {
      await api('/api/credit', 'POST', {
        customer: creditForm.customer.trim(),
        credit_limit: Number(creditForm.credit_limit) || 0,
        payment_days: Number(creditForm.payment_days) || 30,
      })
      setMsg({ ok: true, text: `已授信 ${creditForm.customer}` })
      setCreditForm({ customer: '', credit_limit: '', payment_days: '30' })
      loadCredit()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  const TABS: { id: Tab; label: string }[] = [
    { id: 'vendor', label: '供应商·合同·比价' },
    { id: 'payable', label: '应付·付款计划' },
    { id: 'credit', label: '授信·逾期·催收' },
  ]

  return (
    <div className="space-y-5">
      <PageHead
        title={
          fixedTab ? (TABS.find((t) => t.id === fixedTab)?.label ?? '供应商与资金') : '供应商与资金'
        }
        desc={
          fixedTab
            ? '供应资金 · 二级子页'
            : '供应商合同比价 · 应付账期付款 · 赊销授信催收（AI Agent）'
        }
      />
      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <div className={`flex gap-2 ${fixedTab ? 'hidden' : ''}`}>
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

      {tab === 'vendor' && (
        <>
          <Panel
            title="供应商"
            actions={
              <div className="flex gap-2">
                <input
                  className="input w-40"
                  placeholder="名称/编码/联系人"
                  value={kw}
                  onChange={(e) => setKw(e.target.value)}
                />
                <button className="btn btn-ghost" onClick={searchSupplier}>
                  搜索
                </button>
                <button className="btn btn-ok" disabled={busy} onClick={runCompare}>
                  AI 比价（SKU-001）
                </button>
              </div>
            }
            bleed
          >
            {suppliers.length === 0 ? (
              <Empty text="暂无数据" />
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>编码</th>
                      <th>名称</th>
                      <th>联系人</th>
                      <th>结算</th>
                      <th>账期</th>
                      <th>关注</th>
                    </tr>
                  </thead>
                  <tbody>
                    {suppliers.map((s) => (
                      <tr key={s.id}>
                        <td>{s.code}</td>
                        <td>{s.name}</td>
                        <td>
                          {s.contact} {s.phone}
                        </td>
                        <td>
                          <Tag tone={s.settlement_mode === 'CONSIGN' ? 'warn' : 'ok'}>
                            {s.settlement_mode === 'CONSIGN' ? '代销' : '买断'}
                          </Tag>
                        </td>
                        <td>{s.credit_days} 天</td>
                        <td>
                          <button
                            className={`btn !py-0.5 !px-2 ${followMap[s.id] ? 'btn-ok' : 'btn-ghost'}`}
                            onClick={() => toggleFollow(s.id)}
                          >
                            {followMap[s.id] ? '已关注 ✓' : '+ 关注'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          {compareAns && (
            <Panel title={`AI 比价结果（${compareAns.tools_used?.join(' → ')}）`}>
              <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                {compareAns.answer}
              </div>
            </Panel>
          )}

          <Panel title="我的到货动态（Set 关注 + ZSet 收件箱）" className="mt-4">
            {feedList.length === 0 ? (
              <div className="text-[12px] text-[#9ca3af] px-1">
                关注供应商后，其入库到货会推送到这里
              </div>
            ) : (
              <ul className="space-y-1.5 max-h-[200px] overflow-y-auto">
                {feedList.map((f, i) => {
                  let ev: any = {}
                  try {
                    ev = JSON.parse(f.event)
                  } catch {
                    /* ignore */
                  }
                  return (
                    <li
                      key={i}
                      className="flex justify-between text-[13px] border-b border-[#f3f4f6] py-1.5"
                    >
                      <span>
                        <Tag tone="ok">到货</Tag> {ev.supplier} 入库{' '}
                        <span className="font-mono">{ev.po_no}</span>
                      </span>
                      <span className="text-[#9ca3af] text-[12px]">
                        {new Date(Number(f.score)).toLocaleString('zh-CN')}
                      </span>
                    </li>
                  )
                })}
              </ul>
            )}
          </Panel>

          <div className="grid grid-cols-2 gap-4">
            <Panel title="各供应商报价（SKU-001）" bleed>
              {quotes.length === 0 ? (
                <Empty text="暂无数据" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>供应商</th>
                        <th>单价</th>
                        <th>交期</th>
                      </tr>
                    </thead>
                    <tbody>
                      {quotes.map((q, i) => (
                        <tr key={i}>
                          <td>{q.supplier}</td>
                          <td className="font-medium">¥{Number(q.price).toFixed(2)}</td>
                          <td>{q.lead_days} 天</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <Panel title="合同条款" bleed>
              {contracts.length === 0 ? (
                <Empty text="暂无数据" />
              ) : (
                <div className="divide-y">
                  {contracts.map((c) => (
                    <div key={c.id} className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[13px] font-medium">{c.title}</span>
                        <Tag tone={c.contract_type === 'REBATE' ? 'warn' : 'ok'}>
                          {c.contract_type === 'REBATE' ? '返利' : '采购'}
                        </Tag>
                        <span className="text-[12px] text-[#9ca3af]">{c.contract_no}</span>
                      </div>
                      <div className="text-[12px] text-[#6b7280] mt-1 line-clamp-2">{c.terms}</div>
                      {c.rebate_clause && (
                        <div className="text-[12px] text-[#4f46e5] mt-1">
                          返点：{c.rebate_clause}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </>
      )}

      {tab === 'payable' && (
        <>
          <div className="grid grid-cols-3 gap-4">
            <Panel
              title="7 天内到期/逾期"
              actions={<span className="text-[12px] text-[#9ca3af]">付款计划</span>}
              bleed
            >
              {plan.length === 0 ? (
                <Empty text="近期无到期应付" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>采购单</th>
                        <th>供应商</th>
                        <th>未付</th>
                        <th>到期</th>
                      </tr>
                    </thead>
                    <tbody>
                      {plan.map((p) => (
                        <tr key={p.purchase_order_no}>
                          <td>{p.purchase_order_no}</td>
                          <td>{p.supplier}</td>
                          <td>¥{Number(p.left_amt).toFixed(0)}</td>
                          <td>
                            <Tag tone={Number(p.days_to_due) < 0 ? 'bad' : 'warn'}>
                              {Number(p.days_to_due) < 0
                                ? `逾期${-Number(p.days_to_due)}天`
                                : `${p.due_date}`}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <Panel title="返利记录" bleed>
              {rebates.length === 0 ? (
                <Empty text="暂无数据" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>供应商</th>
                        <th>期间</th>
                        <th>预计/已返</th>
                        <th>状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rebates.map((r) => (
                        <tr key={r.id}>
                          <td>{r.supplier}</td>
                          <td>{r.period}</td>
                          <td>
                            ¥{Number(r.expected_amt).toFixed(0)} / ¥
                            {Number(r.received_amt).toFixed(0)}
                          </td>
                          <td>
                            <Tag tone={r.status === 'RECEIVED' ? 'ok' : 'warn'}>
                              {r.status === 'RECEIVED' ? '已返' : '待返'}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
            <Panel
              title="AI 付款计划"
              actions={
                <button className="btn btn-ok" disabled={busy} onClick={runPayplan}>
                  生成计划
                </button>
              }
            >
              {payPlanAns ? (
                <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                  {payPlanAns.answer}
                </div>
              ) : (
                <Empty text="点「生成计划」让 Agent 排出本周付款顺序" />
              )}
            </Panel>
          </div>

          <Panel
            title="应付账单"
            actions={<span className="text-[12px] text-[#9ca3af]">点选未付清单付款</span>}
            bleed
          >
            {payables.length === 0 ? (
              <Empty text="暂无数据" />
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>采购单</th>
                      <th>供应商</th>
                      <th>总额</th>
                      <th>已付</th>
                      <th>状态</th>
                      <th>到期日</th>
                    </tr>
                  </thead>
                  <tbody>
                    {payables.map((p) => (
                      <tr
                        key={p.id}
                        className={`cursor-pointer ${paySel?.id === p.id ? 'bg-[#eef2ff]' : ''}`}
                        onClick={() => selectPayable(p)}
                      >
                        <td>{p.purchase_order_no}</td>
                        <td>{p.supplier}</td>
                        <td>¥{Number(p.total_amt).toFixed(2)}</td>
                        <td>¥{Number(p.paid_amt).toFixed(2)}</td>
                        <td>
                          <Tag tone={statusTone(p.status)}>
                            {p.status === 'OPEN'
                              ? '待付'
                              : p.status === 'PARTIAL'
                                ? '部分'
                                : '已付'}
                          </Tag>
                        </td>
                        <td>{p.due_date}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {paySel && (
              <div className="flex items-center gap-3 px-4 py-3 border-t bg-[#f9fafb]">
                <span className="text-[13px]">
                  为 <b>{paySel.purchase_order_no}</b> 付款
                </span>
                <input
                  className="input w-32"
                  value={payAmt}
                  onChange={(e) => setPayAmt(e.target.value)}
                />
                <button className="btn btn-ok" disabled={busy} onClick={payPayable}>
                  确认付款
                </button>
              </div>
            )}
          </Panel>
        </>
      )}

      {tab === 'credit' && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <Panel
              title="客户授信"
              actions={
                <div className="flex gap-2">
                  <input
                    className="input w-36"
                    placeholder="客户名"
                    value={creditForm.customer}
                    onChange={(e) => setCreditForm({ ...creditForm, customer: e.target.value })}
                  />
                  <input
                    className="input w-28"
                    placeholder="额度"
                    value={creditForm.credit_limit}
                    onChange={(e) => setCreditForm({ ...creditForm, credit_limit: e.target.value })}
                  />
                  <input
                    className="input w-24"
                    placeholder="账期天"
                    value={creditForm.payment_days}
                    onChange={(e) => setCreditForm({ ...creditForm, payment_days: e.target.value })}
                  />
                  <button className="btn btn-ok" disabled={busy} onClick={saveCredit}>
                    授信
                  </button>
                </div>
              }
              bleed
            >
              {credits.length === 0 ? (
                <Empty text="暂无数据" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>客户</th>
                        <th>额度</th>
                        <th>已占用</th>
                        <th>可用</th>
                        <th>账期</th>
                      </tr>
                    </thead>
                    <tbody>
                      {credits.map((c) => (
                        <tr key={c.id}>
                          <td>{c.customer}</td>
                          <td>¥{Number(c.credit_limit).toFixed(0)}</td>
                          <td>¥{Number(c.used_amt).toFixed(0)}</td>
                          <td>
                            <span className={Number(c.available) < 0 ? 'text-red-600' : ''}>
                              ¥{Number(c.available).toFixed(0)}
                            </span>
                          </td>
                          <td>{c.payment_days} 天</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <Panel
              title="AI 催收建议"
              actions={
                <button className="btn btn-ok" disabled={busy} onClick={runCollect}>
                  生成催收
                </button>
              }
            >
              {collectAns ? (
                <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                  {collectAns.answer}
                </div>
              ) : (
                <Empty text="点「生成催收」让 Agent 按逾期天数排出催收名单" />
              )}
            </Panel>
          </div>

          <Panel title="逾期应收（催收清单）" bleed>
            {overdue.length === 0 ? (
              <Empty text="没有逾期应收，回款健康" />
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>销售单</th>
                      <th>客户</th>
                      <th>欠款</th>
                      <th>到期日</th>
                      <th>逾期</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overdue.map((o) => (
                      <tr key={o.sale_order_no}>
                        <td>{o.sale_order_no}</td>
                        <td>{o.customer}</td>
                        <td>¥{Number(o.left_amt).toFixed(2)}</td>
                        <td>{o.due_date}</td>
                        <td>
                          <Tag tone="bad">{o.days_overdue} 天</Tag>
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
    </div>
  )
}
