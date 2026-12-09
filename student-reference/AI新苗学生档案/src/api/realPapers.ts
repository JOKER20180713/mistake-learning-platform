import request from './request'

export type RealPaper = {
  id: string
  paper_id: string
  title: string
  subject: string
  region: string
  province: string
  city: string
  year: string
  school_year: string
  grade: string
  semester: string
  grade_term: string
  exam_type: string
  question_count: number
  views: number
  level: string
  difficulty: string
  captured_at: string
  updated_at: string
  has_json: boolean
  has_practiced?: boolean
  practice_count?: number
  last_practiced_at?: string
  mistake_qids?: string[]
}

export type QuestionAttemptState = {
  item_key: string
  qid: string
  sub_question?: string
  state: 'correct' | 'wrong'
  is_correct: boolean
  judged_at?: string
}

export type RealImageIndexItem = {
  placeholder?: string
  type?: string
  part?: string
  path?: string
  src?: string
  ok?: boolean
  pixel?: {
    css?: { w?: number; h?: number }
    natural?: { w?: number; h?: number }
    device_px?: { w?: number; h?: number }
    dpr?: number
  }
}

export type RealQuestion = {
  qid: string
  paper_id?: string
  source_paper_id?: string
  qno: string
  index: number
  section: string
  qtype: string
  difficulty: string
  source: string
  stem: string
  options: Array<{ label: string; html: string }>
  answer: string
  analysis: string
  knowledge_tags: string[]
  sub_questions?: Array<{
    qid: string
    qno: string
    label: string
    stem?: string
    options?: Array<{ label: string; html: string }>
    answer?: string
    analysis?: string
  }>
  mistake_items?: Array<{
    key?: string
    item_key?: string
    label?: string
    qid?: string
    parent_qid?: string
    parent_key?: string
    question_no?: string
    paper_question_no?: string
    item_type?: 'question' | 'sub_question' | 'blank' | 'choice'
    level?: number
  }>
  images_map: Record<string, string>
  images_map_full?: Record<string, string>
  images_index?: RealImageIndexItem[]
  assets_base: string
}

export type RealPaperListParams = {
  subject?: string
  year?: string
  region?: string
  grade?: string
  level?: string
  difficulty?: string
  title?: string
  school?: string
  sort?: 'latest' | 'hot'
  scope?: 'all' | 'done' | 'todo'
  student_id?: string | number
}

export type GeneratedRealPaperPayload = {
  student_id?: string | number
  subject?: string
  grade?: string
  region?: string
  template?: string
  question_count?: number
  exclude_practiced?: boolean
  name?: string
}

export type GeneratedRealPaperSlot = {
  slot: number
  qid: string
  question_no?: string
  question_type?: string
  source_paper_id?: string
  source_paper_title?: string
  candidate_count?: number
  available_count?: number
  used_practiced_fallback?: boolean
  status?: 'selected' | 'missing' | string
}

export type GeneratedRealPaperResult = {
  paper_pool_count: number
  question_count: number
  question_count_source?: string
  selected_count: number
  missing_count: number
  status: string
  slots: GeneratedRealPaperSlot[]
  book_id?: number | null
}

export type GeneratedPaperOptions = {
  subjects: string[]
  templates: string[]
  question_counts: Record<string, Record<string, {
    question_count: number
    source?: string
  }>>
}

export async function fetchRealPapers(params: RealPaperListParams = {}) {
  const res = await request.get('/real-papers', {
    params,
    timeout: 30000,
  })
  const data = res?.data ?? {}
  return {
    ok: res?.ok !== false,
    total: Number(data.total || 0),
    papers: Array.isArray(data.papers) ? data.papers as RealPaper[] : [],
    subjects: Array.isArray(data.subjects) ? data.subjects.map(String) : [],
  }
}

export async function fetchGeneratedPaperOptions(signal?: AbortSignal) {
  const res = await request.get('/real-papers/generated/options', { timeout: 30000, signal })
  const data = res?.data ?? res ?? {}
  return {
    subjects: Array.isArray(data.subjects) ? data.subjects.map(String) : [],
    templates: Array.isArray(data.templates) ? data.templates.map(String) : [],
    question_counts: (data.question_counts || {}) as GeneratedPaperOptions['question_counts'],
  } as GeneratedPaperOptions
}

export async function previewGeneratedRealPaper(payload: GeneratedRealPaperPayload) {
  const res = await request.post('/real-papers/generated/preview', payload, { timeout: 60000 })
  return (res?.data ?? res ?? {}) as GeneratedRealPaperResult
}

export async function createGeneratedRealPaper(payload: GeneratedRealPaperPayload) {
  const res = await request.post('/real-papers/generated', payload, { timeout: 60000 })
  return (res?.data ?? res ?? {}) as GeneratedRealPaperResult
}

export async function fetchRealPaperDetail(paperId: string, params: { student_id?: string | number } = {}) {
  const res = await request.get(`/real-papers/${paperId}`, { params, timeout: 30000 })
  const data = res?.data ?? {}
  return {
    ok: res?.ok !== false,
    paper: data.paper as RealPaper,
    groups: Array.isArray(data.groups) ? data.groups : [],
    questions: Array.isArray(data.questions) ? data.questions as RealQuestion[] : [],
    mistakeQids: Array.isArray(data.mistake_qids) ? data.mistake_qids.map(String) : [],
    attemptStates: Array.isArray(data.attempt_states) ? data.attempt_states as QuestionAttemptState[] : [],
  }
}

export async function fetchGeneratedRealPaperDetail(bookId: string | number, params: { student_id?: string | number } = {}) {
  const res = await request.get(`/real-papers/books/${bookId}`, { params, timeout: 30000 })
  const data = res?.data ?? {}
  return {
    ok: res?.ok !== false,
    paper: data.paper as RealPaper,
    groups: Array.isArray(data.groups) ? data.groups : [],
    questions: Array.isArray(data.questions) ? data.questions as RealQuestion[] : [],
    mistakeQids: Array.isArray(data.mistake_qids) ? data.mistake_qids.map(String) : [],
    attemptStates: Array.isArray(data.attempt_states) ? data.attempt_states as QuestionAttemptState[] : [],
  }
}

export async function fetchGeneratedPracticeBookPdf(bookId: string | number) {
  const data: any = await request.get(`/real-papers/books/${encodeURIComponent(bookId)}/download-pdf`, {
    responseType: 'blob',
    timeout: 300000,
  })
  return data instanceof Blob ? data : new Blob([data], { type: 'application/pdf' })
}

export async function createMistakeBookFromRealPaper(payload: {
  student_id: string | number
  name: string
  subject?: string
  term?: string
  source?: string
  paper_id?: string
  paper_title?: string
  qids: string[]
  mistake_items?: Array<{
    qid: string
    item_key?: string
    parent_qid?: string
    label?: string
    question_no?: string
    paper_question_no?: string
    item_type?: string
  }>
}) {
  const res = await request.post('/mistake_books', payload, { timeout: 30000 })
  return {
    ok: res?.ok !== false,
    book_id: res?.book_id ?? res?.data?.book_id,
    count: Number(res?.count ?? res?.data?.count ?? 0),
    practice: res?.practice ?? res?.data?.practice,
    error: res?.error,
  }
}
