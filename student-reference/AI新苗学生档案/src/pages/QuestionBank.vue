<template>
  <div class="student-bank-page">
    <template v-if="!previewOpen">
    <section class="student-bank-hero">
      <div>
        <h1>学习资料</h1>
        <p>教师分发、自主上传和系统生成的学习内容统一保存在这里。</p>
      </div>
      <div class="hero-actions">
        <a-button @click="refreshAll">刷新</a-button>
        <a-button type="primary" :disabled="!session.isBound" @click="uploadOpen = true">自主上传</a-button>
      </div>
    </section>

    <a-alert
      v-if="!session.isBound"
      type="warning"
      show-icon
      message="请先绑定真实学生档案"
      description="学习资料按学校学生身份保存，演示档案不能上传或接收资料。"
    />

    <section class="student-bank-library">
      <div class="library-filters">
        <div class="query-filters">
          <a-select v-model:value="sourceCategory" class="filter-select" @change="onSourceCategoryChange">
            <a-select-option value="all">全部来源</a-select-option>
            <a-select-option v-for="source in summary.by_source" :key="source.source_category" :value="source.source_category">
              {{ source.label }}
            </a-select-option>
          </a-select>
          <a-select v-model:value="nodeKind" class="filter-select" @change="resetAndLoadNodes">
            <a-select-option value="all">全部层级</a-select-option>
            <a-select-option value="folder">文件夹</a-select-option>
            <a-select-option value="file">文件</a-select-option>
            <a-select-option value="question">题目</a-select-option>
          </a-select>
          <a-input v-model:value="keywordDraft" class="search-input" allow-clear placeholder="按资料名称搜索" @press-enter="applyKeyword" />
          <a-button @click="applyKeyword">查询</a-button>
        </div>
      </div>

      <a-spin :spinning="loading">
        <div class="bank-table-wrap">
          <table class="bank-table">
            <thead>
              <tr>
                <th>资料</th>
                <th>层级</th>
                <th>题库</th>
                <th>子项 / 题数</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody v-if="displayRows.length">
              <tr v-for="node in displayRows" :key="node.node_uid">
                <td>
                  <div class="resource-title" :style="{ paddingLeft: `${node.treeDepth * 24}px` }">
                    <button
                      v-if="node.node_kind === 'folder'"
                      class="expand-button"
                      type="button"
                      :aria-label="expandedNodeIds.has(node.node_uid) ? '收起文件夹' : '展开文件夹'"
                      @click="toggleFolder(node)"
                    >{{ expandedNodeIds.has(node.node_uid) ? '−' : '+' }}</button>
                    <span class="resource-icon">{{ kindIcon(node.node_kind) }}</span>
                    <b :title="displayNodeTitle(node)">{{ displayNodeTitle(node) }}</b>
                    <a-tag v-if="node.content_type === 'pending_upload'" color="orange">待审核</a-tag>
                    <span
                      v-if="node.has_practiced"
                      class="practiced-chip"
                      :title="practiceStatusTitle(node)"
                    >已做</span>
                  </div>
                </td>
                <td><span class="kind-chip">{{ kindLabel(node) }}</span></td>
                <td>
                  <span :class="['origin-chip', node.content_type === 'source_category_folder' ? '' : node.student_content_origin === 'teacher_distributed' ? 'distributed' : node.student_content_origin === 'ai_generated' ? 'generated' : 'uploaded']">
                    {{ originLabel(node) }}
                  </span>
                </td>
                <td>{{ node.node_kind === 'file' ? (node.question_count || 0) : (node.child_count || 0) }}</td>
                <td>
                  <div class="node-actions">
                    <a-button v-if="node.node_kind === 'file'" size="small" @click="openPreview(node)">进入</a-button>
                    <a-button
                      v-if="node.can_delete"
                      size="small"
                      danger
                      :loading="deletingNodeUid === node.node_uid"
                      @click="confirmDeleteNode(node)"
                    >删除</a-button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
          <a-empty v-if="!loading && !displayRows.length" description="暂无资料，可调整来源、层级或搜索条件" />
        </div>
      </a-spin>
    </section>
    </template>

    <section v-else class="student-preview-layout">
      <div class="student-preview-panel">
        <header class="student-preview-head">
          <div>
            <h2>{{ previewData?.page_title || previewData?.paper?.paper_title || previewTitle }}</h2>
            <p>{{ previewData?.paper?.subject_name || '' }}{{ previewData?.paper?.subject_name ? ' · ' : '' }}{{ previewQuestionCount ? `${previewQuestionCount} 题` : '未解析题目' }}</p>
          </div>
          <a-tag>{{ sourceCategoryLabel(previewData?.node) }}</a-tag>
        </header>
        <a-spin :spinning="previewLoading">
          <QuestionBlockPreview
            v-if="previewQuestionBlocks.length"
            class="qb-page-html"
            :questions="previewQuestionBlocks"
            :show-all-answers="previewShowAllAnswers"
          />
          <div v-else-if="!previewLoading && previewData?.questions?.length" class="fallback-question-list">
            <article v-for="(question, index) in previewData.questions" :key="question.qid || index" class="fallback-question">
              <div class="fallback-question-head">
                <b>第{{ question.question_no || index + 1 }}题</b>
                <a-tag color="blue">{{ formatQuestionTypeLabel(question.qtype || question.question_type) }}</a-tag>
              </div>
              <div v-html="question.stem_html_tex || question.stem_resolved || question.stem_html || question.stem || ''"></div>
            </article>
          </div>
          <div v-else-if="!previewLoading && previewOriginalFiles.length" class="fallback-question-list">
            <p>资料已接收，尚未解析题目。可以查看或下载原文件。</p>
            <article v-for="file in previewOriginalFiles" :key="file.url" class="fallback-question">
              <a :href="originalFileUrl(file.url)" :download="file.name" target="_blank" rel="noopener">下载 {{ file.name }}</a>
              <img v-if="/\.(png|jpe?g|webp|gif|bmp)$/i.test(file.name)" :src="originalFileUrl(file.url)" :alt="file.name" style="display:block;max-width:100%;height:auto;margin-top:12px" />
            </article>
          </div>
          <a-empty v-else-if="!previewLoading" description="当前资料暂无可预览内容" />
        </a-spin>
      </div>

      <aside class="preview-side">
        <a-button class="preview-back" @click="closePreview">返回资料库</a-button>

        <a-card :bordered="false" class="preview-side-card">
          <template #title>答案显示</template>
          <div class="preview-answer-actions">
            <a-button type="primary" size="small" :disabled="previewShowAllAnswers" @click="previewShowAllAnswers = true">全部展开</a-button>
            <a-button size="small" :disabled="!previewShowAllAnswers" @click="previewShowAllAnswers = false">全部收起</a-button>
          </div>
        </a-card>

        <a-card :bordered="false" class="preview-side-card preview-mistake-card">
          <template #title>
            <div class="preview-mistake-title">
              <span>答题判定</span>
              <a-button
                type="primary"
                size="small"
                class="preview-mark-rest-correct"
                :disabled="previewJudgementReadonly || previewUnjudgedCount === 0 || submittingPreviewMistakes"
                @click="markPreviewUnjudgedCorrect"
              >剩余一键判对<span v-if="previewUnjudgedCount"> ({{ previewUnjudgedCount }})</span></a-button>
            </div>
          </template>
          <div class="preview-mistake-help">{{ previewJudgementReadonly ? '已载入原卷对错记录，订正题仍计错；审核通过后可提交判定。' : '每题选择“对”或“错”；未判定的题不会提交。' }}</div>
          <div class="preview-mistake-list">
            <div
              v-for="item in previewMistakeItems"
              :key="item.key"
              class="preview-mistake-choice"
              :class="{
                'is-correct': previewCorrectItemKeys.has(item.key),
                'is-wrong': previewMistakeChecked[item.key],
              }"
            >
              <span class="preview-mistake-item" :class="`preview-mistake-item--level-${item.level || 0}`">{{ item.label }}</span>
              <span class="preview-judgement-actions" role="group" :aria-label="`${item.label}判定`">
                <button
                  type="button"
                  class="preview-judgement-btn preview-judgement-btn--correct"
                  :class="{ 'is-selected': previewCorrectItemKeys.has(item.key) }"
                  :aria-pressed="previewCorrectItemKeys.has(item.key)"
                  :disabled="previewJudgementReadonly"
                  @click="setPreviewItemJudgement(item.key, 'correct')"
                >对</button>
                <button
                  type="button"
                  class="preview-judgement-btn preview-judgement-btn--wrong"
                  :class="{ 'is-selected': !!previewMistakeChecked[item.key] }"
                  :aria-pressed="!!previewMistakeChecked[item.key]"
                  :disabled="previewJudgementReadonly"
                  @click="setPreviewItemJudgement(item.key, 'wrong')"
                >错</button>
              </span>
            </div>
          </div>
          <a-button
            type="primary"
            size="small"
            block
            :disabled="previewJudgementReadonly || !previewJudgedAttemptItems.length"
            :loading="submittingPreviewMistakes"
            @click="submitPreviewMistakes"
          >
            提交判定结果
          </a-button>
        </a-card>
      </aside>
    </section>

    <a-modal v-model:open="uploadOpen" title="自主上传学习资料" :confirm-loading="uploading" @ok="submitUpload">
      <a-form layout="vertical">
        <a-form-item label="资料名称">
          <a-input v-model:value="uploadTitle" placeholder="可不填，默认使用文件夹名称" />
        </a-form-item>
        <a-form-item label="题库资料文件夹" required>
          <div class="upload-picker-grid">
            <label class="upload-picker upload-picker-primary">
              <b>选择本地文件夹</b>
              <span>保留 JSON 与图片子目录</span>
              <input class="upload-hidden-input" type="file" multiple webkitdirectory directory @change="selectUploadFiles" />
            </label>
            <label class="upload-picker">
              <b>选择本地文件</b>
              <span>Word、PDF、JSON 或图片</span>
              <input class="upload-hidden-input" type="file" multiple accept=".pdf,.doc,.docx,.json,image/*" @change="selectUploadFiles" />
            </label>
          </div>
          <div v-if="uploadFiles.length" class="upload-selection">已选择 {{ uploadSelectionLabel }}</div>
          <div class="upload-folder-help">选择包含 page.json 的文件夹，题目图片、答案图片等子目录会一并上传。</div>
        </a-form-item>
        <a-alert type="info" show-icon message="上传后可在用户上传中查看题目与答案，审核通过后可提交答题判定。" />
      </a-form>
    </a-modal>

  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { message, Modal } from 'ant-design-vue'
import { useSession } from '@/stores/session'
import request from '@/api/request'
import QuestionBlockPreview from '@/components/QuestionBlockPreview.vue'
import type { QuestionBlockItem } from '@/components/QuestionBlockPreview.vue'
import { stripLeadingQuestionNumber } from '@question-block-shared/question-preview-renderer.js'
import { fetchGeneratedRealPaperDetail, type RealPaper, type RealQuestion } from '@/api/realPapers'
import { getRealPaperRenderer, type MistakeItem } from '@/utils/realPaperRenderers'
import { readStudentViewPreferences, writeStudentViewPreferences } from '@/utils/viewPreferences'
import {
  buildJudgedAttemptRecords,
  buildMistakeCheckedMap,
  buildSelectedMistakeRecords,
} from '@/utils/mistakeAttemptRecords'
import {
  deleteStudentGeneratedQuestionBankNode,
  fetchStudentQuestionBankNodes,
  fetchStudentQuestionBankPreview,
  fetchStudentQuestionBankSummary,
  importStudentQuestionBankFolder,
  uploadStudentQuestionBankFolder,
  type StudentQuestionBankNode,
  type StudentQuestionBankSummary,
} from '@/api/questionBank'

const session = useSession()
const route = useRoute()
const nodes = ref<StudentQuestionBankNode[]>([])
const summary = reactive<StudentQuestionBankSummary>({
  total: 0,
  by_kind: {},
  by_origin: {},
  by_source: [],
})
type DisplayNode = StudentQuestionBankNode & { treeDepth: number }
const expandedNodeIds = ref(new Set<string>())
const childrenByParent = reactive<Record<string, StudentQuestionBankNode[]>>({})
const loading = ref(false)
const uploading = ref(false)
const uploadOpen = ref(false)
const uploadTitle = ref('')
const sourcePath = ref('')
const uploadFiles = ref<File[]>([])
const uploadSelectionLabel = ref('')
// 默认展示完整资料库，避免把 AI生成目录隐藏在单一来源筛选之外。
const contentOrigin = 'all'
const sourceCategory = ref('all')
const nodeKind = ref('all')
const keywordDraft = ref('')
const keyword = ref('')
const previewOpen = ref(false)
const previewLoading = ref(false)
const previewTitle = ref('资料预览')
const previewData = ref<any>(null)
const previewOriginalFiles = computed(() => Array.isArray(previewData.value?.original_files) ? previewData.value.original_files : [])
function originalFileUrl(path: string) {
  const identity = identityParams()
  const url = new URL(path, window.location.origin)
  if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/student/question-bank/')) return ''
  if (identity) {
    url.searchParams.set('student_id', String(identity.student_id))
    url.searchParams.set('account_key', identity.account_key)
  }
  return url.toString()
}
const previewJudgementReadonly = computed(() => previewData.value?.can_practice === false)
const previewShowAllAnswers = ref(false)
const previewMistakeChecked = ref<Record<string, boolean>>({})
const previewCorrectItemKeys = ref(new Set<string>())
const previewServerMistakeQids = ref(new Set<string>())
const submittingPreviewMistakes = ref(false)
const openedGeneratedBookId = ref('')
const deletingNodeUid = ref('')

const previewQuestionCount = computed(() => {
  const data = previewData.value || {}
  return Number(data.page_record_count ?? data.questions?.length ?? 0) || 0
})

const preparedPreviewHtml = computed(() => {
  const data = previewData.value || {}
  const identity = identityParams()
  return identity ? prepareTeacherPreviewHtml(String(data.page_html || ''), identity) : ''
})

const previewPaperId = computed(() => {
  const node = previewData.value?.node as Partial<StudentQuestionBankNode> | undefined
  if (node?.resource_table === 'learning_practice_books' && node.resource_id) {
    return `book-${node.resource_id}`
  }
  return String(
    previewData.value?.paper?.paper_id
    || node?.node_uid
    || previewData.value?.assets_node_uid
    || ''
  )
})

const previewPaper = computed<RealPaper | null>(() => {
  const paper = previewData.value?.paper
  if (!paper) return null
  return {
    ...paper,
    subject: paper.subject || paper.subject_name || '',
    paper_id: paper.paper_id || previewPaperId.value,
  } as RealPaper
})

const previewPaperRenderer = computed(() => getRealPaperRenderer(previewPaper.value, previewPaperId.value))

const usesSequentialGeneratedNumbering = computed(() => {
  const node = previewData.value?.node as Partial<StudentQuestionBankNode> | undefined
  return String(node?.source_category || '').startsWith('ai_generated')
    || node?.student_content_origin === 'ai_generated'
    || node?.resource_table === 'learning_practice_books'
})

function previewAnswerContent(value: unknown): string {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(previewAnswerContent).filter(Boolean).join('\n\n')
  if (!value || typeof value !== 'object') return ''
  const record = value as Record<string, unknown>
  for (const key of ['answer_html', 'answer', 'answer_text', 'html', 'text', 'content']) {
    const content = previewAnswerContent(record[key])
    if (content.trim()) return content
  }
  return ''
}

function normalizePreviewOptions(options: unknown) {
  if (!Array.isArray(options)) return []
  return options.map((option: any) => (
    option && typeof option === 'object'
      ? { label: String(option.label || ''), html: previewOptionHtml(option) }
      : { label: '', html: String(option || '') }
  ))
}

type PreviewRealQuestion = RealQuestion & {
  source_qno?: string
  display_qno?: string
  source_grading?: { state?: string; corrected?: boolean; note?: string }
}

const previewRealQuestions = computed<PreviewRealQuestion[]>(() => {
  const rows = Array.isArray(previewData.value?.questions) ? previewData.value.questions : []
  const questions = rows.map((question: any, index: number) => ({
    ...question,
    qid: String(question.qid || index + 1),
    paper_id: String(question.paper_id || previewPaperId.value),
    qno: String(question.question_no || question.qno || index + 1),
    source_qno: String(question.source_qno || question.question_no || question.qno || index + 1),
    index: Number(question.index || index + 1),
    section: String(question.section || ''),
    qtype: String(question.qtype || question.question_type || ''),
    difficulty: String(question.difficulty || ''),
    source: String(question.source || ''),
    stem: String(question.stem_html_tex || question.stem_resolved || question.stem_html || question.stem || ''),
    options: normalizePreviewOptions(question.options),
    answer: previewAnswerContent(question.answer_html || question.answer || question.answer_text),
    analysis: previewAnswerContent(question.analysis_html || question.analysis),
    knowledge_tags: Array.isArray(question.knowledge_tags) ? question.knowledge_tags : [],
    sub_questions: Array.isArray(question.sub_questions)
      ? question.sub_questions.map((sub: any, subIndex: number) => ({
          ...sub,
          qid: String(sub.qid || `${question.qid || index + 1}-sub${subIndex + 1}`),
          qno: String(sub.qno || sub.no || subIndex + 1),
          label: String(sub.label || `${question.question_no || question.qno || index + 1}-${sub.qno || sub.no || subIndex + 1}`),
          stem: String(sub.stem_html_tex || sub.stem_html || sub.stem || ''),
          options: normalizePreviewOptions(sub.options),
          answer: String(sub.answer_html || sub.answer || ''),
          analysis: String(sub.analysis_html || sub.analysis || ''),
        }))
      : [],
    images_map: question.images_map || {},
    images_map_full: question.images_map_full || {},
    images_index: question.images_index || [],
    assets_base: question.assets_base || previewData.value?.assets_base || '',
  })).sort((left, right) => (
    questionTypeSortRank(left.qtype) - questionTypeSortRank(right.qtype)
    || left.index - right.index
  ))

  if (!usesSequentialGeneratedNumbering.value) return questions
  return questions.map((question, index) => ({
    ...question,
    // 显示题号与题源题号分开：qno 仍用于小问解析和提交定位。
    display_qno: String(index + 1),
  }))
})

function previewOptionHtml(option: unknown): string {
  if (option && typeof option === 'object') {
    const value = option as Record<string, unknown>
    return String(value.html ?? value.text ?? value.content ?? '')
  }
  return String(option ?? '')
}

function previewAnswerHtml(question: RealQuestion) {
  // JSON uploads can keep the entire worked solution in answer. Preserve it,
  // including any 解析/详解 sections, alongside legacy answer-image markup.
  const answer = String(question.answer || '').trim()
  const analysis = String(question.analysis || '').trim()
  if (!answer && !analysis) return ''
  return [
    answer ? `<div class="qb-answer-value"><b>答案：</b>${answer}</div>` : '',
    analysis ? `<div class="qb-analysis-value"><b>解析：</b>${analysis}</div>` : '',
  ].filter(Boolean).join('')
}

function formatQuestionTypeLabel(value: unknown): string {
  const text = String(value || '').trim()
  const compact = text.replace(/\s+/g, '')
  if (!compact || /^(?:未分类|未知|unknown|null|none)$/i.test(compact)) return '其他'
  if (/多选|多项选择|multiple[_-]?choice/i.test(compact)) return '多选题'
  if (/单选|单项选择|single[_-]?choice/i.test(compact)) return '单选题'
  if (/填空|blank|fill[_-]?in/i.test(compact)) return '填空题'
  if (/实验|探究|experiment/i.test(compact)) return '实验题'
  if (/判断|是非|true[_-]?false|judg/i.test(compact)) return '判断题'
  if (/解答|计算|证明|综合|主观|solution|subjective/i.test(compact)) return '解答题'
  if (/选择|choice/i.test(compact)) return '单选题'
  if (/^(?:其他|其它|other)$/i.test(compact)) return '其他'
  return text
}

function questionTypeSortRank(value: unknown): number {
  const order: Record<string, number> = {
    单选题: 0,
    多选题: 1,
    填空题: 2,
    实验题: 3,
    解答题: 4,
  }
  return order[formatQuestionTypeLabel(value)] ?? 5
}

const previewQuestionBlocks = computed<QuestionBlockItem[]>(() => previewRealQuestions.value.map((question, index) => ({
  qid: String(question.qid || index + 1),
  qno: String(question.display_qno || question.qno || index + 1),
  index: Number(question.index || index + 1),
  qtype: question.qtype ? formatQuestionTypeLabel(question.qtype) : '',
  stem: usesSequentialGeneratedNumbering.value
    ? stripLeadingQuestionNumber(previewPaperRenderer.value.questionStem(question))
    : previewPaperRenderer.value.questionStem(question),
  options: previewPaperRenderer.value.questionOptions(question),
  subQuestions: previewPaperRenderer.value.renderableSubQuestions(question).map((sub) => ({
    qid: sub.qid,
    qno: sub.qno,
    stem: previewPaperRenderer.value.subQuestionStem(sub),
    options: previewPaperRenderer.value.subQuestionOptions(sub),
  })),
  answerHtml: previewAnswerHtml(question),
  imagesMap: question.images_map,
  imagesMapFull: question.images_map_full,
  imagesIndex: question.images_index,
  assetsBase: question.assets_base || previewData.value?.assets_base,
  paperId: String(question.paper_id || previewPaperId.value),
  assetQuery: identityParams() || undefined,
})))

type PreviewNumbering = { display: string; source: string }

const previewNumberingByQid = computed(() => {
  const numbering = new Map<string, PreviewNumbering[]>()
  if (!usesSequentialGeneratedNumbering.value) return numbering
  const append = (qid: string, value: PreviewNumbering) => {
    if (!qid) return
    const values = numbering.get(qid) || []
    values.push(value)
    numbering.set(qid, values)
  }
  previewRealQuestions.value.forEach((question) => {
    const qid = String(question.qid || '')
    const value = {
      display: String(question.display_qno || question.qno || ''),
      source: String(question.source_qno || question.qno || ''),
    }
    append(qid, value)
    const subQuestions = question.sub_questions || []
    subQuestions.forEach((sub) => append(String(sub.qid || ''), value))
  })
  return numbering
})

function numberingForMistakeItem(item: any, rawLabel: string): PreviewNumbering | undefined {
  const qid = String(item.parent_qid || item.parentQid || item.qid || '')
  const candidates = previewNumberingByQid.value.get(qid) || []
  if (candidates.length <= 1) return candidates[0]
  const sourceNo = String(item.paper_question_no || item.questionNo || item.question_no || rawLabel)
  return candidates.find(({ source }) => (
    sourceNo === source
    || sourceNo.startsWith(`${source}-`)
    || sourceNo.startsWith(`${source}（`)
    || rawLabel === source
    || rawLabel.startsWith(`${source}-`)
    || rawLabel.startsWith(`${source}（`)
  )) || candidates[0]
}

function sequentialMistakeLabel(rawLabel: string, level: number, numbering?: PreviewNumbering): string {
  if (!numbering) return rawLabel
  if (level <= 0) return numbering.display
  if (numbering.source && rawLabel.startsWith(numbering.source)) {
    const suffix = rawLabel.slice(numbering.source.length)
    if (suffix) return `${numbering.display}${suffix}`
  }
  if (rawLabel.startsWith(numbering.display)) return rawLabel
  return rawLabel ? `${numbering.display}-${rawLabel}` : numbering.display
}

const previewMistakeItems = computed<MistakeItem[]>(() => {
  const data = previewData.value || {}
  const backendItems = Array.isArray(data.mistake_items) ? data.mistake_items : []
  const rawItems = backendItems.length
    ? data.mistake_items
    : previewPaperRenderer.value.mistakeItems(previewRealQuestions.value)
  return rawItems
    .map((item: any) => {
      const rawLabel = String(item.label || item.question_no || '')
      const level = Number(item.level || 0)
      const numbering = numberingForMistakeItem(item, rawLabel)
      return {
        key: String(item.item_key || item.key || ''),
        label: sequentialMistakeLabel(rawLabel, level, numbering),
        qid: String(item.qid || item.parent_qid || item.parentQid || ''),
        parentQid: String(item.parent_qid || item.parentQid || ''),
        parentKey: String(item.parent_key || item.parentKey || ''),
        level,
        itemType: item.item_type || item.itemType || 'question',
        // 界面使用新题号，提交时仍用题源中的原始题号定位试题。
        questionNo: numbering?.source
          || String(item.paper_question_no || item.questionNo || item.question_no || item.label || ''),
      }
    })
    .filter((item: MistakeItem) => Boolean(item.key && item.label && item.qid))
})

const previewJudgedAttemptItems = computed(() => buildJudgedAttemptRecords(
  previewMistakeItems.value,
  previewMistakeChecked.value,
  previewCorrectItemKeys.value,
))

const previewUnjudgedCount = computed(() => previewMistakeItems.value.filter((item) => (
  !previewMistakeChecked.value[item.key] && !previewCorrectItemKeys.value.has(item.key)
)).length)

const selectedPreviewMistakes = computed(() => (
  buildSelectedMistakeRecords(previewMistakeItems.value, previewMistakeChecked.value)
))

const displayRows = computed<DisplayNode[]>(() => {
  const rows: DisplayNode[] = []
  const appendRows = (items: StudentQuestionBankNode[], depth: number) => {
    sortResourceNodes(items).forEach((item) => {
      rows.push({ ...item, treeDepth: depth })
      if (expandedNodeIds.value.has(item.node_uid)) {
        appendRows(childrenByParent[item.node_uid] || [], depth + 1)
      }
    })
  }
  appendRows(nodes.value, 0)
  return rows
})

const resourceNumberCollator = new Intl.Collator('zh-CN', {
  numeric: true,
  sensitivity: 'base',
})

function resourceSequence(title: string) {
  const match = String(title || '').match(/(?:专题|第)?\s*0*(\d{1,4})/)
  return match ? Number(match[1]) : null
}

function sortResourceNodes(items: StudentQuestionBankNode[]) {
  return [...items].sort((left, right) => {
    const kindOrder = { folder: 0, file: 1, question: 2 }
    const kindDifference = kindOrder[left.node_kind] - kindOrder[right.node_kind]
    if (kindDifference) return kindDifference
    if (left.content_type === 'generated_practice_batch' && right.content_type === 'generated_practice_batch') {
      const timeDifference = String(right.created_at || '').localeCompare(String(left.created_at || ''))
      if (timeDifference) return timeDifference
    }
    const leftSequence = resourceSequence(left.title)
    const rightSequence = resourceSequence(right.title)
    if (leftSequence !== null && rightSequence !== null && leftSequence !== rightSequence) {
      return leftSequence - rightSequence
    }
    if (leftSequence !== null && rightSequence === null) return -1
    if (leftSequence === null && rightSequence !== null) return 1
    return resourceNumberCollator.compare(String(left.title || ''), String(right.title || ''))
  })
}

function identityParams() {
  if (!session.studentId || !session.account?.account_key) return null
  return { student_id: session.studentId, account_key: session.account.account_key }
}

async function loadSummary() {
  const identity = identityParams()
  if (!session.isBound || !identity) return
  const response: any = await fetchStudentQuestionBankSummary(identity)
  const data = response?.data || response
  summary.total = Number(data?.total || 0)
  summary.by_kind = data?.by_kind || {}
  summary.by_origin = data?.by_origin || {}
  summary.by_source = data?.by_source || []
}

async function loadNodes() {
  const identity = identityParams()
  if (!session.isBound || !identity) {
    nodes.value = []
    return
  }
  loading.value = true
  try {
    const response: any = await fetchStudentQuestionBankNodes({
      ...identity,
      parent_node_uid: '',
      node_kind: nodeKind.value,
      source_category: sourceCategory.value,
      content_origin: contentOrigin,
      q: keyword.value,
    })
    nodes.value = response?.data?.items || response?.items || []
    await openRequestedGeneratedBook()
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '学习资料加载失败')
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  try {
    await Promise.all([loadSummary(), loadNodes()])
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '学习资料刷新失败')
  }
}

function onSourceCategoryChange(value: string) {
  sourceCategory.value = value
  resetAndLoadNodes()
}

function applyKeyword() {
  keyword.value = keywordDraft.value.trim()
  resetAndLoadNodes()
}

function saveQuestionBankPreferences() {
  writeStudentViewPreferences(session, 'question-bank', {
    sourceCategory: sourceCategory.value,
    nodeKind: nodeKind.value,
    keyword: keyword.value,
  })
}

function clearExpandedNodes() {
  expandedNodeIds.value = new Set()
  Object.keys(childrenByParent).forEach((key) => delete childrenByParent[key])
}

function resetAndLoadNodes() {
  saveQuestionBankPreferences()
  clearExpandedNodes()
  return loadNodes()
}

function confirmDeleteNode(node: StudentQuestionBankNode) {
  const isBatch = node.content_type === 'generated_practice_batch'
  Modal.confirm({
    title: `确认删除“${displayNodeTitle(node)}”？`,
    content: isBatch
      ? '将删除该批次文件夹及其中全部练习，删除后无法恢复。'
      : '将删除该练习及其中全部题目，删除后无法恢复。',
    okText: '确认删除',
    cancelText: '取消',
    okType: 'danger',
    async onOk() {
      const identity = identityParams()
      if (!identity) {
        message.warning('未找到已绑定的学生身份')
        return
      }
      deletingNodeUid.value = node.node_uid
      try {
        const response: any = await deleteStudentGeneratedQuestionBankNode(node.node_uid, identity)
        const data = response?.data || response
        const deletedCount = Number(data?.deleted_count || 0)
        message.success(isBatch ? `已删除该批次的 ${deletedCount} 套练习` : '练习已删除')
        clearExpandedNodes()
        await refreshAll()
      } catch (error: any) {
        const code = String(error?.response?.data?.error || '')
        const text = code === 'student_generated_delete_forbidden'
          ? '该内容不是学生自主生成，不能删除'
          : (code || error?.message || '删除失败')
        message.error(text)
        throw error
      } finally {
        deletingNodeUid.value = ''
      }
    },
  })
}

async function toggleFolder(node: StudentQuestionBankNode) {
  const next = new Set(expandedNodeIds.value)
  if (next.has(node.node_uid)) {
    next.delete(node.node_uid)
    expandedNodeIds.value = next
    return
  }
  if (!childrenByParent[node.node_uid]) {
    const identity = identityParams()
    if (!identity) return
    try {
      const response: any = await fetchStudentQuestionBankNodes({
        ...identity,
        parent_node_uid: node.node_uid,
        node_kind: nodeKind.value,
        source_category: sourceCategory.value,
        content_origin: contentOrigin,
        q: keyword.value,
      })
      childrenByParent[node.node_uid] = response?.data?.items || response?.items || []
    } catch (error: any) {
      message.error(error?.response?.data?.error || error?.message || '文件夹加载失败')
      return
    }
  }
  next.add(node.node_uid)
  expandedNodeIds.value = next
}

function kindLabel(node: StudentQuestionBankNode) {
  if (node.content_type === 'source_category_folder') return '来源分类'
  return ({ folder: '文件夹', file: '文件', question: '题目' } as const)[node.node_kind] || '资料'
}

function displayNodeTitle(node?: Partial<StudentQuestionBankNode> | null) {
  if (node?.source_category === 'video_explanation' && node?.content_type === 'source_category_folder') {
    return '专属讲义'
  }
  return String(node?.title || '未命名资料')
}

function sourceCategoryLabel(node?: Partial<StudentQuestionBankNode> | null) {
  if (node?.source_category === 'video_explanation') return '专属讲义'
  if (node?.source_category === 'ai_generated' && node?.source_label) return String(node.source_label)
  return String(node?.source_category_label || node?.source_label || '资料')
}

function kindIcon(kind: StudentQuestionBankNode['node_kind']) {
  return ({ folder: '夹', file: '卷', question: '题' } as const)[kind] || '资'
}

function originLabel(node: StudentQuestionBankNode) {
  if (node.content_type === 'source_category_folder') return '学习资料 · 来源分类'
  if (node.student_content_origin === 'ai_generated') {
    return `AI生成 · ${String(node.source_label || '生成练习')}`
  }
  return node.student_content_origin === 'teacher_distributed' ? '学习资料 · 教师分发' : '学习资料 · 自主上传'
}

function practiceStatusTitle(node: StudentQuestionBankNode) {
  const current = Number(node.current_item_count || 0)
  const judged = Number(node.judged_item_count || 0)
  const last = String(node.last_practiced_at || '').trim()
  return [current ? `已判定 ${judged}/${current} 题` : '全部题目已判定', last ? `最近：${last}` : '']
    .filter(Boolean)
    .join('；')
}

function prepareTeacherPreviewHtml(rawHtml: string, identity: { student_id: string | number; account_key: string }) {
  if (!rawHtml) return ''
  const document = new DOMParser().parseFromString(rawHtml, 'text/html')
  // A source album may reuse the same qid at multiple positions (for example
  // question 3 and question 82). A single qid -> number map lets the later
  // occurrence overwrite the earlier one, which makes the visible numbering
  // look randomly ordered. Keep an occurrence queue for every qid instead.
  const questionNosByQid = new Map<string, string[]>()
  previewRealQuestions.value.forEach((question, index) => {
    const qid = String(question.qid || '')
    if (!qid) return
    const numbers = questionNosByQid.get(qid) || []
    numbers.push(String(question.qno || question.index || index + 1))
    questionNosByQid.set(qid, numbers)
  })
  document.querySelectorAll('script, style, iframe, object, embed, link, meta').forEach((element) => element.remove())
  const noisySelector = [
    '.ques-additional', '.look-more-src', '.quest-source', '.ques-source', '.source-info', '.source',
    '.operate', '.operation', '.actions', '.similar', '.collect', '.basket', '.wrong', '.recommend',
    '.item.knowlegde', '.item.knowledge', '.exam-item__info',
  ].join(',')
  document.querySelectorAll(noisySelector).forEach((element) => element.remove())
  document.querySelectorAll('a').forEach((element) => {
    const span = document.createElement('span')
    span.innerHTML = element.innerHTML
    span.className = 'qb-page-text-link'
    element.replaceWith(span)
  })
  document.querySelectorAll('img').forEach((image) => {
    const src = image.getAttribute('src') || ''
    if (!src.includes('/api/student/question-bank/nodes/') || !src.includes('/assets/')) return
    const url = new URL(src, window.location.origin)
    url.searchParams.set('student_id', String(identity.student_id))
    url.searchParams.set('account_key', identity.account_key)
    image.setAttribute('src', `${url.pathname}${url.search}`)
  })
  document.querySelectorAll('.tk-quest-item').forEach((item, index) => {
    const qid = String(
      item.getAttribute('questionid')
      || item.getAttribute('data-question-id')
      || item.getAttribute('data-qid')
      || item.getAttribute('data-sys-id')
      || `${previewPaperId.value}-${index + 1}`
    )
    const questionNumbers = questionNosByQid.get(qid)
    const questionNo = questionNumbers?.shift() || String(index + 1)
    item.setAttribute('data-qb-qid', qid)
    item.setAttribute('data-qb-question-no', questionNo)
    const number = document.createElement('span')
    number.className = 'qb-question-no'
    number.textContent = `${questionNo}.`
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'qb-answer-toggle'
    button.textContent = previewShowAllAnswers.value ? '收起答案' : '展开答案'
    item.prepend(button)
    item.prepend(number)
  })
  return document.body.innerHTML
}

function loadPreviewMistakeState() {
  const stateByKey = new Map<string, string>(
    (previewData.value?.attempt_states || []).map((item: any) => [String(item.item_key || ''), String(item.state || '')])
  )
  if (previewJudgementReadonly.value) {
    const sourceByQid = new Map(previewRealQuestions.value.map(question => [question.qid, question.source_grading?.state]))
    for (const item of previewMistakeItems.value) {
      if (stateByKey.has(item.key)) continue
      const parentQid = item.parentQid || item.qid
      const state = sourceByQid.get(item.qid) || sourceByQid.get(parentQid)
      // A correct parent confirms all its sub-questions. A wrong parent does
      // not establish which sub-question was wrong without a specific record.
      if (state === 'correct' || (state === 'wrong' && item.qid === parentQid)) {
        stateByKey.set(item.key, state)
      }
    }
  }
  previewServerMistakeQids.value = new Set(
    (previewData.value?.mistake_qids || []).map((qid: unknown) => String(qid))
  )
  previewMistakeChecked.value = buildMistakeCheckedMap(previewMistakeItems.value, (item) => (
    stateByKey.get(item.key) === 'wrong'
    ||
    previewServerMistakeQids.value.has(item.key)
    || previewServerMistakeQids.value.has(item.qid)
  ))
  previewCorrectItemKeys.value = new Set(
    previewMistakeItems.value
      .filter((item) => stateByKey.get(item.key) === 'correct')
      .map((item) => item.key)
  )
}

function setPreviewItemJudgement(itemKey: string, result: 'correct' | 'wrong') {
  if (previewJudgementReadonly.value) return
  const nextCorrect = new Set(previewCorrectItemKeys.value)
  const nextWrong = { ...previewMistakeChecked.value }
  nextCorrect.delete(itemKey)
  nextWrong[itemKey] = false
  if (result === 'correct') nextCorrect.add(itemKey)
  if (result === 'wrong') nextWrong[itemKey] = true
  previewCorrectItemKeys.value = nextCorrect
  previewMistakeChecked.value = nextWrong
}

function markPreviewUnjudgedCorrect() {
  if (previewJudgementReadonly.value) return
  const next = new Set(previewCorrectItemKeys.value)
  for (const item of previewMistakeItems.value) {
    if (!previewMistakeChecked.value[item.key] && !next.has(item.key)) next.add(item.key)
  }
  previewCorrectItemKeys.value = next
}

async function submitPreviewMistakes() {
  if (previewJudgementReadonly.value) return
  if (!session.studentId || !previewPaperId.value) {
    message.warning('未找到学生身份或资料标识，无法提交错题记录')
    return
  }
  if (!previewJudgedAttemptItems.value.length) {
    message.info('请先为题目选择“对”或“错”，或将剩余题一键判对')
    return
  }
  submittingPreviewMistakes.value = true
  try {
    const sourceCategory = String(previewData.value?.node?.source_category || '').trim()
    const sourceLabel = String(
      previewData.value?.node?.source_category_label
      || previewData.value?.node?.source_label
      || ''
    ).trim()
    const response: any = await request.post('/attempt/submit-paper', {
      student_id: session.studentId,
      subject: previewData.value?.paper?.subject_name || previewData.value?.paper?.subject || '数学',
      source: 'student_question_bank',
      source_category: sourceCategory,
      source_label: sourceLabel,
      scene_type: 'student_question_bank',
      paper_id: previewPaperId.value,
      paper_title: previewData.value?.page_title || previewData.value?.paper?.paper_title || previewTitle.value,
      attempt_items: previewJudgedAttemptItems.value,
    }, { timeout: 60000 })
    if (response?.ok === false) throw new Error(response.error || '提交失败')
    previewData.value.mistake_qids = selectedPreviewMistakes.value.map((item) => item.item_key)
    previewServerMistakeQids.value = new Set(selectedPreviewMistakes.value.map((item) => item.item_key))
    await refreshAll()
    message.success(`已提交 ${previewJudgedAttemptItems.value.length} 个题项，其中错题 ${selectedPreviewMistakes.value.length} 个`)
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '提交错题记录失败')
  } finally {
    submittingPreviewMistakes.value = false
  }
}

async function openPreview(node: StudentQuestionBankNode) {
  const identity = identityParams()
  if (!identity) return
  previewOpen.value = true
  previewLoading.value = true
  previewTitle.value = node.title
  previewData.value = null
  previewShowAllAnswers.value = false
  previewMistakeChecked.value = {}
  previewCorrectItemKeys.value = new Set()
  try {
    if (node.resource_table === 'learning_practice_books' && node.resource_id) {
      const generated = await fetchGeneratedRealPaperDetail(node.resource_id, { student_id: session.studentId })
      if (generated?.ok === false) throw new Error('生成练习加载失败')
      previewData.value = {
        node,
        page_title: generated.paper?.paper_title || node.title,
        page_record_count: generated.questions.length,
        paper: generated.paper,
        questions: generated.questions,
        mistake_qids: generated.mistakeQids,
        attempt_states: generated.attemptStates,
      }
    } else {
      const response: any = await fetchStudentQuestionBankPreview(node.node_uid, identity)
      previewData.value = response?.data || response
    }
    loadPreviewMistakeState()
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '资料预览加载失败')
  } finally {
    previewLoading.value = false
  }
}

async function fetchGeneratedChildren(parentNodeUid: string) {
  if (childrenByParent[parentNodeUid]) return childrenByParent[parentNodeUid]
  const identity = identityParams()
  if (!identity) return []
  const response: any = await fetchStudentQuestionBankNodes({
    ...identity,
    parent_node_uid: parentNodeUid,
    node_kind: 'all',
    source_category: 'ai_generated',
    content_origin: contentOrigin,
    q: '',
  })
  const items = response?.data?.items || response?.items || []
  childrenByParent[parentNodeUid] = items
  return items
}

async function findGeneratedBookNode(
  parentNodeUid: string,
  bookId: string,
  ancestorNodeUids: string[] = [],
  visited = new Set<string>(),
): Promise<{ node: StudentQuestionBankNode; ancestorNodeUids: string[] } | null> {
  if (!parentNodeUid || visited.has(parentNodeUid)) return null
  visited.add(parentNodeUid)
  const children = await fetchGeneratedChildren(parentNodeUid)
  for (const child of children) {
    if (
      child.node_kind === 'file'
      && child.resource_table === 'learning_practice_books'
      && String(child.resource_id || '') === bookId
    ) {
      return { node: child, ancestorNodeUids }
    }
    if (child.node_kind !== 'folder') continue
    const found = await findGeneratedBookNode(
      child.node_uid,
      bookId,
      [...ancestorNodeUids, child.node_uid],
      visited,
    )
    if (found) return found
  }
  return null
}

async function openRequestedGeneratedBook() {
  const bookId = String(route.query.book_id || '').trim()
  if (!bookId || openedGeneratedBookId.value === bookId) return
  const aiRoot = nodes.value.find((node) => (
    node.source_category === 'ai_generated'
    && node.content_type === 'source_category_folder'
  ))
  if (!aiRoot) return
  const found = await findGeneratedBookNode(aiRoot.node_uid, bookId)
  if (found) {
    expandedNodeIds.value = new Set([aiRoot.node_uid, ...found.ancestorNodeUids])
    openedGeneratedBookId.value = bookId
    await openPreview(found.node)
    return
  }
  message.warning('未找到对应的生成练习')
}

function closePreview() {
  previewOpen.value = false
  previewData.value = null
  previewShowAllAnswers.value = false
  previewMistakeChecked.value = {}
  previewCorrectItemKeys.value = new Set()
  previewServerMistakeQids.value = new Set()
}

async function submitUpload() {
  const identity = identityParams()
  if (!session.isBound || !identity) {
    message.warning('请先绑定真实学生档案')
    return
  }
  if (!uploadFiles.value.length && !sourcePath.value.trim()) {
    message.warning('请选择题库资料文件夹')
    return
  }
  uploading.value = true
  try {
    let response: any
    if (uploadFiles.value.length) {
      const form = new FormData()
      form.append('student_id', String(identity.student_id))
      form.append('account_key', String(identity.account_key))
      form.append('title', uploadTitle.value.trim())
      form.append('grade_id', String(session.student?.grade_id || 1))
      uploadFiles.value.forEach((file) => {
        form.append('files', file, file.name)
        form.append('relative_paths', file.webkitRelativePath || file.name)
      })
      response = await uploadStudentQuestionBankFolder(form)
    } else {
      response = await importStudentQuestionBankFolder({
        ...identity,
        source_path: sourcePath.value.trim(),
        title: uploadTitle.value.trim(),
        grade_id: session.student?.grade_id || 1,
      })
    }
    const count = Number(response?.data?.question_count || response?.question_count || 0)
    message.success(`资料已提交审核${count ? `，共 ${count} 题` : ''}`)
    uploadOpen.value = false
    uploadTitle.value = ''
    sourcePath.value = ''
    uploadFiles.value = []
    uploadSelectionLabel.value = ''
    await refreshAll()
  } catch (error: any) {
    message.error(error?.response?.data?.error || error?.message || '资料上传失败')
  } finally {
    uploading.value = false
  }
}

function selectUploadFiles(event: Event) {
  const input = event.target as HTMLInputElement
  uploadFiles.value = Array.from(input.files || [])
  const root = String(uploadFiles.value[0]?.webkitRelativePath || '').split('/')[0]
  uploadSelectionLabel.value = root
    ? `文件夹：${root}（${uploadFiles.value.length} 个文件）`
    : `${uploadFiles.value.length} 个文件`
}

onMounted(async () => {
  await session.init()
  const saved = readStudentViewPreferences(session, 'question-bank', {
    sourceCategory: 'all',
    nodeKind: 'all',
    keyword: '',
  })
  sourceCategory.value = String(saved.sourceCategory || 'all')
  nodeKind.value = ['all', 'folder', 'file', 'question'].includes(String(saved.nodeKind))
    ? String(saved.nodeKind)
    : 'all'
  keyword.value = String(saved.keyword || '')
  keywordDraft.value = keyword.value
  const querySource = String(route.query.source_category || '')
  if (querySource) sourceCategory.value = querySource
  saveQuestionBankPreferences()
  await refreshAll()
})
</script>

<style scoped>
.student-bank-page { display: grid; gap: 18px; color: #10233f; }
.upload-picker-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.upload-picker { position: relative; display: grid; width: 100%; gap: 5px; overflow: hidden; padding: 13px 14px; border: 1px solid #d9e2ef; border-radius: 8px; background: #fff; color: #24415f; text-align: left; cursor: pointer; }
.upload-picker-primary { border-color: #70a5eb; background: #eff6ff; }
.upload-picker span { color: #667085; font-size: 12px; }
.upload-hidden-input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.upload-selection { margin-top: 8px; color: #1769e0; font-size: 13px; }
.upload-folder-help { margin-top: 7px; color: #667085; font-size: 12px; }
.student-bank-hero, .student-bank-library { border: 1px solid #e1e8f1; border-radius: 12px; background: #fff; }
.student-bank-hero { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 22px 24px; }
.student-bank-hero h1 { margin: 0; color: #10233f; }
.student-bank-hero h1 { font-size: 28px; }
.student-bank-hero p { margin: 7px 0 0; color: #667085; }
.hero-actions { display: flex; gap: 10px; }
.student-bank-library { overflow: hidden; }
.library-filters { display: grid; gap: 14px; padding: 18px 22px; border-bottom: 1px solid #e8edf4; background: #fbfcfe; }
.query-filters { display: grid; grid-template-columns: 170px 150px minmax(220px, 1fr) auto; gap: 10px; }
.filter-select, .search-input { width: 100%; }
.bank-table-wrap { min-height: 210px; overflow-x: auto; padding: 0 22px 20px; }
.bank-table { width: 100%; min-width: 980px; border-collapse: collapse; text-align: left; }
.bank-table th { padding: 14px 12px; border-bottom: 1px solid #dfe6ef; background: #f5f7fa; color: #344054; font-weight: 700; }
.bank-table td { padding: 14px 12px; border-bottom: 1px solid #e8edf4; color: #344054; vertical-align: middle; }
.bank-table tbody tr:hover { background: #f7faff; }
.node-actions { display: flex; align-items: center; gap: 8px; white-space: nowrap; }
.resource-title { display: flex; align-items: center; gap: 9px; min-width: 240px; }
.resource-title b { max-width: 300px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #172033; }
.practiced-chip { display: inline-flex; align-items: center; min-height: 24px; padding: 0 8px; flex: 0 0 auto; border: 1px solid #b7eb8f; border-radius: 999px; background: #f6ffed; color: #389e0d; font-size: 12px; font-weight: 700; }
.expand-button { width: 28px; height: 28px; flex: 0 0 auto; border: 1px solid #aac4e8; border-radius: 6px; background: #eef5ff; color: #1769e0; cursor: pointer; }
.resource-icon { display: grid; width: 34px; height: 34px; place-items: center; flex: 0 0 auto; border-radius: 8px; background: #fff4cf; color: #996c00; font-weight: 700; }
.kind-chip, .origin-chip { display: inline-flex; align-items: center; min-height: 28px; padding: 0 9px; border-radius: 6px; font-size: 13px; white-space: nowrap; }
.kind-chip { border: 1px solid #dce4ee; background: #f5f7fa; color: #667085; }
.origin-chip.distributed { border: 1px solid #91caff; background: #e6f4ff; color: #0958d9; }
.origin-chip.generated { border: 1px solid #d3adf7; background: #f9f0ff; color: #531dab; }
.origin-chip.uploaded { border: 1px solid #b7eb8f; background: #f6ffed; color: #389e0d; }
.bank-table code { padding: 3px 7px; border-radius: 5px; background: #eef3f8; color: #175aa8; white-space: nowrap; }
.muted { color: #98a2b3; }
.student-preview-layout { display: grid; grid-template-columns: minmax(0, 1fr) 292px; align-items: start; gap: 16px; }
.student-preview-panel { min-width: 0; overflow: hidden; border: 1px solid #e1e8f1; border-radius: 12px; background: #fff; }
.student-preview-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; padding: 18px 22px; border-bottom: 1px solid #e8edf4; }
.student-preview-head > div:first-child { display: grid; gap: 8px; }
.student-preview-head h2, .student-preview-head p { margin: 0; }
.student-preview-head p { color: #667085; }
.preview-side { position: sticky; top: 16px; display: grid; gap: 14px; }
.preview-back { width: 100%; height: 40px; font-weight: 600; }
.preview-side-card { border: 1px solid #e5edf8; border-radius: 8px; box-shadow: 0 4px 14px rgba(15, 23, 42, .04); }
.preview-side-card :deep(.ant-card-head) { min-height: 44px; padding: 0 16px; border-bottom-color: #eef2f7; }
.preview-side-card :deep(.ant-card-head-title) { padding: 12px 0; font-size: 15px; font-weight: 700; }
.preview-side-card :deep(.ant-card-body) { padding: 14px 16px; }
.preview-answer-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.preview-mistake-help { margin-bottom: 10px; color: #6b7280; font-size: 12px; line-height: 1.6; }
.preview-mistake-title { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.preview-mistake-title :deep(.preview-mark-rest-correct) { height: 30px; padding-inline: 11px; border-radius: 6px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.preview-mistake-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px 8px; max-height: calc(100vh - 390px); min-height: 170px; overflow-y: auto; padding: 2px 2px 12px 0; }
.preview-mistake-choice { display: grid; grid-template-columns: minmax(0, 1fr) 80px; align-items: center; gap: 6px; min-width: 0; }
.preview-mistake-item { min-width: 0; overflow: visible; overflow-wrap: anywhere; word-break: break-all; white-space: normal; font-size: 13px; line-height: 1.25; }
.preview-mistake-item--level-2 { color: #4b5563; }
.preview-judgement-actions { display: inline-flex; flex: 0 0 80px; width: 80px; height: 30px; overflow: hidden; border: 1px solid #cbd5e1; border-radius: 7px; background: #fff; }
.preview-judgement-btn { flex: 1 1 50%; min-width: 0; height: 100%; padding: 0; border: 0; border-radius: 0; background: transparent; color: #64748b; font-size: 12px; font-weight: 600; cursor: pointer; transition: background-color .16s ease, color .16s ease; }
.preview-judgement-btn--wrong { border-left: 2px solid #94a3b8; }
.preview-judgement-btn:not(:disabled):hover { background: #eff6ff; color: #1677ff; }
.preview-judgement-btn:disabled { cursor: default; }
.preview-judgement-btn:focus-visible { position: relative; z-index: 1; outline: 2px solid #1677ff; outline-offset: -2px; }
.preview-judgement-btn--correct.is-selected { background: #f0fdf4; color: #15803d; }
.preview-judgement-btn--wrong.is-selected { background: #fff1f0; color: #cf1322; }
.fallback-question-list { display: grid; gap: 14px; padding: 20px 24px; }
.fallback-question { padding: 16px; border: 1px solid #e5ebf3; border-radius: 7px; }
.fallback-question-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.fallback-question-head :deep(.ant-tag) { margin-inline-end: 0; font-weight: 600; }
:deep(.ant-empty) { margin: 42px 0; }
@media (max-width: 900px) {
  .query-filters { grid-template-columns: 1fr 1fr; }
  .search-input { grid-column: span 2; }
  .student-preview-layout { grid-template-columns: 1fr; }
  .preview-side { position: static; grid-row: 1; grid-template-columns: 1fr 1fr; }
  .preview-back { grid-column: 1 / -1; }
  .preview-mistake-list { max-height: 220px; min-height: 0; }
}
@media (max-width: 600px) {
  .student-bank-page { gap: 12px; }
  .student-bank-hero { align-items: stretch; flex-direction: column; padding: 18px; }
  .student-bank-hero h1 { font-size: 24px; }
  .hero-actions > * { flex: 1; }
  .library-filters { padding: 15px 17px; }
  .query-filters { grid-template-columns: 1fr; }
  .search-input { grid-column: auto; }
  .bank-table-wrap { padding-inline: 12px; }
  .student-preview-head { flex-direction: column; padding: 16px; }
  .preview-side { grid-template-columns: 1fr; }
  .preview-back { grid-column: auto; }
  .question-bank-preview { padding: 14px; }
}
</style>
