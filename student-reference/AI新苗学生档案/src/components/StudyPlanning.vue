<template>
  <section class="study-planning">
    <a-spin :spinning="loading">
      <div class="period-toolbar">
        <div class="period-tabs">
          <button v-for="item in periodOptions" :key="item.value" :class="{ active: period === item.value }" @click="changePeriod(item.value)">
            {{ item.label }}
          </button>
        </div>
        <div class="period-nav">
          <a-button aria-label="上一周期" @click="movePeriod(-1)">‹</a-button>
          <a-date-picker v-if="period === 'today'" v-model:value="anchorDate" :allow-clear="false" @change="load" />
          <a-week-picker v-else-if="period === 'week'" v-model:value="anchorDate" :allow-clear="false" format="YYYY年 第w周" placeholder="选择周" @change="load" />
          <a-month-picker v-else v-model:value="anchorDate" :allow-clear="false" placeholder="选择月份" @change="load" />
          <strong>{{ rangeLabel }}</strong>
          <a-button aria-label="下一周期" @click="movePeriod(1)">›</a-button>
          <a-button v-if="!isCurrentPeriod" type="link" @click="backToCurrent">回到当前</a-button>
        </div>
      </div>

      <div class="metric-grid">
        <div class="metric-card primary"><span>练习题数</span><strong>{{ current.total_questions || 0 }}</strong><small>共 {{ current.session_count || 0 }} 次练习</small></div>
        <div class="metric-card"><span>答对题数</span><strong>{{ current.correct_questions || 0 }}</strong><small>答错 {{ current.wrong_questions || 0 }} 题</small></div>
        <div class="metric-card"><span>正确率</span><strong>{{ percent(current.accuracy_rate) }}</strong><small>按已作答题目计算</small></div>
        <div class="metric-card"><span>学习时长</span><strong>{{ current.duration_minutes || 0 }}<em>分钟</em></strong><small>{{ period === 'today' ? '今日投入' : `学习 ${current.study_days || 0} 天` }}</small></div>
      </div>

      <div class="planning-grid">
        <a-card :bordered="false" class="content-card trend-card">
          <template #title>{{ period === 'today' ? `${shortDate(data.anchor_date)} 练习明细` : `${periodLabel}学习趋势` }}</template>
          <template #extra><span v-if="period === 'today' && todaySessions.length" class="record-count">{{ todaySessions.length }} 次练习</span></template>
          <div class="trend-card-content">
            <template v-if="period === 'today'">
              <div v-if="todaySessions.length" class="session-list">
                <div v-for="item in todaySessions" :key="item.id" class="session-row">
                  <div class="source-icon">{{ sourceIcon(item.source_type) }}</div>
                  <div class="session-main">
                    <strong>{{ item.source_name }}</strong>
                    <span><b>{{ sourceLabel(item.source_type) }}</b>{{ timeText(item.practiced_at) }}</span>
                  </div>
                  <div class="session-score"><strong>{{ percent(item.accuracy_rate) }}</strong><span>答对 {{ item.correct_questions }}/{{ item.total_questions }}</span></div>
                  <a-button v-if="item.entry_method === 'manual'" type="text" danger @click="removeSession(item.id)">删除</a-button>
                </div>
              </div>
              <a-empty v-else description="这一天还没有练习记录，完成系统练习或手动录入后会显示在这里" />
            </template>
            <template v-else>
              <div v-if="period === 'week'" class="week-trend-grid">
                <div v-for="item in weekTrendRows" :key="item.date" class="week-day-card" :class="{ empty: !item.total_questions, today: item.date === data.anchor_date }">
                  <div class="week-day-head"><strong>{{ weekdayText(item.date) }}</strong><span>{{ shortDate(item.date) }}</span></div>
                  <div class="week-day-total"><b>{{ item.total_questions }}</b><span>题</span></div>
                  <div class="week-day-meta"><span>{{ item.session_count }} 次练习</span><em>{{ item.total_questions ? percent(item.accuracy_rate) : '--' }}</em></div>
                  <div class="accuracy-track"><i :style="{ width: item.total_questions ? percent(item.accuracy_rate) : '0%' }"></i></div>
                </div>
              </div>
              <div v-else-if="monthlyTrendRows.length" class="trend-list month-trend-list">
                <div v-for="item in monthlyTrendRows" :key="item.month" class="trend-row month-trend-row" :class="{ selected: item.month === selectedMonthKey, empty: !item.total_questions }">
                  <span>{{ monthText(item.month) }}</span>
                  <div class="bar-track"><i :style="{ width: barWidth(item.total_questions) }"></i></div>
                  <strong>{{ item.total_questions }}题</strong>
                  <span class="month-sessions">{{ item.session_count }}次</span>
                  <em>{{ item.total_questions ? percent(item.accuracy_rate) : '--' }}</em>
                </div>
              </div>
              <a-empty v-else description="当前周期暂无练习数据" />
            </template>
          </div>
        </a-card>

        <a-card :bordered="false" class="content-card plan-card">
          <template #title>{{ planCardTitle }}</template>
          <template #extra><a-tag v-if="plan" :color="isTeacherPlan ? 'geekblue' : 'blue'">{{ isTeacherPlan ? '教师发布' : '自主创建' }}</a-tag></template>
          <div class="plan-card-content">
            <div v-if="plan" class="active-plan">
              <div class="plan-summary"><div><strong>{{ plan.title }}</strong><span>{{ plan.start_date }} 至 {{ plan.end_date }}</span></div><b>{{ percent(plan.completion_rate) }}</b></div>
              <div class="plan-progress"><i :style="{ width: percent(plan.completion_rate) }"></i></div>
              <div class="task-list">
                <div v-for="task in plan.tasks" :key="task.id" class="task-row" :class="[task.status, { today: isToday(task.scheduled_date) }]">
                  <div class="task-date"><strong>{{ dayText(task.scheduled_date) }}</strong><span>{{ shortDate(task.scheduled_date) }}</span></div>
                  <div class="task-main"><strong>{{ task.title }}</strong><span>{{ task.target_questions }}题 · 约{{ task.estimated_minutes }}分钟</span><small v-if="task.recommendation_reason">{{ task.recommendation_reason }}</small></div>
                  <a-tag :color="task.status === 'completed' ? 'green' : task.status === 'in_progress' ? 'blue' : 'default'">{{ taskStatus(task.status) }}</a-tag>
                  <div class="task-actions">
                    <a-button v-if="task.practice_book_id" size="small" :loading="downloadingTaskId === task.id" @click="downloadTask(task)">去下载</a-button>
                    <a-button v-if="task.practice_book_id && task.status !== 'completed'" size="small" type="primary" @click="goTask(task)">去完成</a-button>
                    <a-button v-else-if="!task.practice_book_id && task.status !== 'completed'" size="small" type="primary" :loading="submittingTaskId === task.id" @click="submitTask(task)">标记完成</a-button>
                  </div>
                </div>
              </div>
            </div>
            <div v-else class="empty-plan">
              <div class="calendar-symbol">7</div>
              <div class="empty-plan-copy">
                <h3>还没有学业规划</h3>
                <p>教师发布的班级计划会自动出现在这里；你也可以用已有补差训练自主安排七天学习。</p>
              </div>
              <a-button type="primary" @click="openPlan">生成七天计划</a-button>
            </div>
          </div>
        </a-card>
      </div>
    </a-spin>

    <a-modal v-model:open="entryOpen" title="录入今日练习" ok-text="保存练习" :confirm-loading="saving" @ok="saveEntry">
      <a-form layout="vertical" class="entry-form">
        <a-form-item label="资料或试卷名称" required><a-input v-model:value="entry.source_name" placeholder="例如：函数专项训练第3页" /></a-form-item>
        <div class="form-two">
          <a-form-item label="练习来源"><a-select v-model:value="entry.source_type" :options="sourceOptions" /></a-form-item>
          <a-form-item label="练习时间"><a-date-picker v-model:value="entry.practiced_at" show-time format="YYYY-MM-DD HH:mm" style="width:100%" /></a-form-item>
        </div>
        <div class="form-three">
          <a-form-item label="总题数" required><a-input-number v-model:value="entry.total_questions" :min="1" style="width:100%" /></a-form-item>
          <a-form-item label="答对"><a-input-number v-model:value="entry.correct_questions" :min="0" style="width:100%" /></a-form-item>
          <a-form-item label="答错"><a-input-number v-model:value="entry.wrong_questions" :min="0" style="width:100%" /></a-form-item>
        </div>
        <a-form-item label="学习时长（分钟）"><a-input-number v-model:value="entry.duration_minutes" :min="0" style="width:100%" /></a-form-item>
        <a-alert type="info" show-icon message="保存后会立即计入今日、本周和本月统计。" />
      </a-form>
    </a-modal>

    <a-modal v-model:open="planOpen" title="主动生成七天计划" ok-text="确认生成" :confirm-loading="planSaving" :ok-button-props="{ disabled: !selectedBooks.length }" @ok="savePlan">
      <a-alert type="info" show-icon message="计划仅在你确认后创建，到期不会自动续期，未完成任务也不会自动顺延。" />
      <a-form layout="vertical" class="plan-form">
        <a-form-item label="开始日期"><a-date-picker v-model:value="planStart" style="width:100%" /></a-form-item>
        <a-form-item label="选择已生成的补差训练（最多7份）">
          <a-checkbox-group v-model:value="selectedBooks" class="book-selector">
            <label v-for="book in remedialBooks" :key="book.id" class="book-option">
              <a-checkbox :value="book.id" :disabled="selectedBooks.length >= 7 && !selectedBooks.includes(book.id)" />
              <span><strong>{{ book.name }}</strong><small>{{ book.question_count }}题 · {{ shortDate(book.created_at) }}</small></span>
            </label>
          </a-checkbox-group>
          <a-empty v-if="!remedialBooks.length" description="暂无已生成的补差训练，请先到“补差训练”生成练习" />
        </a-form-item>
      </a-form>
    </a-modal>
  </section>
</template>

<script setup lang="ts">
import dayjs, { type Dayjs } from 'dayjs'
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message, Modal } from 'ant-design-vue'
import { createManualPracticeSession, createSevenDayPlan, deleteManualPracticeSession, fetchRemedialBooks, fetchStudyPlanningOverview, submitStudyPlanTask } from '@/api/studyPlanning'
import { downloadPracticeBookPdf, practiceBookPdfErrorMessage } from '@/utils/practiceBookPdf'

const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const planSaving = ref(false)
const submittingTaskId = ref<number | null>(null)
const downloadingTaskId = ref<number | null>(null)
const entryOpen = ref(false)
const planOpen = ref(false)
const period = ref<'today' | 'week' | 'month'>('today')
const anchorDate = ref<Dayjs>(dayjs())
const data = ref<any>({ periods: {}, today_sessions: [], daily_trend: [], plan: null })
const remedialBooks = ref<any[]>([])
const selectedBooks = ref<number[]>([])
const planStart = ref<Dayjs>(dayjs())
const entry = reactive({ source_name: '', source_type: 'material', practiced_at: dayjs() as Dayjs, total_questions: 10, correct_questions: 8, wrong_questions: 2, duration_minutes: 20 })
const periodOptions = [{ label: '按日', value: 'today' }, { label: '按周', value: 'week' }, { label: '按月', value: 'month' }] as const
const sourceOptions = [{ label: '教辅资料', value: 'material' }, { label: '学校试卷', value: 'paper' }, { label: '学校作业', value: 'homework' }, { label: '其他练习', value: 'other' }]
const current = computed(() => data.value?.periods?.[period.value] || {})
const todaySessions = computed(() => data.value?.today_sessions || [])
const plan = computed(() => data.value?.plan || null)
const isTeacherPlan = computed(() => plan.value?.source_type === 'teacher_plan')
const planCardTitle = computed(() => !plan.value ? '学业规划' : isTeacherPlan.value ? (plan.value?.period_type === 'day' ? '今日学业规划' : '阶段学业规划') : '七天自主计划')
const periodLabel = computed(() => periodOptions.find(item => item.value === period.value)?.label || '')
const rangeLabel = computed(() => {
  const item = current.value
  if (!item?.start_date) return ''
  if (period.value === 'today') return dayjs(item.start_date).format('YYYY年M月D日')
  if (period.value === 'month') return dayjs(item.start_date).format('YYYY年M月')
  return `${dayjs(item.start_date).format('M月D日')} - ${dayjs(item.end_date).format('M月D日')}`
})
const isCurrentPeriod = computed(() => {
  const now = dayjs()
  if (period.value === 'today') return anchorDate.value.isSame(now, 'day')
  if (period.value === 'month') return anchorDate.value.isSame(now, 'month')
  return anchorDate.value.startOf('week').add(1, 'day').isSame(now.startOf('week').add(1, 'day'), 'day')
})
const trendRows = computed(() => {
  const rows = data.value?.daily_trend || []
  if (period.value === 'month') return rows
  const start = dayjs(current.value.start_date)
  const end = dayjs(current.value.end_date)
  return rows.filter((item: any) => !dayjs(item.date).isBefore(start, 'day') && !dayjs(item.date).isAfter(end, 'day'))
})
const weekTrendRows = computed(() => {
  const start = dayjs(current.value.start_date)
  const rows = new Map((data.value?.daily_trend || []).map((item: any) => [item.date, item]))
  return Array.from({ length: 7 }, (_, index) => {
    const date = start.add(index, 'day').format('YYYY-MM-DD')
    return rows.get(date) || { date, total_questions: 0, correct_questions: 0, wrong_questions: 0, accuracy_rate: 0, duration_minutes: 0, session_count: 0 }
  })
})
const monthlyTrendRows = computed(() => {
  const rows = data.value?.monthly_trend
  if (Array.isArray(rows) && rows.length) {
    return [...rows].sort((a: any, b: any) => String(b.month || '').localeCompare(String(a.month || '')))
  }
  // Compatibility for an older backend process: never render a blank month
  // panel when the selected month's summary is already available.
  const summary = data.value?.periods?.month
  if (!summary) return []
  return [{
    month: anchorDate.value.format('YYYY-MM'),
    session_count: Number(summary.session_count || 0),
    total_questions: Number(summary.total_questions || 0),
    correct_questions: Number(summary.correct_questions || 0),
    wrong_questions: Number(summary.wrong_questions || 0),
    accuracy_rate: Number(summary.accuracy_rate || 0),
    duration_minutes: Number(summary.duration_minutes || 0),
    study_days: Number(summary.study_days || 0),
  }]
})
const selectedMonthKey = computed(() => anchorDate.value.format('YYYY-MM'))
const maxQuestions = computed(() => {
  const rows = period.value === 'month' ? monthlyTrendRows.value : trendRows.value
  return Math.max(1, ...rows.map((item: any) => Number(item.total_questions || 0)))
})

function percent(value: any) { return `${Math.round(Number(value || 0) * 100)}%` }
function shortDate(value: any) { return value ? dayjs(value).format('M/D') : '--' }
function timeText(value: any) { return value ? dayjs(value).format('HH:mm') : '--' }
function isToday(value: any) { return value ? dayjs(value).isSame(dayjs(), 'day') : false }
function weekdayText(value: any) { return ['周日','周一','周二','周三','周四','周五','周六'][dayjs(value).day()] }
function monthText(value: any) { return dayjs(`${value}-01`).format('YYYY年M月') }
function dayText(value: any) { const diff = dayjs(value).startOf('day').diff(dayjs().startOf('day'), 'day'); return diff === 0 ? '今天' : diff === 1 ? '明天' : `第${Math.max(1, diff + 1)}天` }
function barWidth(value: any) { return `${Math.max(3, Math.round(Number(value || 0) / maxQuestions.value * 100))}%` }
function sourceIcon(value: string) { return value === 'paper' || value?.includes('paper') ? '卷' : value === 'material' ? '资' : value?.includes('remedial') ? '补' : '练' }
function sourceLabel(value: string) { return sourceOptions.find(item => item.value === value)?.label || (value?.includes('practice_book') ? '系统练习' : '练习记录') }
function taskStatus(value: string) { return value === 'completed' ? '已完成' : value === 'in_progress' ? '进行中' : '待开始' }
function goTask(task: any) {
  if (task?.practice_book_id) {
    router.push({
      name: 'question-bank',
      query: { source_category: 'ai_generated', book_id: String(task.practice_book_id) },
    })
  }
}
async function downloadTask(task: any) {
  if (!task?.practice_book_id || downloadingTaskId.value !== null) return
  downloadingTaskId.value = Number(task.id)
  try {
    await downloadPracticeBookPdf(task.practice_book_id, task.title)
    message.success('PDF已生成并开始下载')
  } catch (error: any) {
    message.error(await practiceBookPdfErrorMessage(error))
  } finally {
    downloadingTaskId.value = null
  }
}
async function submitTask(task: any) {
  if (!task?.id) return
  submittingTaskId.value = Number(task.id)
  try {
    const res: any = await submitStudyPlanTask(task.id)
    if (res?.data?.plan) data.value = { ...data.value, plan: res.data.plan }
    else await load()
    message.success('计划任务已提交')
  } catch (error: any) {
    message.error(error?.response?.data?.error || '计划任务提交失败')
  } finally {
    submittingTaskId.value = null
  }
}

async function load() {
  loading.value = true
  try { const res: any = await fetchStudyPlanningOverview(anchorDate.value.format('YYYY-MM-DD')); data.value = res?.data || res }
  catch (error: any) { message.error(error?.response?.data?.error || error?.message || '学业规划加载失败') }
  finally { loading.value = false }
}
function changePeriod(value: 'today' | 'week' | 'month') { period.value = value }
function movePeriod(step: number) {
  const unit = period.value === 'today' ? 'day' : period.value === 'week' ? 'week' : 'month'
  anchorDate.value = anchorDate.value.add(step, unit)
  load()
}
function backToCurrent() { anchorDate.value = dayjs(); load() }
function openEntry() { entry.practiced_at = dayjs(); entryOpen.value = true }
async function saveEntry() {
  if (!entry.source_name.trim()) return message.warning('请输入资料或试卷名称')
  const correct = Number(entry.correct_questions || 0)
  const wrong = Number(entry.wrong_questions || 0)
  const total = Number(entry.total_questions || 0)
  if (correct + wrong !== total) return message.warning('答对与答错题数之和应等于总题数')
  saving.value = true
  try {
    await createManualPracticeSession({ ...entry, practiced_at: entry.practiced_at.format('YYYY-MM-DD HH:mm:ss'), unanswered_questions: 0, subject: '数学' })
    entryOpen.value = false; message.success('练习已录入，并更新今日、本周和本月统计'); await load()
  } catch (error: any) { message.error(error?.response?.data?.error || '练习录入失败') }
  finally { saving.value = false }
}
async function removeSession(id: number) {
  Modal.confirm({ title: '删除这条练习记录？', content: '删除后，今日、本周和本月统计会同步更新。', okType: 'danger', async onOk() { await deleteManualPracticeSession(id); await load() } })
}
async function openPlan() {
  planOpen.value = true; selectedBooks.value = []; planStart.value = dayjs()
  try { const res: any = await fetchRemedialBooks(); remedialBooks.value = res?.data?.books || [] }
  catch { remedialBooks.value = []; message.error('补差训练列表加载失败') }
}
async function savePlan() {
  if (!selectedBooks.value.length) return
  planSaving.value = true
  try { await createSevenDayPlan({ start_date: planStart.value.format('YYYY-MM-DD'), book_ids: selectedBooks.value }); planOpen.value = false; message.success('七天计划已创建'); await load() }
  catch (error: any) { message.error(error?.response?.data?.error || '七天计划生成失败') }
  finally { planSaving.value = false }
}
onMounted(load)
</script>

<style scoped>
.study-planning{max-width:1420px;margin:0 auto}.period-toolbar{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:16px}.period-tabs{display:inline-flex;padding:4px;border-radius:10px;background:#eef4fc}.period-tabs button{border:0;background:transparent;padding:9px 22px;border-radius:7px;color:#52627a;font-weight:600;cursor:pointer}.period-tabs button.active{background:#fff;color:#1677ff;box-shadow:0 2px 8px rgba(31,87,145,.12)}.period-nav{display:flex;align-items:center;gap:8px}.period-nav strong{min-width:128px;text-align:center;color:#3d4d65;font-size:13px}.period-nav :deep(.ant-picker){width:132px}.metric-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:16px}.metric-card{min-height:112px;padding:19px 21px;border:1px solid #e2eaf5;border-radius:10px;background:#fff;display:flex;flex-direction:column}.metric-card.primary{background:linear-gradient(135deg,#1677ff,#4a9cff);border:0}.metric-card span{font-size:14px;color:#66758c}.metric-card strong{margin:5px 0 3px;color:#14213a;font-size:29px;line-height:34px}.metric-card strong em{font-size:13px;font-style:normal;margin-left:4px}.metric-card small{color:#8c99aa}.metric-card.primary span,.metric-card.primary strong,.metric-card.primary small{color:#fff}
.planning-grid{display:flex;flex-direction:column;gap:16px}.content-card{border:1px solid #dfe8f4;border-radius:14px;box-shadow:0 8px 28px rgba(31,63,101,.055);overflow:hidden}.plan-card{order:-1;background:linear-gradient(112deg,#fff 0%,#fff 68%,#f4f8ff 100%)}.content-card :deep(.ant-card-head){min-height:58px;padding:0 28px;border-color:#eaf0f7}.content-card :deep(.ant-card-head-title){font-size:17px;font-weight:700;color:#17243a}.content-card :deep(.ant-card-body){padding:0!important}.trend-card-content{padding:20px 28px 24px}.plan-card-content{padding:18px 28px}.record-count{display:inline-flex;align-items:center;height:28px;padding:0 11px;border-radius:14px;background:#f0f5fb;color:#66758c;font-size:12px;font-weight:600}
.session-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.session-row{position:relative;display:flex;align-items:center;gap:13px;min-width:0;padding:16px;border:1px solid #e6edf6;border-radius:12px;background:#fbfdff;transition:border-color .2s,box-shadow .2s,transform .2s}.session-row:hover{border-color:#bdd7fb;box-shadow:0 7px 18px rgba(39,102,176,.08);transform:translateY(-1px)}.source-icon{flex:0 0 42px;width:42px;height:42px;display:grid;place-items:center;border-radius:11px;background:#e9f3ff;color:#1677ff;font-size:14px;font-weight:800}.session-main,.task-main{display:flex;flex-direction:column;min-width:0;flex:1}.session-main strong,.task-main strong{color:#172640;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.session-main span,.task-main span{display:flex;align-items:center;gap:9px;font-size:12px;color:#8b97a8;margin-top:5px}.task-main small{margin-top:5px;color:#5f7391;font-size:11px;line-height:1.45}.session-main span b{padding:2px 7px;border-radius:5px;background:#eef4fb;color:#63748b;font-size:11px;font-weight:600}.session-score{display:flex;flex-direction:column;text-align:right;min-width:70px}.session-score strong{color:#159264;font-size:18px;line-height:22px}.session-score span{margin-top:3px;color:#8693a5;font-size:11px}.session-row :deep(.ant-btn-dangerous){position:absolute;top:2px;right:2px;opacity:0}.session-row:hover :deep(.ant-btn-dangerous){opacity:1}
.trend-list,.task-list{display:flex;flex-direction:column}.trend-list{padding:0 4px}.trend-row{display:grid;grid-template-columns:58px minmax(100px,1fr) 66px 52px;gap:14px;align-items:center;padding:11px 0;color:#66758c}.trend-row>span{padding-left:2px}.trend-row strong{color:#34435b;font-size:12px;text-align:right;white-space:nowrap}.trend-row em{padding-right:2px;font-size:12px;color:#1677ff;font-style:normal;text-align:right;white-space:nowrap}.bar-track{height:9px;border-radius:9px;background:#edf3fb;overflow:hidden}.bar-track i{display:block;height:100%;border-radius:9px;background:linear-gradient(90deg,#1677ff,#5cabff)}.plan-summary{display:flex;justify-content:space-between;align-items:center;padding-bottom:12px}.plan-summary>div{display:flex;flex-direction:column}.plan-summary span{font-size:12px;color:#8794a7;margin-top:3px}.plan-summary b{color:#1677ff;font-size:20px}.plan-progress{height:7px;border-radius:7px;background:#edf3fb;overflow:hidden;margin-bottom:12px}.plan-progress i{display:block;height:100%;background:#1677ff;border-radius:7px}.task-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 28px}.task-row{display:grid;grid-template-columns:45px minmax(0,1fr) auto auto;align-items:center;gap:11px;padding:10px 0;border-bottom:1px solid #eef2f7}.task-row.today{background:linear-gradient(90deg,#f5f9ff,transparent);border-radius:8px;padding-left:8px}.task-date{width:45px;display:flex;flex-direction:column}.task-date strong{font-size:12px}.task-date span{font-size:11px;color:#96a1b1}.task-actions{display:flex;align-items:center;gap:6px}.task-row.completed .task-main strong{text-decoration:line-through;color:#8995a6}
.month-trend-list{gap:6px}.month-trend-row{grid-template-columns:92px minmax(120px,1fr) 70px 54px 48px;padding:13px 12px;border-radius:9px}.month-trend-row.selected{background:#f3f8ff;box-shadow:inset 3px 0 0 #1677ff}.month-trend-row.empty{opacity:.6}.month-trend-row .month-sessions{padding-left:0;color:#8290a3;font-size:12px;text-align:right;white-space:nowrap}
.week-trend-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px}.week-day-card{min-width:0;padding:14px 13px 12px;border:1px solid #e4ebf4;border-radius:11px;background:#fbfdff}.week-day-card.today{border-color:#8fc1ff;background:#f4f9ff;box-shadow:inset 0 0 0 1px rgba(22,119,255,.08)}.week-day-card.empty{background:#fafbfc}.week-day-head{display:flex;align-items:center;justify-content:space-between;gap:5px}.week-day-head strong{color:#33445e;font-size:13px}.week-day-head span{color:#97a3b3;font-size:11px}.week-day-total{display:flex;align-items:baseline;margin:12px 0 8px}.week-day-total b{color:#14233c;font-size:25px;line-height:1;font-variant-numeric:tabular-nums}.week-day-total span{margin-left:3px;color:#7d8a9d;font-size:12px}.week-day-card.empty .week-day-total b{color:#b7c0cc}.week-day-meta{display:flex;align-items:center;justify-content:space-between;gap:4px;color:#8a97a9;font-size:11px}.week-day-meta em{color:#1677ff;font-style:normal;font-weight:600}.accuracy-track{height:5px;margin-top:9px;border-radius:5px;background:#eaf0f7;overflow:hidden}.accuracy-track i{display:block;height:100%;border-radius:5px;background:linear-gradient(90deg,#1677ff,#63acff)}
.empty-plan{display:flex;align-items:center;gap:18px;min-height:74px}.calendar-symbol{flex:0 0 56px;width:56px;height:56px;display:grid;place-items:center;border-radius:14px;background:#e8f2ff;color:#1677ff;font-size:25px;font-weight:800;box-shadow:inset 0 0 0 1px rgba(22,119,255,.06)}.empty-plan-copy{min-width:0;flex:1}.empty-plan h3{margin:0 0 5px;color:#17243a;font-size:16px}.empty-plan p{margin:0;color:#7d899b;line-height:1.6}.empty-plan :deep(.ant-btn){flex:0 0 auto;height:40px;margin-left:16px;padding:0 24px}.form-two,.form-three{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}.form-three{grid-template-columns:repeat(3,1fr)}.plan-form{margin-top:16px}.book-selector{display:flex;flex-direction:column;width:100%;gap:8px}.book-option{display:flex;align-items:center;gap:8px;padding:11px;border:1px solid #e1e8f1;border-radius:8px;cursor:pointer}.book-option>span{display:flex;flex-direction:column}.book-option small{color:#8794a7;margin-top:2px}
@media(max-width:1100px){.metric-grid{grid-template-columns:repeat(2,1fr)}.session-list{grid-template-columns:1fr}.period-toolbar{align-items:flex-start;flex-direction:column}.week-trend-grid{grid-template-columns:repeat(4,minmax(0,1fr))}}@media(max-width:640px){.metric-grid{grid-template-columns:1fr 1fr;gap:8px}.metric-card{padding:14px;min-height:98px}.period-tabs{display:flex}.period-tabs button{padding:8px 16px}.period-nav{width:100%;flex-wrap:wrap}.period-nav strong{order:-1;width:100%;text-align:left}.form-two,.form-three{grid-template-columns:1fr}.content-card :deep(.ant-card-head){padding:0 18px}.trend-card-content,.plan-card-content{padding:16px}.empty-plan{align-items:flex-start;flex-wrap:wrap}.empty-plan-copy{flex-basis:calc(100% - 74px)}.empty-plan :deep(.ant-btn){width:100%;margin-left:0}.task-list{grid-template-columns:1fr}.task-row{grid-template-columns:42px minmax(0,1fr);align-items:flex-start}.task-row :deep(.ant-tag),.task-actions{grid-column:2}.session-row{padding:13px}.session-score strong{font-size:16px}.week-trend-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.trend-row{grid-template-columns:48px minmax(70px,1fr) 54px 42px;gap:8px}.month-trend-row{grid-template-columns:70px minmax(60px,1fr) 52px 40px}.month-trend-row .month-sessions{display:none}}
</style>
