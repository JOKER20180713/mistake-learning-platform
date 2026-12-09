<template>
  <a-card :bordered="false">
    <template #title>AI学习规划</template>

    <div class="grid">
      <!-- 左侧：参数设置 -->
      <a-card title="参数设置" :bordered="false">
        <div class="form-col">
          <div class="row">
            <div class="label">起始日期</div>
            <a-date-picker v-model:value="startDate" class="planner-ctl" />
          </div>

          <div class="row">
            <div class="label">结束日期</div>
            <a-date-picker v-model:value="endDate" class="planner-ctl" />
          </div>

          <div class="row">
            <div class="label">每天学习分钟</div>
            <a-input-number v-model:value="dailyMinutes" :min="30" :max="300" :step="10" class="planner-ctl" />
          </div>

          <!-- 1) 学科 & 学期 两个按钮 -->
          <div class="row row--seg">
            <div class="label">学科</div>
            <div class="planner-seg">
              <a-segmented v-model:value="subjectKey" :options="subjectOptions" />
            </div>
          </div>
          <div class="row row--seg mt8">
            <div class="label">学期</div>
            <div class="planner-seg">
              <a-segmented v-model:value="termKey" :options="termOptions" />
            </div>
          </div>

          <!-- 2) 章节/小节选择（支持多选） -->
          <div class="row mt16 row--cascader">
            <div class="label">章节/小节</div>
            <a-cascader
              v-model:value="chapterSelection"
              :options="cascaderOptions"
              :field-names="fieldNames"
              :multiple="true"
              :show-search="{ filter: cascaderFilter }"
              placeholder="选择章节或小节，可多选"
              class="planner-cascader"
              @change="onChapterChange"
            />
          </div>
          <div class="picked">
            <span class="sub-label">已选：</span>
            <template v-if="pickedChapters.length">
              <a-tag
                v-for="(it, idx) in pickedChapters"
                :key="it.key"
                closable
                @close="removePicked(it)"
              >
                {{ it.labelPath }}
              </a-tag>
            </template>
            <a-typography-text v-else type="secondary">暂无</a-typography-text>
          </div>

          <!-- 模式选择 -->
          <div class="row row--seg mt12">
            <div class="label">学习模式</div>
            <div class="planner-seg">
              <a-segmented v-model:value="modeKey" :options="modeOptions" />
            </div>
          </div>

          <!-- 根据模式 & 学科 & 学期 自动推荐 -->
          <a-alert type="info" show-icon class="mt8" :message="recommendTitle" />
          <div class="recommend mt8">
            <a-space wrap>
              <template v-if="recommendChapters.length">
                <a-tag
                  v-for="rec in recommendChapters"
                  :key="rec.key"
                  @click="addPicked(rec)"
                  style="cursor:pointer"
                >
                  + {{ rec.labelPath }}
                </a-tag>
              </template>
              <a-typography-text v-else type="secondary">暂无推荐</a-typography-text>
            </a-space>
            <div class="mt8">
              <a-button type="link" @click="addAllRecommend" :disabled="!recommendChapters.length">一键加入推荐</a-button>
              <a-divider type="vertical" />
              <a-button type="link" danger @click="clearPicked" :disabled="!pickedChapters.length">清空已选</a-button>
            </div>
          </div>

          <!-- 底部动作 -->
          <div class="row mt16">
            <a-space>
              <a-button type="primary" @click="genLocal">本地生成</a-button>
              <a-button :loading="remoteLoading" @click="genRemote">向后端请求AI规划</a-button>
              <a-button @click="exportCSV">导出CSV</a-button>
            </a-space>
          </div>
        </div>
      </a-card>

      <!-- 右侧：学习计划预览 -->
      <a-card title="学习计划预览" :bordered="false">
        <a-table
          :dataSource="preview"
          :pagination="{ pageSize: 12 }"
          rowKey="key"
          :locale="{ emptyText: 'No data' }"
        >
          <a-table-column title="日期" dataIndex="date" width="120" />
          <a-table-column title="科目" dataIndex="subject" width="100" />
          <a-table-column title="任务类型" dataIndex="type" width="120" />
          <a-table-column title="主题/知识点" dataIndex="topic" />
          <a-table-column title="时长(分钟)" dataIndex="minutes" width="120" />
        </a-table>
      </a-card>
    </div>
  </a-card>
</template>

<script setup lang="ts">
import dayjs from 'dayjs'
import { h, ref, computed, watch } from 'vue'
import { message, notification, Button } from 'ant-design-vue'
import { getAiPlan, type AiPlanErrorKind } from '@/api'
import { useSession } from '@/stores/session'

const session = useSession()
const remoteLoading = ref(false)
const AI_PLAN_NOTIF_KEY = 'ai-plan-error'

function describeAiPlanFailure(kind: AiPlanErrorKind | undefined): { title: string; desc: string } {
  if (kind === 'timeout') {
    return {
      title: '请求超时',
      desc: '请求在规定时间内未完成，请稍后再试或检查网络。',
    }
  }
  if (kind === 'network') {
    return {
      title: '网络异常',
      desc: '无法连接到服务器，请确认后端已启动且本机网络正常。',
    }
  }
  return { title: 'AI 规划失败', desc: '' }
}

function notifyAiPlanFailure(
  kind: AiPlanErrorKind | undefined,
  detail: string,
  onRetry: () => void
) {
  const { title, desc } = describeAiPlanFailure(kind)
  const description = kind === 'timeout' || kind === 'network' ? desc : detail || '请求失败'
  notification.error({
    key: AI_PLAN_NOTIF_KEY,
    message: title,
    description,
    duration: 0,
    btn: () =>
      h(
        Button,
        {
          type: 'primary',
          size: 'small',
          onClick: () => {
            notification.close(AI_PLAN_NOTIF_KEY)
            onRetry()
          },
        },
        { default: () => '重试' }
      ),
  })
}

/** ---------- 基础状态 ---------- */
const startDate     = ref(dayjs().startOf('week').add(1,'day'))
const endDate       = ref(dayjs().add(28,'day'))
const dailyMinutes  = ref<number>(90)

const subjectOptions = ['语文','数学','英语','物理','化学','生物'].map(s => ({ label: s, value: s }))
const termOptions    = ['高一上','高一下','高二上','高二下','高三上','高三下'].map(t => ({ label: t, value: t }))
const subjectKey     = ref('数学')
const termKey        = ref('高一下')

/** ---------- 章节树（示例数据，后端打通后替换） ---------- */
type Node = { label:string; value:string; children?: Node[] }
type LeafPicked = { key:string; labelPath:string; valuePath:string[] }

const fieldNames = { label:'label', value:'value', children:'children' }

const chapterTrees: Record<string, Node[]> = {
  数学: [
    { label:'必修一', value:'sx-bx1', children:[
      { label:'集合与命题', value:'sx-bx1-1', children:[
        { label:'集合的概念', value:'sx-bx1-1-1' },
        { label:'命题与关系', value:'sx-bx1-1-2' },
      ]},
      { label:'函数概念与表示', value:'sx-bx1-2', children:[
        { label:'函数与映射', value:'sx-bx1-2-1' },
        { label:'函数表示法', value:'sx-bx1-2-2' },
      ]},
    ]},
    { label:'必修二', value:'sx-bx2', children:[
      { label:'一元二次函数', value:'sx-bx2-1', children:[
        { label:'二次函数图像与性质', value:'sx-bx2-1-1' },
        { label:'配方法与求根', value:'sx-bx2-1-2' },
      ]},
      { label:'一元二次方程/不等式', value:'sx-bx2-2', children:[
        { label:'根与系数关系', value:'sx-bx2-2-1' },
        { label:'解不等式', value:'sx-bx2-2-2' },
      ]},
    ]},
  ],
  物理: [
    { label:'必修一', value:'wl-bx1', children:[
      { label:'直线运动', value:'wl-bx1-1' },
      { label:'力与运动', value:'wl-bx1-2' },
    ]},
  ],
  化学: [
    { label:'必修一', value:'hx-bx1', children:[
      { label:'化学计量', value:'hx-bx1-1' },
      { label:'离子反应', value:'hx-bx1-2' },
    ]},
  ],
  生物: [
    { label:'必修一', value:'sw-bx1', children:[
      { label:'分子与细胞', value:'sw-bx1-1' },
      { label:'代谢与酶', value:'sw-bx1-2' },
    ]},
  ],
  语文: [
    { label:'必修上', value:'yw-bxs', children:[
      { label:'文言文', value:'yw-bxs-1' },
      { label:'现代文阅读', value:'yw-bxs-2' },
    ]},
  ],
  英语: [
    { label:'必修上', value:'yy-bxs', children:[
      { label:'语法-时态', value:'yy-bxs-1' },
      { label:'完形阅读', value:'yy-bxs-2' },
    ]},
  ],
}

/** ---------- Cascader ---------- */
const cascaderOptions = computed<Node[]>(() => chapterTrees[subjectKey.value] || [])
const chapterSelection = ref<string[][]>([]) // 选中的 valuePath 列表
const pickedChapters   = ref<LeafPicked[]>([])

function labelPathOf(path: string[]): string {
  // 将 valuePath 转 labelPath
  const m: Record<string, string> = {}
  const stack: Node[] = (chapterTrees[subjectKey.value] || [])
  const dfs = (nodes: Node[]) => {
    for (const n of nodes) {
      m[n.value] = n.label
      if (n.children) dfs(n.children)
    }
  }
  dfs(stack)
  return path.map(v => m[v] || v).join(' / ')
}

function onChapterChange(paths: string[][]) {
  // 同步到 pickedChapters（去重）
  const set = new Set(pickedChapters.value.map(x => x.valuePath.join('>')))
  for (const p of paths) {
    const key = p.join('>')
    if (!set.has(key)) {
      pickedChapters.value.push({ key, valuePath: p, labelPath: labelPathOf(p) })
      set.add(key)
    }
  }
}

function removePicked(item: LeafPicked) {
  pickedChapters.value = pickedChapters.value.filter(x => x.key !== item.key)
  // 同步到 cascader v-model
  chapterSelection.value = chapterSelection.value.filter(p => p.join('>') !== item.valuePath.join('>'))
}

function addPicked(rec: LeafPicked) {
  // 防止重复
  const key = rec.key
  if (!pickedChapters.value.some(x => x.key === key)) {
    pickedChapters.value.push(rec)
    chapterSelection.value.push(rec.valuePath.slice())
  }
}

function addAllRecommend() {
  recommendChapters.value.forEach(addPicked)
}

function clearPicked() {
  pickedChapters.value = []
  chapterSelection.value = []
}

function cascaderFilter(input: string, path: any[]) {
  const s = input.toLowerCase()
  return path.some((n: any) => String(n.label).toLowerCase().includes(s))
}

/** ---------- 模式选择 & 推荐 ---------- */
const modeOptions = [
  { label: '基础夯实（弱项修补）', value: 'basic' },
  { label: '拔高培优（重难点突破）', value: 'advanced' },
]
const modeKey = ref<'basic'|'advanced'>('basic')

const recommendTitle = computed(() => {
  return (modeKey.value === 'basic' ? '系统推荐（薄弱点夯实）' : '系统推荐（重难点拔高）')
      + ' —— ' + subjectKey.value + ' · ' + termKey.value
})

/** 根据学科 + 学期 + 模式 返回推荐章节（示例逻辑） */
function pickRecommend(subject: string, term: string, mode: 'basic'|'advanced'): LeafPicked[] {
  const tree = chapterTrees[subject] || []
  const flatten: { path:string[] }[] = []

  const walk = (nodes: Node[], acc: string[]) => {
    for (const n of nodes) {
      const np = [...acc, n.value]
      if (n.children && n.children.length) walk(n.children, np)
      else flatten.push({ path: np })
    }
  }
  walk(tree, [])

  // 简单示例：basic 取每册的第1个叶子；advanced 取每册的最后一个叶子
  const buckets: Record<string, string[][]> = {}
  for (const leaf of flatten) {
    const book = leaf.path[0] // 每册（如 必修一）
    buckets[book] ||= []
    buckets[book].push(leaf.path)
  }

  const result: LeafPicked[] = []
  Object.keys(buckets).forEach(book => {
    const paths = buckets[book]
    const chosen = mode === 'basic' ? paths[0] : paths[paths.length - 1]
    if (chosen) {
      const key = chosen.join('>')
      result.push({
        key,
        valuePath: chosen,
        labelPath: labelPathOf(chosen),
      })
    }
  })

  // 模拟根据学期略微筛选（比如“高一下”优先必修二）
  if (term.includes('下')) {
    return result.reverse()
  }
  return result
}

const recommendChapters = computed<LeafPicked[]>(() =>
  pickRecommend(subjectKey.value, termKey.value, modeKey.value)
)

/** 当学科/学期/模式变更时，保留用户已选，但不自动覆盖。需要用户点击“+标签”添加 */
watch([subjectKey, termKey], () => {
  // 更换学科时清空现有选择（避免跨学科值不兼容，也可以选择不清空）
  pickedChapters.value = []
  chapterSelection.value = []
})

/** ---------- 计划预览（示例生成） ---------- */
type PlanRow = { key:string; date:string; subject:string; type:string; topic:string; minutes:number }
const preview = ref<PlanRow[]>([])

function genLocal() {
  if (!pickedChapters.value.length) {
    message.warning('请先选择章节/小节（可一键加入系统推荐）')
    return
  }
  const days = endDate.value.diff(startDate.value, 'day') + 1
  const items: PlanRow[] = []
  let i = 0
  let d = startDate.value.startOf('day')
  while (d.isBefore(endDate.value) || d.isSame(endDate.value, 'day')) {
    const pick = pickedChapters.value[i % pickedChapters.value.length]
    items.push({
      key: d.format('YYYYMMDD') + '-' + i,
      date: d.format('YYYY-MM-DD'),
      subject: subjectKey.value,
      type: modeKey.value === 'basic' ? '基础夯实' : '拔高培优',
      topic: pick.labelPath,
      minutes: dailyMinutes.value,
    })
    d = d.add(1,'day'); i++
    if (items.length >= days) break
  }
  preview.value = items
  message.success('已本地生成预览')
}

async function genRemote() {
  if (!pickedChapters.value.length) {
    message.warning('请先选择章节/小节（可一键加入系统推荐）')
    return
  }
  remoteLoading.value = true
  const closeLoading = message.loading('正在向后端请求 AI 规划…', 0)
  try {
    const res = await getAiPlan(session.studentId, {
      start_date: startDate.value.format('YYYY-MM-DD'),
      end_date: endDate.value.format('YYYY-MM-DD'),
      daily_minutes: dailyMinutes.value,
      subject: subjectKey.value,
      term: termKey.value,
      mode: modeKey.value,
      chapters: pickedChapters.value.map((c) => ({
        label_path: c.labelPath,
        value_path: c.valuePath,
      })),
    })
    if (res.ok && res.data?.length) {
      preview.value = res.data.map((row, idx) => ({
        key: row.key ?? `remote-${idx}-${row.date}`,
        date: row.date,
        subject: row.subject,
        type: row.type,
        topic: row.topic,
        minutes: row.minutes,
      }))
      message.success('AI 规划已生成')
      return
    }
    notifyAiPlanFailure(res.errorKind, res.error || '请求失败', () => void genRemote())
  } finally {
    closeLoading()
    remoteLoading.value = false
  }
}

function exportCSV() {
  if (!preview.value.length) { message.warning('没有可导出的数据'); return }
  const header = ['日期','科目','任务类型','主题/知识点','时长(分钟)']
  const lines = [header.join(',')]
  preview.value.forEach(r => {
    lines.push([r.date, r.subject, r.type, `"${r.topic}"`, r.minutes].join(','))
  })
  const blob = new Blob([lines.join('\n')], { type:'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = '学习计划.csv'
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<style scoped>
.grid{
  display:grid;
  grid-template-columns: minmax(0, min(520px, 100%)) minmax(0, 1fr);
  gap:16px;
}
.form-col{ max-width: 560px; }
.planner-ctl{ width: 240px; max-width: 100%; }
.planner-cascader{ width: 520px; max-width: 100%; }
.planner-seg{
  min-width: 0;
  flex: 1;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
.row{ display:flex; align-items:center; gap:12px; margin-top:8px; }
.row .label{ width:88px; flex-shrink:0; text-align:right; color:#666; }
.row--seg{ align-items:flex-start; }
.row--cascader{ align-items:flex-start; }
.mt8{ margin-top: 8px; }
.mt12{ margin-top: 12px; }
.mt16{ margin-top: 16px; }
.picked{ margin-top:8px; }
.sub-label{ color:#666; margin-right:8px; }
.recommend{ background:#fafafa; border:1px dashed #eee; padding:8px 12px; border-radius:6px; }
@media (max-width: 767.98px){
  .grid{ grid-template-columns: 1fr; }
  .form-col{ max-width: none; }
  .row{ flex-wrap: wrap; }
  .row .label{
    width: 100%;
    text-align: left;
    margin-bottom: 2px;
  }
  .row--seg .planner-seg{ width: 100%; }
  .planner-ctl,
  .planner-cascader{ width: 100% !important; }
}
</style>
