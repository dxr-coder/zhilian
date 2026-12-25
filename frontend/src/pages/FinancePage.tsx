// 功能：财务与回款——点选应收后收款，金额可改
// 数据流向：GET receivable+summary；点行选中 → POST pay 该单
// 数据形状：{sale_order_no,customer,total_amt,paid_amt,status} → 收款后刷新列表
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { pct, receivableStatus, statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Stat, Tag, Toast } from '../components/ui'

export default function FinancePage() {
  const [list, setList] = useState<any[]>([])
  const [sum, setSum] = useState<any>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [payAmt, setPayAmt] = useState<string>('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const [l, s] = await Promise.all([
        api<any[]>('/api/finance/receivable'),
        api<any>('/api/finance/summary'),
      ])
      setList(l || [])
      setSum(s)
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const row = list.find((x) => x.sale_order_no === selected) || null
  const left = row ? Number(row.total_amt) - Number(row.paid_amt) : 0

  function selectRow(r: any) {
    if (r.status === 'PAID') {
      setSelected(null)
      setPayAmt('')
      setMsg({ ok: false, text: '该单已结清，无需收款' })
      return
    }
    setSelected(r.sale_order_no)
    const l = Number(r.total_amt) - Number(r.paid_amt)
    setPayAmt(String(l > 0 ? l : 0))
    setMsg(null)
  }

  async function pay() {
    if (!row) {
      setMsg({ ok: false, text: '请先在列表中点选一笔应收' })
      return
    }
    const amount = Number(payAmt)
    if (!amount || amount <= 0) {
      setMsg({ ok: false, text: '收款金额必须大于 0' })
      return
    }
    setBusy(true)
    try {
      await api(`/api/finance/receivable/${row.sale_order_no}/pay`, 'POST', {
        amount,
        method: 'TRANSFER',
      })
      setMsg({
        ok: true,
        text: `已对 ${row.sale_order_no}（${row.customer}）收款 ${amount} 元`,
      })
      setSelected(null)
      setPayAmt('')
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <PageHead title="财务应收" desc="点选待收单据，录入本次收款金额" />

      <div className="grid grid-cols-3 gap-4">
        <Stat label="应收合计" value={sum?.total_receivable ?? '—'} unit="元" hint="全部销售应收" />
        <Stat label="已收款" value={sum?.total_paid ?? '—'} unit="元" hint="累计回款" />
        <Stat label="回款率" value={pct(sum?.recovery_rate)} hint="已收 / 应收" accent />
      </div>

      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <Panel
        title="应收账款"
        actions={<span className="text-[12px] text-[#9ca3af]">点一行选中，再点下方收款</span>}
        bleed
      >
        <div className="max-h-[320px] overflow-y-auto">
          <table className="table">
            <thead>
              <tr>
                <th>销售单</th>
                <th>客户</th>
                <th className="text-right">金额</th>
                <th className="text-right">已收</th>
                <th className="text-right">待收</th>
                <th className="text-right">状态</th>
              </tr>
            </thead>
            <tbody>
              {list.map((r) => {
                const active = r.sale_order_no === selected
                const due = Number(r.total_amt) - Number(r.paid_amt)
                return (
                  <tr
                    key={r.sale_order_no}
                    onClick={() => selectRow(r)}
                    className={`row-click ${active ? 'row-active' : ''}`}
                  >
                    <td className="font-mono text-[12px] text-[#4b5563]">{r.sale_order_no}</td>
                    <td>{r.customer}</td>
                    <td className="text-right tnum">{r.total_amt}</td>
                    <td className="text-right tnum text-[#4b5563]">{r.paid_amt}</td>
                    <td className="text-right tnum">{Math.max(due, 0)}</td>
                    <td className="text-right">
                      <Tag tone={statusTone(r.status)}>{receivableStatus(r.status)}</Tag>
                    </td>
                  </tr>
                )
              })}
              {!list.length && (
                <tr>
                  <td colSpan={6}>
                    <Empty text="暂无应收" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="收款">
        {!row ? (
          <p className="text-[13px] text-[#9ca3af]">请先在上方列表点选一笔待收款</p>
        ) : (
          <div className="flex flex-wrap items-end gap-4">
            <div>
              <div className="text-[12px] text-[#9ca3af] mb-1">当前单据</div>
              <div className="text-[14px] font-medium text-[#111827]">
                {row.sale_order_no}
                <span className="text-[#9ca3af] font-normal ml-2">{row.customer}</span>
              </div>
            </div>
            <div>
              <div className="text-[12px] text-[#9ca3af] mb-1">待收金额</div>
              <div className="text-[14px] font-medium tnum text-[#111827]">{left} 元</div>
            </div>
            <div>
              <label className="label">本次收款</label>
              <input
                type="number"
                min={0.01}
                step={0.01}
                value={payAmt}
                onChange={(e) => setPayAmt(e.target.value)}
                className="field w-36 tnum"
              />
            </div>
            <button onClick={pay} disabled={busy} className="btn btn-primary">
              {busy ? '提交中…' : '确认收款'}
            </button>
          </div>
        )}
      </Panel>
    </div>
  )
}
