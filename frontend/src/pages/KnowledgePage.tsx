// 功能：制度知识库——自然语言问制度（多轮会话），返回依据与出处
// 数据流向：POST /api/ai/knowledge/ask {question,history[近3轮]} → 会话线程追加；GET/POST /api/knowledge
// 数据形状：ask → {answer,sources:[{title}]}；turns → [{q,a,sources}]；doc → {id,title,category,status}
import { useEffect, useState, useRef } from 'react'
import { api, getSession } from '../lib/api'
import { knowledgeStatus, statusTone } from '../lib/status'
import { Empty, PageHead, Panel, Tag, Toast } from '../components/ui'

// section：二级导航子页——'qa'=制度问答（只问） / 'docs'=知识文档（PDF/召回/列表维护）
export default function KnowledgePage({ section }: { section?: 'qa' | 'docs' } = {}) {
  const sec = section ?? 'qa'
  const [q, setQ] = useState('采购超过多少钱需要审批')
  // 多轮会话：每轮 {q,a,sources,citations}；提问时带近 3 轮 history + sessionId 给后端
  const [turns, setTurns] = useState<{ q: string; a: string; sources: any[]; citations?: any[] }[]>(
    [],
  )
  // 会话 id：sessionStorage 持久 → 刷新后从服务端恢复（摘要+近2轮）
  const [sid, setSid] = useState(() => {
    let s = sessionStorage.getItem('jxc_chat_sid')
    if (!s) {
      s = 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
      sessionStorage.setItem('jxc_chat_sid', s)
    }
    return s
  })
  const [sessList, setSessList] = useState<any[]>([])
  const [showHist, setShowHist] = useState(false)
  const [docs, setDocs] = useState<any[]>([])
  const [showCite, setShowCite] = useState<{ qi: string; title: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({ title: '', category: '流程', content: '' })
  const [editId, setEditId] = useState<number | null>(null)
  const role = getSession()?.role
  const canWrite = role === 'OPERATOR' || role === 'ADMIN'

  useEffect(() => {
    api<any[]>('/api/knowledge')
      .then(setDocs)
      .catch(() => {})
    // 恢复服务端会话（刷新不丢）+ 拉最近会话列表
    api<any>(`/api/ai/knowledge/session/${sid}`)
      .then((s) => {
        const restored = (s?.turns || []).map((t: any) => ({
          q: t.q || '',
          a: t.a || '',
          sources: [],
          citations: [],
        }))
        if (restored.length) setTurns(restored)
      })
      .catch(() => {})
    api<any>('/api/ai/knowledge/sessions')
      .then((r) => setSessList(r?.sessions || []))
      .catch(() => {})
  }, [sid])

  // 切换历史会话：换 sid → 存 sessionStorage → 重拉历史（useEffect 依赖 sid 自动触发）
  function switchSession(newSid: string) {
    if (newSid === sid) return
    sessionStorage.setItem('jxc_chat_sid', newSid)
    setSid(newSid)
    setTurns([])
    setShowHist(false)
  }

  // 新会话：生成新 sid
  function newSession() {
    const s = 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
    sessionStorage.setItem('jxc_chat_sid', s)
    setSid(s)
    setTurns([])
    setShowHist(false)
  }

  async function ask() {
    const text = q.trim()
    if (!text || busy) return
    setBusy(true)
    setErr('')
    try {
      const history = turns.slice(-3).map((t) => ({ question: t.q, answer: t.a }))
      // SSE 流式：逐句打字机渲染，done 时补 sources/citations
      const token = (await import('../lib/api')).getSession()?.token || ''
      const resp = await fetch('/api/ai/knowledge/ask_stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ question: text, history, sessionId: sid }),
      })
      if (!resp.ok || !resp.body) throw new Error(`流式请求失败 ${resp.status}`)
      const reader = resp.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      let acc = ''
      // 先占位一轮，边收边渲染
      setTurns((prev) => [...prev, { q: text, a: '', sources: [], citations: [] }])
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() || ''
        for (const line of lines) {
          if (!line.trim()) continue
          try {
            const ev = JSON.parse(line)
            if (ev.type === 'delta') {
              acc += ev.text
              setTurns((prev) => {
                const next = [...prev]
                next[next.length - 1] = { ...next[next.length - 1], a: acc }
                return next
              })
            } else if (ev.type === 'done') {
              setTurns((prev) => {
                const next = [...prev]
                next[next.length - 1] = {
                  ...next[next.length - 1],
                  a: acc || ev.answer || '',
                  sources: ev.sources || [],
                  citations: ev.citations || [],
                }
                return next
              })
            }
          } catch {
            /* 半行忽略 */
          }
        }
      }
      setQ('')
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function vote(t: any, v: 'up' | 'down') {
    try {
      await api('/api/ai/knowledge/feedback', 'POST', {
        question: t.q,
        answer: t.a,
        vote: v,
        sourceDoc: t.sources?.[0]?.title || '',
      })
      setMsg({ ok: true, text: v === 'up' ? '已记录反馈' : '已记录，将纳入评测集改进' })
    } catch (e: any) {
      setErr(e.message)
    }
  }

  // 引用溯源：点 citation → 检索原文 → 展开 chunk（不跳页，行内抽屉）
  async function showOriginal(question: string, title: string) {
    try {
      const r: any = await api('/api/ai/knowledge/retrieve', 'POST', { question })
      const hits = r?.hits || r?.chunks || r?.sources || []
      const hit = hits.find((h: any) => h.title === title) || hits[0]
      if (hit) {
        setShowCite({ qi: question, title: hit.title || title, text: hit.text || '' })
      }
    } catch (e: any) {
      setErr(e.message)
    }
  }

  async function saveDoc(publish: boolean) {
    setErr('')
    if (!form.title.trim() || !form.content.trim()) {
      setErr('标题和正文不能为空')
      return
    }
    try {
      const r = await api<any>('/api/knowledge', 'POST', {
        id: editId,
        title: form.title,
        category: form.category,
        content: form.content,
      })
      const id = r.id
      if (publish) {
        await api(`/api/knowledge/${id}/publish`, 'POST', {})
      }
      setShowForm(false)
      setEditId(null)
      setForm({ title: '', category: '流程', content: '' })
      setMsg({ ok: true, text: publish ? '文档已保存并发布' : '草稿已保存' })
      const list = await api<any[]>('/api/knowledge')
      setDocs(list || [])
    } catch (e: any) {
      setErr(e.message)
    }
  }

  const [retQ, setRetQ] = useState('')
  const [pdfBusy, setPdfBusy] = useState(false)
  const pdfRef = useRef<HTMLInputElement | null>(null)
  const [retBusy, setRetBusy] = useState(false)
  const [retRes, setRetRes] = useState<any>(null)

  async function uploadPdf(file: File) {
    setPdfBusy(true)
    setMsg(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('scope', 'GLOBAL')
      fd.append('category', '导入')
      const token = (await import('../lib/api')).getSession()?.token || ''
      const resp = await fetch('/api/ai/knowledge/pdf', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: fd,
      })
      const data = await resp.json()
      if (data.code !== 0) throw new Error(data.msg || '上传失败')
      setMsg({ ok: true, text: `PDF 入库成功：${file.name} → ${data.data?.chunks ?? '?'} 个片段` })
    } catch (e: any) {
      setMsg({ ok: false, text: e.message })
    } finally {
      setPdfBusy(false)
    }
  }

  async function runRetrieve() {
    if (!retQ.trim()) return
    setRetBusy(true)
    try {
      setRetRes(await api<any>('/api/ai/knowledge/retrieve', 'POST', { question: retQ }))
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setRetBusy(false)
    }
  }

  const formRef = useRef<HTMLDivElement | null>(null)

  async function startEdit(d: any) {
    // 列表接口不含正文（51 篇全带太重）——先拉详情再开表单，否则正文永远为空
    setErr('')
    try {
      const full = await api<any>(`/api/knowledge/${d.id}`)
      setEditId(d.id)
      setForm({
        title: full.title ?? d.title,
        category: full.category ?? d.category,
        content: full.content || '',
      })
      setShowForm(true)
      // 表单在页面顶部、按钮在底部列表——滚动到表单避免“点了没反应”的观感
      requestAnimationFrame(() =>
        formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
      )
    } catch (e: any) {
      setErr(e.message)
    }
  }

  async function publish(id: number) {
    try {
      await api(`/api/knowledge/${id}/publish`, 'POST', {})
      setMsg({ ok: true, text: '文档已发布' })
      const list = await api<any[]>('/api/knowledge')
      setDocs(list || [])
    } catch (e: any) {
      setErr(e.message)
    }
  }

  async function unpublishDoc(id: number) {
    if (!window.confirm('下线该文档？将从检索索引中移除')) return
    try {
      await api(`/api/knowledge/${id}/unpublish`, 'POST', {})
      setMsg({ ok: true, text: '文档已下线（索引已移除）' })
      setDocs((await api<any[]>('/api/knowledge')) || [])
    } catch (e: any) {
      setErr(e.message)
    }
  }

  async function reindexDoc(id: number) {
    try {
      await api(`/api/knowledge/${id}/reindex`, 'POST', {})
      setMsg({ ok: true, text: '重建索引完成' })
    } catch (e: any) {
      setErr(e.message)
    }
  }
  return (
    <div className="space-y-5">
      <PageHead
        title={sec === 'qa' ? '制度问答' : '知识文档'}
        desc={sec === 'qa' ? '问审批阈值、补货规则，答案附出处' : 'PDF 入库 · 召回预览 · 文档维护'}
        actions={
          sec === 'docs' &&
          canWrite && (
            <button
              onClick={() => {
                setShowForm(!showForm)
                setEditId(null)
                setForm({ title: '', category: '流程', content: '' })
              }}
              className="btn btn-primary btn-sm"
            >
              {showForm ? '收起' : '新建文档'}
            </button>
          )
        }
      />

      {err && <Toast ok={false} text={err} />}
      {msg && !err && <Toast ok={msg.ok} text={msg.text} />}

      {sec === 'docs' && showForm && canWrite && (
        <div ref={formRef}>
          <Panel title={editId != null ? '编辑文档' : '新建文档'}>
            <div className="grid grid-cols-2 gap-3">
              <input
                className="field"
                placeholder="标题"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
              />
              <input
                className="field"
                placeholder="分类"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              />
            </div>
            <textarea
              rows={4}
              className="field mt-3"
              placeholder="正文（Markdown）"
              value={form.content}
              onChange={(e) => setForm({ ...form, content: e.target.value })}
            />
            <div className="mt-3 flex gap-2">
              <button onClick={() => saveDoc(false)} className="btn btn-ghost">
                保存草稿
              </button>
              <button onClick={() => saveDoc(true)} className="btn btn-ok">
                保存并发布
              </button>
            </div>
          </Panel>
        </div>
      )}

      {sec === 'qa' && (
        <Panel
          title="问制度"
          actions={
            <div className="flex items-center gap-2">
              <div className="relative">
                <button onClick={() => setShowHist(!showHist)} className="btn btn-ghost btn-sm">
                  历史会话 ▾
                </button>
                {showHist && (
                  <div className="absolute right-0 z-20 mt-1 w-64 rounded-lg border border-[#e5e7eb] bg-white p-2 shadow-lg">
                    <button
                      onClick={newSession}
                      className="mb-1 w-full rounded px-2 py-1.5 text-left text-[12px] text-[#4f46e5] hover:bg-[#eef2ff]"
                    >
                      ＋ 新会话
                    </button>
                    <div className="max-h-48 overflow-y-auto">
                      {sessList.length === 0 && (
                        <div className="px-2 py-1 text-[11px] text-[#9ca3af]">暂无历史</div>
                      )}
                      {sessList.map((s) => (
                        <button
                          key={s.session_id}
                          onClick={() => switchSession(s.session_id)}
                          className={`w-full rounded px-2 py-1.5 text-left text-[12px] hover:bg-[#f3f4f6] ${
                            s.session_id === sid ? 'bg-[#eef2ff] text-[#4f46e5]' : 'text-[#374151]'
                          }`}
                        >
                          <div className="truncate">{s.preview || '(空会话)'}</div>
                          <div className="text-[10px] text-[#9ca3af]">{s.turns} 轮</div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <button onClick={newSession} className="btn btn-ghost btn-sm">
                新会话
              </button>
            </div>
          }
        >
          <div className="flex gap-2">
            <input
              className="field flex-1"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && ask()}
              placeholder="试试：安全库存低于多少要补货 / 毛利怎么算"
            />
            <button onClick={ask} disabled={busy || !q.trim()} className="btn btn-primary">
              {busy ? '查询中…' : '提问'}
            </button>
          </div>

          {turns.length > 0 && (
            <div className="mt-4 max-h-[480px] space-y-4 overflow-y-auto border-t border-[#e5e7eb] pt-4">
              {turns.map((t, i) => (
                <div key={i}>
                  <div className="mb-2 flex justify-end">
                    <div className="max-w-[80%] rounded-lg bg-[#4f46e5] px-3 py-1.5 text-[13px] text-white">
                      {t.q}
                    </div>
                  </div>
                  <div className="whitespace-pre-wrap text-[15px] leading-relaxed text-[#111827]">
                    {t.a || '（无答案）'}
                  </div>
                  {!!t.sources?.length && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {t.sources.map((s: any, j: number) => (
                        <Tag key={j} tone="mute">
                          依据：{s.title}
                        </Tag>
                      ))}
                    </div>
                  )}
                  {!!t.citations?.length && (
                    <div className="mt-1.5 space-y-0.5">
                      {t.citations.slice(0, 5).map((c: any, j: number) => (
                        <div
                          key={j}
                          className="text-[11px] text-[#9ca3af] cursor-pointer hover:text-[#4f46e5]"
                          onClick={() => showOriginal(t.q, c.title)}
                        >
                          「{String(c.sent).slice(0, 40)}…」 → {c.title} 🔍
                        </div>
                      ))}
                    </div>
                  )}
                  {showCite && showCite.qi === t.q && (
                    <div className="mt-2 rounded-lg border border-[#e5e7eb] bg-[#f9fafb] px-3 py-2">
                      <div className="text-[11px] font-medium text-[#4f46e5]">
                        原文出处：{showCite.title}
                        <button
                          className="ml-2 text-[#9ca3af] hover:text-[#dc2626]"
                          onClick={() => setShowCite(null)}
                        >
                          ✕
                        </button>
                      </div>
                      <div className="mt-1 text-[12px] text-[#6b7280] line-clamp-6 whitespace-pre-wrap">
                        {showCite.text}
                      </div>
                    </div>
                  )}
                  <div className="mt-1.5 flex gap-3 text-[11px] text-[#9ca3af]">
                    <button onClick={() => vote(t, 'up')} className="hover:text-[#059669]">
                      👍 有用
                    </button>
                    <button onClick={() => vote(t, 'down')} className="hover:text-[#dc2626]">
                      👎 不准
                    </button>
                  </div>
                </div>
              ))}
              {busy && <div className="text-[12px] text-[#9ca3af]">思考中…</div>}
            </div>
          )}
        </Panel>
      )}

      {sec === 'docs' && (
        <>
          <div className="grid lg:grid-cols-2 gap-4">
            <Panel
              title="PDF 知识入库"
              actions={
                <div className="flex gap-2">
                  <input
                    ref={pdfRef}
                    type="file"
                    accept=".pdf"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) void uploadPdf(f)
                      e.target.value = ''
                    }}
                  />
                  <button
                    className="btn btn-ok"
                    disabled={pdfBusy}
                    onClick={() => pdfRef.current?.click()}
                  >
                    {pdfBusy ? '解析入库中…' : '上传 PDF'}
                  </button>
                  <span className="text-[11px] text-[#9ca3af]">
                    PyMuPDF 解析 · 扫描页 OCR · 自动切块入库
                  </span>
                </div>
              }
            >
              <div className="text-[12px] text-[#9ca3af]">
                支持文本型与扫描型 PDF；入库后即可被制度问答与召回预览检索到。
              </div>
            </Panel>

            <Panel
              title="召回预览（RAG 可解释性）"
              actions={<span className="text-[11px] text-[#9ca3af]">看检索真正捞到了哪些片段</span>}
            >
              <div className="flex gap-2">
                <input
                  className="input flex-1"
                  placeholder="输入问题，只检索不生成，例如：采购超过多少钱要审批"
                  value={retQ}
                  onChange={(e) => setRetQ(e.target.value)}
                />
                <button className="btn btn-primary" disabled={retBusy} onClick={runRetrieve}>
                  {retBusy ? '检索中…' : '召回预览'}
                </button>
              </div>
              {retRes && (
                <div className="mt-3 space-y-2 max-h-[240px] overflow-y-auto">
                  {(retRes.hits || retRes.chunks || retRes.sources || []).map(
                    (c: any, i: number) => (
                      <div
                        key={i}
                        className="rounded-lg border border-[#e5e7eb] bg-[#f9fafb] px-3 py-2"
                      >
                        <div className="text-[12px] font-medium text-[#4f46e5]">
                          {c.title || c.source || `片段 ${i + 1}`}
                          {c.score != null && (
                            <span className="ml-2 text-[#9ca3af]">
                              score {Number(c.score).toFixed(3)}
                            </span>
                          )}
                        </div>
                        <div className="text-[12px] text-[#6b7280] mt-0.5 line-clamp-3">
                          {c.text || c.content || JSON.stringify(c).slice(0, 200)}
                        </div>
                      </div>
                    ),
                  )}
                  {!(retRes.hits || []).length &&
                    !retRes.chunks?.length &&
                    !retRes.sources?.length && (
                      <div className="text-[12px] text-[#9ca3af]">没有召回片段（换个问法试试）</div>
                    )}
                </div>
              )}
            </Panel>
          </div>

          <Panel title="制度文档" bleed>
            <div className="max-h-[300px] overflow-y-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>标题</th>
                    <th>分类</th>
                    <th className="text-right">状态</th>
                  </tr>
                </thead>
                <tbody>
                  {docs.map((d) => (
                    <tr key={d.id}>
                      <td>
                        {d.title}
                        {canWrite && (
                          <span className="ml-2">
                            <button
                              onClick={() => startEdit(d)}
                              className="text-[11px] text-[#4f46e5] hover:underline mr-2"
                            >
                              编辑
                            </button>
                            {d.status !== 'PUBLISHED' && (
                              <button
                                onClick={() => publish(d.id)}
                                className="text-[11px] text-[#059669] hover:underline mr-2"
                              >
                                发布
                              </button>
                            )}
                            {d.status === 'PUBLISHED' && (
                              <button
                                onClick={() => unpublishDoc(d.id)}
                                className="text-[11px] text-[#dc2626] hover:underline mr-2"
                              >
                                下线
                              </button>
                            )}
                            <button
                              onClick={() => reindexDoc(d.id)}
                              className="text-[11px] text-[#9ca3af] hover:underline"
                            >
                              重建索引
                            </button>
                          </span>
                        )}
                      </td>
                      <td className="text-[#9ca3af]">{d.category}</td>
                      <td className="text-right">
                        <Tag tone={statusTone(d.status)}>{knowledgeStatus(d.status)}</Tag>
                      </td>
                    </tr>
                  ))}
                  {!docs.length && (
                    <tr>
                      <td colSpan={3}>
                        <Empty text="暂无文档" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
    </div>
  )
}
