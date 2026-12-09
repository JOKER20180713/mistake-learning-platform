// src/api/auth.ts
import request from '@/api/request'

export type StudentProfileResp = {
  id?: number | string
  student_id?: number | string
  name?: string
  class_id?: number
  class_name?: string
  grade_id?: number
  grade_name?: string
  school_name?: string
}

export type AccountProfileResp = {
  id?: number
  account_type?: string
  username?: string
  account_key?: string
  phone?: string | null
  student_bind_key?: string | null
  student_id?: number | string | null
  teacher_id?: number | string | null
  status?: string
  created_at?: string
  last_login_at?: string | null
}

export type AuthPayload = {
  account: AccountProfileResp
  student?: StudentProfileResp | null
}

export type ApiSuccess<T> = { ok: true; data: T }
export type ApiFail = { ok: false; error: string }
export type ApiResp<T> = ApiSuccess<T> | ApiFail

function normalizeError(e: any, fallback: string): ApiFail {
  return {
    ok: false,
    error: e?.response?.data?.error || e?.message || fallback,
  }
}

/** 注册统一账号：POST /api/auth/register */
export async function registerAccount(payload: {
  username: string
  password: string
  phone?: string
}): Promise<ApiResp<AuthPayload>> {
  try {
    const res = await request.post('/auth/register', payload)
    return res as ApiResp<AuthPayload>
  } catch (e: any) {
    return normalizeError(e, 'register_failed')
  }
}

/** 登录统一账号：POST /api/auth/login */
export async function loginAccount(payload: {
  username: string | number
  password: string
}): Promise<ApiResp<AuthPayload>> {
  try {
    const res = await request.post('/auth/login', payload)
    return res as ApiResp<AuthPayload>
  } catch (e: any) {
    return normalizeError(e, 'login_failed')
  }
}

/** 绑定学生档案：POST /api/auth/bind-student */
export async function bindStudentAccount(payload: {
  username: string
  bind_key: string
}): Promise<ApiResp<AuthPayload>> {
  try {
    const res = await request.post('/auth/bind-student', payload)
    return res as ApiResp<AuthPayload>
  } catch (e: any) {
    return normalizeError(e, 'bind_failed')
  }
}

/** 解除学生档案绑定：POST /api/auth/unbind-student */
export async function unbindStudentAccount(payload: {
  username: string
}): Promise<ApiResp<AuthPayload>> {
  try {
    const res = await request.post('/auth/unbind-student', payload)
    return res as ApiResp<AuthPayload>
  } catch (e: any) {
    return normalizeError(e, 'unbind_failed')
  }
}

/** 兼容旧登录：POST /api/auth/login，旧参数 sid/pwd */
export type LoginData = {
  student_id: number
  name: string
  class_id: number
  class_name: string
  grade_id: number
  grade_name: string
  school_name: string
}

export type LoginSuccess = { ok: true; data: LoginData }
export type LoginFail = { ok: false; error: string }
export type LoginResp = LoginSuccess | LoginFail

export async function loginBySid(
  sid: string | number,
  pwd: string
): Promise<LoginResp> {
  try {
    const res = await request.post('/auth/login', { sid, pwd })
    return res as LoginResp
  } catch (e: any) {
    return normalizeError(e, 'login_failed') as LoginResp
  }
}

/** 退出登录（可选）：POST /api/auth/logout */
export async function logout(): Promise<{ ok: boolean; [k: string]: any }> {
  try {
    const res = await request.post('/auth/logout', {})
    return res
  } catch (e: any) {
    return { ok: false, error: e?.response?.data?.error || e?.message || 'logout_failed' }
  }
}

/** 自检（可选）：GET /api/auth/me */
export async function whoAmI(): Promise<{ ok: boolean; [k: string]: any }> {
  try {
    const res = await request.get('/auth/me')
    return res
  } catch (e: any) {
    return { ok: false, error: e?.response?.data?.error || e?.message || 'whoami_failed' }
  }
}

/** 旧批量校验/绑定：POST /api/auth/bind */
export async function bindBulk(payload: {
  students: Array<{ sid: string | number; pwd: string; name?: string }>
}): Promise<{ ok: boolean; [k: string]: any }> {
  try {
    const res = await request.post('/auth/bind', payload)
    return res
  } catch (e: any) {
    return { ok: false, error: e?.response?.data?.error || e?.message || 'bind_failed' }
  }
}
