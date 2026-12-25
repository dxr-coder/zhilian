// 功能：总账与发票——试算平衡、分录、开票
// 数据流向：GET /api/gl/* · GET/POST /api/invoice
// 数据形状：{code,name,total_dr,total_cr,balance}；{voucher_no,account_code,debit,credit}
import { useCallback, useEffect, useState } from 'react'
import { api, getSession } from '../lib/api'
import { invoiceStatus, statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

export default function LedgerPage() {
  const [balance, setBalance] = useState<any[]>([])
  const [entries, setEntries] = useState<any[]>([])
  const [invoices, setInvoices] = useState<any[]>([])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [period, setPeriod] = useState<any>(null)
  const isAdmin = getSession()?.role === 'ADMIN'

  async function loadPeriod() {
    try {
      setPeriod(await api<any>('/api/gl/period'))
    } catch {
      /* 面板降级隐藏 */
    }
  }

  async function togglePeriod(lock: boolean) {
    if (!period?.period) return
    try {
      const r = await api<any>(
        `/api/gl/period/${period.period}/${lock ? 'lock' : 'unlock'}`,
        'POST',
      )
      setPeriod(r)
      setMsg({ ok: true, text: lock ? `期间 ${r.period} 已结账` : `期间 ${r.period} 已反结账` })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  const load = useCallback(async () => {
    try {
      const [b, e, inv] = await Promise.all([
        api<any[]>('/api/gl/trial-balance'),
        api<any[]>('/api/gl/entries?limit=15'),
        api<any[]>('/api/invoice'),
      ])
      setBalance(b || [])
      setEntries(e || [])
      setInvoices(inv || [])
    } catch (err: any) {
      setMsg({ ok: false, text: err.message })
    }
  }, [])

  useEffect(() => {
    load()
    loadPeriod()
  }, [load])

  const [vForm, setVForm] = useState({
    remark: '',
    refType: 'MANUAL',
    drCode: '6401',
    drAmt: '',
    crCode: '2202',
    crAmt: '',
  })

  async function postVoucher() {
    const dr = Number(vForm.drAmt)
    const cr = Number(vForm.crAmt)
    if (!dr || !cr) {
      setMsg({ ok: false, text: '借贷金额必须 > 0' })
      return
    }
    if (dr !== cr) {
      setMsg({ ok: false, text: `借贷不平：借 ${dr} ≠ 贷 ${cr}` })
      return
    }
    if (vForm.drCode === vForm.crCode) {
      setMsg({ ok: false, text: '借贷不能是同一科目' })
      return
    }
    setBusy(true)
    try {
      const r = await api<any>('/api/gl/voucher', 'POST', {
        refType: vForm.refType || 'MANUAL',
        refId: 'MANUAL',
        remark: vForm.remark || '手工凭证',
        lines: [
          { code: vForm.drCode, debit: dr, credit: 0 },
          { code: vForm.crCode, debit: 0, credit: cr },
        ],
      })
      setMsg({ ok: true, text: `凭证 ${r.voucherNo || r.voucher_no || ''} 已过账` })
      setVForm({ ...vForm, remark: '', drAmt: '', crAmt: '' })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function issueInvoice() {
    setBusy(true)
    setMsg(null)
    try {
      const sales = await api<any[]>('/api/sale')
      const target = (sales || []).find(
        (s: any) => s.status === 'SHIPPED' || s.status === 'COMPLETED',
      )
      if (!target) {
        setMsg({ ok: false, text: '没有可开票的已出库销售单' })
        return
      }
      const r = await api<any>('/api/invoice/issue', 'POST', { saleOrderNo: target.order_no })
      setMsg({ ok: true, text: `已开票 ${r.invoice_no} · ${target.order_no}` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function voidInv(no: string) {
    if (!window.confirm(`作废发票 ${no}？作废后不可恢复`)) return
    try {
      await api(`/api/invoice/${no}/void`, 'POST', {})
      setMsg({ ok: true, text: `发票 ${no} 已作废` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }
  return (
    <div className="space-y-5">
      <PageHead
        title="总账发票"
        desc="试算平衡、最近凭证与销售开票"
        actions={
          <button onClick={issueInvoice} disabled={busy} className="btn btn-primary btn-sm">
            {busy ? '开票中…' : '对已出库单开票'}
          </button>
        }
      />

      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <div className="grid lg:grid-cols-2 gap-4">
        <Panel
          title="试算平衡"
          actions={<span className="text-[12px] text-[#9ca3af]">借方合计 = 贷方合计时账平</span>}
          bleed
        >
          <div className="max-h-[300px] overflow-y-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>科目</th>
                  <th>名称</th>
                  <th className="text-right">借方</th>
                  <th className="text-right">贷方</th>
                  <th className="text-right">余额</th>
                </tr>
              </thead>
              <tbody>
                {balance.map((a) => (
                  <tr key={a.code}>
                    <td className="font-mono text-[12px]">{a.code}</td>
                    <td>{a.name}</td>
                    <td className="text-right tnum">{a.total_dr}</td>
                    <td className="text-right tnum">{a.total_cr}</td>
                    <td className="text-right tnum font-medium">{a.balance}</td>
                  </tr>
                ))}
                {!balance.length && (
                  <tr>
                    <td colSpan={5}>
                      <Empty text="暂无科目数据" />
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Panel>

        {period && (
          <Panel
            title="会计期间结账（D3）"
            actions={<span className="text-[11px] text-[#9ca3af]">结账后禁止入账，反结账留痕</span>}
          >
            <div className="flex items-center gap-4">
              <div>
                <div className="text-[13px] text-[#6b7280]">
                  当前期间 <span className="font-mono font-medium">{period.period}</span>
                </div>
                <div className="mt-1">
                  {period.locked ? (
                    <Tag tone="mute">
                      已结账 · {period.locked_by || '-'}{' '}
                      {String(period.locked_at || '').slice(0, 16)}
                    </Tag>
                  ) : (
                    <Tag tone="ok">未结账</Tag>
                  )}
                </div>
              </div>
              {isAdmin && (
                <div className="flex gap-2 ml-auto">
                  {period.locked ? (
                    <button className="btn btn-ghost" onClick={() => togglePeriod(false)}>
                      反结账
                    </button>
                  ) : (
                    <button className="btn btn-ok" onClick={() => togglePeriod(true)}>
                      结账
                    </button>
                  )}
                </div>
              )}
            </div>
          </Panel>
        )}
      </div>

      <Panel
        title="手工凭证（借贷必平）"
        actions={<span className="text-[11px] text-[#9ca3af]">POST /api/gl/voucher 真录入</span>}
      >
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="label">摘要</label>
            <input
              className="field"
              value={vForm.remark}
              onChange={(e) => setVForm({ ...vForm, remark: e.target.value })}
              placeholder="如：计提12月运费"
            />
          </div>
          <div>
            <label className="label">业务类型</label>
            <input
              className="field"
              value={vForm.refType}
              onChange={(e) => setVForm({ ...vForm, refType: e.target.value })}
            />
          </div>
          <div>
            <label className="label">借方科目代码</label>
            <input
              className="field font-mono"
              value={vForm.drCode}
              onChange={(e) => setVForm({ ...vForm, drCode: e.target.value })}
              placeholder="如 6401"
            />
          </div>
          <div>
            <label className="label">借方金额</label>
            <input
              className="field tnum"
              type="number"
              value={vForm.drAmt}
              onChange={(e) => setVForm({ ...vForm, drAmt: e.target.value })}
            />
          </div>
          <div>
            <label className="label">贷方科目代码</label>
            <input
              className="field font-mono"
              value={vForm.crCode}
              onChange={(e) => setVForm({ ...vForm, crCode: e.target.value })}
              placeholder="如 2202"
            />
          </div>
          <div>
            <label className="label">贷方金额</label>
            <input
              className="field tnum"
              type="number"
              value={vForm.crAmt}
              onChange={(e) => setVForm({ ...vForm, crAmt: e.target.value })}
            />
          </div>
        </div>
        <div className="mt-3 flex items-center gap-3">
          <button className="btn btn-ok" disabled={busy} onClick={postVoucher}>
            过账凭证
          </button>
          <span className="text-[12px] text-[#9ca3af]">
            借方合计必须 = 贷方合计，否则拒绝（与自动凭证同表同规则）
          </span>
        </div>
      </Panel>

      <div className="grid lg:grid-cols-2 gap-4">
        <Panel title="最近凭证" bleed>
          <div className="max-h-[300px] overflow-y-auto">
            <table className="table">
              <tbody>
                {entries.slice(0, 10).map((e, i) => (
                  <tr key={i}>
                    <td className="font-mono text-[11px] text-[#4b5563]">{e.voucher_no}</td>
                    <td>{e.account_code}</td>
                    <td className="text-right tnum">{Number(e.debit) > 0 ? e.debit : '—'}</td>
                    <td className="text-right tnum">{Number(e.credit) > 0 ? e.credit : '—'}</td>
                  </tr>
                ))}
                {!entries.length && (
                  <tr>
                    <td colSpan={4}>
                      <Empty text="暂无凭证（出库/收款后自动生成）" />
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="销售发票" bleed>
          <div className="max-h-[300px] overflow-y-auto">
            <table className="table">
              <tbody>
                {invoices.slice(0, 8).map((inv) => (
                  <tr key={inv.invoice_no}>
                    <td className="font-mono text-[11px] text-[#4b5563]">{inv.invoice_no}</td>
                    <td>{inv.sale_order_no}</td>
                    <td className="text-right tnum">{inv.total_amt}</td>
                    <td className="text-right">
                      {inv.status === 'ISSUED' && (
                        <button
                          onClick={() => voidInv(inv.invoice_no)}
                          className="text-[12px] text-[#dc2626] hover:underline mr-2"
                        >
                          作废
                        </button>
                      )}
                      <Tag tone={statusTone(inv.status)}>{invoiceStatus(inv.status)}</Tag>
                    </td>
                  </tr>
                ))}
                {!invoices.length && (
                  <tr>
                    <td colSpan={4}>
                      <Empty text="暂无发票" />
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  )
}
