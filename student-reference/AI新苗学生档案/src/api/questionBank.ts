import http from './http'

export type StudentQuestionBankOrigin = 'teacher_distributed' | 'ai_generated' | 'student_upload'

export interface StudentQuestionBankNode {
  node_uid: string
  node_kind: 'folder' | 'file' | 'question'
  parent_node_uid?: string | null
  title: string
  source_category?: string
  source_category_label?: string
  source_label?: string
  student_content_origin?: StudentQuestionBankOrigin
  child_count?: number
  question_count?: number
  content_type?: string
  resource_table?: string | null
  resource_id?: string | null
  paper_kind?: string | null
  resource_uid?: string | null
  created_at?: string
  has_practiced?: boolean
  practice_count?: number
  current_item_count?: number
  judged_item_count?: number
  unjudged_item_count?: number
  last_practiced_at?: string
  can_delete?: boolean
}

export interface StudentQuestionBankSummary {
  total: number
  by_kind: Partial<Record<StudentQuestionBankNode['node_kind'], number>>
  by_origin: Partial<Record<StudentQuestionBankOrigin, number>>
  by_source: Array<{ source_category: string; label: string; count: number }>
}

export interface StudentQuestionBankIdentity {
  student_id: string | number
  account_key: string
}

export function fetchStudentQuestionBankSummary(params: StudentQuestionBankIdentity) {
  return http.get('/api/student/question-bank/summary', { params, __skipStudentId: true })
}

export function fetchStudentQuestionBankNodes(params: StudentQuestionBankIdentity & {
  parent_node_uid?: string
  node_kind?: string
  source_category?: string
  content_origin?: string
  q?: string
}) {
  return http.get('/api/student/question-bank/nodes', { params, __skipStudentId: true })
}

export function fetchStudentQuestionBankPreview(nodeUid: string, params: StudentQuestionBankIdentity) {
  return http.get(`/api/student/question-bank/nodes/${encodeURIComponent(nodeUid)}/preview`, {
    params,
    __skipStudentId: true,
  })
}

export function deleteStudentGeneratedQuestionBankNode(nodeUid: string, params: StudentQuestionBankIdentity) {
  return http.delete(`/api/student/question-bank/nodes/${encodeURIComponent(nodeUid)}`, {
    params,
    __skipStudentId: true,
  })
}

export function importStudentQuestionBankFolder(payload: StudentQuestionBankIdentity & {
  source_path: string
  title?: string
  subject_id?: number
  grade_id?: number
}) {
  return http.post('/api/student/question-bank/import-standard-folder', payload, { __skipStudentId: true })
}

export function uploadStudentQuestionBankFolder(form: FormData) {
  return http.post('/api/student/question-bank/import-standard-folder', form, {
    __skipStudentId: true,
    timeout: 120000,
  })
}
