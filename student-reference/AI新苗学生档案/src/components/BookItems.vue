<template>
  <div class="book-items">
    <!-- 顶部条：左信息 | 右操作 -->
    <div class="detail-bar">
      <div class="left">
        <a-button :loading="loading" @click="refetchAll" class="mr-3">重新加载</a-button>

        <span class="seg">题组</span><span class="val" :title="book?.name">{{ book?.name || '-' }}</span>
        <span class="sep">|</span>
        <span class="seg">学科</span><span class="val">{{ book?.subject_text || book?.subject || '-' }}</span>
        <span class="sep">|</span>
        <span class="seg">学期</span><span class="val">{{ book?.term_label || book?.term || '-' }}</span>
        <span class="sep">|</span>
        <span class="seg">题数</span>
        <!-- 改为“已加载/总数”，便于定位少于数据库数量的情况 -->
        <span class="val">
          <template v-if="qids.length">{{ questions.length }}/{{ qids.length }}</template>
          <template v-else>0</template>
        </span>

        <template v-if="failedQids.length">
          <span class="sep">|</span>
          <a-tag color="orange">拉取失败：{{ failedQids.length }}</a-tag>
          <a-button size="small" type="link" @click="retryFailed">补拉失败项</a-button>
        </template>
      </div>

      <div class="right">
        <!-- 操作：与现有逻辑一致 -->
        <a-button class="mr-2" @click="openPicker('append')" :disabled="!qids.length">添加到练习本</a-button>
        <a-button class="mr-3" @click="openPicker('create')">自命名创建练习</a-button>
        <a-button type="default" @click="$emit('close')">返回</a-button>
      </div>
    </div>

    <a-alert v-if="error" type="error" :message="error" show-icon class="mb-3" />

    <a-skeleton v-if="loading && !questions.length" :paragraph="{ rows: 6 }" active />

    <div v-else class="book-practice-layout" :class="{ 'book-practice-layout--with-side': canRecordMistakes }">
      <div class="q-list">
        <div v-if="!qids.length" class="py-10 text-center text-[13px] text-gray-500">
          没有题目可展示
        </div>

        <div v-for="(q, i) in questions" :key="q.qid || ('empty-' + i)" class="q-item">
          <div class="q-head">
            <span class="idx">{{ i + 1 }}.</span>
            <span v-if="mistakeLabelsFor(q.qid).length" class="mistake-labels">
              <span class="mistake-label-title">错题小题</span>
              <a-tag v-for="label in mistakeLabelsFor(q.qid)" :key="label" color="red">
                {{ label }}
              </a-tag>
            </span>
          </div>
          <a-card class="q-card" :bordered="true" size="small">
            <QuestionPreview
              :stem="q.stem"
              :options="q.options"
              :images-map="q.images_map"
              :images-map-full="q.images_map_full"
              :assets-base="q.assets_base"
              :paper-id="q.paper_id"
            />
          </a-card>
        </div>
      </div>

      <aside v-if="canRecordMistakes" class="practice-side">
        <a-card :bordered="false" class="side-card mistake-card">
          <template #title>
            <div class="mistake-card-title">
              <span>答题判定</span>
              <a-button type="primary" size="small" class="mark-rest-correct" :disabled="!unjudgedCount || submittingMistakes" @click="markUnjudgedCorrect">
                剩余一键判对<span v-if="unjudgedCount"> ({{ unjudgedCount }})</span>
              </a-button>
            </div>
          </template>
          <div class="mistake-help">每题选择“对”或“错”；未判定的题不会提交。</div>
          <div class="mistake-list">
            <div
              v-for="item in practiceMistakeItems"
              :key="item.key"
              class="mistake-choice"
            >
              <span class="mistake-item">{{ item.label }}</span>
              <span class="judgement-actions" role="group" :aria-label="`${item.label}判定`">
                <button type="button" class="judgement-btn judgement-btn--correct" :class="{ 'is-selected': correctItemKeys.has(item.key) }" :aria-pressed="correctItemKeys.has(item.key)" @click="setItemJudgement(item.key, 'correct')">对</button>
                <button type="button" class="judgement-btn judgement-btn--wrong" :class="{ 'is-selected': !!mistakeChecked[item.key] }" :aria-pressed="!!mistakeChecked[item.key]" @click="setItemJudgement(item.key, 'wrong')">错</button>
              </span>
            </div>
          </div>
          <div class="mistake-submit">
            <a-button
              type="primary"
              size="small"
              block
              :disabled="!judgedAttemptRecords.length"
              :loading="submittingMistakes"
              @click="submitMistakes"
            >
              提交判定结果
            </a-button>
          </div>
        </a-card>
      </aside>
    </div>

    <!-- 弹窗：选择/创建练习本（复用组件） -->
    <PracticePicker
      ref="pickerRef"
      :student-id="session.studentId"
      :qids="qids"
      :subject="book?.subject_text || book?.subject"
      :term-no="book?.term_no"
      @done="onPickerDone"
      @cancel="onPickerCancel"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch, computed } from 'vue'
import { message } from 'ant-design-vue'
import request from '@/api/request'
import QuestionPreview from '@/components/QuestionPreview.vue'
import PracticePicker from '@/components/PracticePicker.vue'
import { submitPaperAttempt } from '@/api/exercise'
import { useSession } from '@/stores/session'
import { buildJudgedAttemptRecords } from '@/utils/mistakeAttemptRecords'

type SourceKind = 'mistake' | 'practice' | 'ai'

const props = defineProps<{
  bookId: number | string
  book?: any
  /** 可传入覆盖来源；不传则自动从 book.category 推断 */
  source?: SourceKind
}>()
defineEmits<{ (e: 'close'): void }>()

const session = useSession()

/* ================== 路由构造（通用三源） ================== */
const BASE = import.meta.env.DEV ? '' : '/api'
const kind = computed<SourceKind>(() => {
  if (props.source) return props.source
  const cat = String(props.book?.category || '').trim()
  if (cat === '自主练习') return 'practice'
  if (cat === '错题本') return 'mistake'
  return 'ai' // 其他默认当作 AI（预留）
})

const collection = computed(() => {
  switch (kind.value) {
    case 'practice': return 'practice_books'
    case 'mistake':  return 'mistake_books'
    case 'ai':       return 'ai_books'       // ★ 预留：等你后端提供 /ai_books/:id/items
  }
})

/* ================== 数据状态 ================== */
const loading = ref(false)
const error = ref<string | null>(null)
const qids = ref<string[]>([])
const qidMistakeLabels = ref<Record<string, string[]>>({})

type QView = {
  qid: string
  stem: string
  options: string[]
  images_map?: Record<string, string>
  images_map_full?: Record<string, string>
  assets_base?: string
  paper_id?: string
}
const questions = ref<QView[]>([])
const failedQids = ref<string[]>([])
const submittingMistakes = ref(false)
const mistakeChecked = ref<Record<string, boolean>>({})
const correctItemKeys = ref(new Set<string>())

const canRecordMistakes = computed(() => kind.value !== 'mistake' && questions.value.length > 0)
const practiceMistakeItems = computed(() => {
  return questions.value.map((q, index) => ({
    key: String(q.qid),
    qid: String(q.qid),
    label: `第 ${index + 1} 题`,
    question_no: `第${index + 1}题`,
  }))
})

const selectedMistakeRecords = computed(() => {
  const out: Array<Record<string, any>> = []
  for (const item of practiceMistakeItems.value) {
    if (!mistakeChecked.value[item.key]) continue
    out.push({
      qid: item.qid,
      item_key: item.key,
      parent_qid: '',
      label: item.label,
      question_no: item.question_no,
      paper_question_no: item.question_no,
      item_type: 'question',
    })
  }
  return out
})

const judgedAttemptRecords = computed(() => buildJudgedAttemptRecords(
  practiceMistakeItems.value as any,
  mistakeChecked.value,
  correctItemKeys.value,
))

const unjudgedCount = computed(() => practiceMistakeItems.value.filter((item) => (
  !mistakeChecked.value[item.key] && !correctItemKeys.value.has(item.key)
)).length)

function setItemJudgement(itemKey: string, result: 'correct' | 'wrong') {
  const nextCorrect = new Set(correctItemKeys.value)
  const nextWrong = { ...mistakeChecked.value }
  nextCorrect.delete(itemKey)
  nextWrong[itemKey] = false
  if (result === 'correct') nextCorrect.add(itemKey)
  if (result === 'wrong') nextWrong[itemKey] = true
  correctItemKeys.value = nextCorrect
  mistakeChecked.value = nextWrong
}

function markUnjudgedCorrect() {
  const next = new Set(correctItemKeys.value)
  practiceMistakeItems.value.forEach((item) => {
    if (!mistakeChecked.value[item.key] && !next.has(item.key)) next.add(item.key)
  })
  correctItemKeys.value = next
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
  const label = String(item?.label ?? item?.question_no ?? '').trim()
  if (label) return label
  const itemKey = String(item?.item_key ?? item?.key ?? item?.qid ?? '').trim()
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

function mistakeLabelsFor(qid: string) {
  return qidMistakeLabels.value[qid] || []
}

/* ================== 拉取 qids（通用） ================== */
async function fetchQids() {
  error.value = null
  qids.value = []
  qidMistakeLabels.value = {}
  failedQids.value = []

  const sid = session.studentId
  if (!sid) { error.value = '未找到学生身份'; return }

  const url = `${BASE}/${collection.value}/${props.bookId}/items`
  const res = await request.get(url, {
    params: { student_id: String(sid) },
    __skipStudentId: true,
  })
  if (kind.value === 'mistake') {
    const items = (res?.items ?? res?.data?.items ?? []) as any[]
    if (Array.isArray(items) && items.length) {
      applyMistakeItems(items)
    } else {
      const arr = (res?.qids ?? res?.data?.qids ?? []) as any[]
      applyMistakeItems(Array.isArray(arr) ? arr.map((qid) => ({ qid })) : [])
    }
  } else {
    const arr = (res?.qids ?? res?.data?.qids ?? []) as any[]
    qids.value = (Array.isArray(arr) ? arr : []).map(String)
  }
}

function stripLeadingQuestionNo(stem: string): string {
  let s = String(stem || '').trimStart()

  // 兼容纯文本："7. 题干"、"第7题 题干"、"（7）题干"
  s = s.replace(/^\s*(?:第\s*\d+\s*题|[（(]\s*\d+\s*[)）]|[一二三四五六七八九十百]+[、.．]|\d+\s*[、.．])(?:\s|&nbsp;|　)+/i, '')

  // 兼容 HTML 包裹："<p>7. 题干</p>"、"<div>第7题 题干</div>"
  s = s.replace(/^(\s*<(?:p|div|span)[^>]*>\s*)(?:第\s*\d+\s*题|[（(]\s*\d+\s*[)）]|[一二三四五六七八九十百]+[、.．]|\d+\s*[、.．])(?:\s|&nbsp;|　)+/i, '$1')

  return s
}

/* ================== 按 qid 拉题面 ================== */
async function fetchOne(qid: string): Promise<QView | null> {
  try {
    const url = `${BASE}/questions/by_qid`
    const res = await request.get(url, { params: { qid }, __skipStudentId: true })
    const data = res?.data?.data ?? res?.data
    if (!data) return { qid, stem: '', options: [] }
    return {
      qid,
      paper_id: String(data.paper_id || ''),
      stem: stripLeadingQuestionNo(String(data.stem || '')),
      options: Array.isArray(data.options) ? data.options : [],
      images_map: data.images_map || undefined,
      images_map_full: data.images_map_full || undefined,
      assets_base: data.assets_base || undefined,
    }
  } catch {
    return null
  }
}

async function fetchQuestions() {
  questions.value = []
  failedQids.value = []
  if (!qids.value.length) return

  const out: QView[] = []
  const failed: string[] = []
  const BATCH = 8

  for (let i = 0; i < qids.value.length; i += BATCH) {
    const chunk = qids.value.slice(i, i + BATCH)
    const part = await Promise.all(chunk.map(fetchOne))
    part.forEach((r, idx) => {
      const id = chunk[idx]
      if (r) out.push(r)
      else failed.push(id)
    })
  }

  // 保持与 qids 顺序一致
  const map = new Map(out.map(x => [x.qid, x]))
  questions.value = qids.value
    .filter(id => map.has(id))               // 仅成功的
    .map(id => map.get(id) as QView)

  failedQids.value = failed
}

/* 仅重试失败项 */
async function retryFailed() {
  if (!failedQids.value.length) return
  const toRetry = failedQids.value.slice()
  failedQids.value = []
  const part = await Promise.all(toRetry.map(fetchOne))
  const ok = part.filter(Boolean) as QView[]
  const map = new Map(questions.value.map(x => [x.qid, x]))
  ok.forEach(item => map.set(item.qid, item))
  // 仍保持总顺序
  questions.value = qids.value
    .filter(id => map.has(id))
    .map(id => map.get(id) as QView)

  // 统计仍失败的
  const stillFail = toRetry.filter((id, i) => !part[i])
  failedQids.value = stillFail
  if (!stillFail.length) message.success('失败项已全部补拉成功')
}

/* ================== 入口刷新 ================== */
async function refetchAll() {
  loading.value = true
  error.value = null
  try {
    await fetchQids()
    await fetchQuestions()
  } catch (e: any) {
    error.value = e?.message || '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(refetchAll)
watch(() => props.bookId, refetchAll)
watch(() => kind.value, refetchAll) // 来源变化时重拉

/* ================== 练习选择弹窗 ================== */
const pickerRef = ref<InstanceType<typeof PracticePicker> | null>(null)

function openPicker(mode: 'append' | 'create') {
  if (!session.studentId) {
    message.warning('请先选择学生')
    return
  }
  if (mode === 'append' && qids.value.length === 0) {
    message.info('当前题组没有可追加的题目')
    return
  }
  pickerRef.value?.open(mode)
}

function onPickerDone(payload: any) {
  if (payload?.type === 'append') {
    message.success('已追加到练习本')
  } else if (payload?.type === 'create') {
    message.success('已创建练习本')
  } else {
    message.success('操作成功')
  }
}

async function submitMistakes() {
  if (!canRecordMistakes.value) return
  if (!session.studentId) {
    message.warning('未找到学生身份，无法提交错题记录')
    return
  }
  if (!judgedAttemptRecords.value.length) {
    message.info('请先为题目选择“对”或“错”，或将剩余题一键判对')
    return
  }

  submittingMistakes.value = true
  try {
    const res: any = await submitPaperAttempt({
      student_id: session.studentId,
      subject: book?.subject_text || book?.subject || '数学',
      source: kind.value === 'practice' ? 'practice_book' : 'ai_practice_book',
      paper_id: `${kind.value}_book:${props.bookId}`,
      paper_title: book?.name || '习题本练习',
      attempt_items: judgedAttemptRecords.value,
    })
    if (res?.ok === false) throw new Error(res.error || '提交失败')
    message.success(`已提交 ${res?.attempt_count || res?.data?.attempt_count || judgedAttemptRecords.value.length} 个题项，错题 ${selectedMistakeRecords.value.length} 个`)
  } catch (e: any) {
    message.error(e?.message || '提交错题记录失败')
  } finally {
    submittingMistakes.value = false
  }
}

function onPickerCancel() { /* 可留空 */ }

watch(
  () => questions.value.map(q => q.qid).join('|'),
  () => {
    mistakeChecked.value = {}
    correctItemKeys.value = new Set()
  }
)

const book = props.book
</script>

<style scoped>
.detail-bar{ display:flex; align-items:center; justify-content:space-between; gap:12px; padding:4px 4px 12px 4px; }
.left{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.right{ margin-left:auto; display:flex; align-items:center; }
.seg{ color: rgba(0,0,0,.55); }
.val{ font-weight:600; }
.sep{ opacity:.45; user-select:none; margin:0 4px; }
.book-practice-layout{ margin-top:8px; }
.book-practice-layout--with-side{ display:grid; grid-template-columns:minmax(0,1fr) 260px; gap:16px; align-items:start; }
.q-list{ min-width:0; }
.q-item{ margin-bottom: 18px; }
.q-head{ display:flex; align-items:center; gap:12px; margin:6px 2px; }
.idx{ font-weight:600; width:28px; text-align:right; color:#666; }
.mistake-labels{ display:inline-flex; align-items:center; gap:4px; flex-wrap:wrap; }
.mistake-label-title{ color:#888; font-size:12px; }
.q-card{ background:#fff; }
.practice-side{ position:sticky; top:16px; }
.side-card{ border:1px solid #eef2f7; box-shadow:0 4px 14px rgba(15,23,42,.04); }
.mistake-card-title{ display:flex; align-items:center; justify-content:space-between; gap:6px; }
.mistake-card-title :deep(.mark-rest-correct){ height:30px; padding-inline:11px; border-radius:6px; font-size:12px; font-weight:600; white-space:nowrap; }
.mistake-help{ color:#6b7280; font-size:12px; line-height:1.6; margin-bottom:10px; }
.mistake-list{ display:grid; gap:8px; max-height:calc(100vh - 260px); overflow:auto; padding:2px 0 8px; }
.mistake-choice{ display:grid; grid-template-columns:minmax(48px, 1fr) 80px; align-items:center; gap:6px; min-width:0; }
.mistake-item{ min-width:48px; margin-left:0; color:#111827; overflow:visible; overflow-wrap:anywhere; white-space:normal; line-height:1.25; }
.judgement-actions{ display:inline-flex; flex:0 0 80px; width:80px; height:30px; overflow:hidden; border:1px solid #cbd5e1; border-radius:7px; background:#fff; }
.judgement-btn{ flex:1 1 50%; min-width:0; height:100%; padding:0; border:0; border-radius:0; background:transparent; color:#64748b; font-size:12px; font-weight:600; cursor:pointer; transition:background-color .16s ease, color .16s ease; }
.judgement-btn--wrong{ border-left:2px solid #94a3b8; }
.judgement-btn:hover{ background:#eff6ff; color:#1677ff; }
.judgement-btn:focus-visible{ position:relative; z-index:1; outline:2px solid #1677ff; outline-offset:-2px; }
.judgement-btn--correct.is-selected{ background:#f0fdf4; color:#15803d; }
.judgement-btn--wrong.is-selected{ background:#fff1f0; color:#cf1322; }
.mistake-submit{ margin-top:12px; }
@media (max-width: 1200px){
  .book-practice-layout--with-side{ grid-template-columns:1fr; }
  .practice-side{ position:static; }
}
.mr-2{ margin-right: 8px; }
.mr-3{ margin-right: 12px; }
.mb-3{ margin-bottom: 12px; }
</style>
