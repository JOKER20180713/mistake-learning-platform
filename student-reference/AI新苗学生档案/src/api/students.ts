import http from './http'

export interface StudentRow {
  id: number
  name: string
  class_id: number
  class_name: string
  grade_id: number
  grade_name: string
  school_name: string
}

/** GET /api/students/:id */
export function fetchStudent(studentId: string | number) {
  return http.get<{ ok: boolean; data: StudentRow }>(`/api/students/${studentId}`)
}

/** GET /api/classes/:class_id/students  → 用来首选一个学生ID */
export function listStudentsByClass(classId: string | number) {
  return http.get<{ ok: boolean; count: number; data: { id: number; name: string }[] }>(
    `/api/classes/${classId}/students`
  )
}
