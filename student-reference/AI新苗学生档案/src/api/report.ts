// src/api/report.ts
import request from './request'

/** 学科常量：与后端 SUBJECT_ALIAS/subjects 表一致 */
export const SUBJECTS = [
  { id: 81, key: 'chinese', name: '语文' },
  { id: 82, key: 'math',    name: '数学' },
  { id: 83, key: 'english', name: '英语' },
  { id: 84, key: 'physics', name: '物理' },
  { id: 85, key: 'chem',    name: '化学' },
  { id: 86, key: 'bio',     name: '生物' },
]

/** ---- 类型 ---- */
export type Book = { id: string; name: string }

export type KNode = {
  id: string
  title: string
  rate: number | null      // 我的掌握度（0~1 或 0~100）
  avg: number | null       // 班级均值（0~1 或 0~100）
  trend: number
  children?: KNode[] | null
  _weight?: number
  practice_count?: number
  mastery_status?: string
  mastery_tone?: 'strong' | 'risk' | 'weak'
  class_mastery_status?: string
  class_mastery_tone?: 'strong' | 'risk' | 'weak'
  is_weak?: boolean
  layer_code?: 'A' | 'B' | 'C'
  layer?: string
}

/** 学生在某节点下做过的练习（此阶段仅展示 qid 与对错与时间） */
export type PracticeItem = {
  qid: string
  correct: boolean | null   // true 正确 / false 错误 / null 未知
  done_at?: string          // 可选：作答时间
}

export type BookPracticeSummary = {
  total: number
  correct: number
}

/** 课本列表（已适配 { ok, data: { subject_id, books } } 结构） */
export async function getReportBooks(subject: number | string): Promise<Book[]> {
  const { data } = await request.get('/report/books', { params: { subject } })
  const payload = data?.data ?? data ?? {}
  const booksRaw = payload.books ?? []
  return Array.isArray(booksRaw)
    ? booksRaw.map((b: any) => ({ id: String(b.id), name: String(b.name ?? '') }))
    : []
}

/**
 * 知识树（书 -> 章 -> 节(L2/L3/L4)）
 * 返回 { root, nodes }，其中 nodes = root.children（页面直接渲染章列表）
 */
export async function getReportTree(
  student_id: string | number,
  opts: { subject: number | string; book_id: string | number }
): Promise<{ root: KNode | null; nodes: KNode[] }> {
  const { data } = await request.get('/report/tree', {
    params: { student_id, subject: opts.subject, book_id: opts.book_id },
  })
  const payload = data?.data ?? data ?? {}
  const root = (payload.tree ?? null) as KNode | null
  const nodes = Array.isArray(root?.children) ? (root!.children as KNode[]) : []
  return { root, nodes }
}

/**
 * 节点练习记录（仅 qid + 对错 + 时间）
 * 新接口：GET /practice/by_node?student_id=&node_id=
 * 兼容老接口：/report/node_practice
 */
export async function getNodePractice(
  student_id: string | number,
  node_id: string
): Promise<PracticeItem[]> {
  // 优先新接口
  try {
    const { data } = await request.get('/practice/by_node', {
      params: { student_id, node_id },
    })
    const payload = data?.data ?? data ?? {}
    const list = payload.items ?? payload.list ?? []
    if (!Array.isArray(list)) return []
    return list.map((x: any) => ({
      qid: String(x.qid ?? x.question_id ?? ''),
      correct:
        typeof x.correct === 'boolean'
          ? x.correct
          : (x.is_correct ?? (typeof x.wrong === 'number' ? x.wrong === 0 : null)),
      done_at: x.done_at ?? x.ts ?? x.time ?? undefined,
    }))
  } catch {
    // 降级到旧接口（兼容你的现网/本地老后端）
    try {
      const { data } = await request.get('/report/node_practice', {
        params: { student_id, node_id },
      })
      const payload = data?.data ?? data ?? {}
      const list = payload.items ?? payload.list ?? []
      if (!Array.isArray(list)) return []
      return list.map((x: any) => ({
        qid: String(x.qid ?? x.question_id ?? ''),
        correct:
          typeof x.correct === 'boolean'
            ? x.correct
            : (x.is_correct ?? (typeof x.wrong === 'number' ? x.wrong === 0 : null)),
        done_at: x.done_at ?? x.ts ?? x.time ?? undefined,
      }))
    } catch {
      return []
    }
  }
}

/** 当前课本的练习汇总：答对题数 / 总做题量。 */
export async function getBookPracticeSummary(
  student_id: string | number,
  book_id: string | number
): Promise<BookPracticeSummary> {
  const { data } = await request.get('/practice/by_book', {
    params: { student_id, book_id, limit: 0 },
  })
  const payload = data?.data ?? data ?? {}
  return {
    total: Number(payload.total) || 0,
    correct: Number(payload.correct_total) || 0,
  }
}
