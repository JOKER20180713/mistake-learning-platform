// 统一题组（书目）行的字段
export type BookRow = {
  id: number | string
  name?: string
  subject?: string
  term_no?: number | null
  term_label?: string
  source?: string
  status?: string
  assigned_at?: string | null
  created_at?: string | null
  updated_at?: string | null
  // 原始数据（调试/扩展用）
  __raw?: any
}

/** 把后端返回（错题本 / 自主练习）规整为 BookRow */
export function normalizeBookRow(row: any): BookRow {
  const subject =
    row?.subject_text ?? row?.subject ?? ''
  const term_no: number | null =
    row?.term_no != null ? Number(row.term_no) : null
  const term_label =
    row?.term_label ?? row?.term_text ?? row?.term ?? ''

  return {
    id: row?.id,
    name: row?.name,
    subject,
    term_no,
    term_label,
    source: row?.source,
    status: row?.status,
    assigned_at: row?.assigned_at ?? null,
    created_at: row?.created_at ?? null,
    updated_at: row?.updated_at ?? null,
    __raw: row,
  }
}
