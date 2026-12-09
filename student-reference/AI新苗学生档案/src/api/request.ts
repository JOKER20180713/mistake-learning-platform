// src/api/request.ts
import axios, { AxiosError, AxiosRequestConfig } from 'axios'
import { useSession } from '@/stores/session'

// ====== 基地址：优先 .env 的 VITE_API_BASE，否则走 /api 由 Vite 代理到后端 ======
const rawBase = (import.meta.env.VITE_API_BASE || '').trim()
const BASE = rawBase || '/api'

if ((window as any).Capacitor?.isNativePlatform?.() && !rawBase) {
  console.error('[AI新苗] Android 构建缺少 VITE_API_BASE，请使用 .env.android 配置后端地址。')
}

const request = axios.create({
  baseURL: BASE,
  timeout: 15000,
  withCredentials: true, // 使用后端会话/Cookie 必开
  headers: {
    'X-Requested-With': 'XMLHttpRequest',
  },
})

/** 生产环境 base 为 https://api.xxx/jxapi 时，路径不要再带 /api（否则变成 /jxapi/api/...） */
function stripLeadingApiWhenExternalBase(url: string, base: string): string {
  if (!url || !/^https?:\/\//i.test(base)) return url
  if (url.startsWith('/api/')) return url.slice(4)
  if (url === '/api') return '/'
  return url
}

// 不需要自动附带 student_id 的接口（登录/绑定/登出/自检等）
const SKIP_AUTO_SID: RegExp[] = [
  /^\/auth\/login\b/i,
  /^\/auth\/register\b/i,
  /^\/auth\/bind\b/i,
  /^\/auth\/bind-student\b/i,
  /^\/auth\/unbind-student\b/i,
  /^\/auth\/logout\b/i,
  /^\/auth\/me\b/i,
  // 仅匹配 /ai/xxx（如 OCR），勿用 /ai\b 以免误伤 /ai-plan
  /^\/ai\//i,
]

// 简单判断是否普通对象
const isPlainObject = (v: any) => Object.prototype.toString.call(v) === '[object Object]'

// 从本地缓存兜底读取 student_id
function readStudentIdFromLocal(): string | undefined {
  try {
    const raw = localStorage.getItem('ai_student_profile')
    if (!raw) return undefined
    const obj = JSON.parse(raw)
    const sid = obj?.id
    return sid ? String(sid) : undefined
  } catch {
    return undefined
  }
}

// 将 HeadersLike 转为普通对象（某些环境下 config.headers 可能是 Headers）
function normalizeHeaders(h: any): Record<string, any> {
  if (!h) return {}
  if (typeof h.get === 'function' && typeof h.entries === 'function') {
    try {
      return Object.fromEntries(h.entries())
    } catch {
      return {}
    }
  }
  return h as Record<string, any>
}

// —— 请求拦截器：自动附加 student_id —— //
request.interceptors.request.use((config: AxiosRequestConfig<any> & { url?: string }) => {
  try {
    const rawUrl = String(config.url || '')
    const url = stripLeadingApiWhenExternalBase(rawUrl, BASE)
    if (url !== rawUrl) config.url = url

    // 绝对 URL（http/https）不处理
    if (/^https?:\/\//i.test(url)) return config

    // 读会话；会话未就绪时再从本地兜底
    let sid: string | undefined
    let isDemo = false
    try {
      const session = useSession?.()
      sid = session?.studentId ? String(session.studentId) : undefined
      isDemo = Boolean(session?.isDemo)
    } catch {
      sid = undefined
    }

    // 数据库作用域必须由真实/演示会话显式声明，不能再由学生 ID
    // 推断。吕弈德既是真实学生又曾被用作演示模板，仅按 ID 路由会
    // 把真实错题写入每天重置的虚拟库。
    config.headers = config.headers || {}
    ;(config.headers as Record<string, string>)['X-Student-Data-Scope'] = isDemo ? 'virtual' : 'formal'
    if (isDemo) {
      try {
        const sessionKey = sessionStorage.getItem('ai_demo_session_key') || ''
        if (sessionKey) {
          ;(config.headers as Record<string, string>)['X-Demo-Session-Key'] = sessionKey
        }
      } catch {}
    }

    // 跳过无需附带 student_id 的接口
    if (SKIP_AUTO_SID.some(re => re.test(url))) return config
    if (!sid) sid = readStudentIdFromLocal()

    // 没有可用的 student_id 就不处理（让请求自行报 400）
    if (!sid) return config

    const method = (config.method || 'get').toLowerCase()

    // —— GET / DELETE：写 params；当未传或传了空串才补 —— //
    if (method === 'get' || method === 'delete') {
      const p: any = config.params || {}
      const needFill = !('student_id' in p) || p.student_id === undefined || p.student_id === null || p.student_id === ''
      if (needFill) p.student_id = sid
      config.params = p
      return config
    }

    // —— 其他方法（POST/PUT/PATCH）：塞到 data；FormData 或 multipart 跳过 —— //
    const headersObj = normalizeHeaders(config.headers)
    const ct = String(headersObj['Content-Type'] || headersObj['content-type'] || '')
    const isMultipart =
      ct.includes('multipart/form-data') ||
      (typeof FormData !== 'undefined' && config.data instanceof FormData)
    if (isMultipart) return config

    if (config.data == null) {
      config.data = { student_id: sid }
    } else if (isPlainObject(config.data)) {
      const d = config.data as Record<string, any>
      const needFill = !('student_id' in d) || d.student_id === undefined || d.student_id === null || d.student_id === ''
      if (needFill) config.data = { student_id: sid, ...d }
    }
  } catch {
    // 忽略所有拦截器内部错误，避免影响请求
  }
  return config
})

// —— 响应拦截器 —— //
request.interceptors.response.use(
  (resp) => {
    // 直接返回后端 JSON 对象（一般是 { ok, data, ... }）
    return resp.data
  },
  (error: AxiosError) => {
    const status = error.response?.status
    if (status === 401 || status === 403) {
      // 未登录或无权限：跳转登录页（保留当前地址以便登录后回跳）
      const base = import.meta.env.BASE_URL
      const loginPath = `${base}login`
      const routePath = location.pathname.startsWith(base) ? `/${location.pathname.slice(base.length)}` : '/knowledge'
      const cur = encodeURIComponent(routePath + location.search + location.hash)
      if (location.pathname !== loginPath) {
        location.href = `${loginPath}?redirect=${cur}`
      }
    }
    return Promise.reject(error)
  }
)

export default request
