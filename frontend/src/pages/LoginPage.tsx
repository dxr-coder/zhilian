// 功能：登录页——左品牌右表单（浅色结构）
// 数据流向：POST /api/auth/login → Session → App
import { useState } from 'react'
import { login, type Session } from '../lib/api'

const DEMO = [
  ['admin', 'admin123', '管理员'],
  ['operator', 'op123', '业务员'],
  ['viewer', 'view123', '只读'],
] as const

export default function LoginPage({ onLogin }: { onLogin: (s: Session) => void }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('admin123')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      onLogin(await login(username, password))
    } catch (e: any) {
      setErr(e.message || '登录失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-h-screen grid lg:grid-cols-2">
      {/* 品牌区 */}
      <div className="hidden lg:flex flex-col justify-between p-12 bg-[#111827] text-white relative overflow-hidden">
        <div className="absolute -right-24 -top-24 w-80 h-80 rounded-full bg-[#4f46e5]/30 blur-3xl" />
        <div className="absolute -left-16 bottom-0 w-64 h-64 rounded-full bg-[#22d3ee]/15 blur-3xl" />
        <div className="relative text-sm font-semibold tracking-wide text-white/60">JinxiaoCun</div>
        <div className="relative max-w-md">
          <div className="tag tag-brand mb-4">小家电 · 中心仓</div>
          <h1 className="text-[36px] leading-[1.15] font-bold tracking-tight">
            库存、回款、
            <br />
            <span className="text-[#a5b4fc]">经营问答</span>
            一套管完
          </h1>
          <p className="mt-4 text-white/55 text-[15px] leading-relaxed">
            采购到门店补货全链路，经营数据随口问，
            <br />
            制度文档即刻查，发票图片自动识别。
          </p>
        </div>
        <div className="relative flex gap-6 text-[11px] text-white/35">
          <span>多仓调拨</span>
          <span>开票总账</span>
          <span>序列号</span>
          <span>智能问答</span>
        </div>
      </div>

      {/* 表单区 */}
      <div className="flex items-center justify-center p-8 bg-[#f6f7fb]">
        <form onSubmit={submit} className="w-full max-w-[360px] rise">
          <div className="lg:hidden flex items-center gap-2 mb-6">
            <div className="w-8 h-8 rounded-lg bg-[#4f46e5] text-white flex items-center justify-center text-sm font-bold">
              进
            </div>
            <span className="font-semibold text-[#111827]">进销存中台</span>
          </div>

          <h1 className="text-[22px] font-bold text-[#111827] tracking-tight">登录</h1>
          <p className="text-[13px] text-[#9ca3af] mt-1 mb-6">选择体验账号，或输入分配给你的凭据</p>

          <label className="label">账号</label>
          <input
            className="field mb-4"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
          />

          <label className="label">密码</label>
          <input
            type="password"
            className="field mb-5"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
          />

          {err && (
            <div className="mb-4">
              <div className="tag tag-bad">{err}</div>
            </div>
          )}

          <button type="submit" disabled={busy} className="btn btn-primary w-full">
            {busy ? '登录中…' : '进入系统'}
          </button>

          <div className="mt-6 grid grid-cols-3 gap-2">
            {DEMO.map(([u, p, r]) => (
              <button
                key={u}
                type="button"
                onClick={() => {
                  setUsername(u)
                  setPassword(p)
                }}
                className="panel px-3 py-2.5 text-left hover:border-[#4f46e5] transition"
              >
                <div className="text-[11px] text-[#9ca3af]">{r}</div>
                <div className="text-[13px] font-medium text-[#111827] mt-0.5">{u}</div>
              </button>
            ))}
          </div>
        </form>
      </div>
    </div>
  )
}
