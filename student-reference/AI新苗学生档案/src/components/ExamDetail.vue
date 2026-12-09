<template>
  <div class="detail-wrap">
    <!-- 学科切换 -->
    <div class="subj-bar">
      <a-segmented v-model:value="subj" :options="subjects" size="large" class="seg" />
    </div>

    <!-- 主体：左图 + 右侧 1 卡（支持展开） -->
    <div class="grid">
      <!-- 左：分布柱状图（展开时隐藏） -->
      <a-card class="twin" :title="`班级等级分布（${subj}）`">
        <div class="toolbar">
          <a-tag v-if="flagHasMyLevel" color="blue">我的等级：{{ myLevel }}</a-tag>
          <a-tag v-else color="red">未提供我的等级</a-tag>
        </div>
        <div ref="barRef" class="bar"></div>
        <a-empty v-if="!hasData" description="暂无分布数据" />
      </a-card>

      <!-- 右：根据 subj 切换的单卡片 -->
      <a-card class="twin" :title="rightCardTitle">
        <div class="right-body scroll">
          <!-- 全科：薄弱科目 -->
          <template v-if="subj === '全科'">
            <a-list
              :data-source="weakSubjects"
              :loading="weakSubjLoading"
              :locale="{ emptyText: '暂无薄弱科目' }"
              item-layout="horizontal"
            >
              <template #renderItem="{ item }">
                <a-list-item>
                  <a-list-item-meta
                    :title="item.name"
                    :description="`我的等级：${item.level || '—'}`"
                  ></a-list-item-meta>
                  <a-tag v-if="item.level" color="blue">{{ item.level }}</a-tag>
                </a-list-item>
              </template>
            </a-list>
          </template>

          <!-- 单科：薄弱知识点 -->
          <template v-else>
            <a-list
              :data-source="weakKItems"
              :loading="weakKLoading"
              :locale="{ emptyText: '暂无薄弱知识点' }"
              item-layout="vertical"
            >
              <template #renderItem="{ item }">
                <a-list-item class="weak-item">
                  <a-list-item-meta
                    :title="metaTitle(item)"
                    :description="metaDesc(item)"
                  ></a-list-item-meta>

                  <template #extra>
                    <SpecialTrainBtn
                      :student-id="session.studentId"
                      :subject="subj"
                      :kp-id="item.leafKpId"
                      :kp-name="item.leafKpName"
                      :exam-id="null"
                      :snapshot="props.exam?.examName || null"
                      :fallback-tip="false"
                      :loading="trainingKey === String(item.leafKpId)"
                      @train="onTrain"
                    />
                  </template>

                  <template #actions>
                    <span>掌握度：<b>{{ fmtScore(item.masteryScore) }}</b></span>
                    <a-tag v-if="item.masteryScore === null" color="default">无分数</a-tag>
                  </template>
                </a-list-item>
              </template>
            </a-list>
          </template>
        </div>
      </a-card>
    </div>

    <a-modal
      v-model:open="trainModalOpen"
      centered
      title="专项训练"
      :confirm-loading="trainSubmitting"
      ok-text="生成训练"
      cancel-text="取消"
      @ok="confirmSpecialTraining"
    >
      <div class="train-dialog">
        <div class="train-kp">
          <span>知识点</span>
          <strong>{{ trainTarget?.kpName || trainTarget?.kpId || '-' }}</strong>
        </div>
        <div class="train-count-row">
          <span>题目数量</span>
          <a-input-number
            v-model:value="trainCount"
            :min="1"
            :max="50"
            :precision="0"
            addon-after="题"
          />
        </div>
        <div class="train-count-row">
          <span>过滤已做题目</span>
          <a-switch v-model:checked="trainExcludeDone" />
        </div>
      </div>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed, onMounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { message } from 'ant-design-vue'
import { useSession } from '@/stores/session'
import { fetchGradeLevelDistribution } from '@/api/gradeLevels'
import { fetchLeafKpsBySnapshot, type LeafItem } from '@/api/leafKps'
import SpecialTrainBtn from '@/components/SpecialTrainBtn.vue'
import { createKnowledgePointPracticeBook } from '@/api/practice'

type Counts = Record<string, number>

const subjects = ['全科', '语文', '数学', '英语', '物理', '化学', '生物']
/** ✅ 默认显示数学 */
const subj = ref<'全科' | '语文' | '数学' | '英语' | '物理' | '化学' | '生物'>('数学')

const AXIS = [
  'A1','A2','A3','A4','A5',
  'B1','B2','B3','B4','B5',
  'C1','C2','C3','C4','C5',
  'D1','D2','D3','D4','D5',
  'E',
]
const ORDER_WEAK_TO_STRONG = [
  'E',
  'D1','D2','D3','D4','D5',
  'C1','C2','C3','C4','C5',
  'B1','B2','B3','B4','B5',
  'A1','A2','A3','A4','A5',
]
const LV_INDEX: Record<string, number> =
  Object.fromEntries(ORDER_WEAK_TO_STRONG.map((k, i) => [k, i]))

function toAscii(s: string) {
  return s.replace(/[\uFF01-\uFF5E]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0))
}
function normKey(raw: unknown): string | null {
  if (raw == null) return null
  const s = toAscii(String(raw)).trim().toUpperCase().replace(/\s+/g, '')
  return AXIS.includes(s) ? s : null
}

const props = defineProps<{ exam?: any | null; prevExam?: any | null }>()
const session = useSession()
const router = useRouter()

const fmtScore = (x: number | null) =>
  (x == null ? '—' : (x <= 1 && x >= 0 ? x.toFixed(2) : String(x)))

const getBook = (it: LeafItem & { bookName?: string | null }) =>
  it.bookName || (Array.isArray(it.levels) ? it.levels[0] : '—')
const getKpTitle = (it: LeafItem) => it.leafKpName || String(it.leafKpId)
const metaTitle = (it: LeafItem & { bookName?: string | null }) =>
  [getBook(it), getKpTitle(it)].filter(Boolean).join('  ')
const metaDesc = () => null

const barRef = ref<HTMLDivElement>()
const counts = ref<Counts>({})
const myLevel = ref<string | null>(null)
const flagHasMyLevel = computed(() => !!myLevel.value)
const hasData = computed(() => Object.values(counts.value).some(v => (v ?? 0) > 0))

async function loadDist() {
  counts.value = {}
  myLevel.value = null

  const snapshot = props.exam?.examName
  if (!snapshot || !session.studentId) return

  const subjectParam = subj.value === '全科' ? 'ALL' : subj.value
  const res: any = await fetchGradeLevelDistribution(
    session.studentId,
    snapshot,
    { subject: subjectParam, scope: 'grade' }
  )

  const obj: Counts = {}
  if (res?.countsMap && typeof res.countsMap === 'object') {
    AXIS.forEach(k => { obj[k] = 0 })
    Object.entries(res.countsMap).forEach(([k, v]) => {
      const key = normKey(k)
      if (key) obj[key] = Number(v) || 0
    })
  } else {
    const buckets: any[] = Array.isArray(res?.buckets) ? res.buckets : []
    const countsArr: any[] =
      Array.isArray(res?.counts) ? res.counts :
      (Array.isArray(res?.['计数']) ? res['计数'] : [])
    AXIS.forEach(k => { obj[k] = 0 })
    for (let i = 0; i < Math.min(buckets.length, countsArr.length); i++) {
      const key = normKey(buckets[i])
      if (key) obj[key] = Number(countsArr[i]) || 0
    }
  }

  counts.value = obj
  myLevel.value = normKey(res?.myLevel)

  await nextTick()
  renderBar()
}

function renderBar() {
  const el = barRef.value
  if (!el) return
  const ec = echarts.getInstanceByDom(el) || echarts.init(el)
  if (!hasData.value) { ec.clear(); return }

  const hi = myLevel.value
  const seriesData = AXIS.map(lbl => ({
    value: counts.value[lbl] ?? 0,
    itemStyle: { color: hi && lbl === hi ? '#1677ff' : '#d6e4ff' }
  }))

  ec.setOption({
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 40, right: 16, top: 24, bottom: 36 },
    xAxis: { type: 'category', data: AXIS, axisLabel: { interval: 0 } },
    yAxis: { type: 'value', minInterval: 1 },
    series: [{ type: 'bar', barWidth: '62%', data: seriesData, label: { show: true, position: 'top' } }]
  }, true)
  ec.resize()
}

const rightCardTitle = computed(() =>
  subj.value === '全科'
    ? `薄弱科目（Top ${weakTopN}）`
    : `薄弱知识点（${subj.value}）`
)

const weakTopN = 3
const weakSubjLoading = ref(false)
const weakSubjects = ref<{ name: string; level: string | null }[]>([])

async function loadWeakSubjects() {
  weakSubjects.value = []
  if (!props.exam?.examName || !session.studentId) return
  const snapshot = props.exam.examName
  const singleSubjects = subjects.filter(s => s !== '全科')

  weakSubjLoading.value = true
  try {
    const results = await Promise.all(
      singleSubjects.map(async (name) => {
        const r: any = await fetchGradeLevelDistribution(
          session.studentId!,
          snapshot,
          { subject: name, scope: 'grade' }
        )
        return { name, level: normKey(r?.myLevel) }
      })
    )
    results.sort((a, b) => {
      const ia = a.level ? LV_INDEX[a.level] ?? 999 : 9999
      const ib = b.level ? LV_INDEX[b.level] ?? 999 : 9999
      return ia - ib
    })
    weakSubjects.value = results.slice(0, weakTopN)
  } finally {
    weakSubjLoading.value = false
  }
}

const weakKLoading = ref(false)
const weakKItems = ref<LeafItem[]>([])

async function loadWeakKnowledges() {
  weakKItems.value = []
  const studentId = session.studentId
  const snapshot  = props.exam?.examName
  if (!studentId || !snapshot) return

  weakKLoading.value = true
  try {
    const subjectParam = subj.value === '全科' ? 'ALL' : subj.value
    const res = await fetchLeafKpsBySnapshot(studentId, snapshot, { subject: subjectParam, bottom: 50 })
    weakKItems.value = res.items
  } finally {
    weakKLoading.value = false
  }
}

type TrainPayload = {
  studentId?: number | string
  subject?: string
  kpId?: number | string
  kpName?: string | null
  examId?: number | string | null
  snapshot?: string | null
}

const trainModalOpen = ref(false)
const trainSubmitting = ref(false)
const trainTarget = ref<TrainPayload | null>(null)
const trainCount = ref(10)
const trainExcludeDone = ref(true)
const trainingKey = ref<string | null>(null)

function onTrain(p: TrainPayload) {
  if (!p.studentId || !p.kpId) {
    message.warning('缺少学生或知识点信息，暂时无法生成专项训练')
    return
  }
  trainTarget.value = p
  trainCount.value = 10
  trainExcludeDone.value = true
  trainModalOpen.value = true
}

function pickBookId(res: any) {
  return res?.book_id ?? res?.id ?? res?.data?.book_id ?? res?.data?.id ?? null
}

async function confirmSpecialTraining() {
  const target = trainTarget.value
  if (!target?.studentId || !target?.kpId) return

  const count = Math.max(1, Math.min(50, Number(trainCount.value || 10)))
  trainingKey.value = String(target.kpId)
  trainSubmitting.value = true
  try {
    const kpName = String(target.kpName || target.kpId)
    const result = await createKnowledgePointPracticeBook({
      student_id: target.studentId,
      knowledge_point_id: target.kpId,
      knowledge_point_name: kpName,
      limit: count,
      subject: target.subject,
      exclude_done: trainExcludeDone.value,
      term: props.exam?.term_label || props.exam?.term || '',
      status: '未复习',
    })
    const bookId = pickBookId(result)
    trainModalOpen.value = false
    const generatedCount = Number(result?.count ?? result?.data?.count ?? count)
    message.success(`已生成专项训练（${generatedCount}题）`)
    await router.push({
      name: 'question-bank',
      query: {
        source_category: 'ai_generated',
        book_id: bookId ? String(bookId) : undefined,
      },
    })
  } catch (e: any) {
    message.error(e?.message || '专项训练生成失败')
  } finally {
    trainSubmitting.value = false
    trainingKey.value = null
  }
}

/** ✅ 默认数学：首次挂载按“数学”分支加载 */
onMounted(() => {
  loadDist()
  subj.value === '全科' ? loadWeakSubjects() : loadWeakKnowledges()
})
watch(() => props.exam?.examName, () => {
  loadDist()
  subj.value === '全科' ? loadWeakSubjects() : loadWeakKnowledges()
})
watch(subj, () => {
  loadDist()
  subj.value === '全科' ? loadWeakSubjects() : loadWeakKnowledges()
})

window.addEventListener('resize', () => {
  const ec = barRef.value ? echarts.getInstanceByDom(barRef.value) : null
  if (ec) ec.resize()
})
</script>

<style scoped>
.subj-bar{ margin-bottom: 16px }
:deep(.seg.ant-segmented){
  padding:7px;
  border:1px solid #e1eaf5;
  border-radius:12px;
  background:#f4f7fb;
}
:deep(.seg .ant-segmented-group){ display:flex; flex-wrap:wrap; gap:12px; }
:deep(.seg .ant-segmented-item){ border-radius:10px; }
:deep(.seg .ant-segmented-item-selected){
  box-shadow: 0 8px 20px rgba(15, 23, 42, .08);
}
:deep(.seg .ant-segmented-item-label){
  min-width:76px;
  padding:11px 24px;
  text-align:center;
  font-size:16px;
  font-weight:700;
}

.grid{
  display:grid;
  grid-template-columns: 1fr 1fr;
  gap:18px;
  align-items: stretch;
}
.twin{
  display:flex;
  flex-direction:column;
  border-color:#dfe8f5;
  border-radius:8px;
  overflow:hidden;
  box-shadow:none;
}
.twin :deep(.ant-card-head){
  min-height:68px;
  border-bottom-color:#e8edf4;
  background:#fbfdff;
}
.twin :deep(.ant-card-head-title){
  color:#061a33;
  font-size:20px;
  font-weight:800;
}
.twin :deep(.ant-card-body){
  flex:1;
  padding:22px 30px 24px;
}
.bar{ height: 390px }
.right-body{ display:flex; flex-direction:column; }

.right-body.scroll{ max-height: 390px; overflow: auto; }
.right-body.scroll::-webkit-scrollbar{ width:10px; }
.right-body.scroll::-webkit-scrollbar-thumb{
  border:2px solid transparent;
  border-radius:999px;
  background:#8c8c8c;
  background-clip:content-box;
}
.right-body.scroll::-webkit-scrollbar-track{ background:transparent; }

.weak-item :deep(.ant-list-item-meta-title){
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.weak-item :deep(.ant-list-item-meta-description){
  color:#6b7280;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.weak-item :deep(.ant-list-item-extra){
  margin-left: 16px;
}

.toolbar{ display:flex; gap:8px; margin-bottom:12px }

.train-dialog{ display:flex; flex-direction:column; gap:16px; }
.train-kp,
.train-count-row{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:16px;
}
.train-kp span,
.train-count-row span{ color:#64748b; }
.train-kp strong{
  flex:1;
  text-align:right;
  overflow:hidden;
  white-space:nowrap;
  text-overflow:ellipsis;
}
.train-tip{
  margin:0;
  color:#64748b;
  line-height:1.7;
}

@media (max-width:1100px){
  .grid{ grid-template-columns: 1fr }
}
</style>
