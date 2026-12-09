<template>
  <div class="mistakes-page" :class="{ 'mistakes-page--list': !showDetail }">
    <!-- 详情模式 顶栏 -->
    <div v-if="showDetail" class="detail-bar">
      <div class="detail-main">
        <a-button class="detail-back-btn" @click="backToList">返回</a-button>
        <div class="detail-title" v-if="currentRow">
          <h2 :title="currentRow.name">{{ currentRow.name || '-' }}</h2>
          <div class="detail-meta">
            <span class="detail-meta__subject">{{ currentRow.subject_text || '-' }}</span>
            <span class="detail-meta__term">
              {{ currentRow.kind === 'compiled' ? `每册 ${currentRow.volume_size || 15} 题` : (currentRow.term_label || termLabelFromNo(currentRow.term_no) || '-') }}
            </span>
            <span class="detail-meta__count">{{ qids.length }} 题</span>
          </div>
        </div>
      </div>
      <div class="detail-actions">
        <a-button :loading="itemLoading" @click="refetchAll">重新加载</a-button>
        <a-checkbox v-model:checked="allChecked">
          {{ allChecked ? '清空' : '全选' }}
        </a-checkbox>
        <a-button type="primary" :disabled="selectedCount === 0" @click="openPicker()">
          生成练习（{{ selectedCount }}）
        </a-button>
        <a-button :loading="exportingPdf" @click="exportDetailPdf" :disabled="!questions.length || itemLoading">导出PDF</a-button>
      </div>
    </div>

    <!-- 列表模式 -->
    <div v-if="!showDetail" class="book-list-view">
      <div class="book-titlebar">
        <div class="book-mode-tabs" role="tablist" aria-label="错题本类型">
          <button
            type="button"
            class="book-mode-tab"
            :class="{ 'is-active': bookMode === 'detail' }"
            role="tab"
            :aria-selected="bookMode === 'detail'"
            @click="changeBookMode('detail')"
          >
            详细错题本
          </button>
          <button
            type="button"
            class="book-mode-tab"
            :class="{ 'is-active': bookMode === 'compiled' }"
            role="tab"
            :aria-selected="bookMode === 'compiled'"
            @click="changeBookMode('compiled')"
          >
            合订错题本
          </button>
        </div>
        <div class="book-mode-help">
          {{ bookMode === 'compiled' ? '按单学科每 15 道错题自动合订，新增错题会自动更新。' : '按原试卷和练习来源查看每一本详细错题本。' }}
        </div>
      </div>

      <div class="book-stats">
        <div class="book-stat">
          <span>{{ bookMode === 'compiled' ? '当前合订本' : '当前错题本' }}</span>
          <strong>{{ totalBooks }}</strong>
        </div>
        <div class="book-stat">
          <span>{{ bookMode === 'compiled' ? '错题总数' : '未复习' }}</span>
          <strong>{{ secondaryStatValue }}</strong>
        </div>
        <div class="book-stat book-stat--wide">
          <span>最近更新</span>
          <strong>{{ latestTime }}</strong>
        </div>
      </div>

      <div class="book-filter-panel" :class="{ 'book-filter-panel--compiled': bookMode === 'compiled' }">
        <div class="book-filter-group">
          <a-select
            v-model:value="subjectKey"
            :options="subjectOptions"
            :dropdownMatchSelectWidth="false"
            class="mistakes-select mistakes-select--subj"
            @change="onSubjectChange"
          />
        </div>
        <div v-if="bookMode === 'detail'" class="book-filter-group">
          <a-select
            v-model:value="termKey"
            :options="termOptions"
            :disabled="termLoading"
            :dropdownMatchSelectWidth="false"
            class="mistakes-select mistakes-select--term"
            placeholder="选择学期"
            @change="onChangeTerm"
          />
        </div>
        <a-input-search
          v-model:value="keyword"
          class="mistakes-search"
          :placeholder="bookMode === 'compiled' ? '输入合订本名称、来源或学科' : '输入名称、来源、学科或学期'"
          @search="onSearch"
          allow-clear
        />
      </div>

      <div class="book-table-panel">
      <a-table
        :data-source="pagedTableData"
        :loading="loading"
        row-key="id"
        :pagination="false"
        size="small"
        class="book-table"
      >
        <a-table-column key="name"     title="名称"      data-index="name" :width="560">
          <template #default="{ text }">
            <div class="book-cell-multiline">{{ text || '-' }}</div>
          </template>
        </a-table-column>
        <a-table-column key="subject"  title="学科"      :width="70" :customRender="(o) => o.record.subject_text || '-'" />
        <a-table-column
          v-if="bookMode === 'detail'"
          key="term"
          title="学期"
          :width="88"
          :customRender="(o) => o.record.term_label || termLabelFromNo(o.record.term_no) || '-'"
        />
        <a-table-column
          v-else
          key="count"
          title="题数"
          :width="88"
          :customRender="(o) => `${o.record.question_count || 0}/${o.record.volume_size || 15}`"
        />
        <a-table-column key="source"   title="来源"      data-index="source_mode" :width="132">
          <template #default="{ text }">
            <span class="book-source-tag">{{ text || '-' }}</span>
          </template>
        </a-table-column>
        <a-table-column key="status"   title="状态"      data-index="status" :width="82" />
        <a-table-column key="time"     title="时间"      :width="116" :customRender="(o) => o.record.assigned_at || o.record.created_at || o.record.updated_at || '-'" />
        <a-table-column key="action" title="操作" align="center" :width="86">
          <template #default="{ record }">
            <a-button type="primary" size="small" @click="openDetail(record)">进入</a-button>
          </template>
        </a-table-column>
      </a-table>
      <div v-if="tableData.length > listPageSize" class="book-pagination">
        <a-pagination
          v-model:current="listPage"
          :total="tableData.length"
          :page-size="listPageSize"
          :locale="paginationLocale"
          :show-size-changer="false"
          show-quick-jumper
          show-less-items
        />
      </div>
      </div>
    </div>

    <!-- 详情模式：题目渲染 + 勾选 -->
    <div v-else id="detail-root">
      <a-skeleton v-if="itemLoading && !questions.length" active :paragraph="{ rows: 6 }" />
      <a-alert v-else-if="!qids.length" type="info" show-icon message="提示" description="当前题组没有可展示的题目。" />
      <div v-else class="detail-layout" :class="{ 'detail-layout--with-side': showMistakePanel }">
        <div class="q-list">
          <QuestionBlockPreview
            :questions="questionBlocks"
            :mistake-labels-by-qid="qidMistakeLabels"
            selectable
            v-model:selected="selected"
          />
        </div>

        <aside v-if="showMistakePanel" class="paper-side">
          <a-card :bordered="false" class="side-card mistake-card">
            <template #title>错题标记</template>
            <div class="mistake-list">
              <a-checkbox
                v-for="item in mistakeItems"
                :key="item.key"
                v-model:checked="mistakeChecked[item.key]"
                class="mistake-item"
                :class="`mistake-item--level-${item.level || 0}`"
              >
                {{ item.label }}
              </a-checkbox>
            </div>
            <div class="mistake-submit">
              <a-button
                type="primary"
                size="small"
                :loading="submittingMistakes"
                :disabled="attemptRecords.length === 0"
                @click="submitMistakes"
              >
                提交
              </a-button>
            </div>
          </a-card>
        </aside>
      </div>
    </div>

    <!-- 选择/创建生成练习 -->
    <PracticePicker
      ref="pickerRef"
      :student-id="session.studentId"
      :qids="selectedQids"
      :subject="currentRow?.subject_text || currentRow?.subject"
      :term-no="currentRow?.term_no"
      @done="onPickerDone"
    />

    <!-- 隐形导出组件 -->
    <PdfExporter
      ref="pdfRef"
      :title="exportTitle"
      :questions="exportQuestions"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import request from '@/api/request'
import { useSession } from '@/stores/session'
import { TERM_NO_OPTIONS, TERM_NO_LABELS } from '@/api/overview'
import QuestionBlockPreview, { type QuestionBlockItem } from '@/components/QuestionBlockPreview.vue'
import PracticePicker from '@/components/PracticePicker.vue'
import PdfExporter from '@/components/PdfExporter.vue'
import { normalizeQuestionOptionHtml } from '@question-block-shared/question-preview-renderer.js'

import { submitPaperAttempt } from '@/api/exercise'
import type { RealQuestion } from '@/api/realPapers'
import { getRealPaperRenderer } from '@/utils/realPaperRenderers'
import {
  buildAttemptRecords,
  buildMistakeCheckedMap,
  buildSelectedMistakeQids,
  buildSelectedMistakeRecords,
} from '@/utils/mistakeAttemptRecords'

const API = {
  errors: '/mistake_books',
  compiled: '/mistake_books/compiled',
  byQid: '/questions/by_qid',
}

const session = useSession()
const route = useRoute()
const router = useRouter()
const studentId = () => session.studentId
const LIST_STATE_KEY = 'mistakes:list-state'
type BookMode = 'detail' | 'compiled'
const bookMode = ref<BookMode>(String(route.query.view || '') === 'compiled' ? 'compiled' : 'detail')

const subjectOptions = [
  { label: '全部学科', value: 'ALL' },
  { label: '语文', value: '语文' }, { label: '数学', value: '数学' }, { label: '英语', value: '英语' },
  { label: '物理', value: '物理' }, { label: '化学', value: '化学' }, { label: '生物', value: '生物' },
]
const subjectKey = ref('ALL')
function onSubjectChange() {
  resetListPage()
  reload()
}

const termLoading = ref(false)
const termOptions = ref<{ label: string; value: string | number }[]>([
  { label: '全部学期', value: 'ALL' },
  ...TERM_NO_OPTIONS,
])
const termKey = ref<string | number>('ALL')
async function onChangeTerm(val: string | number) {
  termKey.value = val
  resetListPage()
  await loadBooks()
}
function termLabelFromNo(no?: number | null) {
  if (!no) return ''
  return (TERM_NO_LABELS as any)?.[Number(no)] || ''
}

function normalizeBookSource(row: any) {
  const text = [
    row?.source_category,
    row?.source_category_label,
    row?.source_label,
    row?.source,
    row?.category,
    row?.type,
    row?.name,
    row?.paper_title,
    row?.src,
  ].map((x) => String(x || '').trim()).filter(Boolean).join(' ')
  const lower = text.toLowerCase()

  if (/错题合订/.test(text) || lower.includes('compiled')) return '错题合订'
  if (/精品专辑/.test(text) || lower.includes('premium_album')) return '精品专辑'
  if (/用户上传|教师上传/.test(text) || lower.includes('user_upload')) return '用户上传'
  if (/高考真题|高考卷/.test(text) || lower.includes('gaokao_real')) return '高考真题'
  if (/学校试卷/.test(text) || lower.includes('school_paper')) return '学校试卷'
  if (/章节练习/.test(text) || lower.includes('chapter_practice')) return '章节练习'
  if (/AI\s*生成/.test(text) || lower.includes('ai_generated')) return 'AI生成'
  if (/专项训练/.test(text) || lower.includes('special_training')) return '专项训练'
  if (/AI补差|补差训练|补差/.test(text) || lower.includes('remedial')) return 'AI补差训练'
  if (/AI培优|培优训练|培优/.test(text) || lower.includes('enhance') || lower.includes('advanced')) return 'AI培优训练'
  if (/AI测试|测试训练|掌握测试|覆盖预检/.test(text) || lower.includes('ai_test') || lower.includes('mastery')) return 'AI测试训练'
  if (/高考/.test(text)) return '高考真题'
  if (/试卷练习|试卷|考试|联考|月考|期中|期末/.test(text) || lower.includes('real_paper') || lower.includes('paper')) return '学校试卷'
  if (/自主练习|手动|自建/.test(text) || lower.includes('custom') || lower.includes('practice_book')) return '自主练习'

  return '其他来源'
}

const keyword = ref('')
const loading = ref(false)
const books = ref<any[]>([])
const openedQueryBookId = ref('')
const listPageSize = 10
const listPage = ref(1)
const paginationLocale = {
  jump_to: '跳转',
  jump_to_confirm: '确定',
  page: '页',
}

function adaptRow(row: any) {
  const subject_text = row.subject_text ?? row.subject ?? ''
  const term_no    = row.term_no ?? null
  const term_label = row.term_label ?? row.term_text ?? row.term ?? ''
  const source_mode = normalizeBookSource(row)
  return {
    id: row.id,
    kind: row.kind || 'detail',
    name: row.name,
    source: row.source,
    source_mode,
    status: row.status,
    subject_text,
    term_no,
    term_label,
    assigned_at: row.assigned_at,
    created_at: row.created_at ?? row.updated_at,
    updated_at: row.updated_at,
    volume_no: Number(row.volume_no || 0),
    volume_size: Number(row.volume_size || 15),
    question_count: Number(row.question_count || row.count || 0),
    raw: row,
  }
}

const tableData = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const data = books.value.filter((book) => {
    if (subjectKey.value !== 'ALL' && book.subject_text !== subjectKey.value) return false
    return true
  })
  if (!kw) return data
  const hit = (s?: string) => (s || '').toLowerCase().includes(kw)
  return data.filter(b =>
    hit(b.name) || hit(b.source) || hit(b.source_mode) || hit(b.subject_text) ||
    hit(b.term_label) || hit(String(b.term_no ?? ''))
  )
})
const pagedTableData = computed(() => {
  const start = (listPage.value - 1) * listPageSize
  return tableData.value.slice(start, start + listPageSize)
})
watch(tableData, (data) => {
  const maxPage = Math.max(1, Math.ceil(data.length / listPageSize))
  if (listPage.value > maxPage) listPage.value = maxPage
})
const totalBooks = computed(() => tableData.value.length)
const pendingBooks = computed(() => tableData.value.filter((book) => String(book.status || '').includes('未')).length)
const secondaryStatValue = computed(() => {
  if (bookMode.value === 'compiled') {
    return tableData.value.reduce((sum, book) => sum + Number(book.question_count || 0), 0)
  }
  return pendingBooks.value
})
const latestTime = computed(() => {
  const times = tableData.value
    .map((book) => String(book.assigned_at || book.created_at || book.updated_at || '').trim())
    .filter(Boolean)
    .sort()
  return times.length ? times[times.length - 1] : '-'
})
function resetListPage() {
  listPage.value = 1
}
function onSearch() {
  resetListPage()
}

function buildParams() {
  const p: Record<string, any> = {}
  const sid = studentId()
  if (sid) p.student_id = String(sid)
  if (subjectKey.value !== 'ALL') p.subject = subjectKey.value
  if (bookMode.value === 'detail') {
    const v = termKey.value
    const n = Number(v)
    if (v !== 'ALL' && Number.isFinite(n) && n >= 1 && n <= 6) p.term_no = n
  }
  return p
}

async function changeBookMode(nextMode: BookMode) {
  if (bookMode.value === nextMode || loading.value) return
  bookMode.value = nextMode
  keyword.value = ''
  resetListPage()
  openedQueryBookId.value = ''
  await router.replace({
    name: 'mistakes',
    query: nextMode === 'compiled' ? { view: 'compiled' } : {},
  })
  await loadBooks()
}

async function loadBooks() {
  if (!session.inited) { try { await session.ensureReady() } catch {} }
  const sid = studentId()
  if (!sid) {
    message.warning('未找到学生身份，无法加载列表')
    books.value = []
    return
  }
  loading.value = true
  try {
    const res = await request.get(bookMode.value === 'compiled' ? API.compiled : API.errors, {
      params: buildParams(),
      __skipStudentId: true,
      timeout: 60000,
    })
    const rows = (res?.books ?? res?.data?.books ?? []) as any[]
    books.value = Array.isArray(rows) ? rows.map(adaptRow) : []
    const queryBookId = String(route.query.book_id || '')
    if (bookMode.value === 'detail' && queryBookId && openedQueryBookId.value !== queryBookId) {
      const target = books.value.find((book) => String(book.id) === queryBookId)
      if (target) {
        openedQueryBookId.value = queryBookId
        await openDetail(target)
      }
    }
  } catch (e: any) {
    message.warning(e?.message || '加载失败')
    books.value = []
  } finally {
    loading.value = false
  }
}
async function reload() { await loadBooks() }

const showDetail = ref(false)
const currentRow = ref<any | null>(null)
const itemLoading = ref(false)
const qids = ref<string[]>([])
const qidMistakeLabels = ref<Record<string, string[]>>({})
const mistakeItemsCache = ref<any[] | null>(null)
const mistakeChecked = ref<Record<string, boolean>>({})
const serverMistakeQids = ref<Set<string>>(new Set())
const submittingMistakes = ref(false)

type QView = {
  qid: string
  qno?: string
  index?: number
  section?: string
  qtype?: string
  difficulty?: string
  source?: string
  stem: string
  options: string[]
  sub_questions?: any[]
  answer?: string
  analysis?: string
  knowledge_tags?: string[]
  images_map?: Record<string, string>
  images_map_full?: Record<string, string>
  images_index?: any[]
  assets_base?: string
  paper_id?: string
}
const questions = ref<QView[]>([])

function mergedQuestionImagesMap(question: QView): Record<string, string> | undefined {
  const relative = question.images_map || {}
  const absolute = question.images_map_full || {}
  const merged = { ...relative, ...absolute }
  return Object.keys(merged).length ? merged : undefined
}

function cleanQuestionStem(text: unknown) {
  if (text == null) return ''
  return String(text)
    .replace(/^\s*第\s*\d+\s*题\s*[\.．、:：]?\s*/u, '')
    .replace(/^\s*[（(]\s*\d+\s*[)）]\s*[\.．、:：]?\s*/u, '')
    .replace(/^\s*\d+\s*[\.．、]\s*/u, '')
    .trim()
}

function normalizeOptionObjects(options: any[]) {
  if (!Array.isArray(options)) return []
  return options.map((op, idx) => {
    if (op && typeof op === 'object') {
      return {
        label: String(op.label ?? String.fromCharCode(65 + idx)),
        html: normalizeQuestionOptionHtml(op),
      }
    }
    return {
      label: String.fromCharCode(65 + idx),
      html: String(op ?? ''),
    }
  })
}

// 错题本详情只复盘已经收录的错题；新增错题仍在原答题场景提交，避免重复记录。
const showMistakePanel = computed(() => false)

const practicePaperForRenderer = computed(() => ({
  subject: currentRow.value?.subject_text || currentRow.value?.subject || subjectKey.value || '数学',
  paper_id: String(currentRow.value?.id || ''),
  id: String(currentRow.value?.id || ''),
} as any))

const paperRenderer = computed(() => getRealPaperRenderer(practicePaperForRenderer.value, String(currentRow.value?.id || '')))

const questionBlocks = computed<QuestionBlockItem[]>(() => questions.value.map((q, idx) => ({
  qid: q.qid,
  qno: q.qno || String(idx + 1),
  index: q.index || idx + 1,
  stem: cleanQuestionStem(q.stem),
  options: q.options,
  answerHtml: String(q.answer || '').trim()
    ? paperRenderer.value.answerHtml(String(q.answer || ''))
    : '',
  imagesMap: q.images_map,
  imagesMapFull: q.images_map_full,
  imagesIndex: q.images_index,
  assetsBase: q.assets_base,
  paperId: q.paper_id,
})))

const realQuestionsForMistakes = computed<RealQuestion[]>(() => questions.value.map((q, idx) => ({
  qid: String(q.qid || ''),
  qno: String(q.qno || idx + 1),
  index: Number(q.index || idx + 1),
  section: String(q.section || ''),
  qtype: String(q.qtype || ''),
  difficulty: String(q.difficulty || ''),
  source: String(q.source || ''),
  stem: String(q.stem || ''),
  options: normalizeOptionObjects(q.options) as any,
  answer: String(q.answer || ''),
  analysis: String(q.analysis || ''),
  knowledge_tags: Array.isArray(q.knowledge_tags) ? q.knowledge_tags : [],
  sub_questions: Array.isArray(q.sub_questions) ? q.sub_questions : [],
  images_map: mergedQuestionImagesMap(q) || {},
  images_index: q.images_index || [],
  assets_base: q.assets_base || '',
})))

const mistakeItems = computed(() => {
  if (!showMistakePanel.value) return []
  return paperRenderer.value.mistakeItems(realQuestionsForMistakes.value)
})

const selectedMistakeQids = computed(() => {
  return buildSelectedMistakeQids(
    mistakeItems.value,
    mistakeChecked.value,
    paperRenderer.value.selectedMistakeQid,
  )
})

const selectedMistakeRecords = computed(() => {
  return buildSelectedMistakeRecords(mistakeItems.value, mistakeChecked.value)
})

const attemptRecords = computed(() => {
  return buildAttemptRecords(mistakeItems.value)
})

function resetMistakeChecked() {
  mistakeChecked.value = buildMistakeCheckedMap(mistakeItems.value, (item) => (
    serverMistakeQids.value.has(item.key) ||
    serverMistakeQids.value.has(item.qid)
  ))
}

async function submitMistakes() {
  if (!attemptRecords.value.length) {
    message.info('当前题组没有可提交的题项')
    return
  }
  if (!session.studentId) {
    message.warning('未找到学生身份，无法提交做题行为')
    return
  }
  submittingMistakes.value = true
  try {
    const res: any = await submitPaperAttempt({
      student_id: session.studentId,
      subject: currentRow.value?.subject_text || currentRow.value?.subject || '数学',
      source: 'mistake_book',
      paper_id: currentRow.value?.id || '',
      paper_title: currentRow.value?.name || '',
      mistake_items: selectedMistakeRecords.value,
      attempt_items: attemptRecords.value,
    })
    if (res?.ok === false) throw new Error(res.error || '提交失败')
    serverMistakeQids.value = new Set(selectedMistakeQids.value)
    resetMistakeChecked()
    message.success(`已提交 ${res?.attempt_count || res?.data?.attempt_count || attemptRecords.value.length} 个题项`)
  } catch (e: any) {
    message.error(e?.message || '提交做题行为失败')
  } finally {
    submittingMistakes.value = false
  }
}

/* 选择 */
const selected = ref<Record<string, boolean>>({})
const selectedQids = computed(() => qids.value.filter(q => !!selected.value[q]))
const allChecked = computed({
  get: () => qids.value.length > 0 && qids.value.every(q => !!selected.value[q]),
  set: (v: boolean) => {
    const next: Record<string, boolean> = {}
    for (const id of qids.value) next[id] = v
    selected.value = next
  },
})
const selectedCount = computed(() => selectedQids.value.length)

function detailUrlFor(row: any) {
  if (row?.kind === 'compiled') {
    return `${API.compiled}/${encodeURIComponent(String(row.subject_text || row.subject || ''))}/${Number(row.volume_no || 0)}/items`
  }
  return `${API.errors}/${row.id}/items`
}

function displayQidFromMistakeItem(item: any) {
  const qid = String(item?.qid ?? '').trim()
  const parentQid = String(item?.parent_qid ?? item?.parentQid ?? '').trim()
  if (parentQid) return parentQid
  const itemKey = String(item?.item_key ?? item?.key ?? qid).trim()
  if (itemKey.includes('#')) return itemKey.split('#')[0]
  if (qid.includes('#')) return qid.split('#')[0]
  return qid
}

function mistakeLabelFromItem(item: any, displayQid: string) {
  const parentQid = String(item?.parent_qid ?? item?.parentQid ?? '').trim()
  const itemType = String(item?.item_type ?? '').trim()
  const itemKey = String(item?.item_key ?? item?.key ?? item?.qid ?? '').trim()
  const isSubQuestion = Boolean(parentQid || itemType === 'sub_question' || (itemKey && itemKey !== displayQid))
  if (!isSubQuestion) return ''
  const label = String(item?.label ?? item?.question_no ?? '').trim()
  if (label) return label
  if (itemKey.includes('#')) return itemKey.split('#').slice(1).join('#')
  return itemKey && itemKey !== displayQid ? itemKey : ''
}

function applyMistakeItems(items: any[]) {
  const ids: string[] = []
  const seen = new Set<string>()
  const labelMap: Record<string, string[]> = {}

  for (const item of items) {
    const displayQid = displayQidFromMistakeItem(item)
    if (!displayQid) continue
    if (!seen.has(displayQid)) {
      seen.add(displayQid)
      ids.push(displayQid)
    }
    const label = mistakeLabelFromItem(item, displayQid)
    if (label) {
      const labels = labelMap[displayQid] || []
      if (!labels.includes(label)) labels.push(label)
      labelMap[displayQid] = labels
    }
  }

  qids.value = ids
  qidMistakeLabels.value = labelMap
}

async function refetchQids() {
  if (!currentRow.value) return
  const url = detailUrlFor(currentRow.value)
  const res = await request.get(url, {
    params: { student_id: String(studentId() || '') },
    __skipStudentId: true,
    timeout: 120000,
  })
  const items = (res?.items ?? res?.data?.items ?? []) as any[]
  if (Array.isArray(items) && items.length) {
    mistakeItemsCache.value = items
    applyMistakeItems(items)
  } else {
    const arr = (res?.qids ?? res?.data?.qids ?? []) as any[]
    const fallbackItems = Array.isArray(arr) ? arr.map((qid) => ({ qid })) : []
    mistakeItemsCache.value = fallbackItems
    applyMistakeItems(fallbackItems)
  }
  const init: Record<string, boolean> = {}
  for (const id of qids.value) init[id] = false
  selected.value = init
}

async function fetchOne(qid: string, paperId = ''): Promise<QView> {
  const params: Record<string, string> = { qid }
  if (paperId) params.paper_id = paperId
  if (studentId()) params.student_id = String(studentId())
  if (session.account?.account_key) params.account_key = String(session.account.account_key)
  const res = await request.get(API.byQid, { params, __skipStudentId: true, timeout: 45000 })
  const data = res?.data?.data ?? res?.data
  if (!data) return { qid, stem: '', options: [], paper_id: paperId || undefined }
  return qViewFromBookItem({ ...data, qid, paper_id: data.paper_id || paperId })
}

function qViewFromBookItem(data: any, fallbackIndex = 0): QView {
  const rawOptions = Array.isArray(data.options)
    ? data.options
    : (Array.isArray(data.options_resolved) ? data.options_resolved : [])
  return {
    qid: String(data.qid || ''),
    paper_id: String(data.paper_id || ''),
    qno: String(data.qno || data.question_no || ''),
    index: Number(data.index || fallbackIndex + 1),
    section: String(data.section || ''),
    qtype: String(data.qtype || data.question_type || ''),
    difficulty: String(data.difficulty || ''),
    source: String(data.source || ''),
    stem: String(data.stem || data.stem_resolved || data.stem_html_tex || data.stem_html || ''),
    options: rawOptions.map((option: any) => normalizeQuestionOptionHtml(option)),
    sub_questions: Array.isArray(data.sub_questions) ? data.sub_questions : [],
    answer: String(data.answer || ''),
    analysis: String(data.analysis || ''),
    knowledge_tags: Array.isArray(data.knowledge_tags) ? data.knowledge_tags : [],
    images_map: data.images_map || undefined,
    images_map_full: data.images_map_full || undefined,
    images_index: data.images_index || undefined,
    assets_base: data.assets_base || undefined,
  }
}

async function refetchQuestions() {
  questions.value = []
  if (!qids.value.length) return

  const out: QView[] = []
  const paperIdByQid = new Map<string, string>()
  if (Array.isArray(mistakeItemsCache.value)) {
    mistakeItemsCache.value.forEach((item) => {
      const displayQid = displayQidFromMistakeItem(item)
      if (displayQid && !paperIdByQid.has(displayQid)) {
        paperIdByQid.set(displayQid, String(item?.paper_id || ''))
      }
    })
  }
  const BATCH = 4
  for (let i = 0; i < qids.value.length; i += BATCH) {
    const chunk = qids.value.slice(i, i + BATCH)
    const settled = await Promise.allSettled(
      chunk.map((qid) => fetchOne(qid, paperIdByQid.get(qid) || ''))
    )
    const part = settled.map((result, idx) => {
      if (result.status === 'fulfilled') return result.value
      console.warn(`[Mistakes] question detail unavailable: ${chunk[idx]}`, result.reason)
      return { qid: chunk[idx], stem: '', options: [] } as QView
    })
    out.push(...part)
  }

  // 错题本同样复用试卷详情的完整题块数据，补齐答案、解析和答案图片。
  const richByQid = new Map<string, any>()
  const paperIds = Array.from(new Set(
    out
      .map((item) => String(item.paper_id || ''))
      .filter((paperId) => (
        Boolean(paperId)
        && !paperId.startsWith('premium_album::')
        && !paperId.startsWith('chapter_practice::')
        && !paperId.startsWith('QB-')
      ))
  ))
  await Promise.all(paperIds.map(async (paperId) => {
    try {
      const richRes = await request.get(`/real-papers/${encodeURIComponent(paperId)}`, { timeout: 120000 })
      const richPayload = richRes?.data?.data ?? richRes?.data ?? richRes ?? {}
      const richQuestions = (richPayload?.questions ?? []) as any[]
      richQuestions.forEach((question: any) => richByQid.set(String(question?.qid || ''), question))
    } catch (e) {
      console.warn(`[Mistakes] paper detail unavailable: ${paperId}`, e)
    }
  }))

  const map = new Map(out.map((item, idx) => {
    const rich = richByQid.get(item.qid)
    return [item.qid, rich ? qViewFromBookItem({ ...item, ...rich, qid: item.qid }, idx) : item]
  }))
  questions.value = qids.value.map(id => map.get(id) || { qid: id, stem: '', options: [] })

  // QuestionPreview 组件内部会分别触发 MathJax；这里不再对整个详情区二次 typeset。
  await nextTick()
  resetMistakeChecked()
}

async function refetchAll() {
  if (!currentRow.value) return
  itemLoading.value = true
  try {
    await refetchQids()
    await refetchQuestions()
  } catch (e:any) {
    message.error(e?.message || '加载题组失败')
    qids.value = []
    qidMistakeLabels.value = {}
    questions.value = []
    mistakeChecked.value = {}
    serverMistakeQids.value = new Set()
  } finally {
    itemLoading.value = false
  }
}

function saveListState(activeBookId = '') {
  try {
    sessionStorage.setItem(LIST_STATE_KEY, JSON.stringify({
      subjectKey: subjectKey.value,
      termKey: termKey.value,
      keyword: keyword.value,
      listPage: listPage.value,
      scrollY: window.scrollY || document.documentElement.scrollTop || 0,
      activeBookId,
    }))
  } catch (e) {
    console.warn('[Mistakes] save list state failed:', e)
  }
}

async function restoreListPosition() {
  await nextTick()
  try {
    const raw = sessionStorage.getItem(LIST_STATE_KEY)
    if (!raw) return
    const state = JSON.parse(raw)
    if (Number.isFinite(Number(state?.listPage))) {
      listPage.value = Math.max(1, Number(state.listPage))
      await nextTick()
    }
    window.scrollTo({ top: Number(state?.scrollY || 0) })
  } catch (e) {
    console.warn('[Mistakes] restore list state failed:', e)
  }
}

async function openDetail(row: any) {
  saveListState(String(row?.id || ''))
  currentRow.value = row
  showDetail.value = true
  await refetchAll()
}
async function backToList() {
  showDetail.value = false
  currentRow.value = null
  qids.value = []
  qidMistakeLabels.value = {}
  questions.value = []
  selected.value = {}
  mistakeChecked.value = {}
  serverMistakeQids.value = new Set()
  await restoreListPosition()
}

/* 练习选择弹窗 */
const pickerRef = ref<InstanceType<typeof PracticePicker> | null>(null)
function openPicker() {
  if (!session.studentId) {
    message.warning('请先选择学生')
    return
  }
  if (selectedCount.value === 0) {
    message.info('请先勾选要加入的题目')
    return
  }
  pickerRef.value?.open('append')
}
function onPickerDone(payload: any) {
  if (payload?.type === 'append') {
    message.success('已生成练习，可在“学习资料 → AI生成”中查看')
    const init: Record<string, boolean> = {}
    for (const id of qids.value) init[id] = false
    selected.value = init
  } else {
    message.success('操作成功')
  }
}

/* ====== 导出 PDF：使用独立组件 ====== */
import type PdfExporterType from '@/components/PdfExporter.vue'
const pdfRef = ref<InstanceType<typeof PdfExporterType> | null>(null)
const exportingPdf = ref(false)
const exportTitle = computed(() => `${currentRow.value?.name || '练习题'}（导出）`)
type ExportQ = {
  qid: string
  stem: string
  options: string[]
  images_map?: Record<string, string>
  images_map_full?: Record<string, string>
  images_index?: any[]
  assets_base?: string
  paper_id?: string
  mistake_labels?: string[]
  is_mistake?: boolean
}
const exportQuestions = computed<ExportQ[]>(() => questions.value.map(q => ({
  qid: q.qid,
  stem: q.stem,
  options: Array.isArray(q.options) ? q.options : [],
  images_map: q.images_map,
  images_map_full: q.images_map_full,
  images_index: q.images_index,
  assets_base: q.assets_base,
  paper_id: q.paper_id,
  mistake_labels: qidMistakeLabels.value[q.qid] || [],
  is_mistake: true,
})))

async function exportDetailPdf() {
  if (exportingPdf.value) return
  if (!currentRow.value || !questions.value.length) {
    message.info('当前没有可导出的题目')
    return
  }
  exportingPdf.value = true
  try {
    const opened = await pdfRef.value?.export()
    if (opened === false) message.warning('浏览器阻止了打印窗口，请允许本站打开弹窗')
  } finally {
    exportingPdf.value = false
  }
}

/* 初始化 */
async function initFromRoute() {
  const legacyMode = String(route.query.mode || '')
  if (legacyMode === 'ai' || legacyMode === 'custom') {
    await router.replace({
      name: 'question-bank',
      query: { source_category: 'ai_generated' },
    })
    return
  }
  await loadBooks()
}

onMounted(initFromRoute)
watch(() => session.studentId, loadBooks)
</script>

<style scoped>
.book-titlebar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  width: 100%;
  padding: 4px 0;
}
.book-mode-tabs {
  display: inline-grid;
  grid-template-columns: repeat(2, minmax(112px, 1fr));
  gap: 6px;
  padding: 4px;
  border: 1px solid #e5eaf2;
  border-radius: 10px;
  background: #f8fafc;
}
.book-mode-tab {
  height: 36px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #334155;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: background .18s ease, color .18s ease, box-shadow .18s ease;
}
.book-mode-tab.is-active {
  background: #fff;
  color: #1677ff;
  box-shadow: 0 1px 4px rgba(15, 23, 42, .08);
}
.book-mode-help {
  color: #64748b;
  font-size: 14px;
  line-height: 22px;
  text-align: right;
}

.mistakes-page {
  min-width: 0;
  min-height: calc(100vh - 96px);
}

.mistakes-page--list {
  display: flex;
  flex-direction: column;
}

.book-list-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  min-height: calc(100vh - 116px);
}
.book-filter-panel {
  display: grid;
  grid-template-columns: minmax(260px, 370px) 180px minmax(280px, 1fr);
  gap: 12px;
  align-items: end;
  padding: 0 0 2px;
}
.book-filter-panel--compiled {
  grid-template-columns: minmax(260px, 370px) minmax(320px, 1fr);
}
.book-filter-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.mistakes-select--subj,
.mistakes-select--term,
.mistakes-search {
  width: 100%;
}
.book-filter-panel :deep(.ant-select-selector),
.book-filter-panel > .ant-btn {
  height: 46px;
  border-radius: 8px;
  font-size: 14px;
}
.book-filter-panel :deep(.ant-select-selector) {
  align-items: center;
  padding: 0 14px;
}
.book-filter-panel :deep(.ant-select-selection-item),
.book-filter-panel :deep(.ant-select-selection-placeholder) {
  line-height: 44px;
  font-weight: 500;
}
.book-filter-panel :deep(.ant-input-search) {
  height: 46px;
}
.book-filter-panel :deep(.ant-input-search .ant-input-group) {
  height: 46px;
  display: flex;
}
.book-filter-panel :deep(.ant-input-search .ant-input-affix-wrapper),
.book-filter-panel :deep(.ant-input-search .ant-input) {
  height: 46px;
  border-start-start-radius: 8px;
  border-end-start-radius: 8px;
  font-size: 14px;
}
.book-filter-panel :deep(.ant-input-search .ant-input-affix-wrapper) {
  display: flex;
  align-items: center;
  padding: 0 14px;
}
.book-filter-panel :deep(.ant-input-search .ant-input) {
  line-height: 44px;
}
.book-filter-panel :deep(.ant-input-search .ant-input-group-addon) {
  width: 46px;
  height: 46px;
  background: transparent;
}
.book-filter-panel :deep(.ant-input-search .ant-input-group-addon .ant-btn) {
  width: 46px;
  height: 46px;
  border-start-end-radius: 8px;
  border-end-end-radius: 8px;
  font-size: 16px;
}
.book-filter-panel > .ant-btn {
  padding: 0 18px;
  font-weight: 600;
}
.book-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.book-stat {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 54px;
  padding: 10px 20px;
  border: 1px solid #e5eaf2;
  border-radius: 8px;
  background: linear-gradient(180deg, #fff, #f8fbff);
}
.book-stat span {
  color: #64748b;
  font-size: 13px;
  font-weight: 700;
  white-space: nowrap;
}
.book-stat strong {
  min-width: 72px;
  color: #0f172a;
  font-size: 22px;
  line-height: 28px;
  font-weight: 800;
  text-align: right;
  white-space: nowrap;
}
.book-stat--wide strong {
  min-width: 118px;
  font-size: 18px;
  line-height: 24px;
}
.book-table-panel {
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  max-width: 100%;
  overflow: hidden;
  box-sizing: border-box;
  border: 1px solid #e5eaf2;
  border-radius: 8px;
  background: #fff;
}
.book-table :deep(.ant-table) {
  color: #0f172a;
  font-size: 16px;
  table-layout: fixed;
}
.book-table :deep(.ant-table-container) {
  border-start-start-radius: 8px;
  border-start-end-radius: 8px;
}
.book-table :deep(.ant-table-body) {
  min-height: 0;
  height: auto;
}
.book-table :deep(.ant-table-thead > tr > th) {
  background: #f8fafc;
  color: #334155;
  font-size: 16px;
  font-weight: 800;
}
.book-table :deep(.ant-table-tbody > tr > td) {
  padding-top: 16px;
  padding-bottom: 16px;
  vertical-align: middle;
  font-size: 16px;
  line-height: 26px;
}
.book-table :deep(.ant-table-thead > tr > th:nth-child(2)),
.book-table :deep(.ant-table-thead > tr > th:nth-child(3)),
.book-table :deep(.ant-table-thead > tr > th:nth-child(5)),
.book-table :deep(.ant-table-thead > tr > th:nth-child(6)),
.book-table :deep(.ant-table-thead > tr > th:nth-child(7)),
.book-table :deep(.ant-table-tbody > tr > td:nth-child(2)),
.book-table :deep(.ant-table-tbody > tr > td:nth-child(3)),
.book-table :deep(.ant-table-tbody > tr > td:nth-child(5)),
.book-table :deep(.ant-table-tbody > tr > td:nth-child(6)),
.book-table :deep(.ant-table-tbody > tr > td:nth-child(7)) {
  white-space: nowrap;
}
.book-cell-multiline {
  display: -webkit-box;
  overflow: hidden;
  color: #021a38;
  font-size: 16px;
  font-weight: 600;
  line-height: 26px;
  white-space: normal;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
}
.book-source-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 112px;
  height: 30px;
  padding: 0 10px;
  overflow: hidden;
  border: 1px solid #cfe1ff;
  border-radius: 999px;
  background: #f3f8ff;
  color: #145fd7;
  font-size: 14px;
  font-weight: 800;
  line-height: 28px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.book-table :deep(.ant-btn-sm) {
  height: 36px;
  padding: 0 14px;
  border-radius: 7px;
  font-size: 16px;
  font-weight: 700;
  line-height: 34px;
}
.book-table :deep(.ant-table-tbody > tr:hover > td) {
  background: #f7fbff;
}
.book-pagination {
  display: flex;
  justify-content: flex-end;
  min-height: 52px;
  padding: 10px 18px;
  border-top: 1px solid #eef2f7;
  background: #fff;
}

.book-pagination :deep(.ant-pagination) {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.book-pagination :deep(.ant-pagination-options) {
  margin-inline-start: 12px;
}

.book-pagination :deep(.ant-pagination-options-quick-jumper) {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.book-pagination :deep(.ant-pagination-options-quick-jumper input) {
  width: 72px;
  height: 36px;
}

.detail-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  width: 100%;
  min-height: 74px;
  padding: 10px 30px;
  border: 1px solid #e5eaf2;
  border-radius: 8px;
  background: #fff;
  box-sizing: border-box;
}
.detail-main {
  display: flex;
  align-items: center;
  min-width: 0;
  gap: 18px;
  flex: 1 1 auto;
}
.detail-back-btn {
  flex: 0 0 auto;
  height: 42px;
  padding: 0 20px;
  border-radius: 8px;
  color: #0f172a;
  font-size: 14px;
  font-weight: 700;
  border-color: #dbe3ef;
  background: #fff;
}
.detail-title {
  display: flex;
  align-items: center;
  gap: 16px;
  min-width: 0;
  flex: 1 1 auto;
  padding: 0;
}
.detail-title h2 {
  min-width: 0;
  margin: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #0f172a;
  font-size: 19px;
  line-height: 28px;
  font-weight: 800;
}
.detail-meta {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex: 0 0 auto;
  gap: 6px;
  margin-top: 0;
  color: #334155;
  font-size: 14px;
  min-width: 0;
  padding: 3px;
  border: 1px solid #e5eaf2;
  border-radius: 10px;
  background: #f8fafc;
}
.detail-meta span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 56px;
  height: 34px;
  padding: 0 12px;
  border: 0;
  border-radius: 7px;
  background: #fff;
  color: #334155;
  font-weight: 700;
  line-height: 34px;
  white-space: nowrap;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.detail-meta .detail-meta__term {
  min-width: 72px;
}
.detail-meta .detail-meta__count {
  min-width: 64px;
}
.detail-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: nowrap;
  gap: 8px;
  flex: 0 0 auto;
  padding-left: 8px;
  border-left: 1px solid #e5eaf2;
}
.detail-actions :deep(.ant-btn) {
  height: 40px;
  min-width: 96px;
  padding: 0 16px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 700;
  box-shadow: none;
}
.detail-actions :deep(.ant-checkbox-wrapper) {
  height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 74px;
  padding: 0 12px;
  border: 1px solid #e5eaf2;
  border-radius: 8px;
  background: #fff;
  color: #0f172a;
  font-weight: 700;
  white-space: nowrap;
}
.detail-actions :deep(.ant-checkbox) {
  margin-inline-end: 4px;
}
.detail-actions :deep(.ant-btn[disabled]) {
  color: #94a3b8;
  border-color: #e5eaf2;
  background: #f3f6fa;
}
#detail-root {
  height: calc(100vh - 142px);
  min-height: 0;
  overflow: hidden;
}

@media (max-width: 900px) {
  .book-titlebar,
  .detail-bar {
    align-items: stretch;
    flex-direction: column;
  }
  .book-mode-tabs,
  .book-filter-panel,
  .book-stats {
    grid-template-columns: 1fr;
  }
  .book-mode-help { text-align: left; }
  .detail-actions,
  .detail-main {
    justify-content: flex-start;
    flex-wrap: wrap;
  }
  .detail-title {
    flex-wrap: wrap;
    row-gap: 8px;
  }
  .detail-meta {
    justify-content: flex-start;
    min-width: 0;
  }
  .detail-actions {
    flex-wrap: wrap;
    padding-left: 0;
    border-left: 0;
  }
}


.detail-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 20px;
  align-items: start;
  height: 100%;
  min-height: 0;
  padding: 18px 0 0 0;
}
.detail-layout--with-side {
  grid-template-columns: minmax(0, 1fr) 260px;
}
.paper-side {
  position: sticky;
  top: 84px;
  align-self: start;
  min-height: calc(100vh - 140px);
  display: flex;
  align-items: center;
}
.side-card {
  width: 100%;
  border-radius: 8px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.06);
}
.mistake-card {
  min-height: 170px;
}
.mistake-card :deep(.ant-card-head) {
  min-height: 38px;
  padding: 0 14px;
}
.mistake-card :deep(.ant-card-head-title) {
  padding: 9px 0;
  font-size: 14px;
  font-weight: 600;
}
.mistake-list {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  column-gap: 18px;
  row-gap: 10px;
  max-height: 260px;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 2px;
}
.mistake-item {
  display: inline-flex;
  align-items: center;
  margin-inline-start: 0 !important;
  min-width: 0;
  width: 100%;
  white-space: nowrap;
  font-size: 13px;
  line-height: 20px;
}
.mistake-item--level-1,
.mistake-item--level-2 {
  padding-left: 0;
}
.mistake-item--level-2 {
  color: #4b5563;
}
.mistake-item :deep(.ant-checkbox) {
  flex: 0 0 auto;
}
.mistake-item :deep(.ant-checkbox + span) {
  display: inline-block;
  min-width: 0;
  padding-inline-start: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mistake-submit {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
@media (max-width: 1100px) {
  .detail-layout--with-side {
    grid-template-columns: minmax(0, 1fr);
  }
  .paper-side {
    position: static;
    min-height: auto;
    display: block;
  }
}
@media (max-width: 768px) {
  #detail-root {
    height: auto;
    overflow: visible;
  }
  .detail-layout {
    height: auto;
  }
  .q-list {
    height: auto;
    overflow: visible;
    padding-right: 0;
  }
  .mistake-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.q-list{
  min-width: 0;
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 0;
}
.q-item{
  margin: 0;
  background: transparent;
}
.q-item + .q-item {
  margin-top: 0;
}
.q-head{
  display:flex;
  align-items:center;
  gap:12px;
  min-height: 54px;
  margin: 0;
  padding: 12px 18px;
  border: 1px solid #e5eaf2;
  border-bottom: 1px solid #eef2f7;
  border-radius: 0;
  background: #fbfdff;
}
.q-item:first-child .q-head {
  border-radius: 10px 10px 0 0;
}
.q-head :deep(.ant-checkbox-wrapper),
.q-head :deep(.ant-checkbox) {
  flex: 0 0 auto;
}
.idx{
  min-width: 34px;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: #eef6ff;
  color: #145fd7;
  font-size: 15px;
  font-weight: 800;
}
.mistake-labels{
  display:inline-flex;
  align-items:center;
  gap:6px;
  flex-wrap:wrap;
}
.mistake-label-title{
  color:#64748b;
  font-size:13px;
  font-weight: 700;
}
.mistake-labels :deep(.ant-tag) {
  margin-inline-end: 0;
  border-radius: 6px;
  font-weight: 700;
}
.q-card{
  background:#fff;
  border: 1px solid #e5eaf2 !important;
  border-top: 0 !important;
  border-radius: 0;
  box-shadow: none;
}
.q-card :deep(.ant-card-body) {
  padding: 22px 24px 30px 18px;
  background: #fff;
  border-radius: 0;
}
.q-item:last-child .q-card {
  border-radius: 0 0 10px 10px;
}
.q-item:last-child .q-card :deep(.ant-card-body) {
  border-radius: 0 0 10px 10px;
}
.q-card :deep(.question-preview),
.q-card :deep(.q-preview),
.q-card :deep(.stem),
.q-card :deep(.question-stem) {
  max-width: 1180px;
}
/* 右侧按钮间距 */
.mr-2{ margin-right: 8px; }
</style>
