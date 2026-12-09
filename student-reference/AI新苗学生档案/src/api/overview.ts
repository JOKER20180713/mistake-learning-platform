// src/api/overview.ts
import request from './request'

/* ---------------- 公共类型 ---------------- */
export type TermOption = { code?: string; label: string; value?: string | number }

export type SubjectRow = {
  name: string
  score?: number
  full?: number
  rate?: number | null
  classRate?: number | null
  pClass?: number | null
  level?: string | null
}

export type ExamRow = {
  examId: number
  examName: string
  date: string
  term?: string
  term_no?: number
  termLabel?: string
  total: {
    score?: number | null
    full?: number | null
    pClass?: number | null
    level?: number | string | null
    diffScore?: number | null
    diffP?: number | null
  }
  subjects: SubjectRow[]
}

export type OverviewData = {
  student: { name: string; school: string; grade: string; class: string }
  classSize?: number | null
  exams: ExamRow[]
}

/* ---------------- 小工具：统一拿 data ---------------- */
function unwrap<T = any>(res: any): T | undefined {
  // 兼容 { ok, data }, axios拦截器通常已做 resp.data
  if (!res) return undefined
  if (res.data && (res.data.data || res.data.exams || res.data.student)) {
    return (res.data.data ?? res.data) as T
  }
  if (res.data) return res.data as T
  return res as T
}

/* =======================================================
 * 旧接口（按学期“2024上/下”）—— 保留兼容，但不再显式传 student_id
 * 由 request 拦截器自动注入 student_id
 * ======================================================= */

/** 学期下拉 */
export async function fetchOverviewTerms(
  _studentId?: number | string, // 已忽略：留参只为兼容旧调用
  params: { days?: number; limit?: number } = {}
): Promise<TermOption[]> {
  const res = await request.get('/overview/terms', { params })
  const payload = unwrap<{ terms?: TermOption[]; data?: { terms?: TermOption[] } }>(res)
  const terms = (payload as any)?.terms ?? (payload as any)?.data?.terms ?? []
  return Array.isArray(terms) ? terms : []
}

/** 按“2024上/下”筛选 */
export async function fetchOverviewByTerm(
  _studentId: number | string | undefined, // 已忽略：留参兼容
  termCode: string,
  params: { days?: number; limit?: number } = {}
): Promise<OverviewData | undefined> {
  const res = await request.get('/overview/by_term', {
    params: { term_code: termCode, ...params },
  })
  return unwrap<OverviewData>(res)
}

/** 全部（不筛学期） */
export async function fetchOverviewAll(
  _studentId?: number | string, // 已忽略：留参兼容
  params: { days?: number; limit?: number } = {},
  timeout?: number
): Promise<OverviewData | undefined> {
  const res = await request.get('/overview', { params, timeout })
  return unwrap<OverviewData>(res)
}

/* =======================================================
 * 新接口：按学期编号 term_no（1=高一上，2=高一下，3=高二上，4=高二下，5=高三上，6=高三下）
 * ======================================================= */

export const TERM_NO_LABELS: Record<number, string> = {
  1: '高一上', 2: '高一下',
  3: '高二上', 4: '高二下',
  5: '高三上', 6: '高三下',
}

export const TERM_NO_OPTIONS: { label: string; value: number }[] =
  Object.entries(TERM_NO_LABELS).map(([no, label]) => ({ label, value: Number(no) }))

/** 按学期编号 term_no 精确筛选（后端：GET /overview/term_no?term_no=1..6）
 *  不要传 student_id；由拦截器自动附带
 */
export async function fetchOverviewByTermNo(
  _studentId: number | string | undefined, // 已忽略：留参兼容
  termNo: number,
  params: { days?: number; limit?: number } = {}
): Promise<OverviewData | undefined> {
  const res = await request.get('/overview/term_no', {
    params: { term_no: Number(termNo), ...params },
  })
  return unwrap<OverviewData>(res)
}
