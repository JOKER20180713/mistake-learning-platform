<template>
  <div class="exam-overview">
    <section v-if="cur" class="overview-summary">
      <div class="summary-main">
        <span class="summary-eyebrow">当前考试</span>
        <h2 :title="cur.examName">{{ cur.examName }}</h2>
        <div class="summary-meta">
          <span>{{ cur.date || '-' }}</span>
          <span>{{ subjectCount }} 科</span>
        </div>
      </div>
      <div class="summary-metrics">
        <div class="metric">
          <span>总分</span>
          <strong>{{ fmt(totalScore) }}</strong>
        </div>
        <div class="metric">
          <span>满分</span>
          <strong>{{ fmt(totalFull) }}</strong>
        </div>
        <div class="metric">
          <span>得分率</span>
          <strong>{{ scoreRate }}</strong>
        </div>
      </div>
    </section>

    <div class="analysis-grid">
      <a-card class="analysis-card radar-card" :bordered="true">
        <template #title>
          <div class="card-title">
            <strong>成绩画像</strong>
          </div>
        </template>
        <div v-if="cur" ref="radarRef" class="radar"></div>
        <a-empty v-else description="暂无考试数据" />
      </a-card>

      <a-card class="analysis-card score-panel" :bordered="true">
        <template #title>
          <div class="card-title">
            <strong>分数明细</strong>
            <span>各科原始分与满分</span>
          </div>
        </template>
        <div v-if="cur" class="detail-grid">
          <div
            v-for="it in detailItems"
            :key="it.key"
            class="score-card"
            :class="{ 'score-card--total': it.key === 'all' }"
          >
            <div class="sc-title">
              <span>{{ it.name }}</span>
              <a-tag v-if="it.grade" :color="gradeColor(it.grade)">{{ it.grade }}</a-tag>
            </div>
            <div class="score-main">
              <strong>{{ fmt(it.score) }}</strong>
              <span>/ {{ fmt(it.full) }}</span>
            </div>
            <div class="score-track">
              <i :style="{ width: scorePercent(it) }"></i>
            </div>
          </div>
        </div>
        <a-empty v-else description="暂无考试数据" />
      </a-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, onMounted, onBeforeUnmount, ref, watch, nextTick } from 'vue'
import type { Overview } from '../api'

const props = defineProps<{
  exams?: Overview['data']['exams']
  current?: any | null
}>()

const cur = computed<any>(() => (props.current ?? (props.exams && props.exams[0]) ?? null))

function fmt(n: any){ return n==null ? '—' : n }

/** 分数明细：各科在前，“全科”放到最后 */
const detailItems = computed(() => {
  const e: any = cur.value
  if (!e) return []

  const subs = (e.subjects || []).map((s: any) => ({
    key: `subj-${s.name}`,
    name: s.name,
    score: s.score ?? 0,
    full: s.full ?? 100,
    grade: s.grade,
  }))

  const totalScore = subs.reduce((a, b) => a + (Number(b.score) || 0), 0)
  const totalFull  = subs.reduce((a, b) => a + (Number(b.full)  || 0), 0)
  const all = {
    key: 'all',
    name: '全科',
    score: (e.total?.score ?? totalScore),
    full:  (e.total?.full  ?? totalFull),
    grade: e.total?.grade,
  }
  return [...subs, all]
})

const totalScore = computed(() => detailItems.value.find((it: any) => it.key === 'all')?.score ?? null)
const totalFull = computed(() => detailItems.value.find((it: any) => it.key === 'all')?.full ?? null)
const subjectCount = computed(() => Math.max(0, detailItems.value.length - 1))
const scoreRate = computed(() => {
  const score = Number(totalScore.value)
  const full = Number(totalFull.value)
  if (!Number.isFinite(score) || !Number.isFinite(full) || full <= 0) return '—'
  return `${Math.round((score / full) * 1000) / 10}%`
})

function scorePercent(it: any) {
  const score = Number(it.score)
  const full = Number(it.full)
  if (!Number.isFinite(score) || !Number.isFinite(full) || full <= 0) return '0%'
  return `${Math.max(0, Math.min(100, (score / full) * 100))}%`
}

function gradeColor(grade?: string) {
  if (!grade) return 'default'
  if (/^A/.test(grade)) return 'green'
  if (/^B/.test(grade)) return 'blue'
  if (/^C/.test(grade)) return 'orange'
  return 'red'
}

const FULLS: Record<string, number> = {
  '语文': 150, '数学': 150, '英语': 150,
  '物理': 100, '化学': 100, '生物': 100,
}

const radarRef = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null

function getRadarData() {
  const e: any = cur.value
  if (!e || !Array.isArray(e.subjects) || !e.subjects.length) {
    return { indicators: [], stu: [], cls: [] }
  }
  const indicators = e.subjects.map((s: any) => ({
    name: s.name,
    max : Number(s.full ?? FULLS[s.name] ?? 150)
  }))
  const stu = e.subjects.map((s: any) => {
    const full = Number(s.full ?? FULLS[s.name] ?? 150)
    if (s.score != null) return Number(s.score)
    if (s.rate  != null) return Number(s.rate) * full
    return 0
  })
  const cls = e.subjects.map((s: any) => {
    const full = Number(s.full ?? FULLS[s.name] ?? 150)
    if (s.classRate != null) return Number(s.classRate) * full
    return 0
  })
  return { indicators, stu, cls }
}

function renderRadar() {
  const el = radarRef.value
  if (!el) return
  if (!chart) chart = echarts.init(el)

  const { indicators, stu, cls } = getRadarData()
  if (!indicators.length) {
    chart.clear()
    return
  }

  chart.setOption({
    color: ['#2563eb', '#8bc671'],
    tooltip: { trigger: 'item' },
    legend: {
      top: 0,
      data: ['学生', '班级平均'],
      itemWidth: 28,
      itemHeight: 12,
      textStyle: { color: '#26364d', fontSize: 14 },
    },
    radar: {
      indicator: indicators,
      radius: '67%',
      center: ['50%', '56%'],
      splitNumber: 4,
      axisName: { color: '#7a8494', fontSize: 14 },
      splitLine: { lineStyle: { color: '#dbe5f1' } },
      splitArea: { areaStyle: { color: ['#f8fbff', '#eef5ff'] } },
      axisLine: { lineStyle: { color: '#dbe5f1' } },
    },
    series: [
      { type: 'radar', name: '学生', data: [{ value: stu, name: '学生' }], areaStyle: { opacity: 0.18 }, symbolSize: 6 },
      { type: 'radar', name: '班级平均', data: [{ value: cls, name: '班级平均' }], areaStyle: { opacity: 0.1 }, symbolSize: 6 },
    ]
  }, true)
  chart.resize()
}

const onResize = () => chart?.resize()

onMounted(async () => {
  await nextTick()
  renderRadar()
  window.addEventListener('resize', onResize)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
watch([cur, () => props.exams], () => nextTick().then(renderRadar))
</script>

<style scoped>
.exam-overview {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.overview-summary {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 24px;
  align-items: center;
  padding: 24px 28px;
  border: 1px solid #dfe8f5;
  border-radius: 8px;
  background: linear-gradient(135deg, #f8fbff 0%, #fff 72%);
}
.summary-eyebrow {
  color: #55708f;
  font-size: 14px;
  font-weight: 700;
}
.summary-main h2 {
  max-width: 720px;
  margin: 8px 0 10px;
  overflow: hidden;
  color: #061a33;
  font-size: 26px;
  font-weight: 800;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.summary-meta,
.summary-metrics {
  display: flex;
  align-items: center;
  gap: 12px;
}
.summary-meta span {
  padding: 4px 10px;
  border-radius: 999px;
  background: #eef5ff;
  color: #4b6686;
  font-weight: 600;
}
.metric {
  min-width: 116px;
  padding: 14px 18px;
  border: 1px solid #d9e6f8;
  border-radius: 8px;
  background: #fff;
}
.metric span {
  display: block;
  color: #60738d;
  font-size: 14px;
  font-weight: 700;
}
.metric strong {
  display: block;
  margin-top: 6px;
  color: #061a33;
  font-size: 28px;
  line-height: 1;
}
.analysis-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.03fr);
  gap: 18px;
  align-items: stretch;
}
.analysis-card {
  display: flex;
  flex-direction: column;
  min-height: 520px;
  border-color: #dfe8f5;
  border-radius: 8px;
  overflow: hidden;
}
.analysis-card :deep(.ant-card-head) {
  flex: 0 0 auto;
  min-height: 70px;
  border-bottom-color: #e8edf4;
  background: #fbfdff;
}
.analysis-card :deep(.ant-card-body) {
  display: flex;
  flex: 1;
  flex-direction: column;
  padding: 24px 30px;
}
.analysis-card :deep(.ant-card-head-title) {
  padding: 18px 0;
}
.card-title {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.card-title strong {
  color: #061a33;
  font-size: 20px;
}
.card-title span {
  color: #60738d;
  font-size: 14px;
  font-weight: 500;
}
.radar {
  flex: 1;
  min-height: 420px;
}
.detail-grid{
  display:grid;
  gap:14px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
@media (max-width: 1200px){
  .detail-grid{ grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 700px){
  .detail-grid{ grid-template-columns: 1fr; }
}

.score-card{
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  height: 132px;
  padding: 16px 18px;
  border:1px solid #dfe8f5;
  border-radius: 8px;
  background: #fff;
}
.score-card--total {
  background: #f7fbff;
  border-color: #bfd8ff;
}
.sc-title {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap: 10px;
  color: #061a33;
  font-size: 17px;
  font-weight:800;
}
.score-main {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-height: 36px;
  margin-top: 14px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.score-main strong {
  color: #061a33;
  font-size: 28px;
  line-height: 1;
}
.score-main span {
  display: inline-flex;
  min-width: 48px;
  color: #66758a;
  font-size: 16px;
  font-weight: 600;
}
.score-track {
  height: 7px;
  margin-top: 14px;
  overflow: hidden;
  border-radius: 999px;
  background: #edf2f7;
}
.score-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: #1f7aff;
}
@media (max-width: 1100px){
  .overview-summary,
  .analysis-grid{ grid-template-columns: 1fr }
  .summary-metrics{ flex-wrap: wrap; }
  .analysis-card{ min-height: auto; }
}
@media (max-width: 767.98px){
  .overview-summary { padding: 18px; }
  .summary-main h2 { white-space: normal; font-size: 22px; }
  .radar{ min-height: 300px; }
  .analysis-card :deep(.ant-card-body){ padding: 18px; }
}
</style>
