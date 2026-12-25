// 功能：库存策略面板——ABC 分类 / 呆滞清理 / CSV 导出导入（批次⑩⑫）
// 数据流向：GET /api/stock/abc · /api/stock/slow-moving · /api/export/products
//          POST /api/import/products {csv} · POST /api/ai/agent/slowmov
// 数据形状：abc {sku, value, cum_share, abc:'A'} · import {inserted, skipped, bad}
import { useCallback, useEffect, useRef, useState } from 'react'
import * as XLSX from 'xlsx'
import { api, getSession } from '../lib/api'
import { Empty, Panel, Tag, Toast } from './ui'

export default function StockStrategyPanel() {
  const canWrite = getSession()?.role === 'OPERATOR' || getSession()?.role === 'ADMIN'
  const [abc, setAbc] = useState<any[]>([])
  const [slow, setSlow] = useState<any[]>([])
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [slowAns, setSlowAns] = useState<any>(null)
  const [importText, setImportText] = useState('')
  const [hot, setHot] = useState<any[]>([])
  const xlsxRef = useRef<HTMLInputElement | null>(null)

  const load = useCallback(async () => {
    try {
      const [a, s, h] = await Promise.all([
        api<any[]>('/api/stock/abc'),
        api<any[]>('/api/stock/slow-moving'),
        api<any[]>('/api/hot/products?n=10').catch(() => []),
      ])
      setAbc(a || [])
      setSlow(s || [])
      setHot(h || [])
    } catch {
      /* 后端未启动时静默 */
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function exportCsv() {
    try {
      const token = getSession()?.token || ''
      const resp = await fetch('/api/export/products', {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!resp.ok) throw new Error(`导出失败 ${resp.status}`)
      const blob = await resp.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'products.csv'
      a.click()
      URL.revokeObjectURL(url)
      setMsg({ ok: true, text: '已导出 products.csv（Excel 可直接打开）' })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function exportXlsx() {
    try {
      const token = getSession()?.token || ''
      const resp = await fetch('/api/export/products.xlsx', {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!resp.ok) throw new Error(`导出失败 ${resp.status}`)
      const blob = await resp.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'products.xlsx'
      a.click()
      URL.revokeObjectURL(url)
      setMsg({ ok: true, text: '已导出 products.xlsx（Excel 原生格式）' })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    }
  }

  async function importXlsx(file: File) {
    setBusy(true)
    try {
      const buf = await file.arrayBuffer()
      const wb = XLSX.read(buf, { type: 'array' })
      const rows: string[][] = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]], {
        header: 1,
        defval: '',
        raw: false,
      })
      const r = await api<any>('/api/import/products.xlsx', 'POST', { rows })
      setMsg({
        ok: true,
        text: `Excel 导入完成：新增 ${r.inserted}、跳过重复 ${r.skipped}、格式错 ${r.bad}`,
      })
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message || 'Excel 解析失败' })
    } finally {
      setBusy(false)
    }
  }

  async function importCsv() {
    if (!importText.trim()) {
      setMsg({ ok: false, text: '先粘贴 CSV 内容（首行可带 sku,name,... 表头）' })
      return
    }
    setBusy(true)
    try {
      const r = await api<any>('/api/import/products', 'POST', { csv: importText })
      setMsg({
        ok: true,
        text: `导入完成：新增 ${r.inserted}、跳过重复 ${r.skipped}、格式错 ${r.bad}`,
      })
      setImportText('')
      load()
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function runSlowAgent() {
    setBusy(true)
    setMsg(null)
    try {
      setSlowAns(await api<any>('/api/ai/agent/slowmov', 'POST', {}))
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4 mt-5">
      {msg && <Toast ok={msg.ok} text={msg.text} />}

      <Panel
        title="销量热度榜（ZSet · 每笔出库自动上榜）"
        actions={<span className="text-[11px] text-[#9ca3af]">驱动补货与陈列</span>}
        bleed
      >
        {hot.length === 0 ? (
          <Empty text="暂无出库记录，卖出即上榜" />
        ) : (
          <div className="max-h-[260px] overflow-y-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>排名</th>
                  <th>SKU</th>
                  <th>商品</th>
                  <th>热度分</th>
                </tr>
              </thead>
              <tbody>
                {hot.map((h, i) => (
                  <tr key={h.id || h.product_id}>
                    <td>
                      <Tag tone={i < 3 ? 'bad' : i < 6 ? 'warn' : 'mute'}>#{i + 1}</Tag>
                    </td>
                    <td>{h.sku}</td>
                    <td>{h.name}</td>
                    <td className="tnum font-medium">{h.hot_score}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <div className="grid grid-cols-2 gap-4">
        <Panel
          title="ABC 分类（按库存资金占比）"
          actions={<span className="text-[11px] text-[#9ca3af]">A 类重点管</span>}
          bleed
        >
          {abc.length === 0 ? (
            <Empty text="暂无有库存商品" />
          ) : (
            <div className="max-h-[260px] overflow-y-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>库存资金</th>
                    <th>累计占比</th>
                    <th>类别</th>
                  </tr>
                </thead>
                <tbody>
                  {abc.slice(0, 8).map((r) => (
                    <tr key={r.sku}>
                      <td>{r.sku}</td>
                      <td>¥{Number(r.value).toFixed(0)}</td>
                      <td>{(Number(r.cum_share) * 100).toFixed(1)}%</td>
                      <td>
                        <Tag tone={r.abc === 'A' ? 'bad' : r.abc === 'B' ? 'warn' : 'mute'}>
                          {r.abc} 类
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
          title="呆滞库存（90 天无动销）"
          actions={
            <button className="btn btn-ok" disabled={busy} onClick={runSlowAgent}>
              AI 清理建议
            </button>
          }
          bleed
        >
          {slowAns ? (
            <div className="px-4 py-3 text-[13px] leading-relaxed whitespace-pre-wrap text-[#374151]">
              {slowAns.answer}
            </div>
          ) : slow.length === 0 ? (
            <Empty text="没有呆滞品，周转健康" />
          ) : (
            <div className="max-h-[260px] overflow-y-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>库存</th>
                    <th>占用资金</th>
                    <th>最后动销</th>
                  </tr>
                </thead>
                <tbody>
                  {slow.slice(0, 6).map((r) => (
                    <tr key={r.sku}>
                      <td>{r.sku}</td>
                      <td>{r.qty}</td>
                      <td>¥{Number(r.value).toFixed(0)}</td>
                      <td className="text-[12px]">{String(r.last_move).slice(0, 10)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <Panel
        title="数据交换（CSV / Excel）"
        actions={
          <div className="flex gap-2">
            <button className="btn btn-ghost" onClick={exportCsv}>
              导出 CSV
            </button>
            <button className="btn btn-ghost" onClick={exportXlsx}>
              导出 Excel
            </button>
            <button className="btn btn-ok" disabled={busy || !canWrite} onClick={importCsv}>
              导入 CSV 文本
            </button>
            <button
              className="btn btn-ok"
              disabled={busy || !canWrite}
              onClick={() => xlsxRef.current?.click()}
            >
              导入 Excel 文件
            </button>
            <input
              ref={xlsxRef}
              type="file"
              accept=".xlsx,.xls"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void importXlsx(f)
                e.target.value = ''
              }}
            />
          </div>
        }
      >
        <textarea
          className="input w-full h-20 font-mono text-[12px]"
          placeholder={
            'sku,name,category,unit_price,cost_price,safety_qty\nSKU-100,加湿器,生活电器,199,120,10'
          }
          value={importText}
          onChange={(e) => setImportText(e.target.value)}
        />
        <div className="mt-1 text-[11px] text-[#9ca3af]">
          CSV 文本粘贴或 Excel 文件直传均可；已有 SKU 自动跳过（幂等）。CSV 带 BOM 不乱码，Excel 为
          .xlsx 原生格式。
        </div>
      </Panel>
    </div>
  )
}
