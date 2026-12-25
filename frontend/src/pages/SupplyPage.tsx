// 功能：供应链——跨仓调拨 + 序列号追踪
// 数据流向：GET/POST /api/transfer · GET /api/serial/trace
// 数据形状：{orderNo,fromWh,toWh,status}；trace → {serial_no,product_name,status,warehouse}
import { useCallback, useEffect, useState } from 'react'
import { api, getSession } from '../lib/api'
import { serialStatus, statusTone, transferStatus as transferStatusCn } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

const transferStatus = (s: string) => transferStatusCn(s)
const WH: Record<string, string> = { MAIN: '中心仓', SZ: '华南仓', BJ: '华北仓' }
const wh = (c: string) => WH[c] || c

export default function SupplyPage() {
  const [stores, setStores] = useState<any[]>([])
  useEffect(() => {
    api<any[]>('/api/store')
      .then(setStores)
      .catch(() => {})
  }, [])
  const [geoX, setGeoX] = useState('120.1551')
  const [geoY, setGeoY] = useState('30.2741')
  const [nearStores, setNearStores] = useState<any[]>([])
  const [nearWhs, setNearWhs] = useState<any[]>([])

  async function loadNearby() {
    try {
      const base = `x=${geoX}&y=${geoY}`
      const [st, wh] = await Promise.all([
        api<any[]>(`/api/geo/stores?${base}&radius_km=50`),
        api<any[]>(`/api/geo/warehouses?${base}&radius_km=200`),
      ])
      setNearStores(st || [])
      setNearWhs(wh || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  const canWrite = getSession()?.role === 'OPERATOR' || getSession()?.role === 'ADMIN'
  const [list, setList] = useState<any[]>([])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({ fromWh: 'MAIN', toWh: 'SZ', productId: 1, qty: 5 })
  const [sn, setSn] = useState('')
  const [snResult, setSnResult] = useState<any>(null)

  const load = useCallback(async () => {
    try {
      setList((await api<any[]>('/api/transfer')) || [])
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function create() {
    setBusy(true)
    setMsg(null)
    try {
      const r = await api<any>('/api/transfer', 'POST', {
        fromWh: form.fromWh,
        toWh: form.toWh,
        items: [{ productId: Number(form.productId), qty: Number(form.qty) }],
      })
      setMsg({
        ok: true,
        text: `调拨单 ${r.orderNo} 已创建（${WH[form.fromWh] || form.fromWh} → ${WH[form.toWh] || form.toWh}）`,
      })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function transition(orderNo: string, to: string) {
    setBusy(true)
    setMsg(null)
    try {
      await api(`/api/transfer/${orderNo}/transition`, 'POST', { to })
      setMsg({ ok: true, text: `${orderNo} → ${transferStatus(to)}` })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function traceSn() {
    if (!sn.trim()) return
    setBusy(true)
    setSnResult(null)
    setMsg(null)
    try {
      const r = await api<any>(`/api/serial/trace/${encodeURIComponent(sn.trim())}`)
      setSnResult(r)
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  const nextAction = (s: string) =>
    s === 'DRAFT' ? 'SHIPPED' : s === 'SHIPPED' ? 'RECEIVED' : s === 'RECEIVED' ? 'COMPLETED' : null

  return (
    <div className="space-y-5">
      <PageHead title="供应链" desc="跨仓调拨与序列号追踪" />

      <Panel
        title="附近门店 / 就近仓（Redis GEO）"
        actions={
          <div className="flex gap-2">
            <input
              className="input w-28"
              value={geoX}
              onChange={(e) => setGeoX(e.target.value)}
              placeholder="经度"
            />
            <input
              className="input w-28"
              value={geoY}
              onChange={(e) => setGeoY(e.target.value)}
              placeholder="纬度"
            />
            <button className="btn btn-primary" onClick={loadNearby}>
              搜附近
            </button>
          </div>
        }
        bleed
      >
        <div className="grid grid-cols-2 gap-4 p-4">
          <div>
            <div className="text-[12px] font-medium text-[#9ca3af] mb-2">
              附近线下门店（50km，线上仓不参与）
            </div>
            {nearStores.length === 0 ? (
              <div className="text-[12px] text-[#9ca3af]">点「搜附近」查询</div>
            ) : (
              <ul className="space-y-1">
                {nearStores.map((s2) => (
                  <li
                    key={s2.code}
                    className="flex justify-between text-[13px] border-b border-[#f3f4f6] py-1.5"
                  >
                    <span>{s2.name}</span>
                    <span className="tnum text-[#4f46e5]">{s2.distance_km} km</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <div className="text-[12px] font-medium text-[#9ca3af] mb-2">
              就近仓推荐（调拨场景，200km）
            </div>
            {nearWhs.length === 0 ? (
              <div className="text-[12px] text-[#9ca3af]">点「搜附近」查询</div>
            ) : (
              <ul className="space-y-1">
                {nearWhs.map((w) => (
                  <li
                    key={w.code}
                    className="flex justify-between text-[13px] border-b border-[#f3f4f6] py-1.5"
                  >
                    <span>{w.name}</span>
                    <span className="tnum text-[#059669]">{w.distance_km} km</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Panel>

      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <Panel
        title="门店档案"
        actions={<span className="text-[11px] text-[#9ca3af]">主数据 · 行级权限的门店维度</span>}
      >
        <div className="max-h-[220px] overflow-y-auto">
          <table className="table">
            <thead>
              <tr>
                <th>编码</th>
                <th>名称</th>
                <th>区域</th>
                <th>店长</th>
                <th className="text-right">状态</th>
              </tr>
            </thead>
            <tbody>
              {stores.map((st) => (
                <tr key={st.id}>
                  <td className="font-mono text-[12px]">{st.code}</td>
                  <td>{st.name}</td>
                  <td>{st.region || '—'}</td>
                  <td>{st.manager || '—'}</td>
                  <td className="text-right">
                    <Tag tone={st.enabled ? 'ok' : 'mute'}>{st.enabled ? '启用' : '停用'}</Tag>
                  </td>
                </tr>
              ))}
              {!stores.length && (
                <tr>
                  <td colSpan={5}>
                    <Empty text="暂无门店" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>

      {canWrite && (
        <Panel title="新建调拨">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
            <select
              className="field"
              value={form.fromWh}
              onChange={(e) => setForm({ ...form, fromWh: e.target.value })}
            >
              <option value="MAIN">中心仓 MAIN</option>
              <option value="SZ">华南仓 SZ</option>
              <option value="BJ">华北仓 BJ</option>
            </select>
            <select
              className="field"
              value={form.toWh}
              onChange={(e) => setForm({ ...form, toWh: e.target.value })}
            >
              <option value="SZ">华南仓 SZ</option>
              <option value="BJ">华北仓 BJ</option>
              <option value="MAIN">中心仓 MAIN</option>
            </select>
            <select
              className="field"
              value={form.productId}
              onChange={(e) => setForm({ ...form, productId: Number(e.target.value) })}
            >
              <option value={1}>电饭煲</option>
              <option value={5}>落地扇</option>
              <option value={9}>电动牙刷</option>
            </select>
            <div className="flex gap-2">
              <input
                type="number"
                min={1}
                className="field w-20 tnum"
                value={form.qty}
                onChange={(e) => setForm({ ...form, qty: Number(e.target.value) })}
              />
              <button onClick={create} disabled={busy} className="btn btn-primary flex-1">
                创建
              </button>
            </div>
          </div>
        </Panel>
      )}

      <Panel
        title="调拨单"
        actions={
          <span className="text-[12px] text-[#9ca3af]">先从调出仓发出，调入仓收货后完成</span>
        }
        bleed
      >
        <div className="max-h-[280px] overflow-y-auto">
          <table className="table">
            <thead>
              <tr>
                <th>单号</th>
                <th>路径</th>
                <th>状态</th>
                <th className="text-right">操作</th>
              </tr>
            </thead>
            <tbody>
              {list.map((t) => {
                const act = nextAction(t.status)
                return (
                  <tr key={t.orderNo}>
                    <td className="font-mono text-[11px] text-[#4b5563]">{t.orderNo}</td>
                    <td>
                      {wh(t.fromWh)} → {wh(t.toWh)}
                    </td>
                    <td>
                      <Tag tone={statusTone(t.status)}>{transferStatus(t.status)}</Tag>
                    </td>
                    <td className="text-right">
                      {act && canWrite && (
                        <button
                          onClick={() => transition(t.orderNo, act)}
                          disabled={busy}
                          className="text-[12px] text-[#4f46e5] hover:underline disabled:opacity-50"
                        >
                          {transferStatus(act)}
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
              {!list.length && (
                <tr>
                  <td colSpan={4}>
                    <Empty text="暂无调拨单" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="序列号追踪">
        <div className="flex gap-2">
          <input
            className="field flex-1"
            placeholder="输入序列号查询"
            value={sn}
            onChange={(e) => setSn(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && traceSn()}
          />
          <button onClick={traceSn} disabled={busy} className="btn btn-primary">
            查询
          </button>
        </div>
        {snResult && (
          <div className="mt-3 text-[13px]">
            <div className="text-[#111827] font-medium font-mono">{snResult.serial_no}</div>
            <div className="text-[#9ca3af] mt-1">
              {snResult.product_name} · {serialStatus(snResult.status)} · {wh(snResult.warehouse)}
              {snResult.ref_id ? ` · 关联 ${snResult.ref_id}` : ''}
            </div>
          </div>
        )}
      </Panel>
    </div>
  )
}
