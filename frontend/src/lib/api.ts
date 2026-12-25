// 功能：REST 客户端——JWT 注入 + 统一 {code,msg,data} 解包
// 数据流向：页面 → api() → Vite 代理 → Java:8081 → Result JSON
// 数据形状：登录返回 {code:0,data:{token,role,username}}；业务失败 code!=0

export type Role = 'VIEWER' | 'OPERATOR' | 'ADMIN'

export interface Session {
  token: string
  role: Role
  username: string
}

const KEY = 'jxc_session'

export function getSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as Session) : null
  } catch {
    return null
  }
}

export function setSession(s: Session | null) {
  if (s) localStorage.setItem(KEY, JSON.stringify(s))
  else localStorage.removeItem(KEY)
}

export class ApiError extends Error {
  code: number
  constructor(code: number, msg: string) {
    super(msg)
    this.code = code
  }
}

export async function api<T = any>(
  path: string,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' = 'GET',
  body?: unknown,
): Promise<T> {
  const s = getSession()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (s?.token) headers.Authorization = `Bearer ${s.token}`

  const res = await fetch(path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

  let json: any
  try {
    json = await res.json()
  } catch {
    throw new ApiError(res.status, `HTTP ${res.status}`)
  }

  // Java 统一 Result；部分 AI 直连形状不同
  if (json && typeof json === 'object' && 'code' in json) {
    if (json.code !== 0) {
      if (json.code === 401) setSession(null)
      throw new ApiError(json.code, json.msg || '请求失败')
    }
    return json.data as T
  }
  return json as T
}

export async function login(username: string, password: string): Promise<Session> {
  const data = await api<{ token: string; role: Role; username: string }>(
    '/api/auth/login',
    'POST',
    { username, password },
  )
  const s: Session = { token: data.token, role: data.role, username: data.username }
  setSession(s)
  return s
}
