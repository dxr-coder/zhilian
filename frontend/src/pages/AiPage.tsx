// 功能：智能问数——预设例句 + 经营问数/智能体双模式 + 结果展示
// 数据流向：点例句或输入 → POST /api/ai/nl2query 或 /api/ai/agent/ask → 答案
// 数据形状：{answer,rows?:[{dim,value}],steps?:[{action,thought}],plan?:[tool]}
import { useState } from 'react'
import { api } from '../lib/api'
import { PageHead, Panel, Spinner } from '../components/ui'

type Mode = 'nl' | 'agent'

const PRESETS: Record<Mode, { q: string; hint: string }[]> = {
  nl: [
    { q: '上月毛利多少', hint: '单值总额' },
    { q: '前天卖了多少', hint: '口语时间' },
    { q: '华东本月销售额', hint: '地区过滤' },
    { q: '前3名品类销售额', hint: 'TopN' },
    { q: '本月比上月毛利怎么样', hint: '环比' },
    { q: '毛利和销售额分别是多少', hint: '两指标' },
    { q: '各品类销售额占比', hint: '占比' },
    { q: '近7天销量趋势', hint: '按天趋势' },
    { q: '按月销售额', hint: '月汇总' },
  ],
  agent: [
    { q: '现在库存还有多少', hint: '查库存' },
    { q: '回款率怎么样', hint: '财务汇总' },
    { q: '采购超过多少钱需要审批', hint: '查制度' },
    { q: '生成补货建议', hint: '库存建议' },
    { q: '有哪些调拨单', hint: '调拨列表' },
    { q: '总账试算平不平衡', hint: '试算平衡' },
    { q: '上月毛利多少，库存够不够', hint: '组合问题' },
  ],
}

const MODE_INFO: Record<Mode, { title: string; desc: string }> = {
  nl: {
    title: '经营问数',
    desc: '口语随便问：前天/上周/华东/品类都认；认不出会告诉你能查什么。',
  },
  agent: {
    title: '智能体',
    desc: '库存、制度、回款、调拨、发票、总账自己选工具查。',
  },
}

function toolLabel(a: string) {
  const m: Record<string, string> = {
    nl2query: '查询经营数据',
    knowledge: '检索制度文档',
    stock_snapshot: '读取库存',
    finance_summary: '读取财务汇总',
    audit_tail: '读取操作记录',
    metrics_catalog: '查看指标目录',
    ocr: '识别单据字段',
    suggest: '生成库存建议',
    transfer_list: '查询调拨单',
    trial_balance: '总账试算平衡',
    invoice_list: '查询发票',
    store_list: '查询门店',
    FINISH: '汇总回答',
  }
  return m[a] || a
}

export default function AiPage() {
  const [mode, setMode] = useState<Mode>('nl')
  const [q, setQ] = useState(PRESETS.nl[0].q)
  const [result, setResult] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function ask(question?: string) {
    const text = (question ?? q).trim()
    if (!text) return
    setQ(text)
    setBusy(true)
    setErr('')
    setResult(null)
    try {
      const path = mode === 'nl' ? '/api/ai/nl2query' : '/api/ai/agent/ask'
      setResult(await api(path, 'POST', { question: text }))
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  function switchMode(m: Mode) {
    setMode(m)
    setResult(null)
    setErr('')
    setQ(PRESETS[m][0].q)
  }

  const answer = result?.answer
  const rows = result?.rows
  const steps = result?.steps
  const plan = result?.plan
  const isErr = result?.status === 'error'

  return (
    <div className="space-y-5">
      <PageHead title="AI 问数" desc="经营数据随口问，智能体可自行选工具" />

      <Panel>
        <div className="flex gap-1 p-1 bg-[#f3f4f6] rounded-lg w-fit mb-4">
          {(
            [
              ['nl', '经营问数'],
              ['agent', '智能体'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => switchMode(id)}
              className={`px-4 py-2 rounded-md text-[13px] font-medium transition ${
                mode === id
                  ? 'bg-white text-[#111827] shadow-sm'
                  : 'text-[#9ca3af] hover:text-[#4b5563]'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="text-[13px] text-[#9ca3af] leading-relaxed">
          <span className="text-[#111827] font-medium">{MODE_INFO[mode].title}：</span>
          {MODE_INFO[mode].desc}
        </div>
      </Panel>

      <div>
        <div className="text-[12px] text-[#9ca3af] mb-2">点一句试试，也可以自己打</div>
        <div className="flex flex-wrap gap-2">
          {PRESETS[mode].map((p) => (
            <button
              key={p.q}
              onClick={() => ask(p.q)}
              disabled={busy}
              className="group bg-white border border-[#e5e7eb] rounded-full px-3.5 py-2 text-[13px] text-[#4b5563] hover:border-[#4f46e5] hover:text-[#4f46e5] transition disabled:opacity-50 text-left"
            >
              <span>{p.q}</span>
              <span className="ml-2 text-[11px] text-[#9ca3af] group-hover:text-[#a5b4fc]">
                {p.hint}
              </span>
            </button>
          ))}
        </div>
      </div>

      <Panel title="提问">
        <div className="flex gap-2">
          <input
            className="field flex-1"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && ask()}
            placeholder={
              mode === 'nl'
                ? '试试：前天卖了多少 / 有多少客户买过货 / 哪个地区卖得最多…'
                : '试试：库存够不够 / 要审批吗 / 有哪些调拨单…'
            }
          />
          <button
            onClick={() => ask()}
            disabled={busy || !q.trim()}
            className="btn btn-primary px-6"
          >
            {busy ? '思考中…' : '提问'}
          </button>
        </div>

        {err && (
          <div className="mt-4">
            <div className="rounded-lg px-4 py-2.5 text-[13px] border bg-red-50 border-red-200 text-red-700">
              {err}
            </div>
          </div>
        )}

        {busy && (
          <div className="mt-5 border-t border-[#e5e7eb] pt-5">
            <Spinner label="正在理解问题并查找答案…" />
          </div>
        )}

        {answer && !busy && (
          <div className="mt-5 border-t border-[#e5e7eb] pt-5">
            <div className="text-[12px] text-[#9ca3af] mb-2">答案</div>
            <div
              className={`text-[15px] leading-relaxed whitespace-pre-wrap rounded-lg px-3 py-2 ${
                isErr ? 'bg-red-50 text-red-700' : 'text-[#111827]'
              }`}
            >
              {answer}
            </div>
            {result?.sql && !isErr && (
              <details className="mt-3 text-[12px] text-[#6b7280]">
                <summary className="cursor-pointer select-none text-[#9ca3af] hover:text-[#4b5563]">
                  查看执行的 SQL 与说明
                </summary>
                {result.explain && <div className="mt-1.5 text-[#4b5563]">{result.explain}</div>}
                <pre className="mt-1.5 p-2.5 bg-[#f6f7fb] border border-[#e5e7eb] rounded-lg overflow-x-auto font-mono text-[11px] leading-relaxed">
                  {result.sql}
                </pre>
              </details>
            )}

            {!!rows?.length && (
              <div className="mt-5">
                <div className="text-[12px] text-[#9ca3af] mb-2">结果</div>
                <table className="table">
                  <thead>
                    <tr>
                      <th>维度</th>
                      <th className="text-right">数值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r: any, i: number) => (
                      <tr key={i}>
                        <td className="text-[#4b5563]">{r.dim ?? '合计'}</td>
                        <td className="text-right font-medium tnum">{r.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {!!plan?.length && (
              <div className="mt-4 text-[12px] text-[#9ca3af]">
                准备：{plan.map(toolLabel).join(' · ')}
              </div>
            )}

            {!!steps?.length && (
              <div className="mt-4">
                <div className="text-[12px] text-[#9ca3af] mb-2">处理步骤</div>
                <ol className="space-y-2">
                  {steps.map((s: any, i: number) => (
                    <li key={i} className="flex items-start gap-3 text-[13px]">
                      <span className="mt-0.5 w-5 h-5 shrink-0 rounded-full bg-[#eef2ff] text-[#4f46e5] text-[11px] font-medium flex items-center justify-center">
                        {i + 1}
                      </span>
                      <span className="text-[#111827]">
                        {s.thought || toolLabel(s.action)}
                        <span className="text-[#9ca3af] ml-2">· {toolLabel(s.action)}</span>
                      </span>
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        )}
      </Panel>
    </div>
  )
}
