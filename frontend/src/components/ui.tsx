// 功能：共享 UI 原语——页面头/面板/统计/标签/空态（结构层统一）
// 数据流向：各 Page 组合使用；无接口
import type { ReactNode } from 'react'

export function PageHead({
  title,
  desc,
  actions,
}: {
  title: string
  desc?: string
  actions?: ReactNode
}) {
  return (
    <div className="page-head">
      <div>
        <h1 className="page-title">{title}</h1>
        {desc && <p className="page-desc">{desc}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  )
}

export function Panel({
  title,
  actions,
  children,
  className = '',
  bleed = false,
}: {
  title?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
  /** 表格等需要贴边时跳过 body 内边距 */
  bleed?: boolean
}) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions) && (
        <div className="panel-head">
          <h2 className="panel-title">{title}</h2>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </div>
      )}
      {bleed ? children : <div className="panel-body">{children}</div>}
    </section>
  )
}

export function Stat({
  label,
  value,
  unit,
  hint,
  accent = false,
}: {
  label: string
  value: ReactNode
  unit?: string
  hint?: string
  accent?: boolean
}) {
  // accent 用内联渐变：.panel 的 background 简写会清掉 Tailwind 渐变图（白底白字=空白卡）
  return (
    <div
      className={accent ? 'p-5 rounded-xl border border-transparent text-white' : 'panel p-5'}
      style={
        accent ? { background: 'linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%)' } : undefined
      }
    >
      <div className={`text-[12px] ${accent ? 'text-white/70' : 'text-[#9ca3af]'}`}>{label}</div>
      <div
        className={`mt-2 text-[28px] font-bold tracking-tight tnum leading-none ${
          accent ? 'text-white' : 'text-[#111827]'
        }`}
      >
        {value}
        {unit && (
          <span
            className={`text-[13px] font-medium ml-1.5 ${accent ? 'text-white/60' : 'text-[#9ca3af]'}`}
          >
            {unit}
          </span>
        )}
      </div>
      {hint && (
        <div className={`mt-2 text-[11px] ${accent ? 'text-white/50' : 'text-[#9ca3af]'}`}>
          {hint}
        </div>
      )}
    </div>
  )
}

export function Tag({
  children,
  tone = 'mute',
}: {
  children: ReactNode
  tone?: 'brand' | 'ok' | 'warn' | 'bad' | 'mute'
}) {
  return <span className={`tag tag-${tone}`}>{children}</span>
}

export function Empty({ text }: { text: string }) {
  return <div className="py-12 text-center text-[13px] text-[#9ca3af]">{text}</div>
}

export function Toast({ ok, text }: { ok: boolean; text: string }) {
  return (
    <div
      className={`rounded-lg px-4 py-2.5 text-[13px] border ${
        ok
          ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
          : 'bg-red-50 border-red-200 text-red-700'
      }`}
    >
      {text}
    </div>
  )
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-[13px] text-[#6b7280] py-2">
      <span className="spin inline-block w-4 h-4 border-2 border-[#4f46e5] border-t-transparent rounded-full" />
      {label || '加载中…'}
    </div>
  )
}
