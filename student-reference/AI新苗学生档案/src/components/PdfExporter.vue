<template>
  <span style="display:none"></span>
</template>

<script setup lang="ts">
import { exportPracticeBookPdfInBrowser } from '@question-block-shared/practice-book-pdf.mjs'

type QView = {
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

const props = defineProps<{
  title: string
  questions: QView[]
}>()

async function doExport() {
  return exportPracticeBookPdfInBrowser({
    title: props.title || '练习题（导出）',
    questions: Array.isArray(props.questions) ? props.questions : [],
  })
}

defineExpose({ export: doExport })
</script>
