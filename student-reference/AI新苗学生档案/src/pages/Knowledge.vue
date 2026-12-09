<template>
  <a-card :loading="pageLoading" class="knowledge-page-card">
    <div class="scope-panel">
      <div class="scope-controls">
        <div class="scope-row">
          <div class="scope-label">
            <span>学科</span>
            <small>选择学习方向</small>
          </div>
          <div class="scope-options">
            <button
              v-for="item in subjectOptions"
              :key="item.value"
              type="button"
              class="scope-chip"
              :class="{ 'is-active': String(subjectId) === String(item.value) }"
              @click="setSubject(item.value)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="scope-row">
          <div class="scope-label">
            <span>课本</span>
            <small>切换教材结构</small>
          </div>
          <div v-if="bookOptions.length" class="scope-options scope-options--books">
            <button
              v-for="item in bookOptions"
              :key="item.value"
              type="button"
              class="scope-chip scope-chip--book"
              :class="{ 'is-active': String(bookId) === String(item.value) }"
              @click="setBook(String(item.value))"
            >
              {{ item.label }}
            </button>
          </div>
          <div v-else class="scope-options">
            <a-skeleton-button active size="small" style="width:140px" />
          </div>
        </div>
      </div>
      <div class="scope-current">
        <span>当前范围</span>
        <strong>{{ currentScopeTitle }}</strong>
        <small>{{ flatNodeCount }} 个知识节点</small>
      </div>
    </div>

    <div class="knowledge-metrics">
      <div class="metric-card">
        <span class="metric-label">我的掌握</span>
        <strong>{{ minePct(avgMineRate, treeRoot?.practice_count) }}</strong>
        <span class="metric-note">当前课本加权</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">班级均值</span>
        <strong>{{ classPct(avgClassRate) }}</strong>
        <span class="metric-note">同课本对照</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">薄弱节点</span>
        <strong>{{ weakNodeCount }}/{{ flatNodeCount }}</strong>
        <span class="metric-note">薄弱节点数 / 总节点数</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">练习总览</span>
        <strong>{{ bookPracticeCorrect }}/{{ bookPracticeTotal }}</strong>
        <span class="metric-note">答对题数 / 总做题量</span>
      </div>
    </div>

    <div class="knowledge-layout">
      <section class="panel panel--tree">
        <header class="panel-head">
          <div>
            <h3>知识结构</h3>
            <p>书 → 章 → 节，点击节点查看练习记录</p>
          </div>
          <a-tag color="blue">{{ selectedBookName || '未选择课本' }}</a-tag>
        </header>

        <a-spin :spinning="treeLoading">
          <div class="tree-shell">

          <KnowledgeTree
            v-if="treeNodes.length"
            :nodes="treeNodes"
            :loading="treeLoading"
            :selected="selectedNodeId || undefined"
            @select="onNodeSelect"
          />
            <a-empty v-else description="暂无知识点数据" />
          </div>
        </a-spin>
      </section>

      <section class="panel panel--detail">
        <header class="panel-head">
          <div>
            <h3>{{ selectedNodeTitle || '选择一个知识点' }}</h3>
            <p>{{ selectedNodeId ? '节点掌握情况与练习记录' : '从左侧知识结构中选择节点后查看明细' }}</p>
          </div>
          <SpecialTrainBtn
            v-if="selectedNodeId"
            :student-id="studentId"
            :subject="selectedSubjectName"
            :kp-id="selectedKnowledgePointId"
            :kp-name="selectedNodeTitle"
            :fallback-tip="false"
            :loading="specialTrainingLoading"
            size="middle"
            @train="openSpecialTraining"
          />
        </header>

        <div class="detail-shell">
          <template v-if="!selectedNodeId">
          <div class="empty-detail">
            <a-empty description="请选择左侧一个知识点" />
          </div>
          </template>

          <template v-else>
          <div class="node-summary">
            <div class="node-score-card">
              <span>我的掌握</span>
              <strong>{{ minePct(selectedNodeRate, selectedNodePracticeCount) }}</strong>
              <a-progress
                :percent="progressValue(selectedNodeRate)"
                :show-info="false"
                stroke-color="#1677ff"
                size="small"
              />
            </div>
            <div class="node-score-card">
              <span>班级均值</span>
              <strong>{{ classPct(selectedNodeAvg) }}</strong>
              <a-progress
                :percent="progressValue(selectedNodeAvg)"
                :show-info="false"
                stroke-color="#94a3b8"
                size="small"
              />
            </div>
            <div class="node-score-card">
              <span>练习记录</span>
              <strong>{{ filteredPracticeItems.length }}</strong>
              <small>已完成题目</small>
            </div>
          </div>

          <div class="practice-panel-title">
            <span>{{ practiceTitle }}</span>
            <div class="practice-panel-actions">
              <a-segmented
                v-model:value="practiceFilter"
                size="small"
                :options="practiceFilterOptions"
                @change="saveKnowledgePreferences"
              />
              <span class="practice-count">{{ filteredPracticeItems.length }}</span>
            </div>
          </div>
            <a-spin :spinning="practiceLoading">
              <template v-if="filteredPracticeItems.length">
                <a-table
                  class="practice-table"
                  :data-source="filteredPracticeItems"
                  :columns="columns"
                  :pagination="false"
                  :row-key="rowKey"
                  size="small"
                  :scroll="{ x: true }"
                  :expanded-row-keys="expandedRowKeys"
                  :expand-row-by-click="true"
                  @expand="onExpand"
                >
                  <!-- 单元格渲染 -->
                  <template #bodyCell="{ column, record }">
                    <template v-if="column.key === 'qid'">
                      <span
                        class="text-blue-600 cursor-pointer"
                        @click.stop="toggleRow(record)"
                      >
                        {{ record.qid }}
                      </span>
                    </template>

                    <template v-else-if="column.key === 'correct'">
                      <a-tag
                        :color="
                          record.correct === true
                            ? 'green'
                            : record.correct === false
                            ? 'red'
                            : 'default'
                        "
                      >
                        {{ record.correct === true ? '对' : record.correct === false ? '错' : '未知' }}
                      </a-tag>
                    </template>

                    <template v-else-if="column.key === 'done_at'">
                      {{ record.done_at || '' }}
                    </template>
                  </template>

                  <!-- 行展开区域 -->
                  <template #expandedRowRender="{ record }">
                    <div class="practice-expanded px-3 py-2 bg-white" @click.stop>
                      <a-skeleton :loading="qState(record.qid).loading" active>
                        <template v-if="qState(record.qid).error">
                          <a-alert type="error" :message="qState(record.qid).error" show-icon />
                        </template>
                        <template v-else>
                          <QuestionPreview
                            v-if="qState(record.qid).loaded"
                            :key="String(record.qid)"
                            :stem="qState(record.qid).stem"
                            :options="qState(record.qid).options"
                            :images-map="qState(record.qid).imagesMap"
                            :images-map-full="qState(record.qid).imagesMapFull"
                            :images-index="qState(record.qid).imagesIndex"
                            :assets-base="qState(record.qid).assetsBase"
                            :paper-id="qState(record.qid).paperId"
                          />
                          <a-empty v-else description="暂无题面数据" />
                        </template>
                      </a-skeleton>
                    </div>
                  </template>
                </a-table>
              </template>
              <a-empty v-else :description="practiceFilter === 'wrong' ? '暂无错题记录' : '暂无练习记录'" />
            </a-spin>
          </template>
        </div>
      </section>
    </div>

    <a-modal
      v-model:open="specialTrainingOpen"
      centered
      title="专项训练"
      :confirm-loading="specialTrainingLoading"
      ok-text="生成训练"
      cancel-text="取消"
      @ok="generateSpecialTraining"
    >
      <div class="special-training-dialog">
        <div class="special-training-kp">
          <span>知识点</span>
          <strong>{{ specialTrainingTarget?.kpName || specialTrainingTarget?.kpId || '-' }}</strong>
        </div>
        <div class="special-training-setting">
          <span>题目数量</span>
          <a-input-number v-model:value="specialTrainingCount" :min="1" :max="50" :precision="0" addon-after="题" />
        </div>
        <div class="special-training-setting">
          <span>过滤已做题目</span>
          <a-switch v-model:checked="specialTrainingExcludeDone" />
        </div>
      </div>
    </a-modal>
  </a-card>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { message } from 'ant-design-vue'
import { useRouter } from 'vue-router'
import KnowledgeTree from '@/components/KnowledgeTree.vue'
import QuestionPreview from '@/components/QuestionPreview.vue'
import SpecialTrainBtn from '@/components/SpecialTrainBtn.vue'
import {
  SUBJECTS,
  getReportBooks,
  getReportTree,
  getNodePractice,
  getBookPracticeSummary,
  type Book,
  type KNode,
  type PracticeItem,
} from '@/api/report'
import { clearQuestionCache, getQuestionByQid } from '@/api/questions'
import { createKnowledgePointPracticeBook } from '@/api/practice'
import { useSession } from '@/stores/session'
import { readStudentViewPreferences, writeStudentViewPreferences } from '@/utils/viewPreferences'

/** ======= 状态 ======= */
const pageLoading = ref(false)
const treeLoading = ref(false)

/** ✅ 默认学科=数学（从 SUBJECTS 中定位“数学”的 id） */
const MATH_ID = (() => {
  const found = SUBJECTS.find(s => s.name === '数学')
  return found ? found.id : SUBJECTS[0].id
})()
const subjectId = ref<number | string>(MATH_ID)

/** 课本 id（string） */
const bookId = ref<string>('')

const books = ref<Book[]>([])
const treeRoot = ref<KNode | null>(null)
const treeNodes = ref<KNode[]>([])

const selectedNodeId = ref<string | null>(null)
const selectedNodeTitle = ref<string | null>(null)
const selectedNodeRate = ref<number | null>(null)
const selectedNodeAvg = ref<number | null>(null)
const selectedNodePracticeCount = ref<number>(0)
const selectedKnowledgePointId = computed(() => {
  const match = String(selectedNodeId.value || '').match(/(\d+)$/)
  return match ? match[1] : ''
})

/** 练习记录 */
const practiceLoading = ref(false)
const practiceItems = ref<PracticeItem[]>([])
const bookPracticeCorrect = ref(0)
const bookPracticeTotal = ref(0)
const practiceFilter = ref<'all' | 'wrong'>('all')
const practiceFilterOptions = [
  { label: '全部', value: 'all' },
  { label: '错题', value: 'wrong' },
]
const filteredPracticeItems = computed(() =>
  practiceFilter.value === 'wrong'
    ? practiceItems.value.filter(item => item.correct === false)
    : practiceItems.value
)

/** 表格列（qid / 对错 / 时间） */
const columns = [
  { title: 'qid',  dataIndex: 'qid',  key: 'qid',  width: 200 },
  { title: '对错', dataIndex: 'correct', key: 'correct', width: 120 },
  { title: '时间', dataIndex: 'done_at', key: 'done_at' },
]

/** rowKey：与 expandedRowKeys 保持一致 —— 都用 qid */
const rowKey = (r: any) => String(r.qid ?? '')
const keyOf  = (r: any) => rowKey(r)

/** 分段控件 options */
const subjectOptions = SUBJECTS.map(s => ({ label: s.name, value: s.id }))
const bookOptions = computed(() =>
  books.value.map(b => ({ label: b.name, value: String(b.id) }))
)
const selectedBookName = computed(() => {
  const hit = books.value.find(b => String(b.id) === String(bookId.value))
  return hit?.name || ''
})
const selectedSubjectName = computed(() => {
  const hit = SUBJECTS.find(s => String(s.id) === String(subjectId.value))
  return hit?.name || ''
})
const currentScopeTitle = computed(() => {
  const parts = [selectedSubjectName.value, selectedBookName.value].filter(Boolean)
  return parts.length ? parts.join(' · ') : '请选择范围'
})

const flatNodes = computed<KNode[]>(() => {
  const out: KNode[] = []
  const walk = (nodes: KNode[] | undefined | null) => {
    for (const node of nodes || []) {
      out.push(node)
      if (node.children?.length) walk(node.children as KNode[])
    }
  }
  walk(treeNodes.value)
  return out
})
const flatNodeCount = computed(() => flatNodes.value.length)
const avgMineRate = computed(() => treeRoot.value?.rate ?? null)
const avgClassRate = computed(() => treeRoot.value?.avg ?? null)
const weakNodeCount = computed(() => flatNodes.value.filter(n => n.is_weak === true).length)

/** 学生 id */
const session = useSession()
const router = useRouter()
const studentId = computed(() => session.student?.id)

type SpecialTrainingTarget = {
  studentId?: number | string
  subject?: string
  kpId?: number | string
  kpName?: string | null
}

const specialTrainingOpen = ref(false)
const specialTrainingLoading = ref(false)
const specialTrainingTarget = ref<SpecialTrainingTarget | null>(null)
const specialTrainingCount = ref(10)
const specialTrainingExcludeDone = ref(true)

function openSpecialTraining(payload: SpecialTrainingTarget) {
  if (!payload.studentId || !payload.kpId) {
    message.warning('缺少学生或知识点信息，暂时无法生成专项训练')
    return
  }
  specialTrainingTarget.value = payload
  specialTrainingCount.value = 10
  specialTrainingExcludeDone.value = true
  specialTrainingOpen.value = true
}

async function generateSpecialTraining() {
  const target = specialTrainingTarget.value
  if (!target?.studentId || !target.kpId) return

  const count = Math.max(1, Math.min(50, Number(specialTrainingCount.value || 10)))
  specialTrainingLoading.value = true
  try {
    const result: any = await createKnowledgePointPracticeBook({
      student_id: target.studentId,
      knowledge_point_id: target.kpId,
      knowledge_point_name: String(target.kpName || target.kpId),
      limit: count,
      subject: target.subject,
      exclude_done: specialTrainingExcludeDone.value,
      term: selectedBookName.value,
      status: '未复习',
    })
    const bookId = result?.book_id ?? result?.id ?? result?.data?.book_id ?? result?.data?.id
    specialTrainingOpen.value = false
    const generatedCount = Number(result?.count ?? result?.data?.count ?? count)
    message.success(`已生成专项训练（${generatedCount}题）`)
    await router.push({
      name: 'question-bank',
      query: {
        source_category: 'ai_generated',
        book_id: bookId ? String(bookId) : undefined,
      },
    })
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '专项训练生成失败')
  } finally {
    specialTrainingLoading.value = false
  }
}

/** 百分号格式化（兼容 0~1 与 0~100） */
const pct = (x: number | null) => {
  if (x == null) return '—'
  const v = x <= 1 && x >= 0 ? x * 100 : x
  return `${Math.round(v)}%`
}

const minePct = (x: number | null, practiceCount: number | null | undefined) =>
  Number(practiceCount || 0) > 0 ? pct(x) : '未练习'

const classPct = (x: number | null) => x == null ? '暂无数据' : pct(x)

function toPercentNumber(x: number | null | undefined) {
  if (x == null) return null
  const n = Number(x)
  if (!Number.isFinite(n)) return null
  return Math.max(0, Math.min(100, n <= 1 && n >= 0 ? n * 100 : n))
}

function averageRate(values: Array<number | null | undefined>) {
  const nums = values
    .map(toPercentNumber)
    .filter((n): n is number => typeof n === 'number')
  if (!nums.length) return null
  return nums.reduce((sum, n) => sum + n, 0) / nums.length
}

function progressValue(x: number | null | undefined) {
  return Math.round(toPercentNumber(x) ?? 0)
}

/** 右侧标题 */
const practiceTitle = computed(() =>
  selectedNodeTitle.value ? `练习记录：${selectedNodeTitle.value}` : '练习记录（qid / 对错 / 时间）'
)

/** ======= 数据拉取 ======= */
/** ✅ 学科切换后：默认课本选“必修一”，若没有则取第一个 */
async function fetchBooksBySubject(sid: number | string, preferredBookId = '') {
  books.value = []
  bookId.value = ''
  try {
    const list = await getReportBooks(sid)
    books.value = list
    if (!books.value.length) {
      message.info('该学科暂无课本')
      return
    }
    const saved = books.value.find(b => String(b.id) === String(preferredBookId))
    // 没有有效缓存时优先“必修一”
    const prefer = saved || books.value.find(b => b.name?.includes('必修一'))
    bookId.value = String((prefer ?? books.value[0]).id)
  } catch (e) {
    console.error(e)
    message.error('加载课本失败')
  }
}

/** 拉知识树，并在成功后默认选中“第一章 …” */
function isStudentMissingError(e: any) {
  const status = e?.response?.status
  const code = e?.response?.data?.error || e?.data?.error || e?.error
  return status === 404 && code === 'student_not_found'
}

async function fetchTree(retriedDemo = false) {
  treeRoot.value = null
  treeNodes.value = []
  selectedNodeId.value = null
  selectedNodeTitle.value = null
  selectedNodeRate.value = null
  selectedNodeAvg.value = null
  selectedNodePracticeCount.value = 0
  practiceItems.value = []
  bookPracticeCorrect.value = 0
  bookPracticeTotal.value = 0

  if (!studentId.value || !subjectId.value || !bookId.value) return
  treeLoading.value = true
  try {
    const { root, nodes } = await getReportTree(String(studentId.value), {
      subject: subjectId.value,
      book_id: bookId.value,
    })
    treeRoot.value = root
    treeNodes.value = Array.isArray(nodes) ? nodes : []

    await fetchBookPracticeSummary()

    // ✅ 默认选择：第一章
    const first = pickDefaultChapter(treeNodes.value)
    if (first) {
      await onNodeSelect(first.id)
    }
  } catch (e) {
    console.error(e)
    if (!retriedDemo && session.isDemo && isStudentMissingError(e)) {
      await session.ensureDemoStudent(true)
      await fetchTree(true)
      return
    }
    message.error('加载知识树失败')
  } finally {
    treeLoading.value = false
  }
}

async function fetchBookPracticeSummary() {
  if (!studentId.value || !bookId.value) return
  try {
    const summary = await getBookPracticeSummary(String(studentId.value), bookId.value)
    bookPracticeCorrect.value = summary.correct
    bookPracticeTotal.value = summary.total
  } catch (e) {
    console.error('[knowledge] load textbook practice summary failed:', e)
    bookPracticeCorrect.value = 0
    bookPracticeTotal.value = 0
  }
}

/** 选择默认“第一章”的逻辑：优先标题包含“第一章”，否则第一个有 children 的节点，再否则列表第一个 */
function pickDefaultChapter(ns: KNode[] | undefined | null): KNode | null {
  if (!ns || !ns.length) return null
  const flat: KNode[] = []
  const dfs = (arr: KNode[]) => {
    for (const n of arr) {
      flat.push(n)
      if (n.children?.length) dfs(n.children)
    }
  }
  dfs(ns)
  return (
    flat.find(n => /第一章/.test(n.title || '')) ||
    flat.find(n => Array.isArray(n.children) && n.children.length > 0) ||
    flat[0] ||
    null
  )
}

async function fetchPractice(nodeId: string) {
  practiceItems.value = []
  expandedRowKeys.value = []    // 切换节点时收起所有展开
  qCache.value = {}             // 清空题面缓存
  clearQuestionCache()          // 节点切换后必须重新获取当前公式/图片资源映射
  if (!studentId.value) return
  practiceLoading.value = true
  try {
    practiceItems.value = await getNodePractice(String(studentId.value), nodeId)
  } catch {
    practiceItems.value = []
  } finally {
    practiceLoading.value = false
  }
}

/** ======= 行展开：缓存题面 ======= */
type QState = {
  loading: boolean
  loaded: boolean
  error: string | null
  stem: string
  options: string[]
  imagesMap?: Record<string, string>
  imagesMapFull?: Record<string, string>
  imagesIndex?: any[]
  assetsBase?: string
  paperId?: string
}
const expandedRowKeys = ref<string[]>([])
const qCache = ref<Record<string, QState>>({})

function ensureQState(qid: string): QState {
  if (!qCache.value[qid]) {
    qCache.value[qid] = { loading: false, loaded: false, error: null, stem: '', options: [] }
  }
  return qCache.value[qid]
}
const qState = (qid: string | number) => ensureQState(String(qid))

async function loadQuestion(qid: string) {
  const s = ensureQState(qid)
  if (s.loaded || s.loading) return
  s.loading = true
  s.error = null
  try {
    const sid = session.student?.id ? String(session.student.id) : undefined
    const data = await getQuestionByQid(qid, sid, session.account?.account_key)
    s.stem = String(data?.stem || '')
    s.options = Array.isArray(data?.options) ? data.options : []
    s.imagesMap = data?.images_map
    s.imagesMapFull = data?.images_map_full
    s.imagesIndex = data?.images_index
    s.assetsBase = data?.assets_base
    s.paperId = data?.paper_id
    s.loaded = true
  } catch (e) {
    console.error('[expandedRow] load question error:', e)
    s.error = '题目获取失败'
  } finally {
    s.loading = false
  }
}

function onExpand(expanded: boolean, record: any) {
  const key = keyOf(record)
  if (expanded) {
    if (!expandedRowKeys.value.includes(key)) expandedRowKeys.value.push(key)
    loadQuestion(key)
  } else {
    expandedRowKeys.value = expandedRowKeys.value.filter(k => k !== key)
  }
}

/** 也支持点击 qid 文本切换展开 */
function toggleRow(record: any) {
  const key = keyOf(record)
  const open = expandedRowKeys.value.includes(key)
  onExpand(!open, record)
}

/** ======= 事件 ======= */
async function onSubjectChange() {
  await fetchBooksBySubject(subjectId.value)
  await fetchTree()
}
async function onBookChange() {
  await fetchTree()
}
async function onNodeSelect(id: string) {
  selectedNodeId.value = id
  // 找该节点、取标题 & rate/avg
  const find = (ns: KNode[] | undefined | null): KNode | null => {
    if (!ns) return null
    for (const n of ns) {
      if (n.id === id) return n
      const hit = find(n.children || null)
      if (hit) return hit
    }
    return null
  }
  const hit = find(treeNodes.value)
  selectedNodeTitle.value = hit?.title ?? null
  selectedNodeRate.value = hit?.rate ?? null
  selectedNodeAvg.value = hit?.avg ?? null
  selectedNodePracticeCount.value = Number(hit?.practice_count || 0)

  await fetchPractice(id)
}

async function setSubject(value: number | string) {
  if (String(subjectId.value) === String(value)) return
  subjectId.value = value
  await onSubjectChange()
  saveKnowledgePreferences()
}

async function setBook(value: string) {
  if (String(bookId.value) === String(value)) return
  bookId.value = value
  await onBookChange()
  saveKnowledgePreferences()
}

function saveKnowledgePreferences() {
  writeStudentViewPreferences(session, 'knowledge', {
    subjectId: String(subjectId.value || ''),
    bookId: String(bookId.value || ''),
    practiceFilter: practiceFilter.value,
  })
}

/** ======= 初始化：优先恢复当前账号上次查看的学科与课本 ======= */
onMounted(async () => {
  pageLoading.value = true
  try {
    await session.init()
    const saved = readStudentViewPreferences(session, 'knowledge', {
      subjectId: String(MATH_ID),
      bookId: '',
      practiceFilter: 'all',
    })
    const savedSubject = SUBJECTS.find(s => String(s.id) === String(saved.subjectId))
    subjectId.value = savedSubject?.id ?? MATH_ID
    practiceFilter.value = saved.practiceFilter === 'wrong' ? 'wrong' : 'all'
    await fetchBooksBySubject(subjectId.value, String(saved.bookId || ''))
    await fetchTree()                           // 课本默认=必修一，树加载后会自动选第一章
    saveKnowledgePreferences()
  } finally {
    pageLoading.value = false
  }
})
</script>

<style scoped>
.knowledge-page-card {
  min-height: 640px;
  border-radius: 8px;
  border: 0;
  background: transparent;
  box-shadow: none;
}

.knowledge-page-card :deep(.ant-card-body) {
  padding: 0;
}

.scope-panel,
.metric-card,
.panel {
  border: 1px solid #e5e7eb;
  background: #fff;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.04);
}

.scope-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(220px, 300px);
  gap: 0;
  margin-bottom: 14px;
  border-radius: 8px;
  overflow: hidden;
}

.scope-controls {
  min-width: 0;
}

.scope-row {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  gap: 14px;
  align-items: center;
  padding: 14px 18px;
}

.scope-row + .scope-row {
  border-top: 1px solid #eef2f7;
}

.scope-current {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-width: 0;
  padding: 16px 20px;
  border-left: 1px solid #eef2f7;
  background: linear-gradient(180deg, #ffffff 0%, #f8fbff 100%);
}

.scope-current span,
.scope-current small {
  color: #64748b;
  font-size: 13px;
  line-height: 20px;
}

.scope-current strong {
  margin: 4px 0;
  color: #0f172a;
  font-size: 20px;
  line-height: 28px;
  font-weight: 800;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scope-label span {
  display: block;
  color: #0f172a;
  font-size: 15px;
  line-height: 22px;
  font-weight: 800;
}

.scope-label small {
  display: block;
  color: #94a3b8;
  font-size: 12px;
  line-height: 18px;
}

.scope-options {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  overflow-x: auto;
  padding: 2px;
}

.scope-options--books {
  flex-wrap: wrap;
  overflow-x: visible;
}

.scope-chip {
  appearance: none;
  height: 36px;
  padding: 0 15px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: #f8fafc;
  color: #334155;
  font-size: 14px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.15s ease, background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.scope-chip:hover {
  color: #145fd7;
  background: #eef6ff;
}

.scope-chip.is-active {
  color: #145fd7;
  border-color: #93c5fd;
  background: #ffffff;
  box-shadow: 0 3px 10px rgba(22, 119, 255, 0.12);
}

.scope-chip--book {
  min-width: 82px;
}

.knowledge-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.metric-card {
  min-height: 68px;
  padding: 10px 16px;
  border-radius: 8px;
  background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  grid-template-areas:
    "label value"
    "note value";
  column-gap: 12px;
  align-items: center;
}

.metric-label,
.metric-note {
  color: #64748b;
  font-size: 13px;
  line-height: 18px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.metric-label {
  grid-area: label;
  align-self: end;
}

.metric-note {
  grid-area: note;
  align-self: start;
}

.metric-card strong {
  grid-area: value;
  display: block;
  margin: 0;
  color: #0f172a;
  font-size: 28px;
  line-height: 34px;
  font-weight: 800;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.knowledge-layout {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  align-items: stretch;
}

.panel {
  min-width: 0;
  height: auto;
  min-height: 620px;
  display: flex;
  flex-direction: column;
  border-radius: 8px;
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 18px;
  border-bottom: 1px solid #eef2f7;
  background: #fbfdff;
}

.panel-head h3 {
  margin: 0;
  color: #0f172a;
  font-size: 17px;
  line-height: 24px;
  font-weight: 800;
}

.panel-head p {
  margin: 3px 0 0;
  color: #64748b;
  font-size: 12px;
  line-height: 18px;
}

.special-training-dialog {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 8px 0;
}

.special-training-kp,
.special-training-setting {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}

.special-training-kp span,
.special-training-setting span {
  color: #64748b;
}

.special-training-kp strong {
  color: #0f172a;
  text-align: right;
}

.tree-shell {
  flex: 1 1 auto;
  min-height: 0;
  overflow: visible;
  padding: 12px 14px 16px;
}

.panel--tree :deep(.ant-spin-nested-loading),
.panel--tree :deep(.ant-spin-container) {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.panel--detail {
  overflow: hidden;
}

.detail-shell {
  flex: 1 1 auto;
  min-height: 0;
  overflow: visible;
}

.empty-detail {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
}

.node-summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  padding: 14px 16px;
  border-bottom: 1px solid #eef2f7;
}

.node-score-card {
  min-width: 0;
  padding: 12px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #eef2f7;
}

.node-score-card span,
.node-score-card small {
  display: block;
  color: #64748b;
  font-size: 12px;
  line-height: 18px;
}

.node-score-card strong {
  display: block;
  margin: 2px 0 6px;
  color: #0f172a;
  font-size: 24px;
  line-height: 30px;
  font-weight: 800;
}

.practice-panel-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px 10px;
  color: #0f172a;
  font-weight: 800;
}

.practice-panel-title span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.practice-panel-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  width: 196px;
  justify-content: flex-end;
}

.practice-panel-actions :deep(.ant-segmented) {
  background: #f1f5f9;
  flex: 0 0 112px;
}

.practice-panel-actions :deep(.ant-segmented-item-label) {
  width: 56px;
  min-height: 24px;
  line-height: 24px;
  font-size: 12px;
  text-align: center;
  padding: 0;
}

.practice-count {
  flex: 0 0 72px;
  min-width: 72px;
  height: 26px;
  padding: 0 8px;
  border: 1px solid #91caff;
  border-radius: 6px;
  background: #f0f7ff;
  color: #145fd7;
  font-size: 12px;
  line-height: 24px;
  font-weight: 800;
  text-align: right;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  white-space: nowrap;
}

.practice-table {
  max-width: 100%;
  padding: 0 16px 16px;
}

.practice-table :deep(.ant-table),
.practice-table :deep(.ant-table-container),
.practice-table :deep(.ant-table-content),
.practice-table :deep(.ant-table-body),
.practice-table :deep(.ant-table-expanded-row-fixed) {
  max-width: 100%;
  min-width: 0;
}

.practice-table :deep(.ant-table-expanded-row > .ant-table-cell) {
  padding: 0;
}

.practice-expanded {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  overflow-x: auto;
}

@media (max-width: 1180px) {
  .scope-panel,
  .knowledge-layout {
    grid-template-columns: 1fr;
  }

  .scope-current {
    border-left: 0;
    border-top: 1px solid #eef2f7;
  }
}

@media (max-width: 767.98px) {
  .knowledge-metrics,
  .node-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .scope-row {
    grid-template-columns: 1fr;
    gap: 8px;
  }
}

@media (max-width: 520px) {
  .knowledge-metrics,
  .node-summary {
    grid-template-columns: 1fr;
  }
}
</style>
