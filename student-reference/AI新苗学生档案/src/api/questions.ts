// src/api/questions.ts
import request from './request'
import { normalizeQuestionOptionHtml } from '@question-block-shared/question-preview-renderer.js'

/** —— 工具：根据环境解析真实路径 —— */
function apiPath(p: string) {
  // request.ts 已统一把 baseURL 设为 /api；这里保持相对后端蓝图路径，避免生产环境变成 /api/api/...
  return p
}

export type QuestionDetail = {
  stem: string
  options: string[]
  paper?: string
  file?: string
  paper_id?: string
  images_map?: Record<string, string>
  images_map_full?: Record<string, string>
  images_index?: any[]
  assets_base?: string
}

/** 轻量内存缓存（本次会话有效） */
const _cache = new Map<string, QuestionDetail>()
const QUESTION_CACHE_VERSION = 'local-assets-v3'

function cacheKey(
  qid: string | number,
  studentId?: string | number,
  accountKey?: string,
) {
  return [
    QUESTION_CACHE_VERSION,
    String(qid),
    String(studentId ?? ''),
    String(accountKey ?? ''),
  ].join('|')
}

function localPaperAssetsBase(paperId: unknown): string | undefined {
  const value = String(paperId ?? '').trim()
  if (!value) return undefined
  return `/api/real-papers/${encodeURIComponent(value)}/assets/`
}

/** 规范化后端返回，兼容多种字段 */
function normalizePayload(payload: any): QuestionDetail {
  const stem = String(
    payload?.stem ??
    payload?.stem_resolved ??
    payload?.stem_html_tex ??
    payload?.stem_html ??
    ''
  )

  const optionsArr =
    payload?.options ??
    payload?.options_resolved ??
    []

  const options: string[] = Array.isArray(optionsArr)
    ? optionsArr.map((option: any) => normalizeQuestionOptionHtml(option))
    : []

  const images_map: Record<string, string> | undefined =
    payload?.images_map ?? payload?.imagesMap ?? undefined

  const images_map_full: Record<string, string> | undefined =
    payload?.images_map_full ?? undefined

  const paper_id: string | undefined = payload?.paper_id
  // 题面资源优先走平台自己的受控资源接口。这样知识图谱、习题本和
  // 试卷详情使用同一份本地公式图片，不依赖旧缓存里的远端地址。
  const assets_base: string | undefined =
    localPaperAssetsBase(paper_id) ?? payload?.assets_base

  return {
    stem,
    options,
    paper: payload?.paper,
    file: payload?.file,
    paper_id,
    images_map,
    images_map_full,
    images_index: Array.isArray(payload?.images_index) ? payload.images_index : undefined,
    assets_base,
  }
}

/** 拉题超时（相似题会并发多题，避免 15s 默认超时拖死页面） */
const BY_QID_TIMEOUT_MS = 45000

/** 单题：按 QID 获取题面（带缓存） */
export async function getQuestionByQid(
  qid: string | number,
  student_id?: string | number,
  account_key?: string,
): Promise<QuestionDetail> {
  const key = cacheKey(qid, student_id, account_key)
  const hit = _cache.get(key)
  if (hit) return hit

  const res: any = await request.get(apiPath('/questions/by_qid'), {
    params: { qid, student_id, account_key },
    timeout: BY_QID_TIMEOUT_MS,
  })
  const mid = res?.data
  const payload = mid?.data ?? mid ?? {}

  const detail = normalizePayload(payload)

  _cache.set(key, detail)
  return detail
}

/** 批量：按多个 QID 获取题面（尽量复用缓存；并发请求未命中部分） */
export async function getQuestionsByQids(
  qids: Array<string | number>,
  student_id?: string | number
): Promise<Array<{ qid: string; detail: QuestionDetail }>> {
  const uniq = Array.from(new Set(qids.map(String)))
  const result: Array<{ qid: string; detail: QuestionDetail }> = []

  const misses: string[] = []
  for (const q of uniq) {
    const key = cacheKey(q, student_id)
    const hit = _cache.get(key)
    if (hit) {
      result.push({ qid: q, detail: hit })
    } else {
      misses.push(q)
    }
  }

  if (misses.length) {
    const concurrency = 4
    for (let i = 0; i < misses.length; i += concurrency) {
      const slice = misses.slice(i, i + concurrency)
      const fetched = await Promise.all(
        slice.map(async (q) => {
          const res: any = await request.get(apiPath('/questions/by_qid'), {
            params: { qid: q, student_id },
            timeout: BY_QID_TIMEOUT_MS,
          })
          const mid = res?.data
          const payload = mid?.data ?? mid ?? {}
          const detail = normalizePayload(payload)
          _cache.set(cacheKey(q, student_id), detail)
          return { qid: q, detail }
        })
      )
      result.push(...fetched)
    }
  }

  // 按传入顺序返回
  const order = new Map(uniq.map((q, i) => [q, i]))
  result.sort((a, b) => (order.get(a.qid)! - order.get(b.qid)!))
  return result
}

/** 调试：重建题库索引（可选） */
export async function reindexQuestions() {
  const { data } = await request.post(apiPath('/questions/reindex'))
  return data
}

/** 工具：清缓存（页面切换或调试用，可选） */
export function clearQuestionCache() {
  _cache.clear()
}
