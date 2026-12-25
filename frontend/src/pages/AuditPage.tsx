// 功能：操作日志——关键变更记录 + 操作者/动作过滤（工程项 D）
// 数据流向：GET /api/audit?limit=30&actor=&action=
// 数据形状：{actor,action,target_id,after_val} → actionCn/resultCn 中文
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { actionCn, resultCn } from '../lib/status'
import { Empty, PageHead, Panel } from '../components/ui'

export default function AuditPage() {
  const [rows, setRows] = useState<any[]>([])
  const [actor, setActor] = useState('')
  const [action, setAction] = useState('')
  const [chain, setChain] = useState<string>('')

  const load = useCallback(() => {
    const qs = new URLSearchParams({ limit: '30' })
    if (actor.trim()) qs.set('actor', actor.trim())
    if (action.trim()) qs.set('action', action.trim())
    api<any[]>(`/api/audit?${qs}`)
      .then(setRows)
      .catch(() => {})
  }, [actor, action])

  useEffect(() => {
    load()
  }, [load])

  async function verifyChain() {
    setChain('校验中…')
    try {
      const r = await api<any>('/api/audit/verify')
      setChain(
        r.ok
          ? `✓ 链完整：校验 ${r.checked} 条，存量 legacy ${r.legacy} 条`
          : `✗ 第 ${r.broken_id} 条断裂（${r.checked} 条已校验）`,
      )
    } catch (e: any) {
      setChain('校验失败：' + e.message)
    }
  }

  return (
    <div className="space-y-5">
      <PageHead
        title="操作日志"
        desc="谁在什么时候改了哪张单"
        actions={
          <div className="flex gap-2">
            <input
              className="input w-36"
              placeholder="按操作者过滤"
              value={actor}
              onChange={(e) => setActor(e.target.value)}
            />
            <input
              className="input w-40"
              placeholder="按动作过滤 e.g. PAY"
              value={action}
              onChange={(e) => setAction(e.target.value)}
            />
            <button className="btn btn-ghost" onClick={verifyChain}>
              校验哈希链
            </button>
          </div>
        }
      />
      {chain && (
        <div
          className={`text-[13px] px-3 py-2 rounded-lg border ${
            chain.startsWith('✓')
              ? 'bg-[#ecfdf5] border-[#a7f3d0] text-[#047857]'
              : chain.startsWith('✗')
                ? 'bg-[#fef2f2] border-[#fecaca] text-[#b91c1c]'
                : 'bg-[#f9fafb] border-[#e5e7eb] text-[#6b7280]'
          }`}
        >
          {chain}
        </div>
      )}
      <Panel title="操作记录" bleed>
        <div className="max-h-[420px] overflow-y-auto">
          <table className="table">
            <thead>
              <tr>
                <th>操作者</th>
                <th>动作</th>
                <th>对象</th>
                <th className="text-right">结果</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a, i) => (
                <tr key={a.id ?? i}>
                  <td>{a.actor}</td>
                  <td className="text-[#4b5563]">{actionCn(a.action)}</td>
                  <td className="font-mono text-[12px] text-[#9ca3af]">{a.target_id}</td>
                  <td className="text-right max-w-[240px] truncate">
                    {resultCn(a.action, a.after_val)}
                  </td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={4}>
                    <Empty text="暂无记录" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  )
}
