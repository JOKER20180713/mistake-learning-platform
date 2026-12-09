import type { RealPaper, RealQuestion } from '@/api/realPapers'

export type RealSubQuestion = NonNullable<RealQuestion['sub_questions']>[number]

export type RealPaperSubjectKey =
  | 'chinese'
  | 'math'
  | 'english'
  | 'physics'
  | 'chemistry'
  | 'biology'
  | 'default'

export type MistakeItem = {
  key: string
  label: string
  qid: string
  parentQid?: string
  parentKey?: string
  level?: number
  itemType?: 'question' | 'sub_question' | 'blank' | 'choice'
  questionNo?: string
}

export type RealPaperRenderer = {
  key: RealPaperSubjectKey
  questionStem(question: RealQuestion): string
  questionOptions(question: RealQuestion): string[]
  subQuestionStem(sub: RealSubQuestion): string
  subQuestionOptions(sub: RealSubQuestion): string[]
  renderableSubQuestions(question: RealQuestion): RealSubQuestion[]
  mistakeItems(questions: RealQuestion[]): MistakeItem[]
  selectedMistakeQid(item: MistakeItem): string
  answerHtml(answer: string): string
}

function includesAny(text: string, words: string[]) {
  const src = text.toLowerCase()
  return words.some((word) => src.includes(word.toLowerCase()))
}

export function detectRealPaperSubject(
  paper: RealPaper | null | undefined,
  fallbackId = ''
): RealPaperSubjectKey {
  const text = [
    paper?.subject,
    paper?.paper_id,
    paper?.id,
    fallbackId,
  ].filter(Boolean).join(' ')

  if (includesAny(text, ['语文', 'chinese', '10_'])) return 'chinese'
  if (includesAny(text, ['数学', 'math', '11_'])) return 'math'
  if (includesAny(text, ['英语', 'english', '12_'])) return 'english'
  if (includesAny(text, ['物理', 'physics', '13_'])) return 'physics'
  if (includesAny(text, ['化学', 'chemistry', '14_'])) return 'chemistry'
  if (includesAny(text, ['生物', 'biology', '15_'])) return 'biology'
  return 'default'
}

export function normalizeMistakeLabel(label: string) {
  const romanMap: Record<string, string> = {
    I: '1',
    II: '2',
    III: '3',
    IV: '4',
    V: '5',
    VI: '6',
    VII: '7',
    VIII: '8',
    IX: '9',
    X: '10',
    'Ⅰ': '1',
    'Ⅱ': '2',
    'Ⅲ': '3',
    'Ⅳ': '4',
    'Ⅴ': '5',
    'Ⅵ': '6',
    'Ⅶ': '7',
    'Ⅷ': '8',
    'Ⅸ': '9',
    'Ⅹ': '10',
  }
  const circledMap: Record<string, string> = {
    '①': '1',
    '②': '2',
    '③': '3',
    '④': '4',
    '⑤': '5',
    '⑥': '6',
    '⑦': '7',
    '⑧': '8',
    '⑨': '9',
    '⑩': '10',
  }
  return String(label || '')
    .replace(/[①②③④⑤⑥⑦⑧⑨⑩]/g, (m) => circledMap[m] || m)
    .replace(/-(Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ|I|II|III|IV|V|VI|VII|VIII|IX|X)$/g, (_, r) => `-${romanMap[r] || r}`)
}

function defaultQuestionOptions(question: RealQuestion) {
  return (question.options || []).map((option) => option.html || '')
}

function normalizeMistakeLabelSafe(label: string) {
  const romanMap: Record<string, string> = {
    I: '1',
    II: '2',
    III: '3',
    IV: '4',
    V: '5',
    VI: '6',
    VII: '7',
    VIII: '8',
    IX: '9',
    X: '10',
    '\u2160': '1',
    '\u2161': '2',
    '\u2162': '3',
    '\u2163': '4',
    '\u2164': '5',
    '\u2165': '6',
    '\u2166': '7',
    '\u2167': '8',
    '\u2168': '9',
    '\u2169': '10',
  }
  const circledMap: Record<string, string> = {
    '\u2460': '1',
    '\u2461': '2',
    '\u2462': '3',
    '\u2463': '4',
    '\u2464': '5',
    '\u2465': '6',
    '\u2466': '7',
    '\u2467': '8',
    '\u2468': '9',
    '\u2469': '10',
  }
  return String(label || '')
    .replace(/[\u2460-\u2469]/g, (m) => circledMap[m] || m)
    .replace(/-(\u2160|\u2161|\u2162|\u2163|\u2164|\u2165|\u2166|\u2167|\u2168|\u2169|I|II|III|IV|V|VI|VII|VIII|IX|X)$/g, (_, r) => `-${romanMap[r] || r}`)
}

function makeMistakeItem(input: MistakeItem): MistakeItem {
  return {
    ...input,
    questionNo: input.questionNo || input.label,
    level: input.level ?? 0,
    itemType: input.itemType || 'question',
  }
}

function backendMistakeItemsForQuestion(question: RealQuestion): MistakeItem[] {
  const rawItems = Array.isArray(question.mistake_items) ? question.mistake_items : []
  return rawItems.flatMap((raw) => {
    const qid = String(raw.qid || question.qid || '').trim()
    const key = String(raw.item_key || raw.key || qid).trim()
    const label = normalizeMistakeLabelSafe(String(
      raw.label || raw.question_no || question.qno || question.index || ''
    ))
    if (!qid || !key || !label) return []
    return [makeMistakeItem({
      key,
      label,
      qid,
      parentQid: String(raw.parent_qid || '').trim() || undefined,
      parentKey: String(raw.parent_key || '').trim() || undefined,
      level: Number(raw.level || 0),
      itemType: raw.item_type || 'question',
      questionNo: String(raw.question_no || label),
    })]
  })
}

function preferBackendMistakeItems(
  questions: RealQuestion[],
  fallback: (questions: RealQuestion[]) => MistakeItem[]
) {
  return questions.flatMap((question) => {
    const canonical = backendMistakeItemsForQuestion(question)
    return canonical.length ? canonical : fallback([question])
  })
}


function questionMistakeItem(question: RealQuestion): MistakeItem | null {
  const qno = question.qno || String(question.index || '')
  if (!qno || !question.qid) return null
  return makeMistakeItem({
    key: question.qid,
    label: `${qno}`,
    qid: question.qid,
    level: 0,
    itemType: 'question',
  })
}

function isChoiceQuestion(question: RealQuestion) {
  const metaText = [question.section, question.qtype].filter(Boolean).join(' ')
  const hasChoiceType = /选择题|单项选择|单选|多项选择|多选|不定项选择|choose|choice/i.test(metaText)
  if (hasChoiceType) return true

  // 兜底：部分真题数据 qtype 不稳定，但选择题通常直接挂在父题 options 上。
  // 对含填空标记的题目不做兜底，避免把英语七选五、语法填空等误判为普通选择题。
  const stem = String(question.stem || '')
  const hasBlankMarker = /<bk\b|_{2,}|＿{2,}|-{5,}|(?:\(|（)\s*(?:&nbsp;|\s|<[^>]+>)*\s*(?:\)|）)/i.test(stem)
  return (question.options || []).length >= 2 && !hasBlankMarker
}

function pushQuestionMistakeItem(items: MistakeItem[], question: RealQuestion) {
  const item = questionMistakeItem(question)
  if (item) items.push(item)
}

function defaultQuestionStem(question: RealQuestion) {
  return question.stem || ''
}

function defaultSubQuestionOptions(sub: RealSubQuestion) {
  return (sub.options || []).map((option) => option.html || '')
}

function defaultSubQuestionStem(sub: RealSubQuestion) {
  return sub.stem || ''
}

function defaultRenderableSubQuestions(question: RealQuestion) {
  return (question.sub_questions || []).filter((sub) =>
    Boolean(String(sub.stem || '').trim()) ||
    Boolean((sub.options || []).length)
  )
}

function answerOnly(answer: string) {
  const html = String(answer || '').trim()
  if (!html) return '暂无答案'
  const analysisMarker =
    /(?:<[^>]*>\s*)*(?:【\s*(?:分析|详解|解析)\s*】|\[\s*(?:分析|详解|解析)\s*\]|(?:分析|详解|解析)\s*[:：])[\s\S]*$/i
  return html.replace(analysisMarker, '').trim() || '暂无答案'
}

function parentAndSubMistakeItems(questions: RealQuestion[]) {
  const items: MistakeItem[] = []
  for (const question of questions) {
    if (isChoiceQuestion(question)) {
      pushQuestionMistakeItem(items, question)
      continue
    }

    const qno = question.qno || String(question.index || '')
    const subQuestions = question.sub_questions || []
    if (subQuestions.length) {
      for (const sub of subQuestions) {
        items.push({
          key: sub.qid,
          label: normalizeMistakeLabel(sub.label || `${qno}-${sub.qno || ''}`),
          qid: sub.qid,
          parentQid: question.qid,
        })
      }
    } else {
      items.push({
        key: question.qid,
        label: `${qno}`,
        qid: question.qid,
      })
    }
  }
  return items
}

function subOnlyMistakeItems(questions: RealQuestion[]) {
  const items: MistakeItem[] = []
  for (const question of questions) {
    const qno = question.qno || String(question.index || '')
    const subQuestions = question.sub_questions || []
    if (subQuestions.length) {
      for (const sub of subQuestions) {
        items.push({
          key: sub.qid,
          label: englishSubQuestionLabel(sub, qno),
          qid: sub.qid,
          parentQid: question.qid,
        })
      }
      continue
    }

    if (isChoiceQuestion(question)) {
      pushQuestionMistakeItem(items, question)
      continue
    }

    const blankLabels = extractEnglishBlankLabels(question)
    if (blankLabels.length) {
      for (const label of blankLabels) {
        items.push({
          key: `${question.qid}#${label}`,
          label,
          qid: question.qid,
        })
      }
      continue
    }

    items.push({
      key: question.qid,
      label: `${qno}`,
      qid: question.qid,
    })
  }
  return items
}

function subQuestionMistakeItems(questions: RealQuestion[]) {
  const items: MistakeItem[] = []
  let nextQuestionNo = 1

  const topNo = (label: string) => {
    const match = String(label || '').match(/^([1-9]\d*)/)
    return match ? Number(match[1]) : 0
  }
  const bumpNextNo = (label: string) => {
    const no = topNo(label)
    if (no >= nextQuestionNo) nextQuestionNo = no + 1
  }
  const continuousSubNo = (sub: RealSubQuestion, fallback: string) => {
    const candidates = [
      sub.qno,
      leadingQuestionNoFromHtml(sub.stem || ''),
      sub.label,
      fallback,
    ]
      .map((value) => normalizeMistakeLabel(String(value || '')))
      .filter(Boolean)

    for (const candidate of candidates) {
      const no = topNo(candidate)
      if (no && no >= nextQuestionNo) return String(no)
    }
    return String(nextQuestionNo || fallback || '')
  }

  for (const question of questions) {
    const qno = question.qno || String(question.index || '')
    const subQuestions = question.sub_questions || []
    if (subQuestions.length) {
      const subItems = subQuestions.flatMap((sub) => {
        const subNo = continuousSubNo(sub, qno)
        const nestedItems = blankMistakeItemsForQuestion({
          ...question,
          qid: sub.qid || question.qid,
          qno: subNo,
          stem: sub.stem || '',
        }, { mode: 'append' })
        bumpNextNo(subNo)
        if (nestedItems.length) return nestedItems
        return [{
          key: sub.qid,
          label: subNo,
          qid: sub.qid,
          parentQid: question.qid,
        }]
      })
      items.push(...subItems)
      continue
    }

    if (isChoiceQuestion(question)) {
      pushQuestionMistakeItem(items, question)
      bumpNextNo(qno)
      continue
    }

    const blankItems = blankMistakeItemsForQuestion(question, { mode: 'replace' })
    if (blankItems.length) {
      items.push(...blankItems)
      bumpNextNo(qno)
      continue
    }

    items.push({
      key: question.qid,
      label: `${qno}`,
      qid: question.qid,
    })
    bumpNextNo(qno)
  }
  return items
}

type BlankMistakeMode = 'none' | 'replace' | 'append'

function stripHtmlText(html: string) {
  return String(html || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\[\[[^\]]+\]\]/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function leadingQuestionNoFromHtml(html: string) {
  const text = stripHtmlText(html || '')
  const match = text.match(/^([1-9]\d{0,2})\s*[\.．、)]/)
  return match ? match[1] : ''
}

function englishSubQuestionLabel(sub: RealSubQuestion, fallback: string) {
  return normalizeMistakeLabel(
    leadingQuestionNoFromHtml(sub.stem || '') ||
    sub.qno ||
    sub.label ||
    fallback
  )
}

function countBlankMarkers(html: string) {
  const source = String(html || '')
  const bkCount = (source.match(/<bk\b[\s\S]*?<\/bk>/gi) || []).length
  if (bkCount) return bkCount
  const underlineCount = (source.match(/(?:_{2,}|＿{2,}|-{5,})/g) || []).length
  if (underlineCount) return underlineCount
  const parenBlankCount = (source.match(/(?:\(|（)\s*(?:&nbsp;|\s|<[^>]+>)*\s*(?:\)|）)/g) || []).length
  if (parenBlankCount) return parenBlankCount
  return (source.match(/(?:_{3,}|＿{3,}|-{5,})/g) || []).length
}

function findSubQuestionMarks(html: string) {
  const source = String(html || '')
  const patterns = [
    /(?:\(|（|&#x?ff08;|&lpar;)\s*([1-9]\d?)\s*(?:\)|）|&#x?ff09;|&rpar;)/gi,
    /(?:\(|（)\s*([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)\s*(?:\)|）)/g,
    /([①②③④⑤⑥⑦⑧⑨⑩])/g,
  ]

  for (const pattern of patterns) {
    const matches = Array.from(source.matchAll(pattern))
      .map((match) => ({
        index: Number(match.index || 0),
        label: String(match[1] || '').trim(),
      }))
      .filter((match) => Boolean(match.label))
    if (matches.length) return matches
  }
  return []
}

function blankMistakeItemsForQuestion(
  question: RealQuestion,
  options: { mode: BlankMistakeMode } = { mode: 'append' }
) {
  if (options.mode === 'none') return []

  const qno = question.qno || String(question.index || '')
  const stem = String(question.stem || '')
  const marks = findSubQuestionMarks(stem)
  if (!qno || !stem || marks.length < 2) return []

  const items: MistakeItem[] = []
  for (let i = 0; i < marks.length; i += 1) {
    const mark = marks[i]
    const next = marks[i + 1]
    const segment = stem.slice(mark.index, next ? next.index : stem.length)
    const blankCount = countBlankMarkers(segment)
    const baseLabel = normalizeMistakeLabel(`${qno}-${mark.label}`)
    if (!blankCount) {
      if (options.mode === 'append') {
        items.push({
          key: `${question.qid}#${baseLabel}`,
          label: baseLabel,
          qid: question.qid,
        })
      }
      continue
    }

    if (blankCount === 1) {
      items.push({
        key: `${question.qid}#${baseLabel}`,
        label: baseLabel,
        qid: question.qid,
      })
      continue
    }

    for (let blankIndex = 1; blankIndex <= blankCount; blankIndex += 1) {
      const label = `${baseLabel}-${blankIndex}`
      items.push({
        key: `${question.qid}#${label}`,
        label,
        qid: question.qid,
      })
    }
  }
  return items
}

function detailedMistakeItemsForQuestion(question: RealQuestion) {
  const qno = question.qno || String(question.index || '')
  if (!qno || !question.qid) return []

  if (isChoiceQuestion(question)) {
    const item = questionMistakeItem(question)
    return item ? [item] : []
  }

  const items: MistakeItem[] = []

  const stem = String(question.stem || '')
  const marks = findSubQuestionMarks(stem)
  if (marks.length) {
    for (let i = 0; i < marks.length; i += 1) {
      const mark = marks[i]
      const next = marks[i + 1]
      const segment = stem.slice(mark.index, next ? next.index : stem.length)
      const subLabel = normalizeMistakeLabelSafe(`${qno}-${mark.label}`)
      const subKey = `${question.qid}#${subLabel}`

      const blankCount = countBlankMarkers(segment)
      if (!blankCount || blankCount === 1) {
        items.push(makeMistakeItem({
          key: subKey,
          label: subLabel,
          qid: question.qid,
          parentQid: question.qid,
          parentKey: question.qid,
          level: 1,
          itemType: 'sub_question',
        }))
        continue
      }

      for (let blankIndex = 1; blankIndex <= blankCount; blankIndex += 1) {
        const blankLabel = `${subLabel}-${blankIndex}`
        items.push(makeMistakeItem({
          key: `${question.qid}#${blankLabel}`,
          label: blankLabel,
          qid: question.qid,
          parentQid: question.qid,
          parentKey: subKey,
          level: 2,
          itemType: 'blank',
        }))
      }
    }
    return items
  }

  for (const sub of question.sub_questions || []) {
    const subLabel = normalizeMistakeLabelSafe(sub.label || `${qno}-${sub.qno || ''}`)
    const subKey = sub.qid || `${question.qid}#${subLabel}`

    const blankCount = countBlankMarkers(sub.stem || '')
    if (!blankCount) {
      items.push(makeMistakeItem({
        key: subKey,
        label: subLabel,
        qid: sub.qid || question.qid,
        parentQid: question.qid,
        parentKey: question.qid,
        level: 1,
        itemType: 'sub_question',
      }))
      continue
    }

    for (let blankIndex = 1; blankIndex <= blankCount; blankIndex += 1) {
      const blankLabel = `${subLabel}-${blankIndex}`
      items.push(makeMistakeItem({
        key: `${subKey}#${blankLabel}`,
        label: blankLabel,
        qid: sub.qid || question.qid,
        parentQid: question.qid,
        parentKey: subKey,
        level: 2,
        itemType: 'blank',
      }))
    }
  }

  if (!items.length) {
    items.push(makeMistakeItem({
      key: question.qid,
      label: `${qno}`,
      qid: question.qid,
      level: 0,
      itemType: 'question',
    }))
  }

  return items
}

function includesDecodedAny(text: string, words: string[]) {
  return words.some((word) => text.includes(word))
}

function shouldUsePhysicsBlankLabels(question: RealQuestion) {
  const text = [
    question.section,
    question.qtype,
    stripHtmlText(question.stem || ''),
  ].join(' ')
  return includesDecodedAny(text, ['\u5b9e\u9a8c', '\u63a2\u7a76', '\u6d4b\u91cf'])
}

function shouldUseChineseBlankLabels(question: RealQuestion) {
  const text = [
    question.section,
    question.qtype,
    stripHtmlText(question.stem || ''),
  ].join(' ')
  return includesDecodedAny(text, [
    '\u540d\u7bc7',
    '\u540d\u53e5',
    '\u9ed8\u5199',
    '\u8865\u5199',
    '\u7a7a\u7f3a',
  ])
}

function isCircledNumberLabel(label: string) {
  return /[①②③④⑤⑥⑦⑧⑨⑩]/.test(String(label || ''))
}

function chemistryMistakeItems(questions: RealQuestion[]) {
  const items: MistakeItem[] = []
  for (const question of questions) {
    if (isChoiceQuestion(question)) {
      pushQuestionMistakeItem(items, question)
      continue
    }

    const qno = question.qno || String(question.index || '')
    const blankItems = blankMistakeItemsForQuestion(question, { mode: 'replace' })
    if (blankItems.length) {
      items.push(...blankItems)
      continue
    }

    const subQuestions = (question.sub_questions || []).filter((sub) => {
      const rawLabel = String(sub.qno || sub.label || '')
      return !isCircledNumberLabel(rawLabel)
    })

    if (subQuestions.length) {
      for (const sub of subQuestions) {
        items.push({
          key: sub.qid,
          label: normalizeMistakeLabel(sub.label || `${qno}-${sub.qno || ''}`),
          qid: sub.qid,
          parentQid: question.qid,
        })
      }
    } else {
      items.push({
        key: question.qid,
        label: `${qno}`,
        qid: question.qid,
      })
    }
  }
  return items
}

function physicsMistakeItems(questions: RealQuestion[]) {
  const items: MistakeItem[] = []
  for (const question of questions) {
    items.push(...detailedMistakeItemsForQuestion(question))
  }
  return items
}

function chineseSubQuestionStem(sub: RealSubQuestion) {
  const stem = String(sub.stem || '').trim()
  const no = normalizeMistakeLabel(sub.qno || sub.label || '')
  if (!no || new RegExp(`^\\s*(?:${no}|${no.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})[\\.．、]`).test(stem)) {
    return stem
  }
  return `<span class="question-no">${no}．</span>${stem}`
}

function formatPhysicsSubQuestionBlocks(html: string) {
  const source = String(html || '').trim()
  if (!source) return source

  return source
    .replace(/(?:\s|&nbsp;|<br\s*\/?>)*([（(]\s*[1-9]\d?\s*[）)])/gi, (_match, label, offset) => {
      const breakTag = offset > 0 ? '<br>' : ''
      return `${breakTag}<span class="physics-sub-no">${label}</span>`
    })
    .replace(/^(?:<br\s*\/?>)+/i, '')
}

function physicsQuestionStem(question: RealQuestion) {
  return formatPhysicsSubQuestionBlocks(question.stem || '')
}

function physicsSubQuestionStem(sub: RealSubQuestion) {
  return formatPhysicsSubQuestionBlocks(sub.stem || '')
}

function extractEnglishBlankLabels(question: RealQuestion): string[] {
  const qtype = String(question.qtype || '')
  const stem = String(question.stem || '')
  const isBlankChoice =
    /七选五|阅读还原|补全|选句填空|语法填空|短文语填/i.test(qtype) ||
    ((question.options || []).length >= 5 && /<bk\b/i.test(stem)) ||
    (!(question.sub_questions || []).length && /<bk\b/i.test(stem))
  if (!isBlankChoice || !stem) return []

  const labels: string[] = []
  const seen = new Set<string>()
  const patterns = [
    /<bk\b[^>]*>[\s\S]*?<u\b[^>]*>\s*(\d{1,3})\s*<\/u>[\s\S]*?<\/bk>/gi,
    /<u\b[^>]*>\s*(\d{1,3})\s*<\/u>/gi,
  ]

  for (const pattern of patterns) {
    for (const match of stem.matchAll(pattern)) {
      const label = String(match[1] || '').trim()
      const no = Number(label)
      if (!label || no < 1 || no > 200 || seen.has(label)) continue
      seen.add(label)
      labels.push(label)
    }
    if (labels.length) break
  }
  return labels
}

function createRenderer(
  key: RealPaperSubjectKey,
  overrides: Partial<RealPaperRenderer> = {}
): RealPaperRenderer {
  return {
    key,
    questionStem: defaultQuestionStem,
    questionOptions: defaultQuestionOptions,
    subQuestionStem: defaultSubQuestionStem,
    subQuestionOptions: defaultSubQuestionOptions,
    renderableSubQuestions: defaultRenderableSubQuestions,
    mistakeItems: parentAndSubMistakeItems,
    selectedMistakeQid: (item) => item.parentQid || item.qid,
    answerHtml: answerOnly,
    ...overrides,
  }
}

const renderers: Record<RealPaperSubjectKey, RealPaperRenderer> = {
  chinese: createRenderer('chinese', {
    subQuestionStem: chineseSubQuestionStem,
    mistakeItems: subQuestionMistakeItems,
    selectedMistakeQid: (item) => item.qid,
  }),
  math: createRenderer('math'),
  english: createRenderer('english', {
    mistakeItems: subOnlyMistakeItems,
    selectedMistakeQid: (item) => item.qid,
  }),
  physics: createRenderer('physics', {
    questionStem: physicsQuestionStem,
    subQuestionStem: physicsSubQuestionStem,
    mistakeItems: physicsMistakeItems,
  }),
  chemistry: createRenderer('chemistry', {
    mistakeItems: physicsMistakeItems,
  }),
  biology: createRenderer('biology', {
    mistakeItems: physicsMistakeItems,
  }),
  default: createRenderer('default'),
}

export function getRealPaperRenderer(
  paper: RealPaper | null | undefined,
  fallbackId = ''
) {
  const renderer = renderers[detectRealPaperSubject(paper, fallbackId)] || renderers.default
  return {
    ...renderer,
    // The backend question_subitems module is the single authority for
    // parent questions, real sub-questions, nested ① children and mixed
    // blank/choice leaves.  Subject renderers remain only as a compatibility
    // fallback for legacy API responses without mistake_items.
    mistakeItems: (questions: RealQuestion[]) => (
      preferBackendMistakeItems(questions, renderer.mistakeItems)
    ),
  }
}
