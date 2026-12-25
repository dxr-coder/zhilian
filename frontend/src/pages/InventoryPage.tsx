// 功能：商品/库存/销售——传统 CRUD 列表 + 出库 + 发票 OCR
// 数据流向：GET /api/product /api/stock/1 /api/sale；POST sale；POST/PUT product；POST /api/ai/ocr/image
// 数据形状：Product{id,sku,name,unit_price,safety_qty}；出库后 stockQty 回显剩余
import { useCallback, useEffect, useState } from 'react'
import { api, getSession } from '../lib/api'
import { saleStatus, statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

type Product = {
  id: number
  sku: string
  name: string
  category: string
  unit_price: number | string
  cost_price: number | string
  safety_qty: number
  enabled: number
}

const STORES = ['苏宁门店', '京东自营', '天猫旗舰店', '国美电器', '线下直营店']

const emptyForm = {
  sku: '',
  name: '',
  category: '厨房电器',
  unitPrice: 0,
  costPrice: 0,
  safetyQty: 20,
}

// section：二级导航子页——'stock'=商品与库存（分仓+商品） / 'sale'=销售开单（出库+销售单）
// 库存策略面板（ABC/呆滞/热榜/数据交换）已独立为「库存策略」子页
// 原页内「识别发票图片」块是采购 OCR 的重复副本（采购页已有），走查后删除
export default function InventoryPage({ section }: { section?: 'stock' | 'sale' } = {}) {
  const sec = section ?? 'stock'
  const role = getSession()?.role
  const canWrite = role === 'OPERATOR' || role === 'ADMIN'

  const [products, setProducts] = useState<Product[]>([])
  const [sales, setSales] = useState<any[]>([])
  const [whList, setWhList] = useState<any[]>([])
  const [stock, setStock] = useState<any>(null)
  const [form, setForm] = useState({ ...emptyForm })
  const [editId, setEditId] = useState<number | null>(null)
  const [qty, setQty] = useState(30)
  const [shipId, setShipId] = useState<number>(1)
  const [storeId, setStoreId] = useState<string>(STORES[0])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(
    async (id = shipId) => {
      try {
        const [ps, st, so, wl] = await Promise.all([
          api<Product[]>('/api/product'),
          api<any>(`/api/stock/${id}`).catch(() => null),
          api<any[]>('/api/sale'),
          // 分仓库存面板：此前 setWhList 从未被调用，面板永远空——补上数据源
          api<any[]>('/api/stock').catch(() => []),
        ])
        setProducts(ps || [])
        setStock(st)
        setSales(so || [])
        setWhList(wl || [])
      } catch (e: any) {
        setMsg({ ok: false, text: e.message })
      }
    },
    [shipId],
  )

  useEffect(() => {
    load(shipId)
  }, [load, shipId])

  function startEdit(p: Product) {
    setEditId(p.id)
    setForm({
      sku: p.sku,
      name: p.name,
      category: p.category,
      unitPrice: Number(p.unit_price),
      costPrice: Number(p.cost_price),
      safetyQty: p.safety_qty,
    })
  }

  function resetForm() {
    setEditId(null)
    setForm({ ...emptyForm })
  }

  async function saveProduct() {
    setBusy(true)
    setMsg(null)
    try {
      if (editId == null) {
        await api('/api/product', 'POST', {
          sku: form.sku,
          name: form.name,
          category: form.category,
          unitPrice: form.unitPrice,
          costPrice: form.costPrice,
          safetyQty: form.safetyQty,
        })
        setMsg({ ok: true, text: `商品 ${form.name} 已创建` })
      } else {
        await api(`/api/product/${editId}`, 'PUT', {
          name: form.name,
          category: form.category,
          unitPrice: form.unitPrice,
          costPrice: form.costPrice,
          safetyQty: form.safetyQty,
        })
        setMsg({ ok: true, text: `商品 ${form.name} 已更新` })
      }
      resetForm()
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function ship() {
    setBusy(true)
    setMsg(null)
    const customer = storeId
    const prod = products.find((x) => x.id === shipId)
    const price = Number(prod?.unit_price ?? 0)
    try {
      const c = await api<any>('/api/sale', 'POST', {
        customer,
        items: [{ productId: shipId, qty, price }],
      })
      await api(`/api/sale/${c.orderNo}/transition`, 'POST', { to: 'APPROVED' })
      const shipR = await api<any>(`/api/sale/${c.orderNo}/transition`, 'POST', {
        to: 'SHIPPED',
      })
      const left = shipR?.stockQty ?? '—'
      setMsg({
        ok: true,
        text: `已出库：${prod?.name || '商品'} × ${qty} 件 → ${customer}（单号 ${c.orderNo}）；中心仓剩余 ${left} 件`,
      })
      load(shipId)
    } catch (e: any) {
      setMsg({ ok: false, text: e.message || '出库失败' })
      load(shipId)
    } finally {
      setBusy(false)
    }
  }

  async function returnSale(orderNo: string) {
    if (!window.confirm(`确认退货 ${orderNo}？库存将加回中心仓`)) return
    setBusy(true)
    setMsg(null)
    try {
      await api(`/api/sale/${orderNo}/transition`, 'POST', { to: 'RETURNED' })
      setMsg({ ok: true, text: `退货完成：${orderNo}，商品已退回中心仓` })
      load(shipId)
    } catch (e: any) {
      setMsg({ ok: false, text: e.message || '退货失败' })
    } finally {
      setBusy(false)
    }
  }

  const low = stock && stock.qty < 20
  const shipProd = products.find((x) => x.id === shipId)

  return (
    <div className="space-y-5">
      <PageHead
        title={sec === 'stock' ? '商品与库存' : '销售开单'}
        desc={
          sec === 'stock'
            ? '分仓库存 · 商品维护 · ABC/呆滞/热榜策略'
            : '中心仓出库到门店 · 销售单与退货'
        }
      />

      {msg && <Toast ok={msg.ok} text={msg.text} />}

      {sec === 'stock' && (
        <>
          <Panel
            title="分仓库存"
            actions={<span className="text-[12px] text-[#9ca3af]">按仓库查看数量</span>}
          >
            {whList.length === 0 ? (
              <p className="text-[13px] text-[#9ca3af]">暂无库存记录</p>
            ) : (
              <div className="max-h-[300px] overflow-y-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>商品</th>
                      <th>仓库</th>
                      <th className="text-right">数量</th>
                    </tr>
                  </thead>
                  <tbody>
                    {whList.slice(0, 16).map((w: any, i: number) => (
                      <tr key={String(w.product_id) + '-' + w.warehouse + '-' + i}>
                        <td>{w.name}</td>
                        <td className="font-mono text-[12px]">{w.warehouse}</td>
                        <td className="text-right tnum">{w.qty}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel
            title="商品管理"
            actions={
              canWrite && (
                <button onClick={resetForm} className="btn btn-ghost btn-sm">
                  新建商品
                </button>
              )
            }
            bleed
          >
            {canWrite && (
              <div className="px-4 py-3 border-b border-[#e5e7eb] bg-[#fafafa]">
                <div className="grid grid-cols-2 lg:grid-cols-6 gap-2">
                  <input
                    className="field"
                    placeholder="SKU"
                    disabled={editId != null}
                    value={form.sku}
                    onChange={(e) => setForm({ ...form, sku: e.target.value })}
                  />
                  <input
                    className="field"
                    placeholder="名称"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                  />
                  <input
                    className="field"
                    placeholder="分类"
                    value={form.category}
                    onChange={(e) => setForm({ ...form, category: e.target.value })}
                  />
                  <input
                    type="number"
                    className="field tnum"
                    placeholder="售价"
                    value={form.unitPrice}
                    onChange={(e) => setForm({ ...form, unitPrice: Number(e.target.value) })}
                  />
                  <input
                    type="number"
                    className="field tnum"
                    placeholder="成本"
                    value={form.costPrice}
                    onChange={(e) => setForm({ ...form, costPrice: Number(e.target.value) })}
                  />
                  <button onClick={saveProduct} disabled={busy} className="btn btn-primary">
                    {editId == null ? '创建' : '保存'}
                  </button>
                </div>
              </div>
            )}

            <div className="max-h-[300px] overflow-y-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>名称</th>
                    <th>分类</th>
                    <th className="text-right">售价</th>
                    <th className="text-right">安全库存</th>
                    {canWrite && <th className="text-right">操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {products.map((p) => (
                    <tr key={p.id}>
                      <td className="font-mono text-[12px] text-[#4b5563]">{p.sku}</td>
                      <td>{p.name}</td>
                      <td className="text-[#9ca3af]">{p.category}</td>
                      <td className="text-right tnum">{p.unit_price}</td>
                      <td className="text-right tnum">{p.safety_qty}</td>
                      {canWrite && (
                        <td className="text-right">
                          <button
                            onClick={() => startEdit(p)}
                            className="text-[#4f46e5] hover:underline text-[13px]"
                          >
                            编辑
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                  {!products.length && (
                    <tr>
                      <td colSpan={6}>
                        <Empty text="暂无商品" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}

      {sec === 'sale' && (
        <div className="grid lg:grid-cols-2 gap-4">
          <Panel title="出库到门店">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[12px] text-[#9ca3af]">{shipProd?.sku || '—'} · 中心仓</div>
                <div className="text-[16px] font-medium text-[#111827] mt-0.5 truncate">
                  {shipProd?.name || '选择商品'}
                </div>
              </div>
              <Tag tone={stock == null ? 'mute' : low ? 'bad' : 'ok'}>
                {stock == null ? '无库存记录' : low ? '库存偏低' : '库存正常'}
              </Tag>
            </div>

            <label className="label mt-4">出库商品</label>
            <select
              value={shipId}
              onChange={(e) => setShipId(Number(e.target.value))}
              className="field"
            >
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}（{p.sku}）
                </option>
              ))}
            </select>

            <label className="label mt-3">出库门店</label>
            <select value={storeId} onChange={(e) => setStoreId(e.target.value)} className="field">
              {STORES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>

            <div className="mt-4 text-[36px] font-semibold text-[#111827] tnum leading-none">
              {stock?.qty ?? '—'}
              <span className="text-[15px] font-normal text-[#9ca3af] ml-2">件</span>
            </div>
            <div className="mt-1.5 text-[12px] text-[#9ca3af]">
              售价 {shipProd?.unit_price ?? '—'} 元
            </div>

            <div className="mt-4 flex gap-2">
              <input
                type="number"
                min={1}
                value={qty}
                onChange={(e) => setQty(Number(e.target.value))}
                className="field w-24 tnum"
              />
              <button
                onClick={ship}
                disabled={busy || !canWrite || !products.length}
                className="btn btn-primary flex-1"
              >
                出库到门店
              </button>
            </div>
          </Panel>

          <Panel title="销售单" bleed>
            <div className="max-h-[300px] overflow-y-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>单号</th>
                    <th>客户</th>
                    <th className="text-right">状态</th>
                    <th className="text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {sales.slice(0, 8).map((s) => (
                    <tr key={s.order_no || s.id}>
                      <td className="font-mono text-[11px] text-[#4b5563]">{s.order_no}</td>
                      <td>{s.customer}</td>
                      <td className="text-right">
                        <Tag tone={statusTone(s.status)}>{saleStatus(s.status)}</Tag>
                      </td>
                      <td className="text-right">
                        {(s.status === 'SHIPPED' || s.status === 'COMPLETED') && canWrite && (
                          <button
                            onClick={() => returnSale(s.order_no)}
                            disabled={busy}
                            className="text-[12px] text-[#dc2626] hover:underline disabled:opacity-50"
                          >
                            退货
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {!sales.length && (
                    <tr>
                      <td colSpan={4}>
                        <Empty text="暂无销售单" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Panel>
        </div>
      )}
    </div>
  )
}
