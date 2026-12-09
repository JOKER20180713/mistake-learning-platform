<template>
  <div class="planner-page">
    <a-card :bordered="false" class="planner-shell">
      <template #title>
        <div class="planner-title">
          <span>AI学习规划</span>
          <a-tag color="blue">掌握测试预览</a-tag>
        </div>
      </template>

      <div class="mode-bar">
        <a-segmented v-model:value="activeMode" :options="modeOptions" />
      </div>

      <section v-if="activeMode === 'test'" class="workspace">
        <div class="config-panel">
          <a-card title="掌握测试配置" :bordered="false" size="small">
            <div class="form-grid">
              <div class="field field-wide">
                <span class="field-label">测试模式</span>
                <a-segmented v-model:value="testConfig.testMode" :options="testModeOptions" @change="resetPreview" />
              </div>
              <div class="field">
                <span class="field-label">学科</span>
                <a-select v-model:value="testConfig.subject" :options="subjectOptions" />
              </div>
              <div class="field">
                <span class="field-label">年级</span>
                <a-select v-model:value="testConfig.grade" :options="gradeOptions" />
              </div>
              <div class="field">
                <span class="field-label">试卷份数</span>
                <a-input-number v-model:value="paperCount" disabled />
                <small v-if="showRoundedBookHint" class="field-hint">
                  已选 {{ enabledBookCount }} 本，简易版按 {{ roundedBookCount }} 本计算
                </small>
              </div>
              <div class="field">
                <span class="field-label">每份题数</span>
                <a-input-number v-model:value="testConfig.questionsPerPaper" :min="19" :max="21" />
              </div>
              <div class="field">
                <span class="field-label">卷型规则</span>
                <a-select v-model:value="testConfig.regionRule" :options="regionRuleOptions" />
              </div>
              <div class="field">
                <span class="field-label">难度策略</span>
                <a-select v-model:value="testConfig.difficulty" :options="difficultyOptions" />
              </div>
            </div>

            <div class="book-range">
              <div class="section-label">教材范围</div>
              <div class="book-list">
                <label
                  v-for="book in testBooks"
                  :key="book.key"
                  class="book-check"
                  :class="{ disabled: book.disabled }"
                >
                  <a-checkbox v-model:checked="book.checked" :disabled="book.disabled" @change="resetPreview" />
                  <span>{{ book.name }}</span>
                  <small>{{ book.desc }}</small>
                </label>
              </div>
            </div>

            <div class="switch-row">
              <span>排除学生已经练习过的题目</span>
              <a-switch v-model:checked="testConfig.excludePracticed" />
            </div>

            <div class="action-row">
              <a-button @click="runPreview">覆盖预检</a-button>
              <a-button type="primary" :disabled="!previewReady || !canGenerate" @click="generateTest">
                生成掌握测试
              </a-button>
            </div>
          </a-card>

          <a-card title="生成规则" :bordered="false" size="small">
            <ul class="rule-list">
              <li>{{ modeRuleText }}</li>
              <li>每套试卷固定 {{ testConfig.questionsPerPaper }} 题，整轮共 {{ totalSlots }} 个题位。</li>
              <li>当某个出卷单元的叶子知识点超过题位时，只合并存在综合候选题的高关联知识点。</li>
              <li>每个测试单元至少覆盖一道题，剩余题位分配给高重要性单元。</li>
              <li>竞赛知识点默认不参与掌握测试。</li>
            </ul>
          </a-card>
        </div>

        <div class="preview-panel">
          <a-card title="覆盖预检" :bordered="false" size="small">
            <div class="summary-grid">
              <div class="summary-item">
                <strong>{{ enabledBookCount }}</strong>
                <span>教材</span>
              </div>
              <div class="summary-item">
                <strong>{{ paperCount }}</strong>
                <span>试卷</span>
              </div>
              <div class="summary-item">
                <strong>{{ totalSlots }}</strong>
                <span>总题位</span>
              </div>
              <div class="summary-item">
                <strong>{{ totalLeafCount }}</strong>
                <span>原始小知识点</span>
              </div>
              <div class="summary-item">
                <strong>{{ totalUncovered }}</strong>
                <span>未覆盖</span>
              </div>
            </div>

            <a-table
              class="coverage-table"
              :columns="coverageColumns"
              :data-source="paperUnits"
              :pagination="false"
              row-key="key"
              size="small"
            >
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'books'">
                  <a-space wrap>
                    <a-tag v-for="book in record.books" :key="book.key">{{ book.book }}</a-tag>
                    <a-tag v-if="record.isPadded" color="orange">自动补位</a-tag>
                  </a-space>
                </template>
                <template v-if="column.key === 'status'">
                  <a-tag :color="record.uncovered === 0 ? 'green' : 'orange'">{{ record.status }}</a-tag>
                </template>
              </template>
            </a-table>

            <a-collapse class="merge-preview" ghost>
              <a-collapse-panel key="merge" header="查看合并测试单元">
                <div class="merge-list">
                  <div v-for="item in filteredMergePreview" :key="`${item.book}-${item.name}`" class="merge-item">
                    <div>
                      <strong>{{ item.book }}</strong>
                      <span>{{ item.name }}</span>
                    </div>
                    <div class="merge-meta">
                      <a-tag color="blue">关联度 {{ item.score }}</a-tag>
                      <a-tag>综合候选题 {{ item.candidates }}</a-tag>
                      <span>{{ item.reason }}</span>
                    </div>
                  </div>
                </div>
              </a-collapse-panel>
            </a-collapse>
          </a-card>

          <a-card title="生成结果" :bordered="false" size="small">
            <template v-if="generated">
              <div class="generated-list">
                <div v-for="paper in generatedPapers" :key="paper.key" class="generated-item">
                  <div>
                    <strong>{{ paper.title }}</strong>
                    <p>{{ paper.desc }}</p>
                  </div>
                  <a-tag color="purple">AI练习题</a-tag>
                </div>
              </div>
            </template>
            <a-empty v-else description="完成覆盖预检后生成测试任务" />
          </a-card>
        </div>
      </section>

      <section v-else class="coming-soon">
        <a-card :bordered="false">
          <template #title>{{ currentModeLabel }}</template>
          <div class="feature-grid">
            <div v-for="item in placeholderCards" :key="item.title" class="feature-card">
              <h3>{{ item.title }}</h3>
              <p>{{ item.desc }}</p>
            </div>
          </div>
          <a-alert
            type="info"
            show-icon
            message="下一阶段接入"
            description="当前先完成掌握测试的前端结构和预检流程，随后再接入补差、培优和学习报告的生成接口。"
          />
        </a-card>
      </section>
    </a-card>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'

type ModeKey = 'test' | 'remedial' | 'advanced' | 'report'
type TestMode = 'one-book' | 'two-books'

type TestBook = {
  key: string
  name: string
  desc: string
  checked: boolean
  disabled?: boolean
}

type CoverageRow = {
  key: string
  book: string
  leafCount: number
  unitCount: number
  mergeGroups: number
  uncovered: number
  available: number
  status: string
}

type PaperUnit = {
  key: string
  title: string
  books: CoverageRow[]
  isPadded?: boolean
  leafCount: number
  unitCount: number
  mergeGroups: number
  uncovered: number
  available: number
  status: string
}

const activeMode = ref<ModeKey>('test')
const previewReady = ref(false)
const generated = ref(false)

const modeOptions = [
  { label: '掌握测试', value: 'test' },
  { label: '补差训练', value: 'remedial' },
  { label: '培优训练', value: 'advanced' },
  { label: '学习报告', value: 'report' },
]

const testModeOptions = [
  { label: '完整版', value: 'one-book' },
  { label: '简易版', value: 'two-books' },
]

const subjectOptions = [{ label: '数学', value: '数学' }]
const gradeOptions = [
  { label: '高一', value: '高一' },
  { label: '高二', value: '高二' },
  { label: '高三', value: '高三' },
]
const regionRuleOptions = [
  { label: '普通卷 19题', value: 'normal' },
  { label: '天津卷 20题', value: 'tianjin' },
  { label: '北京/上海卷 21题', value: 'beijing-shanghai' },
]
const difficultyOptions = [
  { label: '标准渐进', value: 'progressive' },
  { label: '基础诊断', value: 'basic' },
  { label: '偏难诊断', value: 'hard' },
]

const testConfig = reactive({
  testMode: 'one-book' as TestMode,
  subject: '数学',
  grade: '高三',
  questionsPerPaper: 19,
  regionRule: 'normal',
  difficulty: 'progressive',
  excludePracticed: true,
})

const testBooks = reactive<TestBook[]>([
  { key: 'bx1', name: '必修一', desc: '参与测试', checked: true },
  { key: 'bx2', name: '必修二', desc: '参与测试', checked: true },
  { key: 'xx1', name: '选修一', desc: '参与测试', checked: true },
  { key: 'xx2', name: '选修二', desc: '参与测试', checked: true },
  { key: 'xx3', name: '选修三', desc: '参与测试', checked: true },
  { key: 'extra', name: '补充知识点', desc: '参与测试', checked: true },
  { key: 'contest', name: '竞赛知识点', desc: '不参与', checked: false, disabled: true },
])

const coverageRows = ref<CoverageRow[]>([
  { key: 'bx1', book: '必修一', leafCount: 24, unitCount: 19, mergeGroups: 5, uncovered: 0, available: 832, status: '可以生成' },
  { key: 'bx2', book: '必修二', leafCount: 18, unitCount: 18, mergeGroups: 0, uncovered: 0, available: 716, status: '可以生成' },
  { key: 'xx1', book: '选修一', leafCount: 21, unitCount: 19, mergeGroups: 2, uncovered: 0, available: 604, status: '可以生成' },
  { key: 'xx2', book: '选修二', leafCount: 17, unitCount: 17, mergeGroups: 0, uncovered: 0, available: 529, status: '可以生成' },
  { key: 'xx3', book: '选修三', leafCount: 16, unitCount: 16, mergeGroups: 0, uncovered: 0, available: 488, status: '可以生成' },
  { key: 'extra', book: '补充知识点', leafCount: 19, unitCount: 19, mergeGroups: 0, uncovered: 0, available: 342, status: '可以生成' },
])

const coverageColumns = [
  { title: '试卷', dataIndex: 'title', key: 'title', width: 150 },
  { title: '包含教材', dataIndex: 'books', key: 'books', width: 210 },
  { title: '原始小知识点', dataIndex: 'leafCount', key: 'leafCount', width: 120 },
  { title: '测试单元', dataIndex: 'unitCount', key: 'unitCount', width: 100 },
  { title: '合并组', dataIndex: 'mergeGroups', key: 'mergeGroups', width: 80 },
  { title: '未覆盖', dataIndex: 'uncovered', key: 'uncovered', width: 80 },
  { title: '可用未练习题', dataIndex: 'available', key: 'available', width: 120 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 100 },
]

const mergePreview = [
  { book: '必修一', name: '集合的表示 + 集合间的关系', score: '0.84', candidates: 16, reason: '同节高关联，存在综合候选题' },
  { book: '必修一', name: '函数单调性判断 + 单调性应用', score: '0.91', candidates: 28, reason: '高关联且常在综合题中共同出现' },
  { book: '选修一', name: '空间向量数量积 + 夹角问题', score: '0.88', candidates: 21, reason: '同章连续知识点，综合覆盖稳定' },
]

const placeholderCards = [
  { title: '参数配置', desc: '按练习周期、每日练习时间、题型范围和份数生成训练任务。' },
  { title: '候选题过滤', desc: '结合错题知识点、已练习题、题型和难度筛选候选题。' },
  { title: '归档到AI练习', desc: '每次生成的练习题会自动放入同一个AI练习题组。' },
]

const enabledBookMetas = computed(() => testBooks.filter((item) => item.checked && !item.disabled))
const enabledBooks = computed(() =>
  coverageRows.value.filter((row) => enabledBookMetas.value.some((book) => book.key === row.key))
)
const enabledBookCount = computed(() => enabledBooks.value.length)

const paperUnits = computed<PaperUnit[]>(() => {
  const rows = enabledBooks.value
  const groupSize = testConfig.testMode === 'two-books' ? 2 : 1
  const units: PaperUnit[] = []

  for (let start = 0; start < rows.length; start += groupSize) {
    const books = rows.slice(start, start + groupSize)
    const isPadded = testConfig.testMode === 'two-books' && books.length === 1
    const title = testConfig.testMode === 'two-books'
      ? `${books.map((book) => book.book).join(' + ')}${isPadded ? ' + 自动补位' : ''} 简版测试`
      : `${books[0]?.book || ''} 掌握测试`

    units.push({
      key: books.map((book) => book.key).join('-'),
      title,
      books,
      isPadded,
      leafCount: books.reduce((sum, book) => sum + book.leafCount, 0),
      unitCount: Math.min(
        testConfig.questionsPerPaper,
        books.reduce((sum, book) => sum + book.unitCount, 0)
      ),
      mergeGroups: books.reduce((sum, book) => sum + book.mergeGroups, 0),
      uncovered: books.reduce((sum, book) => sum + book.uncovered, 0),
      available: books.reduce((sum, book) => sum + book.available, 0),
      status: books.some((book) => book.uncovered > 0) ? '需处理' : '可以生成',
    })
  }

  return units
})

const roundedBookCount = computed(() => {
  if (testConfig.testMode !== 'two-books') return enabledBookCount.value
  return enabledBookCount.value % 2 === 0 ? enabledBookCount.value : enabledBookCount.value + 1
})
const showRoundedBookHint = computed(() => testConfig.testMode === 'two-books' && enabledBookCount.value % 2 === 1)
const paperCount = computed(() =>
  testConfig.testMode === 'two-books'
    ? Math.ceil(roundedBookCount.value / 2)
    : enabledBookCount.value
)
const totalSlots = computed(() => paperCount.value * testConfig.questionsPerPaper)
const totalLeafCount = computed(() => paperUnits.value.reduce((sum, row) => sum + row.leafCount, 0))
const totalUncovered = computed(() => paperUnits.value.reduce((sum, row) => sum + row.uncovered, 0))
const canGenerate = computed(() => paperCount.value > 0 && totalUncovered.value === 0)
const currentModeLabel = computed(() => modeOptions.find((item) => item.value === activeMode.value)?.label || '')
const modeRuleText = computed(() =>
  testConfig.testMode === 'two-books'
    ? '简易版：两本教材合并生成一套测试；如果选择奇数本教材，自动补位后按偶数本计算。'
    : '完整版：每本教材单独生成一套掌握测试。'
)
const filteredMergePreview = computed(() => {
  const names = new Set(enabledBooks.value.map((book) => book.book))
  return mergePreview.filter((item) => names.has(item.book))
})

const generatedPapers = computed(() =>
  paperUnits.value.map((unit, index) => ({
    key: unit.key,
    title: `${unit.title} 第${index + 1}套`,
    desc: `${testConfig.subject} | ${testConfig.grade} | ${testConfig.questionsPerPaper}题 | 自动归档到AI练习题`,
  }))
)

function resetPreview() {
  previewReady.value = false
  generated.value = false
}

function runPreview() {
  previewReady.value = true
  generated.value = false
  message.success('覆盖预检完成，可以生成掌握测试')
}

function generateTest() {
  if (!previewReady.value) {
    message.warning('请先完成覆盖预检')
    return
  }
  if (!canGenerate.value) {
    message.warning('当前仍有未覆盖知识点，暂不能生成')
    return
  }
  generated.value = true
  message.success('已生成掌握测试预览，后续将接入后端创建AI练习题组')
}
</script>

<style scoped>
.planner-page {
  min-height: 100%;
}

.planner-shell {
  min-height: calc(100vh - 120px);
}

.planner-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.mode-bar {
  margin-bottom: 16px;
}

.workspace {
  display: grid;
  grid-template-columns: minmax(320px, 420px) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.config-panel,
.preview-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-wide {
  grid-column: 1 / -1;
}

.field-label,
.section-label {
  color: #4b5563;
  font-size: 13px;
}

.field-hint {
  color: #f59e0b;
  font-size: 12px;
  line-height: 1.4;
}

.field :deep(.ant-select),
.field :deep(.ant-input-number) {
  width: 100%;
}

.book-range {
  margin-top: 16px;
}

.book-list {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-top: 8px;
}

.book-check {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 8px 10px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
}

.book-check small {
  margin-left: auto;
  color: #6b7280;
}

.book-check.disabled {
  color: #9ca3af;
  background: #f9fafb;
}

.switch-row,
.action-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 16px;
}

.action-row {
  justify-content: flex-end;
}

.rule-list {
  margin: 0;
  padding-left: 18px;
  color: #374151;
  line-height: 1.8;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(90px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.summary-item {
  padding: 10px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fafafa;
}

.summary-item strong {
  display: block;
  color: #111827;
  font-size: 22px;
  line-height: 1.1;
}

.summary-item span {
  color: #6b7280;
  font-size: 12px;
}

.coverage-table {
  margin-top: 8px;
}

.merge-preview {
  margin-top: 12px;
  border-top: 1px solid #f0f0f0;
}

.merge-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.merge-item {
  padding: 10px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
}

.merge-item strong {
  margin-right: 8px;
}

.merge-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  color: #6b7280;
}

.generated-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.generated-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
}

.generated-item p {
  margin: 4px 0 0;
  color: #6b7280;
  font-size: 13px;
}

.coming-soon {
  max-width: 980px;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.feature-card {
  padding: 14px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  background: #fff;
}

.feature-card h3 {
  margin: 0 0 8px;
  font-size: 15px;
}

.feature-card p {
  margin: 0;
  color: #6b7280;
  line-height: 1.6;
}

@media (max-width: 1180px) {
  .workspace {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 760px) {
  .form-grid,
  .book-list,
  .summary-grid,
  .generated-list,
  .feature-grid {
    grid-template-columns: 1fr;
  }
}
</style>
