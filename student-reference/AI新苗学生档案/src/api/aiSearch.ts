import request from './request'

export type OcrResp = {
  ok: boolean
  latex?: string
  conf?: number
  options?: string[]
  engine?: string
  error?: string
}

export type AnalyzeResp = {
  ok: boolean
  labels?: Array<{
    rank: number
    full_path: string
    score: number
    book_name?: string
    chapter_name?: string
    section_name?: string
    hierarchy_parts?: string[]
    path_parts?: string[]
  }>
  similar_questions?: Array<{ question_id?: string; qid?: string; score: number }>
  results?: any[]
  error?: string
}

export async function ocrByImage(file: File, hint = ''): Promise<OcrResp> {
  const fd = new FormData()
  fd.append('file', file)
  if (hint) fd.append('hint', hint)
  return request.post('/ocr', fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 300000,
  })
}

export async function analyzeQuestion(payload: {
  q?: string
  qlatex?: string
  k?: number
}): Promise<AnalyzeResp> {
  return request.post('/analyze', payload, { timeout: 180000 })
}
