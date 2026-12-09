// src/stores/selection.ts
import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { useSession } from './session'
import { fetchOverviewTerms, fetchOverviewByTerm, fetchOverviewAll } from '@/api/overview'

type Term = { code: string; label: string }
type Exam = { id: number; name: string; date: string; label: string; subject_id?: number; class_id?: number }

const LS_KEY = (sid: string) => `sp:lastSel:v1:${sid}`

export const useSelection = defineStore('selection', () => {
  const session = useSession()

  // 下拉数据
  const terms = ref<Term[]>([])
  const exams = ref<Exam[]>([])

  // 当前选择
  const currentTerm = ref<string | undefined>(undefined)
  const currentExamId = ref<number | undefined>(undefined)

  // —— 从本地恢复该学生上次选择 —— 
  function loadFromLocal() {
    if (!session.studentId) return
    try {
      const raw = localStorage.getItem(LS_KEY(session.studentId))
      if (!raw) return
      const parsed = JSON.parse(raw)
      currentTerm.value = parsed.termCode
      currentExamId.value = parsed.examId
    } catch {}
  }

  // —— 保存该学生当前选择 —— 
  function saveToLocal() {
    if (!session.studentId) return
    const payload = { termCode: currentTerm.value, examId: currentExamId.value }
    localStorage.setItem(LS_KEY(session.studentId), JSON.stringify(payload))
  }

  // 将后端 exams 映射为本地 Exam 结构
  function mapExams(list: any[]): Exam[] {
    return (list || []).map((e: any) => ({
      id: Number(e.examId),
      name: String(e.examName ?? ''),
      date: String(e.date ?? ''),
      label: `${e.date ?? ''} ${e.examName ?? ''}`.trim(),
    }))
  }

  // 切换学期 → 拉取考试并合理设默认值（优先本地记忆）
  async function setTerm(code?: string) {
    const preferredExamId = currentExamId.value
    currentTerm.value = code
    currentExamId.value = undefined
    exams.value = []
    if (!session.studentId) return

    let list: any[] = []
    if (!code || code === 'ALL') {
      const data = await fetchOverviewAll(session.studentId)
      list = data?.exams ?? []
    } else {
      const data = await fetchOverviewByTerm(session.studentId, code)
      list = data?.exams ?? []
    }

    const mapped = mapExams(list)
    exams.value = mapped

    // 默认：优先用本地记忆的 examId；不合法则取最近一场（列表第一个）
    const ok = mapped.find(x => x.id === preferredExamId)
    currentExamId.value = ok?.id ?? mapped[0]?.id
    saveToLocal()
  }

  // 切换考试
  function setExam(examId?: number) {
    currentExamId.value = examId
    saveToLocal()
  }

  // —— 初始化（登录后/切换学生后调用） —— 
  async function init() {
    terms.value = []
    exams.value = []
    currentTerm.value = undefined
    currentExamId.value = undefined

    if (!session.studentId) return

    // 1) 拉学期（来自 /overview/terms），并在首位加“全部学期”
    const list = await fetchOverviewTerms(session.studentId)
    const options = (list || []).map((t: any) => ({ code: String(t.code), label: String(t.label ?? t.code) }))
    terms.value = [{ code: 'ALL', label: '全部学期' }, ...options]

    // 2) 恢复本地学期；不合法则默认取“全部学期”（ALL，或后备为第一项）
    loadFromLocal()
    const validTerm = terms.value.find(t => t.code === currentTerm.value)?.code
    if (!validTerm) currentTerm.value = terms.value[0]?.code ?? 'ALL'

    // 3) 触发学期设置（内部会拉取考试并恢复 examId）
    if (currentTerm.value) {
      await setTerm(currentTerm.value)
    }
  }

  // 监听“当前学生”变化：切换学生时，重新初始化（恢复该学生的上次选择）
  watch(() => session.studentId, async (sid) => {
    if (sid) await init()
  }, { immediate: true })

  return {
    terms, exams,
    currentTerm, currentExamId,
    init, setTerm, setExam,
  }
})
