import request from './request'

/**
 * 旧错题本接口：保留原功能
 * 对应后端：GET /api/exercise/mistake_books
 *
 * 注意�?
 * 这个接口仍然读取 mistake_books�?
 * 第一阶段先不要删，避免旧页面或旧逻辑报错�?
 */
export function fetchMistakeBooks(params: {
  student_id: string | number
  subject?: string
  term_no?: number
  term_code?: string
  term_text?: string
}) {
  return request.get('/mistake_books', { params })
}

/**
 * 新错题接口：�?student_question_attempts 派生错题
 * 对应后端：GET /api/exercise/attempt/mistakes
 *
 * 后面�?Mistakes.vue 完成适配后，再把页面切到这个接口�?
 */
export function fetchAttemptMistakes(params: {
  student_id: string | number
  paper_id?: string | number
  question_id?: string | number
}) {
  return request.get('/attempt/mistakes', { params })
}

/**
 * 查询学生做题记录
 * 对应后端：GET /api/exercise/attempts
 */
export function fetchStudentAttempts(params: {
  student_id: string | number
  paper_id?: string | number
  question_id?: string | number
}) {
  return request.get('/attempts', { params })
}

/**
 * 纯做题行为提交接�?
 * 对应后端：POST /api/exercise/attempt/submit-paper
 *
 * 注意�?
 * 如果你仍然通过 POST /api/exercise/mistake_books 提交，并�?payload 里带�?attempt_items�?
 * 就不要再额外调用这个接口，否则同一次提交会重复写入 student_question_attempts�?
 */
export function submitPaperAttempt(payload: {
  student_id: string | number
  paper_id?: string | number
  paper_title?: string
  subject?: string
  subject_text?: string
  source?: string
  mistake_items?: Array<Record<string, any>>
  attempt_items: Array<Record<string, any>>
}) {
  return request.post('/attempt/submit-paper', payload)
}

export function fetchPaperKnowledgeResults(params: {
  student_id: string | number
  paper_id: string | number
}) {
  return request.get('/attempt/paper-knowledge-results', { params })
}
/**
 * 练习本：保留原逻辑
 * 对应后端：GET /api/exercise/practice_books
 */
export function fetchPracticeBooks(params: {
  student_id: string | number
  subject?: string
  term_no?: number
  term_code?: string
  term_text?: string
}) {
  return request.get('/practice_books', { params })
}
