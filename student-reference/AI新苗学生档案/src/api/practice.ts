// src/api/practice.ts
import request from './request'

/* ================= 统一构建 API 路径，不要追加 /api ================= */
function api(path: string): string {
  // 1) 规范化：确保只有一个前导斜杠
  let p = `/${String(path || '').replace(/^\/*/, '')}`
  // 2) 如果不小心传了 /api/xxx，去掉 /api 前缀，交给全局 baseURL 处理
  if (p.startsWith('/api/')) p = p.slice(4) // 去掉开头的 "/api"
  return p // 返回形如 "/practice_books" 的相对接口路径
}

/* ================= 类型与工具 ================= */
export type PracticeItem = {
  qid: string
  wrong: number
  ts?: string | number
  paper_id?: string
  qtype?: string
}

function normalizePracticeList(list: any[]): PracticeItem[] {
  if (!Array.isArray(list)) return []
  return list.map((x: any, i: number): PracticeItem => ({
    qid: String(x.qid ?? x.question_id ?? `Q${i + 1}`),
    wrong:
      typeof x.wrong === 'number'
        ? (x.wrong ? 1 : 0)
        : (x.correct === false || x.is_correct === false ? 1 : 0),
    ts: x.ts ?? x.time ?? x.created_at ?? '',
    paper_id: String(x.paper_id ?? x.source_paper_id ?? '').trim() || undefined,
    qtype: String(x.qtype ?? x.question_type ?? '').trim() || undefined,
  }))
}

/* ================= 练习记录 ================= */
/** GET /practice/by_node?student_id=&node_id=&recursive=1 */
export async function fetchPracticeByNode(
  student_id: string | number,
  node_id: string,
  opts?: { recursive?: boolean }
): Promise<PracticeItem[]> {
  const res = await request.get(api('/practice/by_node'), {
    params: { student_id, node_id, recursive: opts?.recursive ? 1 : 0 },
    __skipStudentId: true,
  })
  const payload = res?.data ?? res ?? {}
  const list = payload.items ?? payload.list ?? []
  return normalizePracticeList(list)
}

/** 通过统一习题本写入链路按知识点创建练习本。 */
export async function createKnowledgePointPracticeBook(payload: {
  student_id: string | number
  knowledge_point_id: string | number
  knowledge_point_name?: string
  limit?: number
  subject?: string
  exclude_done?: boolean
  term?: string
  status?: string
}) {
  return request.post(api('/books/from_knowledge_point'), payload, {
    __skipStudentId: true,
  })
}

/** GET /practice/by_section?student_id=&section_id= */
export async function fetchPracticeBySection(
  student_id: string | number,
  section_id: string | number
): Promise<PracticeItem[]> {
  const res = await request.get(api('/practice/by_section'), {
    params: { student_id, section_id },
    __skipStudentId: true,
  })
  const payload = res?.data ?? res ?? {}
  const list = payload.items ?? payload.list ?? []
  return normalizePracticeList(list)
}

/* ================= 练习本（practice_books） ================= */
export type PracticeBook = {
  id: number
  student_id: number
  category?: string
  subject?: string
  term?: string
  term_no?: number
  term_label?: string
  name: string
  source?: string
  status?: string
  created_at?: string
  updated_at?: string
}

/** GET /practice_books?student_id=&subject=&term_no= */
export async function listPracticeBooks(params: {
  student_id: string | number
  subject?: string
  term_no?: number
  category?: string
}, options: { signal?: AbortSignal } = {}): Promise<PracticeBook[]> {
  const res = await request.get(api('/practice_books'), {
    params,
    signal: options.signal,
    __skipStudentId: true,
  })
  // 兼容两种返回：{ ok, books } 或 { data: { books } }
  return (res?.books ?? res?.data?.books ?? []) as PracticeBook[]
}

/** POST /books （可空 items） */
export async function createPracticeBook(payload: {
  student_id: string | number
  name?: string
  subject?: string
  term?: string
  status?: string
  items?: Array<{ qid: string; src?: string; qtype?: string; paper_id?: string }>
}) {
  const res = await request.post(api('/books'), payload, {
    __skipStudentId: true,
  })
  // 保持原样返回，调用方可取 res.book_id 或 res.data.book_id
  return res
}

/** POST /books/:id/append_items 追加题目 */
export async function appendItemsToPracticeBook(
  bookId: number | string,
  items: Array<{ qid: string; src?: string; qtype?: string; paper_id?: string }>,
  opts?: { student_id?: string | number; dedupe?: boolean }
) {
  const body: any = {
    items,
    dedupe: opts?.dedupe !== false, // 默认去重
  }
  if (opts?.student_id != null) body.student_id = String(opts.student_id)

  const res = await request.post(api(`/books/${bookId}/append_items`), body, {
    __skipStudentId: true,
  })
  return res
}

/* ============== 小工具：qid[] -> items ============= */
export function toItemsFromQids(qids: Array<string | number>): Array<{ qid: string }> {
  return (qids || []).map(q => ({ qid: String(q) }))
}
