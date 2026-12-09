import axios, { type AxiosRequestConfig } from 'axios'
import { useSession } from '@/stores/session'

/** 允许在单次请求里跳过自动附带 student_id */
declare module 'axios' {
  interface AxiosRequestConfig {
    /** 设为 true 可跳过自动附带 student_id */
    __skipStudentId?: boolean
  }
}

/** 开发环境：固定走相对路径（交给 Vite 代理）；生产才读取 VITE_API_BASE */
const baseURL = import.meta.env.DEV ? '' : (import.meta.env.VITE_API_BASE || '')

function stripLeadingApiWhenExternalBase(url: string, base: string): string {
  if (!url || !base || !/^https?:\/\//i.test(base)) return url
  if (url.startsWith('/api/')) return url.slice(4)
  if (url === '/api') return '/'
  return url
}

const instance = axios.create({
  baseURL,
  timeout: 15000,
  // 统一的 params 序列化，数组 → a=1&a=2
  paramsSerializer: (params) => {
    const usp = new URLSearchParams()
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v === undefined || v === null) return
      if (Array.isArray(v)) v.forEach((item) => usp.append(k, String(item)))
      else usp.append(k, String(v))
    })
    return usp.toString()
  },
  withCredentials: false,
})

// --------- 工具：是否需要自动附带 student_id ----------
const NEED_ID_WHITE_LIST =
  /^(?:\/)?(?:api\/)?(overview|mistakes|records|snapshots|knowledge|ai-plan)/i
const EXCLUDE_ID_LIST = [
  /^(?:\/)?(?:api\/)?students(?:\/|$)/i,
  /^(?:\/)?(?:api\/)?classes(?:\/|$)/i,
]

function shouldAttachStudentId(config: AxiosRequestConfig) {
  const url = (config.url || '').toString()
  if (!url) return false
  if (config.__skipStudentId) return false
  if (EXCLUDE_ID_LIST.some((r) => r.test(url))) return false
  return NEED_ID_WHITE_LIST.test(url)
}

// ✅ 请求拦截
instance.interceptors.request.use((config) => {
  try {
    const rawU = String(config.url || '')
    const u = stripLeadingApiWhenExternalBase(rawU, String(baseURL || ''))
    if (u !== rawU) config.url = u

    const session = useSession()

    // 保证 headers 可写
    config.headers = config.headers || {}
    ;(config.headers as Record<string, string>)['X-Student-Data-Scope'] = session?.isDemo ? 'virtual' : 'formal'
    if (session?.isDemo) {
      try {
        const sessionKey = sessionStorage.getItem('ai_demo_session_key') || ''
        if (sessionKey) {
          ;(config.headers as Record<string, string>)['X-Demo-Session-Key'] = sessionKey
        }
      } catch {}
    }

    // 1) 附带 token（如有）
    if (session?.token) {
      ;(config.headers as Record<string, string>)['Authorization'] = `Bearer ${session.token}`
    }

    // 2) 自动附带 student_id（仅白名单接口，且未显式传入）
    const needStudentId = shouldAttachStudentId(config)
    const hasStudentId =
      !!config.params && Object.prototype.hasOwnProperty.call(config.params, 'student_id')

    if (needStudentId && !hasStudentId && session?.studentId) {
      config.params = { ...(config.params || {}), student_id: session.studentId }
    }
  } catch {
    // SSR/初始化阶段忽略
  }
  return config
})

// ✅ 响应拦截（保持你的风格）
instance.interceptors.response.use(
  (res) => res.data,
  (err) => {
    if (err?.response?.status === 401) {
      console.warn('未登录或登录已过期')
    }
    return Promise.reject(err)
  }
)

export default instance
