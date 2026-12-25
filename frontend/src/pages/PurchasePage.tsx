// 功能：采购与审批——创建、AI 风险提示、审批、下单
// 数据流向：POST purchase；选草稿 GET …/risk；approve/transition 到下单/收货/入库
// 数据形状：{order_no,supplier,total_amt,status}；risk {level,summary,recommendation_cn,source,agent{plan,tools_used,steps}}
import { useCallback, useEffect, useState } from 'react'
import { api, getSession } from '../lib/api'
import { purchaseStatus, statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

// section：二级导航子页——'create'=采购开单（表单+OCR+阈值） / 'orders'=单据与审批（列表+风险+推进）
export default function PurchasePage({ section }: { section?: 'create' | 'orders' } = {}) {
  const sec = section ?? 'create'
  const [amt, setAmt] = useState(18000)
  const [supplier, setSupplier] = useState('美的集团')
  // 真实商品/单价（原实现硬编码 productId:1 price:180——走查发现的半拉子，已改为可选商品）
  const [products, setProducts] = useState<any[]>([])
  const [pid, setPid] = useState<number>(0)
  const [price, setPrice] = useState(180)
  const [po, setPo] = useState<string | null>(null)
  const [selectedPo, setSelectedPo] = useState<string | null>(null)
  const [risk, setRisk] = useState<any>(null)
  const [cfgThreshold, setCfgThreshold] = useState('5000')
  const [cfgEnabled, setCfgEnabled] = useState(true)
  const [riskLoading, setRiskLoading] = useState(false)
  const [riskErr, setRiskErr] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const role = getSession()?.role
  const [list, setList] = useState<any[]>([])
  const [ocrBusy, setOcrBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setList((await api<any[]>('/api/purchase')) || [])
    } catch {
      /* ignore */
    }
    try {
      const ps = (await api<any[]>('/api/product')) || []
      setProducts(ps)
      setPid((cur) => (cur === 0 && ps.length > 0 ? ps[0].id : cur))
      setPrice((cur) => {
        if (cur !== 180) return cur
        const first = ps[0]
        return first ? Number(first.unit_price) || 180 : 180
      })
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (!selectedPo) {
      setRisk(null)
      setRiskErr('')
      return
    }
    const row = list.find((x) => x.order_no === selectedPo)
    if (!row || row.status !== 'DRAFT') {
      setRisk(null)
      setRiskErr('')
      return
    }
    let dead = false
    setRiskLoading(true)
    setRisk(null)
    api<any>(`/api/approval/PURCHASE/${selectedPo}/risk`)
      .then((r) => {
        if (!dead) setRisk(r)
      })
      .catch((e: any) => {
        if (!dead) {
          setRisk(null)
          setRiskErr(e.message || '风险评估失败')
        }
      })
      .finally(() => {
        if (!dead) setRiskLoading(false)
      })
    return () => {
      dead = true
    }
  }, [selectedPo, list])

  async function createPo() {
    setBusy(true)
    setMsg(null)
    try {
      if (!supplier.trim()) {
        setMsg({ ok: false, text: '请填写供应商' })
        return
      }
      if (!pid) {
        setMsg({ ok: false, text: '商品未加载完成，请稍候重试' })
        return
      }
      // 数量 = 预计金额 ÷ 单价（单价可改，商品可选——不再硬编码）
      const unit = price > 0 ? price : 1
      const qty = Math.max(1, Math.round(amt / unit))
      const r = await api<any>('/api/purchase', 'POST', {
        supplier: supplier.trim(),
        items: [{ productId: pid, qty, price: unit }],
      })
      setPo(r.orderNo)
      setSelectedPo(r.orderNo)
      setMsg({
        ok: true,
        text: r.needApproval
          ? `采购单 ${r.orderNo} 已创建，需审批后才能下单`
          : `采购单 ${r.orderNo} 已创建，可直接下单`,
      })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function approve() {
    const target = selectedPo || po
    if (!target) return
    if (risk?.level === 'high') {
      const ok = window.confirm(
        'AI 风险为「高」：' + (risk.recommendation_cn || '建议谨慎') + '\n仍要审批通过吗？',
      )
      if (!ok) return
    }
    setBusy(true)
    try {
      await api(`/api/approval/PURCHASE/${target}/approve`, 'POST', { comment: '同意' })
      setMsg({ ok: true, text: `已审批 ${target}` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  /** 发票图片 → 字段 → 预填供应商/金额 */
  async function onOcrFile(file: File | null) {
    if (!file) return
    setOcrBusy(true)
    setMsg(null)
    try {
      const b64 = await new Promise<string>((resolve, reject) => {
        const fr = new FileReader()
        fr.onload = () => resolve(String(fr.result || ''))
        fr.onerror = () => reject(new Error('读取图片失败'))
        fr.readAsDataURL(file)
      })
      const r = await api<any>('/api/ai/ocr/image', 'POST', { image_base64: b64 })
      if (r?.fields?.supplier) setSupplier(String(r.fields.supplier))
      if (r?.fields?.amount) {
        const n = Number(String(r.fields.amount).replace(/,/g, ''))
        if (Number.isFinite(n) && n > 0) setAmt(n)
      }
      if (r?.ok) {
        setMsg({ ok: true, text: '已识别并填入供应商/金额，可直接创建采购单' })
      } else {
        setMsg({ ok: false, text: r?.error || '未识别到完整字段，可手动填写' })
      }
    } catch (e: any) {
      setMsg({ ok: false, text: e.message || '识别失败' })
    } finally {
      setOcrBusy(false)
    }
  }

  async function order() {
    const target = selectedPo || po
    if (!target) return
    setBusy(true)
    try {
      await api(`/api/purchase/${target}/transition`, 'POST', { to: 'ORDERED' })
      setMsg({ ok: true, text: `${target} 已下单` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  /** 采购推进：下单后收货/入库（业务闭环） */
  async function go(orderNo: string, to: string) {
    setBusy(true)
    try {
      await api(`/api/purchase/${orderNo}/transition`, 'POST', { to })
      const label =
        to === 'PARTIAL_RECEIVED'
          ? '部分到货'
          : to === 'RECEIVED'
            ? '收货（已加库存）'
            : to === 'STOCKED'
              ? '已入库'
              : to
      setMsg({ ok: true, text: `${orderNo} → ${label}` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  /** 表内可用的下一步（对齐后端白名单） */
  function nextOps(s: string): { to: string; label: string }[] {
    if (s === 'ORDERED')
      return [
        { to: 'PARTIAL_RECEIVED', label: '部分到货' },
        { to: 'RECEIVED', label: '收货入库' },
      ]
    if (s === 'PARTIAL_RECEIVED') return [{ to: 'RECEIVED', label: '收货入库' }]
    if (s === 'RECEIVED') return [{ to: 'STOCKED', label: '上架完成' }]
    if (s === 'STOCKED') return [{ to: 'RETURNED', label: '采购退货' }]
    return []
  }

  const target = selectedPo || po

  async function loadThreshold() {
    try {
      const list = await api<any[]>('/api/approval/config')
      const pur = (list || []).find((c) => c.biz_type === 'PURCHASE')
      if (pur) {
        setCfgThreshold(String(pur.threshold_amt))
        setCfgEnabled(!!Number(pur.enabled))
      }
    } catch {
      /* ignore */
    }
  }

  useEffect(() => {
    loadThreshold()
  }, [])

  async function saveThreshold() {
    setBusy(true)
    try {
      await api('/api/approval/config/PURCHASE', 'PUT', {
        threshold: Number(cfgThreshold),
        enabled: cfgEnabled,
      })
      setMsg({
        ok: true,
        text: `审批阈值已更新：>${cfgThreshold} 元${cfgEnabled ? ' 需审批' : ' 免审批'}`,
      })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5 max-w-3xl">
      <PageHead
        title={sec === 'create' ? '采购开单' : '单据与审批'}
        desc={
          sec === 'create'
            ? '创建采购单 · AI 风险预审 · 审批阈值可配置'
            : '采购单列表 · AI 风险 · 审批下单推进'
        }
      />

      {msg && <Toast ok={msg.ok} text={msg.text} />}

      {sec === 'create' && (
        <>
          <Panel
            title="审批阈值配置"
            actions={
              <span className="text-[11px] text-[#9ca3af]">「可配置」真功能 · 改完立即生效</span>
            }
          >
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="label">采购审批阈值（元）</label>
                <input
                  type="number"
                  className="field w-40 tnum"
                  value={cfgThreshold}
                  onChange={(e) => setCfgThreshold(e.target.value)}
                />
              </div>
              <label className="flex items-center gap-1.5 text-[13px] text-[#4b5563] pb-2">
                <input
                  type="checkbox"
                  checked={cfgEnabled}
                  onChange={(e) => setCfgEnabled(e.target.checked)}
                />
                启用审批
              </label>
              <button className="btn btn-ok" disabled={busy} onClick={saveThreshold}>
                保存阈值
              </button>
              <span className="text-[12px] text-[#9ca3af] pb-2">
                当前生效：超 {cfgThreshold} 元 {cfgEnabled ? '需管理员审批' : '不需审批'}
              </span>
            </div>
          </Panel>

          <Panel title="新建采购单">
            <div className="flex flex-wrap gap-4 items-end">
              <div className="w-56">
                <label className="label">供应商</label>
                <input
                  className="field"
                  value={supplier}
                  onChange={(e) => setSupplier(e.target.value)}
                  placeholder="新名字可演示高风险"
                />
              </div>
              <div className="w-44">
                <label className="label">预计金额（元）</label>
                <input
                  type="number"
                  value={amt}
                  onChange={(e) => setAmt(Number(e.target.value))}
                  className="field tnum"
                />
              </div>
              <div className="w-52">
                <label className="label">商品</label>
                <select
                  className="field"
                  value={pid || ''}
                  onChange={(e) => {
                    const id = Number(e.target.value)
                    setPid(id)
                    const p = products.find((x) => x.id === id)
                    if (p) setPrice(Number(p.unit_price) || price)
                  }}
                >
                  {products.length === 0 && <option value="">加载中…</option>}
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.sku} {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="w-32">
                <label className="label">单价（元）</label>
                <input
                  type="number"
                  value={price}
                  onChange={(e) => setPrice(Number(e.target.value))}
                  className="field tnum"
                />
              </div>
              <div className="pb-2 text-[12px] text-[#9ca3af]">
                将创建 ≈{' '}
                <span className="tnum font-medium text-[#4b5563]">
                  {Math.max(1, Math.round(amt / (price || 1)))}
                </span>{' '}
                件 × <span className="tnum font-medium text-[#4b5563]">{price}</span> 元
              </div>
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              <button onClick={createPo} disabled={busy} className="btn btn-primary">
                创建采购单
              </button>
              <button
                onClick={approve}
                disabled={busy || !target || riskLoading}
                className="btn btn-ok"
              >
                审批通过
              </button>
              <button onClick={order} disabled={busy || !target} className="btn btn-ghost">
                提交下单
              </button>
            </div>
            <p className="mt-3 text-[12px] text-[#9ca3af]">
              {role === 'ADMIN' ? '当前账号可审批。' : '审批需管理员账号。'}
            </p>
          </Panel>

          <Panel title="识别发票（可选）">
            <div className="flex flex-wrap items-center gap-3">
              <input
                type="file"
                accept="image/*"
                disabled={ocrBusy}
                onChange={(e) => onOcrFile(e.target.files?.[0] || null)}
                className="text-[13px] text-[#4b5563]"
              />
              <span className="text-[12px] text-[#9ca3af]">
                {ocrBusy ? '识别中…' : '上传发票照片 → 自动填供应商与金额'}
              </span>
            </div>
          </Panel>
        </>
      )}
      {sec === 'orders' && (
        <Panel
          title="采购单"
          actions={
            <span className="text-[12px] text-[#9ca3af]">草稿点选看风险；下单后可收货/入库</span>
          }
          bleed
        >
          {selectedPo && riskLoading && (
            <div className="px-5 py-3 text-[13px] text-[#9ca3af] border-b border-[#f3f4f6]">
              Agent 评估中（打分 → 查制度 → 读库存）…
            </div>
          )}
          {riskErr && (
            <div className="px-5 py-3 text-[13px] text-[#b91c1c] bg-[#fef2f2] border-b border-[#f3f4f6]">
              风险评估失败：{riskErr}
            </div>
          )}
          {risk && (
            <div
              className={`px-5 py-3 border-b border-[#f3f4f6] text-[13px] ${
                risk.level === 'high'
                  ? 'bg-[#fef2f2] text-[#b91c1c]'
                  : risk.level === 'medium'
                    ? 'bg-[#fffbeb] text-[#b45309]'
                    : 'bg-[#ecfdf5] text-[#047857]'
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="font-medium">
                    AI 审批风险：{risk.level_cn}
                    {typeof risk.score === 'number' ? `（${risk.score} 分）` : ''}
                  </span>
                  {risk.need_approval && (
                    <span className="ml-2 text-[12px] opacity-80">需管理员审批</span>
                  )}
                </div>
                <span className="text-[11px] opacity-70 shrink-0">
                  {risk.source === 'agent+multi'
                    ? 'Agent · 多工具'
                    : risk.source === 'agent+risk_tool'
                      ? 'Agent · 风险工具'
                      : risk.source === 'agent'
                        ? 'Agent'
                        : risk.source === 'rules+llm'
                          ? '规则+AI'
                          : risk.source === 'java_fallback'
                            ? '仅阈值'
                            : '规则'}
                </span>
              </div>
              {risk.recommendation_cn && (
                <div className="mt-1 font-medium">处置建议：{risk.recommendation_cn}</div>
              )}
              <div className="mt-1 leading-relaxed">{risk.summary}</div>
              {Array.isArray(risk.reasons) && risk.reasons.length > 0 && (
                <ul className="mt-1 text-[12px] opacity-90 list-disc pl-5">
                  {risk.reasons.map((r: string, i: number) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              )}
              {risk.agent?.tools_used?.length > 0 && (
                <div className="mt-1.5 text-[11px] opacity-80">
                  工具链：
                  {risk.agent.tools_used.map((x: string) => (
                    <span
                      key={x}
                      className="mx-1 px-1.5 py-0.5 rounded bg-white/60 border border-current/20 font-mono"
                    >
                      {x}
                    </span>
                  ))}
                  {risk.agent.plan?.length > 0 && (
                    <span className="ml-1">（计划 {risk.agent.plan.length} 步）</span>
                  )}
                  {typeof risk.agent.rounds === 'number' && <span>· {risk.agent.rounds} 轮</span>}
                </div>
              )}
            </div>
          )}

          <div className="max-h-[320px] overflow-y-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>单号</th>
                  <th>供应商</th>
                  <th className="text-right">金额</th>
                  <th className="text-right">状态</th>
                  <th className="text-right pr-5">操作</th>
                </tr>
              </thead>
              <tbody>
                {list.slice(0, 10).map((p) => (
                  <tr
                    key={p.order_no || p.id}
                    onClick={() => setSelectedPo(p.order_no)}
                    className={`row-click ${selectedPo === p.order_no ? 'row-active' : ''}`}
                  >
                    <td className="font-mono text-[11px] text-[#4b5563]">{p.order_no}</td>
                    <td>{p.supplier}</td>
                    <td className="text-right tnum">{p.total_amt}</td>
                    <td className="text-right">
                      <Tag tone={statusTone(p.status)}>{purchaseStatus(p.status)}</Tag>
                    </td>
                    <td className="text-right pr-5 whitespace-nowrap">
                      {nextOps(p.status).map((op) => (
                        <button
                          key={op.to}
                          disabled={busy}
                          onClick={(e) => {
                            e.stopPropagation()
                            go(p.order_no, op.to)
                          }}
                          className="ml-2 text-[12px] text-[#4f46e5] hover:underline disabled:opacity-50"
                        >
                          {op.label}
                        </button>
                      ))}
                    </td>
                  </tr>
                ))}
                {!list.length && (
                  <tr>
                    <td colSpan={5}>
                      <Empty text="暂无采购单" />
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  )
}
