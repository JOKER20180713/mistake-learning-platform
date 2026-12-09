// src/api/index.ts
import request from './request'

/* ======================== 通用工具（更稳健） ======================== */

type AnyObj = Record<string, any>

/** 从各种返回形态中提取“数组数据”。优先 data，再兜底顶层；允许指定候选键路径。 */
export function pickArray<T = any>(res: any, ...keys: string[]): T[] {
  if (!res) return []
  if (Array.isArray(res)) return res as T[]
  const d = (res as AnyObj).data
  if (Array.isArray(d)) return d as T[]
  if (d && typeof d === 'object') {
    for (const k of keys) {
      const v = (d as AnyObj)[k]
      if (Array.isArray(v)) return v as T[]
    }
  }
  for (const k of keys) {
    const v = (res as AnyObj)[k]
    if (Array.isArray(v)) return v as T[]
  }
  const nestedItems = (res as AnyObj)?.data?.data
  if (Array.isArray(nestedItems)) return nestedItems as T[]
  const nestedArr = (res as AnyObj)?.data?.items
  if (Array.isArray(nestedArr)) return nestedArr as T[]
  return []
}

/** 从各种返回形态中提取“对象数据”。允许指定候选键路径。 */
export function pickObject<T = any>(res: any, ...keys: string[]): T {
  if (!res) return {} as T
  if (typeof res === 'object' && !Array.isArray(res)) {
    const d = (res as AnyObj).data
    if (d && typeof d === 'object' && !Array.isArray(d)) return d as T
    for (const k of keys) {
      const v = (res as AnyObj)[k] ?? (res as AnyObj)?.data?.[k]
      if (v && typeof v === 'object' && !Array.isArray(v)) return v as T
    }
    if ('ok' in (res as AnyObj) || 'id' in (res as AnyObj)) return res as T
  }
  return {} as T
}

/** 稳健地拿布尔 ok */
function pickOk(res: any): boolean {
  const v = (res as AnyObj)?.ok
  return v === undefined ? true : !!v
}

/** 数值化（如 total/count 等） */
function toNumber(n: any, fallback = 0): number {
  const x = Number(n)
  return Number.isFinite(x) ? x : fallback
}

/* ======================== 类型 ======================== */
export type Student = {
  id: string
  name: string
  class_id?: string
  class_name?: string
  grade_id?: string
  grade_name?: string
  school_name?: string
}
export type Subject = { id: number | string; name: string }
export type Book = { id: string | number; name: string }

export type WeakKP = {
  subject?: string
  title?: string
  kp?: string
  name?: string
  rate?: number
  mastery?: number
  acc?: number
  wrongTimes?: number
  wrongs?: number
  count?: number
  id?: string | number
}

export type Overview = {
  ok: boolean
  data: {
    student: { name: string; school: string; grade: string; class: string }
    classSize: number
    exams: Array<{
      examId: string | number
      examName: string
      date: string
      term?: string
      total: {
        score: number
        full: number
        stdScore?: number
        grade?: string
        pClass?: number
        classRank?: number
        diffScore?: number
        diffP?: number
      }
      subjects: Array<{
        name: string
        score: number
        full: number
        stdScore?: number
        grade?: string
        rate?: number
        classRate?: number
        pClass?: number
        rank?: number
      }>
      stats?: {
        gradeDist?: Record<string, number>
        perSubject?: Record<string, { gradeDist?: Record<string, number> }>
        subjectGradeDist?: Record<string, Record<string, number>>
      }
      gradeDist?: Record<string, number>
      subjectDist?: Record<string, Record<string, number>>
      weakKps?: WeakKP[]
      weak?: WeakKP[]
      weakness?: WeakKP[]
    }>
  }
}

/* ======================== 登录 / 绑定 ======================== */

export type User = { id: number; username: string; role?: string }
export type StudentLite = { id: string; name: string }

/** 登录：/auth/login */
export async function login(payload: {
  username: string
  password: string
}): Promise<{ ok: boolean; token?: string; user?: User; candidates?: StudentLite[]; error?: string }> {
  try {
    const res = await request.post('/auth/login', payload)
    return {
      ok: pickOk(res),
      token: (res as AnyObj)?.token,
      user: (res as AnyObj)?.user as User | undefined,
      candidates: pickArray<StudentLite>(res, 'candidates'),
    }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'login_failed' }
  }
}

/** 选择并绑定学生：/auth/select-student */
export async function selectStudent(
  token: string,
  student_id: string
): Promise<{ ok: boolean; student?: StudentLite; error?: string }> {
  try {
    const res = await request.post('/auth/select-student', { token, student_id })
    return { ok: pickOk(res), student: pickObject<StudentLite>(res, 'student') }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'bind_failed' }
  }
}

/* ======================== 学生 / 学科 / 课本 ======================== */

export async function getStudents(): Promise<{ ok: boolean; data: Student[]; error?: string }> {
  try {
    const res = await request.get('/students')
    return { ok: pickOk(res), data: pickArray<Student>(res) }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_students_failed' }
  }
}

export async function getStudentById(id: string): Promise<{ ok: boolean; data: Student; error?: string }> {
  try {
    const res = await request.get(`/students/${id}`)
    return { ok: pickOk(res), data: pickObject<Student>(res) }
  } catch (e: any) {
    return { ok: false, data: {} as Student, error: e?.message || 'fetch_student_failed' }
  }
}

export async function getSubjects(): Promise<{ ok: boolean; data: Subject[]; error?: string }> {
  try {
    const res = await request.get('/subjects')
    return { ok: pickOk(res), data: pickArray<Subject>(res) }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_subjects_failed' }
  }
}

/** 课本列表（可按学科筛选） */
export async function getBooks(subjectId?: string | number): Promise<{ ok: boolean; data: Book[]; error?: string }> {
  try {
    const res = await request.get('/books', { params: subjectId ? { subject_id: subjectId } : undefined })
    return { ok: pickOk(res), data: pickArray<Book>(res) }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_books_failed' }
  }
}

/* ======================== 概览 ======================== */

/** 概览（不传 studentId 时，依赖拦截器自动附带） */
export async function getOverview(studentId?: string): Promise<Overview> {
  const params = studentId ? { student_id: studentId } : undefined
  return await request.get('/overview', { params })
}

/* ======================== 学期 / 按学期总览 ======================== */

export type TermOption = { code: string; label: string }

/** GET /overview/terms?student_id=... → { ok, data: { terms: [{code,label}] } } */
export async function fetchSemestersViaOverview(studentId: string | number): Promise<{ ok: boolean; data: TermOption[]; error?: string }> {
  try {
    const res = await request.get('/overview/terms', { params: { student_id: String(studentId) } })
    const terms = pickArray<TermOption>(res, 'terms')
    return { ok: pickOk(res), data: terms }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_terms_failed' }
  }
}

/** GET /overview/by_term?student_id=...&term_code=... → { ok, data: { student, classSize, exams } } */
export async function fetchOverviewByTerm(studentId: string | number, termCode: string): Promise<{ ok: boolean; data: Overview['data']; error?: string }> {
  try {
    const res = await request.get('/overview/by_term', {
      params: { student_id: String(studentId), term_code: termCode },
    })
    return { ok: pickOk(res), data: pickObject<Overview['data']>(res) }
  } catch (e: any) {
    return { ok: false, data: {} as any, error: e?.message || 'fetch_overview_by_term_failed' }
  }
}

/* ======================== 知识树（已切到 /report/tree） ======================== */

export type KNode = { id: string; title: string; rate?: number; avg?: number; children?: KNode[] }

/**
 * 知识树（书 -> 章 -> 节）
 * 新：GET /report/tree?student_id=&subject=&book_id=
 * 返回：{ tree } 或 { nodes } 或直接数组；统一取为 nodes 数组
 */
export async function getKnowledgeTree(
  studentId: string | number,
  opt: { subject?: string | number; book_id?: string | number } = {}
): Promise<{ ok: boolean; data: KNode[]; error?: string }> {
  try {
    const res = await request.get('/report/tree', {
      params: { student_id: String(studentId), subject: opt.subject, book_id: opt.book_id },
    })
    const d = (res as AnyObj)?.data ?? res
    // 支持 data.tree（根节点） / data.nodes（数组） / 直接数组
    let nodes: any = []
    if (Array.isArray(d)) nodes = d
    else if (Array.isArray(d?.nodes)) nodes = d.nodes
    else if (d?.tree?.children && Array.isArray(d.tree.children)) nodes = d.tree.children
    return { ok: true, data: (nodes || []) as KNode[] }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_ktree_failed' }
  }
}

/** 节点题目（最小字段）：GET /practice/by_node?student_id=&node_id= */
export async function getPracticeByNode(
  studentId: string | number,
  nodeId: string
): Promise<{ ok: boolean; data: any[]; error?: string }> {
  try {
    const res = await request.get('/practice/by_node', {
      params: { student_id: String(studentId), node_id: nodeId },
    })
    const items = (res as AnyObj)?.data?.items ?? (res as AnyObj)?.data ?? []
    return { ok: true, data: Array.isArray(items) ? items : [] }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_by_node_failed' }
  }
}

/* ======================== 习题本（错题） ======================== */

export type Mistake = {
  id: string
  student_id: string
  subject_id: string | number
  qid?: string
  title?: string
  images?: string[]
  note?: string
  kpIds?: string[]
  status?: 'open' | 'fixed'
  created_at?: string
  source?: string
  content?: string
  analysis?: string
}

export async function listMistakes(
  studentId?: string,
  ext?: { subject?: string; exam_id?: string | number }
): Promise<{ ok: boolean; data: Mistake[]; error?: string }> {
  try {
    const params = { ...(studentId ? { student_id: studentId } : {}), ...(ext || {}) }
    const res = await request.get('/mistakes', { params })
    return { ok: pickOk(res), data: pickArray<Mistake>(res) }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'fetch_mistakes_failed' }
  }
}

export async function createMistake(payload: Mistake): Promise<{ ok: boolean; data?: any; error?: string }> {
  try {
    const res = await request.post('/mistakes', payload)
    return { ok: pickOk(res), data: (res as AnyObj)?.data ?? res }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'create_mistake_failed' }
  }
}

export async function updateMistake(id: string, patch: Partial<Mistake>): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await request.patch(`/mistakes/${id}`, patch)
    return { ok: pickOk(res) }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'update_mistake_failed' }
  }
}

/** 新版分页列表（用于“习题本”页面） */
export type MistakeItem = {
  id: number
  examName?: string | null
  subject?: string
  kpPath?: string | null
  questionId?: string | number
  createdAt?: string
  title?: string
  excerpt?: string
  difficulty?: string | null
}
export type MistakeListReq = {
  term?: string
  subject?: string
  page?: number
  pageSize?: number
  orderBy?: 'time' | 'exam' | 'kp'
}
export type MistakeListResp = {
  ok: boolean
  total: number
  items: MistakeItem[]
}

export async function fetchMistakeList(params: MistakeListReq): Promise<MistakeListResp> {
  const res = await request.get('/mistakes/list', { params })
  return {
    ok: pickOk(res),
    total: toNumber((res as AnyObj)?.total ?? (res as AnyObj)?.data?.total, 0),
    items: pickArray<MistakeItem>(res, 'items'),
  }
}

export async function deleteMistake(id: number): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await request.delete(`/mistakes/${id}`)
    return { ok: pickOk(res) }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'delete_mistake_failed' }
  }
}

/** 生成 AI 练习题 */
export async function generateAiExercises(payload: {
  term?: string
  subject?: string
  source?: 'all' | 'kp' | 'exams'
  limit?: number
}): Promise<{ ok: boolean; data?: any; error?: string }> {
  try {
    const res = await request.post('/mistakes/ai-exercises', payload)
    return { ok: pickOk(res), data: (res as AnyObj)?.data ?? res }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'generate_ai_exercises_failed' }
  }
}

/* ======================== 相似题 / 加入习题库 / AI 学习计划 ======================== */

export type SimilarQuestion = {
  id: string
  title?: string
  content?: string
  source?: string
  score?: number
}

export async function searchSimilar(payload: { subject: string; text?: string; qid?: string }): Promise<{ ok: boolean; data: SimilarQuestion[]; error?: string }> {
  try {
    const res = await request.post('/similar/search', payload)
    return { ok: pickOk(res), data: pickArray<SimilarQuestion>(res) }
  } catch (e: any) {
    return { ok: false, data: [], error: e?.message || 'similar_search_failed' }
  }
}

export async function addExercise(payload: { question_id: string }): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await request.post('/exercises/add', payload)
    return { ok: pickOk(res) }
  } catch (e: any) {
    return { ok: false, error: e?.message || 'add_exercise_failed' }
  }
}

export type PlanItem = {
  date: string
  subject: string
  topic: string
  minutes: number
  /** 任务类型（本地/后端可能使用不同文案） */
  type: string
  key?: string
}

/** AI 规划请求失败原因（用于区分超时与网络） */
export type AiPlanErrorKind = 'timeout' | 'network' | 'http' | 'unknown'

function classifyAiPlanError(e: any): AiPlanErrorKind {
  if (e?.code === 'ECONNABORTED') return 'timeout'
  if (e?.message === 'Network Error' || e?.response == null) return 'network'
  if (e?.response) return 'http'
  return 'unknown'
}

function pickAxiosErrorMessage(e: any): string {
  const d = e?.response?.data
  if (d && typeof d === 'object' && d.error != null) return String(d.error)
  if (typeof e?.message === 'string' && e.message) return e.message
  return 'fetch_ai_plan_failed'
}

/**
 * POST /api/ai-plan — 向后端请求 AI 学习规划（超时单独放宽到 60s）
 */
export async function getAiPlan(
  studentId: string | undefined,
  payload: Record<string, any>
): Promise<{
  ok: boolean
  data: PlanItem[]
  error?: string
  errorKind?: AiPlanErrorKind
}> {
  try {
    const body: Record<string, any> = { ...payload }
    if (studentId) body.student_id = studentId
    const res = await request.post('/ai-plan', body, { timeout: 60000 })
    if (!pickOk(res)) {
      const err = (res as AnyObj)?.error ?? 'ai_plan_failed'
      return { ok: false, data: [], error: String(err), errorKind: 'http' }
    }
    const rows = pickArray<PlanItem>(res)
    return { ok: true, data: rows }
  } catch (e: any) {
    return {
      ok: false,
      data: [],
      error: pickAxiosErrorMessage(e),
      errorKind: classifyAiPlanError(e),
    }
  }
}
