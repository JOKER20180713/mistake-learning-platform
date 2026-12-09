// src/stores/session.ts
import { defineStore } from 'pinia'
import { fetchStudent, listStudentsByClass } from '@/api/students'
import { createDemoStudentSession } from '@/api/demo'
import {
  bindStudentAccount,
  loginAccount,
  registerAccount,
  unbindStudentAccount,
  type AccountProfileResp,
  type AuthPayload,
  type StudentProfileResp,
} from '@/api/auth'

export interface StudentProfile {
  id: string
  name?: string
  class_id?: number
  class_name?: string
  grade_id?: number
  grade_name?: string
  school_name?: string
  is_demo?: boolean
}

export interface AccountProfile {
  id?: number
  username: string
  account_key?: string
  account_type?: string
  phone?: string | null
  student_bind_key?: string | null
  student_id?: string | number | null
  status?: string
  created_at?: string
  last_login_at?: string | null
}

const STUDENT_KEY = 'ai_student_profile'
const DEMO_STUDENT_KEY = 'ai_demo_student_profile'
const DEMO_SESSION_KEY = 'ai_demo_session_key'
const ACCOUNT_KEY = 'ai_account_profile'
const initializationTasks = new WeakMap<object, Promise<void>>()

function makeSessionKey() {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID()
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function pickPayload<T = any>(res: any): T {
  return (res?.data?.data ?? res?.data ?? res) as T
}

function normalizeAccount(raw: AccountProfileResp | any): AccountProfile | null {
  if (!raw) return null
  const username = String(raw.username || raw.account_key || '').trim()
  if (!username) return null
  return {
    id: raw.id,
    username,
    account_key: raw.account_key || username,
    account_type: raw.account_type,
    phone: raw.phone ?? null,
    student_bind_key: raw.student_bind_key ?? null,
    student_id: raw.student_id ?? null,
    status: raw.status,
    created_at: raw.created_at,
    last_login_at: raw.last_login_at ?? null,
  }
}

function normalizeStudent(raw: StudentProfileResp | any, isDemo = false): StudentProfile | null {
  if (!raw) return null
  const id = raw.id ?? raw.student_id
  if (id === undefined || id === null || id === '') return null
  return {
    id: String(id),
    name: raw.name,
    class_id: raw.class_id,
    class_name: raw.class_name,
    grade_id: raw.grade_id,
    grade_name: raw.grade_name,
    school_name: raw.school_name,
    is_demo: isDemo,
  }
}

function authErrorText(code?: string) {
  const map: Record<string, string> = {
    account_required: '请输入账号',
    account_too_short: '账号至少 3 个字符',
    account_and_password_required: '请输入账号和密码',
    password_too_short: '密码至少 6 位',
    account_exists: '账号已存在，请直接登录',
    phone_exists: '手机号已注册，请直接登录',
    account_not_found: '账号不存在，请先注册',
    account_disabled: '账号已被禁用',
    invalid_credentials: '账号或密码不正确',
    bind_key_required: '请输入绑定密钥',
    invalid_bind_key: '绑定密钥无效，请检查后重试',
    bind_key_already_used: '该绑定密钥已被其他账号使用，请联系学校重置密钥',
    student_not_found: '未找到对应学生，请检查绑定密钥',
    only_student_account_can_bind: '当前账号不是学生账号，不能绑定学生档案',
  }
  return code ? map[code] || code : '操作失败，请稍后重试'
}

export const useSession = defineStore('session', {
  state: () => ({
    account: null as AccountProfile | null,
    student: null as StudentProfile | null,
    inited: false,
    _initting: false,
  }),

  getters: {
    studentId: (s): string | undefined => s.student?.id,
    isLoggedIn: (s): boolean => !!s.account,
    isBound: (s): boolean => !!s.student?.id && !s.student?.is_demo,
    isDemo: (s): boolean => !!s.student?.is_demo,
    isReady: (s): boolean => !!s.account && s.inited,
  },

  actions: {
    load() {
      try {
        const rawAccount = localStorage.getItem(ACCOUNT_KEY)
        if (rawAccount) {
          const obj = JSON.parse(rawAccount)
          const account = normalizeAccount(obj)
          if (account) this.account = account
        }
      } catch {}

      try {
        const rawStudent = localStorage.getItem(STUDENT_KEY)
        if (rawStudent) {
          const obj = JSON.parse(rawStudent)
          const student = normalizeStudent(obj, false)
          if (student) {
            this.student = student
            return
          }
        }
      } catch {}

      try {
        const rawDemoStudent = sessionStorage.getItem(DEMO_STUDENT_KEY)
        if (rawDemoStudent) {
          const obj = JSON.parse(rawDemoStudent)
          const student = normalizeStudent(obj, true)
          if (student) this.student = student
        }
      } catch {}
    },

    save() {
      try {
        if (this.account) localStorage.setItem(ACCOUNT_KEY, JSON.stringify(this.account))
        else localStorage.removeItem(ACCOUNT_KEY)

        if (this.student && !this.student.is_demo) localStorage.setItem(STUDENT_KEY, JSON.stringify(this.student))
        else localStorage.removeItem(STUDENT_KEY)
      } catch {}
    },

    setAccount(p: AccountProfile | AccountProfileResp) {
      const account = normalizeAccount(p)
      if (!account) throw new Error('账号信息异常')
      this.account = account
      this.save()
    },

    setStudent(p: StudentProfile | StudentProfileResp) {
      const student = normalizeStudent(p, false)
      if (!student) throw new Error('学生信息异常')
      this.student = student
      try {
        sessionStorage.removeItem(DEMO_STUDENT_KEY)
        sessionStorage.removeItem(DEMO_SESSION_KEY)
      } catch {}
      this.save()
    },

    setDemoStudent(p: StudentProfile | StudentProfileResp) {
      const student = normalizeStudent(p, true)
      if (!student) return
      this.student = student
      try {
        sessionStorage.setItem(DEMO_STUDENT_KEY, JSON.stringify(this.student))
      } catch {}
      this.save()
    },

    applyAuthPayload(payload: AuthPayload) {
      const account = normalizeAccount(payload?.account)
      if (!account) throw new Error('账号信息异常')
      this.account = account

      const student = normalizeStudent(payload?.student, false)
      if (student) {
        this.student = student
        try {
          sessionStorage.removeItem(DEMO_STUDENT_KEY)
          sessionStorage.removeItem(DEMO_SESSION_KEY)
        } catch {}
      } else {
        this.student = null
        try {
          localStorage.removeItem(STUDENT_KEY)
        } catch {}
      }
      this.save()
    },

    async ensureDemoStudent(forceNew = false) {
      if (!this.account || this.isBound) return this.student

      try {
        if (forceNew) {
          sessionStorage.removeItem(DEMO_STUDENT_KEY)
          sessionStorage.removeItem(DEMO_SESSION_KEY)
        }
        let sessionKey = sessionStorage.getItem(DEMO_SESSION_KEY)
        if (!sessionKey) {
          sessionKey = makeSessionKey()
          sessionStorage.setItem(DEMO_SESSION_KEY, sessionKey)
        }
        const res: any = await createDemoStudentSession({
          account_username: this.account.username,
          session_key: sessionKey,
        })
        const payload = pickPayload<any>(res)
        if (payload?.id) {
          this.setDemoStudent({
            id: String(payload.id),
            name: payload.name || '虚拟学生',
            class_id: payload.class_id,
            class_name: payload.class_name,
            grade_id: payload.grade_id,
            grade_name: payload.grade_name,
            school_name: payload.school_name,
            is_demo: true,
          })
        }
      } catch (e) {
        console.warn('[session] 虚拟学生初始化失败：', e)
      }
      return this.student
    },

    async register(username: string, password: string) {
      const cleanName = username.trim()
      if (!cleanName) throw new Error('请输入账号')
      if (cleanName.length < 3) throw new Error('账号至少 3 个字符')
      if (!password || password.length < 6) throw new Error('密码至少 6 位')

      const res = await registerAccount({ username: cleanName, password })
      if (!res.ok) throw new Error(authErrorText(res.error))
      // 注册后不自动登录，保持当前登录页“注册成功，请登录”的交互。
      return res.data
    },

    async login(username: string | number, password: string) {
      const cleanName = String(username).trim()
      if (!cleanName) throw new Error('请输入账号')
      if (!password) throw new Error('请输入密码')

      const res = await loginAccount({ username: cleanName, password })
      if (!res.ok) throw new Error(authErrorText(res.error))

      this.applyAuthPayload(res.data)
      if (!this.isBound) await this.ensureDemoStudent(true)
      return this.account
    },

    async bindStudentByKey(bindKey: string) {
      const key = bindKey.trim()
      if (!key) throw new Error('请输入绑定密钥')
      if (!this.account?.username) throw new Error('请先登录账号')

      const res = await bindStudentAccount({ username: this.account.username, bind_key: key })
      if (!res.ok) throw new Error(authErrorText(res.error))

      this.applyAuthPayload(res.data)
      return this.student
    },

    async unbindStudent() {
      if (!this.account?.username) {
        this.student = null
        this.save()
        await this.ensureDemoStudent(true)
        return
      }

      const res = await unbindStudentAccount({ username: this.account.username })
      if (!res.ok) throw new Error(authErrorText(res.error))

      this.applyAuthPayload(res.data)
      await this.ensureDemoStudent(true)
    },

    async logout() {
      await fetch('/api/photo-feedback/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role: 'student' }) })
      this.account = null
      this.student = null
      this.save()
      try {
        sessionStorage.removeItem(DEMO_STUDENT_KEY)
        sessionStorage.removeItem(DEMO_SESSION_KEY)
      } catch {}
    },

    async ensureReady() {
      if (this.inited) return
      await this.init()
    },

    async init() {
      if (this.inited) return
      const pending = initializationTasks.get(this)
      if (pending) return pending
      const task = this.initializeSession()
      initializationTasks.set(this, task)
      try {
        await task
      } finally {
        initializationTasks.delete(this)
      }
    },

    async initializeSession() {
      this._initting = true
      try {
        this.load()
        if (this.account) {
          await this.ensureDemoStudent(false)
          this.inited = true
          return
        }

        const DEV_BYPASS =
          import.meta.env.DEV && String(import.meta.env.VITE_DEV_BYPASS_LOGIN) === '1'
        if (DEV_BYPASS) {
          this.setAccount({ username: 'dev-user', created_at: new Date().toISOString() })
          const sidFromEnv = import.meta.env.VITE_DEV_STUDENT_ID as string | undefined
          if (sidFromEnv) {
            try {
              // 开发便捷模式不要求 dev-user 存在于后端账号表，直接选一个学生档案。
              const r: any = await fetchStudent(sidFromEnv)
              const payload = pickPayload<any>(r)
              if (payload?.id) this.setStudent(payload)
            } catch {}
          } else {
            try {
              const r: any = await listStudentsByClass(400)
              const first = r?.data?.data?.[0] ?? r?.data?.[0] ?? r?.[0]
              if (first?.id) {
                const detail: any = await fetchStudent(first.id)
                const payload = pickPayload<any>(detail)
                if (payload?.id) this.setStudent(payload)
              }
            } catch (e) {
              console.warn('[session.init] 开发便捷模式失败：', e)
            }
          }
        }

        this.inited = true
      } finally {
        this._initting = false
      }
    },
  },
})
