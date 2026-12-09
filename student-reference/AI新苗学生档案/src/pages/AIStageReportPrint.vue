<template>
  <div class="print-root">
    <div class="print-toolbar no-print">
      <div>
        <strong>AI阶段学习报告打印版</strong>
        <span>使用浏览器打印 / 另存为 PDF，排版由 print CSS 控制。</span>
      </div>
      <div class="toolbar-actions">
        <button type="button" class="plain-btn" @click="reloadReport" :disabled="loading">重新加载</button>
        <button type="button" class="primary-btn" @click="printPdf" :disabled="loading || !report?.has_report">打印 / 另存为PDF</button>
      </div>
    </div>

    <div v-if="loading" class="screen-state no-print">正在生成报告数据和AI诊断内容...</div>
    <div v-else-if="error" class="screen-state error no-print">{{ error }}</div>
    <div v-else-if="!report?.has_report" class="screen-state no-print">暂无可生成报告的阶段学习数据。</div>

    <template v-else>
      <!-- 第1页：AI核心诊断 -->
      <section class="print-page page-one">
        <header class="report-header">
          <div>
            <p class="eyebrow">AI Learning Report</p>
            <h1>AI阶段学习报告</h1>
            <p class="sub-title">第1页：AI核心诊断</p>
          </div>
          <div class="report-meta">
            <div>学生ID：{{ report.student_id || '-' }}</div>
            <div>学科：{{ report.subject_name || '数学' }}</div>
            <div>范围：{{ report.date_range?.label || '全部累计数据' }}</div>
          </div>
        </header>

        <div class="summary-grid">
          <div class="summary-card">
            <span>完成题量</span>
            <strong>{{ overview.question_count || 0 }}</strong>
          </div>
          <div class="summary-card">
            <span>阶段得分率</span>
            <strong>{{ formatPercent(overview.score_rate) }}</strong>
          </div>
          <div class="summary-card">
            <span>累计得分</span>
            <strong>{{ formatNumber(overview.score) }} / {{ formatNumber(overview.total_score) }}</strong>
          </div>
          <div class="summary-card">
            <span>综合等级</span>
            <strong>{{ overview.level || '-' }}</strong>
          </div>
        </div>

        <section class="diagnosis-panel">
          <h2>1 AI核心诊断</h2>
          <div class="diagnosis-grid">
            <article>
              <h3>整体判断</h3>
              <p>{{ aiComments.overall_diagnosis || fallbackOverallDiagnosis }}</p>
            </article>
            <article>
              <h3>主要问题</h3>
              <p>{{ aiComments.problem_summary || fallbackProblemSummary }}</p>
            </article>
            <article>
              <h3>下一阶段策略</h3>
              <p>{{ aiComments.next_strategy || fallbackNextStrategy }}</p>
            </article>
          </div>
        </section>

        <section class="major-panel">
          <h2>2 主要问题 Top 5</h2>
          <div class="major-list">
            <article v-for="item in majorProblemModules" :key="item.module_key || item.rank" class="major-card">
              <div class="major-head">
                <div>
                  <strong>{{ item.rank }}. {{ item.module_name }}</strong>
                  <span>{{ item.module_path }}</span>
                </div>
                <b>{{ formatPercent(item.score_rate) }}</b>
              </div>
              <div class="major-body">
                <p><em>涉及知识点：</em>{{ joinNames(item.related_knowledge_names, '暂无明确关联知识点') }}</p>
                <p><em>常见考法：</em>{{ item.exam_focus }}</p>
                <p><em>当前判断：</em>{{ moduleComment(item) || item.problem_summary }}</p>
                <p><em>训练方向：</em>{{ item.training_direction }}</p>
              </div>
            </article>
          </div>
        </section>
      </section>

      <!-- 第2页：薄弱项明细 -->
      <section class="print-page page-two">
        <header class="page-header compact">
          <div>
            <p class="eyebrow">Weakness Details</p>
            <h1>第2页：薄弱项明细</h1>
          </div>
          <p>按掌握度从低到高排序，展示当前最需要家长和老师关注的前10个问题。</p>
        </header>

        <section class="weak-align-panel">
          <div class="weak-align-head">
            <h2>1 薄弱模块 Top 10</h2>
            <h2>2 薄弱知识点 Top 10</h2>
          </div>

          <div v-for="row in weakDetailRows" :key="row.rank" class="weak-align-row">
            <article class="weak-module-card aligned-card" :class="{ empty: !row.module }">
              <template v-if="row.module">
                <div class="weak-title">
                  <strong>{{ row.rank }}. {{ row.module.module_name }}</strong>
                  <span>{{ formatPercent(row.module.score_rate) }}</span>
                </div>
                <p class="weak-path">{{ row.module.module_path }}</p>
                <div class="progress-track"><i :style="{ width: progressWidth(row.module.score_rate) }"></i></div>
                <div class="mini-meta compact-meta">
                  <span>涉及{{ row.module.knowledge_count || 0 }}个知识点</span>
                  <span>题量{{ row.module.question_count || 0 }}</span>
                  <span>失分{{ formatNumber(row.module.lost_score) }}</span>
                </div>
              </template>
              <template v-else>暂无模块数据</template>
            </article>

            <article class="weak-kp-card aligned-card" :class="{ empty: !row.knowledge }">
              <template v-if="row.knowledge">
                <div class="kp-rank">{{ row.rank }}</div>
                <div class="kp-main">
                  <strong>{{ row.knowledge.knowledge_name }}</strong>
                  <p>{{ row.knowledge.section_path }}</p>
                  <div class="mini-meta compact-meta">
                    <span>掌握度 {{ formatPercent(row.knowledge.score_rate) }}</span>
                    <span>题量 {{ row.knowledge.question_count || 0 }}</span>
                    <span>题目 {{ formatQuestionNos(row.knowledge.question_nos) }}</span>
                  </div>
                </div>
              </template>
              <template v-else>暂无知识点数据</template>
            </article>
          </div>
        </section>
      </section>

      <!-- 第3页：7天训练计划 -->
      <section class="print-page page-three">
        <header class="page-header compact">
          <div>
            <p class="eyebrow">Training Plan</p>
            <h1>第3页：七天专项训练计划</h1>
          </div>
          <p>预估每天训练2小时，按“概念回补 - 专项训练 - 变式迁移 - 错因整理”推进。</p>
        </header>

        <section class="plan-grid">
          <article v-for="day in sevenDayPlan" :key="day.day" class="day-card">
            <div class="day-head">
              <b>第{{ day.day }}天</b>
              <strong>{{ day.theme }}</strong>
            </div>
            <p class="day-kps">知识点：{{ joinNames(day.knowledge_points, '围绕主要薄弱知识点') }}</p>
            <ul>
              <li v-for="(step, index) in day.time_plan" :key="index">{{ step }}</li>
            </ul>
            <p class="goal"><em>目标：</em>{{ day.goal }}</p>
          </article>
        </section>

        <section class="parent-panel">
          <h2>4 家长关注重点</h2>
          <ol>
            <li v-for="(item, index) in parentFocus" :key="index">{{ item }}</li>
          </ol>
        </section>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import request from '@/api/request'

const route = useRoute()
const report = ref<any>(null)
const loading = ref(false)
const error = ref('')

const overview = computed(() => report.value?.overview || {})
const aiComments = computed(() => report.value?.ai_report_comments || {})
const majorProblemModules = computed(() => normalizeArray(report.value?.major_problem_modules).slice(0, 5))
const weakModulesTop10 = computed(() => normalizeArray(report.value?.weak_modules_top10 || report.value?.weak_modules_top8).slice(0, 10))
const weakKnowledgeTop10 = computed(() => normalizeArray(report.value?.weak_knowledge_top10 || report.value?.weak_knowledge_top8).slice(0, 10))
const weakDetailRows = computed(() => {
  const modules = weakModulesTop10.value
  const knowledge = weakKnowledgeTop10.value
  return Array.from({ length: 10 }, (_, index) => ({
    rank: index + 1,
    module: modules[index] || null,
    knowledge: knowledge[index] || null,
  }))
})
const sevenDayPlan = computed(() => normalizeArray(report.value?.seven_day_plan).slice(0, 7))
const parentFocus = computed(() => {
  const rows = normalizeArray(report.value?.parent_focus)
  return rows.length ? rows : [
    '不要只看总分，要重点看低于85%的模块是否逐步减少。',
    '每天训练后检查错题是否完成归因，尤其关注主要问题 Top 5 中的模块。',
    '第7天回测时重点看薄弱模块是否达到85%以上，而不是只看整套卷分数。',
    '连续两次训练后仍低于70%的模块，需要重新讲解概念和方法链。',
  ]
})

const fallbackOverallDiagnosis = computed(() => {
  const o = overview.value
  const names = majorProblemModules.value.map((item: any) => item.module_name).filter(Boolean).slice(0, 5).join('、')
  return `本阶段共完成${o.question_count || 0}题，累计得分率为${formatPercent(o.score_rate)}，综合等级为${o.level || '待评估'}。主要问题集中在${names || '若干薄弱模块'}，后续训练应围绕这些模块定向推进。`
})
const fallbackProblemSummary = computed(() => '当前主要问题不是简单刷题量不足，而是部分模块的概念、方法链和综合迁移不够稳定，需要按模块拆分训练。')
const fallbackNextStrategy = computed(() => '下一阶段采用明显薄弱模块补差、不稳定模块巩固、综合回测诊断的三步策略，每天按2小时完成专项训练。')

function normalizeArray(value: any): any[] {
  return Array.isArray(value) ? value : []
}
function formatNumber(value: any) {
  const n = Number(value || 0)
  if (!Number.isFinite(n)) return '0'
  return Number.isInteger(n) ? String(n) : n.toFixed(1)
}
function percentNumber(value: any) {
  const n = Number(value || 0) * 100
  if (!Number.isFinite(n)) return 0
  return Math.max(0, Math.min(100, Number(n.toFixed(1))))
}
function formatPercent(value: any) {
  return `${percentNumber(value).toFixed(1)}%`
}
function progressWidth(value: any) {
  return `${percentNumber(value)}%`
}
function joinNames(value: any, fallback = '-') {
  if (!Array.isArray(value)) return fallback
  const arr = value.map((item) => String(item || '').trim()).filter(Boolean)
  return arr.length ? arr.join('、') : fallback
}
function formatQuestionNos(value: any) {
  if (!Array.isArray(value) || !value.length) return '-'
  return value.slice(0, 6).map((item) => `第${item}题`).join('、') + (value.length > 6 ? '等' : '')
}
function moduleComment(item: any) {
  const comments = normalizeArray(aiComments.value?.module_comments)
  const hit = comments.find((row: any) => String(row?.module_key || '') === String(item?.module_key || ''))
    || comments.find((row: any) => String(row?.module_name || '') === String(item?.module_name || ''))
  return String(hit?.comment || '').trim()
}

async function reloadReport() {
  loading.value = true
  error.value = ''
  try {
    const studentId = String(route.query.student_id || route.query.studentId || '').trim()
    const subjectId = String(route.query.subject_id || route.query.subject || 82).trim()
    if (!studentId) throw new Error('缺少 student_id，无法生成打印版报告')
    const res: any = await request.get('/ai-learning/report/stage/print-data', {
      params: {
        student_id: studentId,
        subject_id: subjectId || 82,
      },
      timeout: 180000,
    })
    const payload = res?.data || res
    if (payload?.ok === false) throw new Error(payload?.detail || payload?.error || '报告加载失败')
    report.value = payload?.data || payload

    if (String(route.query.auto_print || '') === '1') {
      setTimeout(() => window.print(), 500)
    }
  } catch (e: any) {
    error.value = e?.message || '打印版报告加载失败'
  } finally {
    loading.value = false
  }
}
function printPdf() {
  window.print()
}

onMounted(reloadReport)
</script>

<style scoped>
.print-root {
  min-height: 100vh;
  background: #eef2f7;
  color: #111827;
  font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", Arial, sans-serif;
}
.print-toolbar {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  padding: 12px 22px;
  background: rgba(255, 255, 255, 0.96);
  border-bottom: 1px solid #e5e7eb;
  box-shadow: 0 4px 18px rgba(15, 23, 42, 0.08);
}
.print-toolbar span {
  margin-left: 12px;
  color: #64748b;
  font-size: 13px;
}
.toolbar-actions {
  display: flex;
  gap: 10px;
}
.plain-btn,
.primary-btn {
  border: 0;
  border-radius: 8px;
  padding: 8px 14px;
  cursor: pointer;
  font-weight: 700;
}
.plain-btn { background: #e5e7eb; color: #111827; }
.primary-btn { background: #2563eb; color: #fff; }
button:disabled { opacity: 0.5; cursor: not-allowed; }
.screen-state {
  width: 760px;
  margin: 80px auto;
  padding: 24px;
  text-align: center;
  border-radius: 14px;
  background: #fff;
  color: #475569;
}
.screen-state.error { color: #b91c1c; }
.print-page {
  width: 210mm;
  min-height: 297mm;
  margin: 16px auto;
  padding: 12mm;
  box-sizing: border-box;
  background: #fff;
  box-shadow: 0 12px 40px rgba(15, 23, 42, 0.16);
  page-break-after: always;
  break-after: page;
  overflow: hidden;
}
.print-page:last-child { page-break-after: auto; break-after: auto; }
.report-header,
.page-header {
  display: flex;
  justify-content: space-between;
  gap: 18px;
  border-bottom: 2px solid #dbeafe;
  padding-bottom: 10px;
  margin-bottom: 10px;
}
.page-header.compact { align-items: flex-end; }
.eyebrow {
  margin: 0 0 3px;
  color: #2563eb;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
h1 {
  margin: 0;
  color: #1d4ed8;
  font-size: 24px;
  line-height: 1.1;
}
h2 {
  margin: 10px 0 8px;
  color: #1d4ed8;
  font-size: 15px;
}
h3 {
  margin: 0 0 5px;
  color: #0f172a;
  font-size: 12px;
}
p { margin: 0; line-height: 1.55; }
.sub-title,
.page-header p {
  margin-top: 4px;
  color: #64748b;
  font-size: 11px;
}
.report-meta {
  min-width: 175px;
  padding: 8px 10px;
  border-radius: 10px;
  background: #eff6ff;
  color: #334155;
  font-size: 10.5px;
  line-height: 1.7;
}
.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-bottom: 10px;
}
.summary-card {
  border: 1px solid #dbeafe;
  border-radius: 10px;
  padding: 8px 9px;
  background: linear-gradient(180deg, #eff6ff, #fff);
}
.summary-card span {
  display: block;
  color: #64748b;
  font-size: 10px;
}
.summary-card strong {
  display: block;
  margin-top: 3px;
  color: #1d4ed8;
  font-size: 17px;
}
.diagnosis-panel,
.major-card,
.weak-align-panel,
.aligned-card,
.day-card,
.parent-panel {
  break-inside: avoid;
  page-break-inside: avoid;
}
.diagnosis-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.diagnosis-grid article {
  min-height: 96px;
  padding: 9px;
  border: 1px solid #fde68a;
  border-radius: 10px;
  background: #fffbeb;
  font-size: 10.6px;
}
.major-list {
  display: grid;
  gap: 7px;
}
.major-card {
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 8px 9px;
  background: #ffffff;
}
.major-head {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: flex-start;
  margin-bottom: 5px;
}
.major-head strong {
  display: block;
  color: #0f172a;
  font-size: 12px;
}
.major-head span {
  display: block;
  margin-top: 2px;
  color: #64748b;
  font-size: 9.5px;
}
.major-head b {
  flex: 0 0 auto;
  color: #ea580c;
  font-size: 14px;
}
.major-body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 3px 12px;
  font-size: 9.7px;
  color: #374151;
}
.major-body em,
.goal em {
  font-style: normal;
  font-weight: 800;
  color: #0f172a;
}
.weak-align-panel {
  break-inside: avoid;
  page-break-inside: avoid;
}
.weak-align-head {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 5px;
}
.weak-align-head h2 {
  margin: 0;
  padding: 5px 8px;
  border-radius: 8px;
  background: #eff6ff;
}
.weak-align-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  align-items: stretch;
  height: 18.4mm;
  margin-bottom: 4.5px;
}
.aligned-card {
  height: 100%;
  box-sizing: border-box;
  overflow: hidden;
}
.aligned-card.empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #94a3b8;
  font-size: 9px;
}
.weak-module-card {
  margin-bottom: 0;
  padding: 5px 6px;
  border: 1px solid #fed7aa;
  border-radius: 8px;
  background: #fff7ed;
}
.weak-title {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: #9a3412;
  font-size: 9.5px;
  line-height: 1.25;
}
.weak-title strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.weak-title span {
  flex: 0 0 auto;
  font-weight: 800;
}
.weak-path,
.weak-module-card p {
  margin: 2px 0 4px;
  color: #64748b;
  font-size: 8px;
  line-height: 1.28;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.progress-track {
  height: 4px;
  border-radius: 999px;
  background: #e5e7eb;
  overflow: hidden;
}
.progress-track i {
  display: block;
  height: 100%;
  background: #fb923c;
}
.mini-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 3px 6px;
  margin-top: 4px;
  color: #64748b;
  font-size: 8px;
  line-height: 1.2;
}
.compact-meta {
  max-height: 18px;
  overflow: hidden;
}
.weak-kp-card {
  display: flex;
  gap: 6px;
  margin-bottom: 0;
  padding: 5px 6px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}
.kp-rank {
  flex: 0 0 18px;
  height: 18px;
  border-radius: 50%;
  background: #dbeafe;
  color: #1d4ed8;
  text-align: center;
  line-height: 18px;
  font-weight: 800;
  font-size: 9px;
}
.kp-main {
  min-width: 0;
}
.kp-main strong {
  display: block;
  font-size: 9.5px;
  line-height: 1.25;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kp-main p {
  margin-top: 2px;
  color: #64748b;
  font-size: 8px;
  line-height: 1.25;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.plan-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.day-card {
  border: 1px solid #dbeafe;
  border-radius: 10px;
  padding: 8px;
  background: #ffffff;
}
.day-head {
  display: flex;
  gap: 6px;
  align-items: center;
  margin-bottom: 5px;
}
.day-head b {
  flex: 0 0 auto;
  padding: 2px 6px;
  border-radius: 999px;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 10px;
}
.day-head strong {
  color: #0f172a;
  font-size: 11px;
}
.day-kps {
  color: #475569;
  font-size: 9px;
}
ul {
  margin: 5px 0 4px 15px;
  padding: 0;
  color: #334155;
  font-size: 8.8px;
  line-height: 1.42;
}
.goal {
  color: #374151;
  font-size: 8.8px;
}
.parent-panel {
  margin-top: 9px;
  padding: 9px 12px;
  border: 1px solid #fed7aa;
  border-radius: 10px;
  background: #fff7ed;
}
.parent-panel h2 { margin: 0 0 6px; color: #c2410c; }
.parent-panel ol {
  margin: 0 0 0 18px;
  padding: 0;
  color: #7c2d12;
  font-size: 10.2px;
  line-height: 1.65;
}
@media print {
  @page {
    size: A4;
    margin: 0;
  }
  .no-print { display: none !important; }
  .print-root { background: #fff; }
  .print-page {
    width: 210mm;
    height: 297mm;
    min-height: 297mm;
    margin: 0;
    padding: 12mm;
    box-shadow: none;
    overflow: hidden;
  }
  body {
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
}
</style>
