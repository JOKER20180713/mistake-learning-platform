<template>
  <div ref="rootEl" class="question-bank-preview" :class="{ 'is-all-expanded': showAllAnswers }" @click="handleQuestionClick">
    <div v-if="html" v-html="html" />
    <article
      v-else
      v-for="(question, index) in questions"
      :key="question.qid || index"
      class="tk-quest-item"
      :data-qb-qid="question.qid"
    >
      <div class="qb-question-head">
        <a-checkbox
          v-if="selectable"
          :checked="Boolean(selected[question.qid])"
          @click.stop
          @update:checked="setSelected(question.qid, Boolean($event))"
        />
        <span class="qb-question-no">{{ question.qno || question.index || index + 1 }}.</span>
        <a-tag v-if="question.qtype" color="blue" class="qb-question-type">{{ question.qtype }}</a-tag>
        <span v-if="mistakeLabelsByQid[question.qid]?.length" class="qb-mistake-labels">
          <span class="qb-mistake-title">错小问</span>
          <a-tag v-for="label in mistakeLabelsByQid[question.qid]" :key="label" color="red">{{ label }}</a-tag>
        </span>
        <button v-if="question.answerHtml" type="button" class="qb-answer-toggle">
          {{ showAllAnswers ? '收起答案' : '展开答案' }}
        </button>
      </div>
      <QuestionPreview
        :stem="question.stem"
        :options="question.options"
        :images-map="question.imagesMap"
        :images-map-full="question.imagesMapFull"
        :images-index="question.imagesIndex"
        :assets-base="question.assetsBase"
        :paper-id="question.paperId"
        :asset-query="question.assetQuery"
      />
      <div v-if="question.subQuestions?.length" class="qb-sub-question-list">
        <div v-for="sub in question.subQuestions" :key="sub.qid || sub.qno" class="qb-sub-question">
          <QuestionPreview
            :stem="sub.stem"
            :options="sub.options"
            :images-map="question.imagesMap"
            :images-map-full="question.imagesMapFull"
            :images-index="question.imagesIndex"
            :assets-base="question.assetsBase"
            :paper-id="question.paperId"
            :asset-query="question.assetQuery"
            compact
          />
        </div>
      </div>
      <div v-if="question.answerHtml" class="item answer">
        <QuestionPreview
          :stem="question.answerHtml"
          :images-map="question.imagesMap"
          :images-map-full="question.imagesMapFull"
          :images-index="question.imagesIndex"
          :assets-base="question.assetsBase"
          :paper-id="question.paperId"
          :asset-query="question.assetQuery"
        />
      </div>
    </article>
  </div>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import QuestionPreview from '@/components/QuestionPreview.vue'
import type { RealImageIndexItem } from '@/api/realPapers'
import { renderMathJaxIn } from '@/utils/mathjax'

export type QuestionBlockSubItem = {
  qid?: string
  qno?: string
  stem: string
  options?: string[]
}

export type QuestionBlockItem = {
  qid: string
  qno?: string
  index?: number
  qtype?: string
  stem: string
  options?: string[]
  answerHtml?: string
  subQuestions?: QuestionBlockSubItem[]
  imagesMap?: Record<string, string>
  imagesMapFull?: Record<string, string>
  imagesIndex?: RealImageIndexItem[]
  assetsBase?: string
  paperId?: string
  assetQuery?: Record<string, string | number | undefined>
}

const props = withDefaults(defineProps<{
  html?: string
  questions?: QuestionBlockItem[]
  showAllAnswers?: boolean
  selectable?: boolean
  selected?: Record<string, boolean>
  mistakeLabelsByQid?: Record<string, string[]>
}>(), {
  html: '', questions: () => [], showAllAnswers: false, selectable: false,
  selected: () => ({}), mistakeLabelsByQid: () => ({}),
})

const emit = defineEmits<{ 'update:selected': [value: Record<string, boolean>] }>()
const rootEl = ref<HTMLElement | null>(null)

async function renderQuestionMath() {
  await nextTick()
  if (!rootEl.value?.isConnected) return
  try {
    await renderMathJaxIn(rootEl.value)
  } catch (error) {
    console.warn('[QuestionBlockPreview] MathJax render skipped:', error)
  }
}

watch(
  () => [props.questions, props.html, props.showAllAnswers],
  renderQuestionMath,
  { deep: true, immediate: true },
)

function setSelected(qid: string, checked: boolean) {
  emit('update:selected', { ...props.selected, [qid]: checked })
}

function handleQuestionClick(event: MouseEvent) {
  const target = event.target as HTMLElement
  const question = target.closest('.tk-quest-item') as HTMLElement | null
  if (!question || target.closest('a, input, select, textarea, .ant-checkbox-wrapper')) return
  if (props.showAllAnswers) return
  if (!question.querySelector('.item.answer, .item.analysis, .exam-answer, .exam-analysis')) return
  if (target.closest('.qb-answer-toggle')) event.preventDefault()
  question.classList.toggle('is-answer-open')
  const button = question.querySelector('.qb-answer-toggle')
  if (button) button.textContent = question.classList.contains('is-answer-open') ? '收起答案' : '展开答案'
}
</script>

<style scoped>
.question-bank-preview { display: block; padding: 22px 28px 30px; color: #111827; line-height: 1.75; }
.question-bank-preview :deep(.tk-quest-item) { position: relative; margin: 0; padding: 14px 16px; overflow: hidden; border: 1px solid #e5ebf3; border-radius: 7px; background: #fff; cursor: pointer; }
.question-bank-preview :deep(.tk-quest-item:last-child) { margin-bottom: 0; }
.question-bank-preview :deep(.tk-quest-item:hover) { border-color: #8fbdff; background: #fbfdff; }
.qb-question-head { display: flex; align-items: center; gap: 10px; min-height: 34px; margin-bottom: 8px; }
.question-bank-preview :deep(.qb-question-no) { display: inline-block; margin: 0 8px 8px 0; color: #111827; font-size: 16px; font-weight: 700; line-height: 1.75; vertical-align: top; }
.qb-question-head .qb-question-no { margin-bottom: 0; }
.qb-question-type { flex: 0 0 auto; margin-inline-end: 0; font-weight: 600; }
.qb-mistake-labels { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
.qb-mistake-title { color: #64748b; font-size: 13px; font-weight: 700; }
.qb-mistake-labels :deep(.ant-tag) { margin-inline-end: 0; }
.question-bank-preview :deep(.qb-answer-toggle) { float: right; margin: 0 0 8px 12px; padding: 4px 12px; border: 1px solid #d5dfec; border-radius: 6px; background: #fff; color: #344054; cursor: pointer; }
.qb-question-head .qb-answer-toggle { float: none; flex: 0 0 auto; margin: 0 0 0 auto; }
.qb-sub-question-list { display: grid; gap: 12px; margin: 12px 0 0 24px; }
.item.answer { white-space: pre-line; }
.qb-sub-question { padding: 10px 12px; border-left: 3px solid #e5edf8; background: #fbfdff; }
.question-bank-preview :deep(.tk-quest-item::after) { display: block; clear: both; content: ''; }
.question-bank-preview :deep(.tk-quest-item .item.answer),
.question-bank-preview :deep(.tk-quest-item .item.analysis),
.question-bank-preview :deep(.tk-quest-item .exam-answer),
.question-bank-preview :deep(.tk-quest-item .exam-analysis) { display: none; width: 100% !important; min-width: 100% !important; max-width: none !important; clear: both; box-sizing: border-box; }
.question-bank-preview :deep(.tk-quest-item.is-answer-open .item.answer),
.question-bank-preview :deep(.tk-quest-item.is-answer-open .item.analysis),
.question-bank-preview :deep(.tk-quest-item.is-answer-open .exam-answer),
.question-bank-preview :deep(.tk-quest-item.is-answer-open .exam-analysis),
.question-bank-preview.is-all-expanded :deep(.tk-quest-item .item.answer),
.question-bank-preview.is-all-expanded :deep(.tk-quest-item .item.analysis),
.question-bank-preview.is-all-expanded :deep(.tk-quest-item .exam-answer),
.question-bank-preview.is-all-expanded :deep(.tk-quest-item .exam-analysis) { display: block; }
.question-bank-preview :deep(table) { max-width: 100%; border-collapse: collapse; }
.question-bank-preview :deep(img:not([src*="formula"]):not([src*="/formula/"]):not([data-image-type="formula"])) { display: block; width: auto; height: auto !important; max-width: 100% !important; object-fit: contain !important; margin: 10px 0; }
.question-bank-preview :deep(.item.answer img:not([data-image-type="formula"])),
.question-bank-preview :deep(.item.analysis img:not([data-image-type="formula"])),
.question-bank-preview :deep(.exam-answer img:not([data-image-type="formula"])),
.question-bank-preview :deep(.exam-analysis img:not([data-image-type="formula"])) { display: block !important; width: 100% !important; min-width: 100% !important; max-width: 100% !important; height: auto !important; max-height: none !important; margin: 12px 0 !important; object-fit: contain !important; }
.question-bank-preview :deep(img[data-qb-render-w]) { width: var(--qb-image-width) !important; max-width: 100% !important; height: auto !important; max-height: none !important; }
.question-bank-preview :deep(img[src*="formula"]),
.question-bank-preview :deep(img[src*="/formula/"]),
.question-bank-preview :deep(img[data-image-type="formula"]) { display: inline-block !important; width: auto !important; height: auto !important; min-width: 0 !important; max-width: 100% !important; max-height: none !important; margin: 0 2px !important; object-fit: contain !important; }
.question-bank-preview :deep(.item.answer img),
.question-bank-preview :deep(.item.analysis img),
.question-bank-preview :deep(.exam-answer img),
.question-bank-preview :deep(.exam-analysis img) { display: block !important; width: 100% !important; min-width: 100% !important; max-width: 100% !important; height: auto !important; margin: 12px 0 !important; }
@media (max-width: 600px) { .question-bank-preview { padding: 14px; } .qb-question-head { align-items: flex-start; flex-wrap: wrap; } }
</style>
