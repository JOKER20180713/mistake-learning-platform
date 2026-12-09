import type { MistakeItem } from '@/utils/realPaperRenderers'

export type MistakeAttemptRecord = {
  qid: string
  item_key: string
  parent_qid?: string
  label?: string
  question_no?: string
  paper_question_no?: string
  item_type?: string
}

export type JudgedAttemptRecord = MistakeAttemptRecord & {
  judgement_state: 'correct' | 'wrong'
}

export function buildSelectedMistakeQids(
  items: MistakeItem[],
  checked: Record<string, boolean>,
  selectedMistakeQid?: (item: MistakeItem) => string
): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const item of items || []) {
    if (!checked?.[item.key]) continue
    const qid = item.key || selectedMistakeQid?.(item) || item.parentQid || item.qid
    if (!qid || seen.has(qid)) continue
    seen.add(qid)
    out.push(qid)
  }
  return out
}

export function buildSelectedMistakeRecords(
  items: MistakeItem[],
  checked: Record<string, boolean>
): MistakeAttemptRecord[] {
  const seen = new Set<string>()
  const out: MistakeAttemptRecord[] = []
  for (const item of items || []) {
    if (!checked?.[item.key]) continue
    const itemKey = item.key || item.qid
    if (!itemKey || seen.has(itemKey)) continue
    seen.add(itemKey)
    out.push({
      qid: item.qid,
      item_key: itemKey,
      parent_qid: item.parentQid || '',
      label: item.label || '',
      question_no: item.label || '',
      paper_question_no: item.questionNo || item.label || '',
      item_type: item.itemType || '',
    })
  }
  return out
}

export function buildAttemptRecords(items: MistakeItem[]): MistakeAttemptRecord[] {
  const seen = new Set<string>()
  const out: MistakeAttemptRecord[] = []
  for (const item of items || []) {
    const itemKey = item.key || item.qid
    if (!itemKey || seen.has(itemKey)) continue
    seen.add(itemKey)
    out.push({
      qid: item.qid,
      item_key: itemKey,
      parent_qid: item.parentQid || '',
      label: item.label || '',
      question_no: item.label || '',
      paper_question_no: item.questionNo || item.label || '',
      item_type: item.itemType || '',
    })
  }
  return out
}

export function buildJudgedAttemptRecords(
  items: MistakeItem[],
  checked: Record<string, boolean>,
  correctItemKeys: ReadonlySet<string>
): JudgedAttemptRecord[] {
  const judgedItems = (items || []).filter((item) => (
    !!checked?.[item.key] || correctItemKeys.has(item.key)
  ))
  const stateByKey = new Map(judgedItems.map((item) => [
    item.key || item.qid,
    checked?.[item.key] ? 'wrong' as const : 'correct' as const,
  ]))
  return buildAttemptRecords(judgedItems).map((record) => ({
    ...record,
    judgement_state: stateByKey.get(record.item_key) || 'correct',
  }))
}

export function buildMistakeCheckedMap(
  items: MistakeItem[],
  isChecked?: (item: MistakeItem) => boolean
): Record<string, boolean> {
  const next: Record<string, boolean> = {}
  for (const item of items || []) {
    next[item.key] = isChecked ? !!isChecked(item) : false
  }
  return next
}
