// 功能：营销配送——智能报价+等级价促销 · 配送在途状态机+Agent（批次⑦⑧）
// 数据流向：GET /api/quote · /promo · /price-rule · /delivery ; POST /api/ai/agent/{quote,delivery}
//          POST /api/delivery/{no}/transition
// 数据形状：quote {unit_price, gross, promos, final_amt} · delivery {delivery_no, status}
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

type Tab = 'quote' | 'delivery' | 'seckill'

/** 秒杀三态：未开始(now<start) / 抢购中 / 已结束(now>end)——服务端 in_window 只有真假，这里补时间语义 */
function skPhase(a: any): 'upcoming' | 'live' | 'ended' {
  const ts = (v: any): number => {
    if (v == null) return NaN
    if (typeof v === 'number') return v
    return new Date(String(v).replace(' ', 'T')).getTime()
  }
  const now = Date.now()
  const st = ts(a.start_at)
  const en = ts(a.end_at)
  if (Number.isNaN(st) || Number.isNaN(en)) {
    return a.in_window ? 'live' : 'upcoming'
  }
  if (now < st) return 'upcoming'
  if (now > en) return 'ended'
  return 'live'
}

function skTime(v: any): string {
  const t = typeof v === 'number' ? v : new Date(String(v).replace(' ', 'T')).getTime()
  if (Number.isNaN(t)) return ''
  const d = new Date(t)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const DL_CN: Record<string, string> = {
  PICKED: '已揽收',
  IN_TRANSIT: '运输中',
  SIGNED: '已签收',
  CANCELLED: '已取消',
}

// fixedTab：二级导航子页模式——固定显示某个 Tab 并隐藏 Tab 栏（营销配送拆三个子页）
export default function PromoPage({ fixedTab }: { fixedTab?: Tab } = {}) {
  const [tab, setTab] = useState<Tab>(fixedTab ?? 'quote')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  // 报价
  const [qForm, setQForm] = useState({ sku: 'SKU-001', customer_level: 'NORMAL', qty: '10' })
  const [quote, setQuote] = useState<any>(null)
  const [promos, setPromos] = useState<any[]>([])
  const [rules, setRules] = useState<any[]>([])
  const [quoteAns, setQuoteAns] = useState<any>(null)

  // 配送
  const [deliveries, setDeliveries] = useState<any[]>([])
  const [dlKw, setDlKw] = useState('')
  const [dlAns, setDlAns] = useState<any>(null)

  const loadQuote = useCallback(async () => {
    try {
      const [p, r] = await Promise.all([api<any[]>('/api/promo'), api<any[]>('/api/price-rule')])
      setPromos(p || [])
      setRules(r || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  const loadDelivery = useCallback(async () => {
    try {
      setDeliveries((await api<any[]>('/api/delivery')) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  const [acts, setActs] = useState<any[]>([])
  const [skMsg, setSkMsg] = useState<{ ok: boolean; text: string } | null>(null)

  async function loadSeckill() {
    try {
      setActs((await api<any[]>('/api/seckill')) || [])
      setSkProducts((await api<any[]>('/api/product')) || [])
    } catch (e: any) {
      setSkMsg({ ok: false, text: e.message })
    }
  }

  const [skProducts, setSkProducts] = useState<any[]>([])
  const [skForm, setSkForm] = useState(() => {
    const pad = (n: number) => String(n).padStart(2, '0')
    const fmt = (d: Date) =>
      `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
    const now = Date.now()
    return {
      productId: '',
      price: '',
      stock: '10',
      startAt: fmt(new Date(now + 3600e3)),
      endAt: fmt(new Date(now + 86400e3)),
    }
  })

  async function createAct() {
    if (!skForm.productId || !skForm.price) {
      setMsg({ ok: false, text: '请选择商品并填写秒杀价' })
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      await api('/api/seckill', 'POST', {
        product_id: Number(skForm.productId),
        seckill_price: Number(skForm.price),
        stock: Number(skForm.stock) || 10,
        start_at: skForm.startAt,
        end_at: skForm.endAt,
      })
      setMsg({ ok: true, text: '秒杀活动已创建（Redis 号牌已预热）' })
      loadSeckill()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }
  async function grab(id: number) {
    try {
      const r = await api<any>(`/api/seckill/${id}/grab`, 'POST', {})
      setSkMsg({ ok: true, text: `抢到了！单号 ${r.order_no}` })
      loadSeckill()
    } catch (e: any) {
      setSkMsg({ ok: false, text: e.message })
      loadSeckill()
    }
  }

  useEffect(() => {
    if (tab === 'quote') loadQuote()
    else if (tab === 'seckill') loadSeckill()
    else loadDelivery()
  }, [tab, loadQuote, loadDelivery])

  async function doQuote() {
    setBusy(true)
    setMsg(null)
    try {
      setQuote(
        await api<any>(
          `/api/quote?sku=${encodeURIComponent(qForm.sku)}&customer_level=` +
            `${encodeURIComponent(qForm.customer_level)}&qty=${encodeURIComponent(qForm.qty)}`,
        ),
      )
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runQuoteAgent() {
    setBusy(true)
    setMsg(null)
    try {
      setQuoteAns(
        await api<any>('/api/ai/agent/quote', 'POST', {
          sku: qForm.sku,
          customer_level: qForm.customer_level,
          qty: Number(qForm.qty) || 1,
        }),
      )
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function searchDelivery() {
    try {
      setDeliveries((await api<any[]>(`/api/delivery?kw=${encodeURIComponent(dlKw)}`)) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function dlTransition(no: string, to: string) {
    setBusy(true)
    try {
      await api(`/api/delivery/${no}/transition`, 'POST', { to })
      setMsg({ ok: true, text: `${no} → ${DL_CN[to] || to}` })
      loadDelivery()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runDeliveryAgent() {
    setBusy(true)
    setMsg(null)
    try {
      setDlAns(await api<any>('/api/ai/agent/delivery', 'POST', { kw: dlKw }))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  const TABS: { id: Tab; label: string }[] = [
    { id: 'quote', label: '报价·促销' },
    { id: 'delivery', label: '配送在途' },
    { id: 'seckill', label: '限时秒杀' },
  ]

  return (
    <div className="space-y-5">
      <PageHead
        title={fixedTab ? (TABS.find((t) => t.id === fixedTab)?.label ?? '营销配送') : '营销配送'}
        desc={fixedTab ? '营销配送 · 二级子页' : '分级价智能报价 · 满减赠品 · 配送在途与签收'}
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

      {tab === 'quote' && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <Panel
              title="智能报价"
              actions={
                <div className="flex gap-2">
                  <button className="btn btn-ghost" disabled={busy} onClick={doQuote}>
                    算价
                  </button>
                  <button className="btn btn-ok" disabled={busy} onClick={runQuoteAgent}>
                    AI 报价
                  </button>
                </div>
              }
            >
              <div className="grid grid-cols-2 gap-2">
                <input
                  className="input"
                  value={qForm.sku}
                  onChange={(e) => setQForm({ ...qForm, sku: e.target.value })}
                  placeholder="SKU"
                />
                <select
                  className="input"
                  value={qForm.customer_level}
                  onChange={(e) => setQForm({ ...qForm, customer_level: e.target.value })}
                >
                  <option value="NORMAL">普通客户</option>
                  <option value="SILVER">银牌客户</option>
                  <option value="GOLD">金牌客户</option>
                </select>
                <input
                  className="input"
                  value={qForm.qty}
                  onChange={(e) => setQForm({ ...qForm, qty: e.target.value })}
                  placeholder="数量"
                />
              </div>
              {quote && (
                <div className="mt-3 rounded-lg bg-[#eef2ff] px-3 py-2.5 text-[13px] leading-relaxed">
                  单价 <b>¥{Number(quote.unit_price).toFixed(2)}</b> × {quote.qty} = ¥
                  {Number(quote.gross).toFixed(2)}
                  {Number(quote.discount_total) > 0 && (
                    <span className="text-[#4f46e5]">
                      {' '}
                      − 优惠 ¥{Number(quote.discount_total).toFixed(2)}
                    </span>
                  )}
                  <div className="mt-1">
                    应付 <b className="text-[#4f46e5]">¥{Number(quote.final_amt).toFixed(2)}</b>
                  </div>
                  {(quote.promos || []).length > 0 && (
                    <div className="mt-1 text-[12px] text-[#6b7280]">
                      命中：{quote.promos.map((p: any) => p.name).join('、')}
                    </div>
                  )}
                </div>
              )}
            </Panel>

            <Panel title="AI 报价建议">
              {quoteAns ? (
                <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                  {quoteAns.answer}
                  <div className="mt-2 text-[12px] text-[#9ca3af]">
                    工具链：{quoteAns.tools_used?.join(' → ')}
                  </div>
                </div>
              ) : (
                <Empty text="点「AI 报价」让 Agent 给出含促销的完整报价" />
              )}
            </Panel>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Panel title="进行中的促销" bleed>
              {promos.length === 0 ? (
                <Empty text="暂无促销" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>名称</th>
                        <th>类型</th>
                        <th>门槛</th>
                        <th>优惠</th>
                        <th>期限</th>
                      </tr>
                    </thead>
                    <tbody>
                      {promos.map((p) => (
                        <tr key={p.id}>
                          <td>{p.name}</td>
                          <td>
                            <Tag tone={p.promo_type === 'REDUCE' ? 'warn' : 'ok'}>
                              {p.promo_type === 'REDUCE' ? '满减' : '赠品'}
                            </Tag>
                          </td>
                          <td>¥{Number(p.threshold_amt).toFixed(0)}</td>
                          <td>
                            {p.promo_type === 'REDUCE'
                              ? `减 ¥${Number(p.off_amt).toFixed(0)}`
                              : p.gift_note}
                          </td>
                          <td className="text-[12px]">
                            {String(p.start_at || '').slice(0, 10)} ~{' '}
                            {String(p.end_at || '').slice(0, 10)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <Panel title="等级价（SKU-001）" bleed>
              {rules.length === 0 ? (
                <Empty text="暂无等级价" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>SKU</th>
                        <th>等级</th>
                        <th>成交价</th>
                        <th>起批量</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rules.map((r) => (
                        <tr key={r.id}>
                          <td>{r.sku}</td>
                          <td>
                            <Tag tone={r.customer_level === 'GOLD' ? 'warn' : 'mute'}>
                              {r.customer_level}
                            </Tag>
                          </td>
                          <td>¥{Number(r.price).toFixed(2)}</td>
                          <td>{r.min_qty}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>
        </>
      )}

      {tab === 'delivery' && (
        <>
          <Panel
            title="配送单"
            actions={
              <div className="flex gap-2">
                <input
                  className="input w-44"
                  placeholder="配送单号/销售单号"
                  value={dlKw}
                  onChange={(e) => setDlKw(e.target.value)}
                />
                <button className="btn btn-ghost" onClick={searchDelivery}>
                  搜索
                </button>
                <button className="btn btn-ok" disabled={busy} onClick={runDeliveryAgent}>
                  AI 在途查询
                </button>
              </div>
            }
            bleed
          >
            {deliveries.length === 0 ? (
              <Empty text="暂无配送单（销售出库自动生成）" />
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>配送单</th>
                      <th>销售单</th>
                      <th>承运</th>
                      <th>状态</th>
                      <th>发出</th>
                      <th>签收</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deliveries.map((d) => (
                      <tr key={d.delivery_no}>
                        <td>{d.delivery_no}</td>
                        <td>{d.sale_order_no}</td>
                        <td>{d.carrier}</td>
                        <td>
                          <Tag tone={statusTone(d.status)}>{DL_CN[d.status] || d.status}</Tag>
                        </td>
                        <td className="text-[12px]">{String(d.shipped_at || '—').slice(0, 19)}</td>
                        <td className="text-[12px]">{String(d.signed_at || '—').slice(0, 19)}</td>
                        <td>
                          <div className="flex gap-1">
                            {d.status === 'PICKED' && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2"
                                disabled={busy}
                                onClick={() => dlTransition(d.delivery_no, 'IN_TRANSIT')}
                              >
                                发运
                              </button>
                            )}
                            {d.status === 'IN_TRANSIT' && (
                              <button
                                className="btn btn-ghost !py-0.5 !px-2"
                                disabled={busy}
                                onClick={() => dlTransition(d.delivery_no, 'SIGNED')}
                              >
                                签收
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

          {dlAns && (
            <Panel title={`AI 在途查询（${dlAns.tools_used?.join(' → ')}）`}>
              <div className="text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
                {dlAns.answer}
              </div>
            </Panel>
          )}
        </>
      )}
      {tab === 'seckill' && (
        <>
          {skMsg && <Toast ok={skMsg.ok} text={skMsg.text} />}
          <Panel
            title="创建秒杀活动"
            actions={
              <span className="text-[11px] text-[#9ca3af]">OPERATOR+ · 创建即 Redis 预热号牌</span>
            }
          >
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="label">商品</label>
                <select
                  className="field w-56"
                  value={skForm.productId}
                  onChange={(e) => setSkForm({ ...skForm, productId: e.target.value })}
                >
                  <option value="">选择商品…</option>
                  {skProducts.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.sku} {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">秒杀价（元）</label>
                <input
                  type="number"
                  className="field w-28 tnum"
                  value={skForm.price}
                  onChange={(e) => setSkForm({ ...skForm, price: e.target.value })}
                  placeholder="如 199"
                />
              </div>
              <div>
                <label className="label">号牌数</label>
                <input
                  type="number"
                  className="field w-24 tnum"
                  value={skForm.stock}
                  onChange={(e) => setSkForm({ ...skForm, stock: e.target.value })}
                />
              </div>
              <div>
                <label className="label">开始</label>
                <input
                  type="datetime-local"
                  className="field"
                  value={skForm.startAt}
                  onChange={(e) => setSkForm({ ...skForm, startAt: e.target.value })}
                />
              </div>
              <div>
                <label className="label">结束</label>
                <input
                  type="datetime-local"
                  className="field"
                  value={skForm.endAt}
                  onChange={(e) => setSkForm({ ...skForm, endAt: e.target.value })}
                />
              </div>
              <button className="btn btn-ok" disabled={busy} onClick={createAct}>
                创建活动
              </button>
            </div>
          </Panel>
          <Panel
            title="限时抢购（Lua 原子扣 + Stream 异步落单）"
            actions={<span className="text-[11px] text-[#9ca3af]">号牌实时来自 Redis</span>}
            bleed
          >
            {acts.length === 0 ? (
              <Empty text="暂无秒杀活动" />
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>活动</th>
                      <th>原价</th>
                      <th>秒杀价</th>
                      <th>剩余号牌</th>
                      <th>状态</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {acts.map((a) => (
                      <tr key={a.id}>
                        <td>{a.title}</td>
                        <td>¥{Number(a.orig_price).toFixed(2)}</td>
                        <td className="text-[#dc2626] font-semibold">
                          ¥{Number(a.seckill_price).toFixed(2)}
                        </td>
                        <td className="tnum">{a.live_stock}</td>
                        <td>
                          {skPhase(a) === 'live' && <Tag tone="ok">抢购中</Tag>}
                          {skPhase(a) === 'upcoming' && (
                            <Tag tone="mute">未开始 · {skTime(a.start_at)}</Tag>
                          )}
                          {skPhase(a) === 'ended' && <Tag tone="bad">已结束</Tag>}
                        </td>
                        <td>
                          <button
                            className="btn btn-ok !py-1 disabled:opacity-40 disabled:cursor-not-allowed"
                            disabled={skPhase(a) !== 'live' || Number(a.live_stock) <= 0}
                            onClick={() => grab(a.id)}
                          >
                            {skPhase(a) === 'live'
                              ? '立即抢'
                              : skPhase(a) === 'upcoming'
                                ? '未开抢'
                                : '已结束'}
                          </button>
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
