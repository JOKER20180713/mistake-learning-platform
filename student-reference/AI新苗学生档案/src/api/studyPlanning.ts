import request from './request'

export function fetchStudyPlanningOverview(date?: string) {
  return request.get('/ai-learning/planning/overview', { params: { date } })
}

export function createManualPracticeSession(payload: Record<string, any>) {
  return request.post('/ai-learning/planning/sessions', payload)
}

export function deleteManualPracticeSession(id: number) {
  return request.delete(`/ai-learning/planning/sessions/${id}`)
}

export function fetchRemedialBooks() {
  return request.get('/ai-learning/planning/remedial-books')
}

export function createSevenDayPlan(payload: { start_date: string; book_ids: number[] }) {
  return request.post('/ai-learning/planning/seven-day-plan', payload)
}

export function submitStudyPlanTask(taskId: number | string) {
  return request.post(`/ai-learning/planning/tasks/${taskId}/submit`, {})
}
