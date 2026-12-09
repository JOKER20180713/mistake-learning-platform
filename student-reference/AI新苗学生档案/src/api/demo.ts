import request from './request'
import type { StudentRow } from './students'

export type DemoStudentRow = StudentRow & {
  is_demo?: boolean
}

export function createDemoStudentSession(payload: {
  account_username?: string
  session_key?: string
}) {
  return request.post<{ ok: boolean; data: DemoStudentRow; stats?: Record<string, number> }>(
    '/demo/student-session',
    payload
  )
}

