<template>
  <div class="question-preview" :class="{ 'question-preview--compact': compact }" ref="rootEl">
    <!-- 题干 -->
    <div class="text-[14px] leading-7 mathjax" v-html="safeStem"></div>

    <!-- 选项（ABCD 原样保留） -->
    <div
      v-if="normOptions.length"
      class="question-options"
      :class="{
        'question-options--image': hasImageOptions,
        'question-options--long': hasLongOptions,
      }"
    >
      <div
        v-for="(html, i) in normOptions"
        :key="i"
        class="question-option mathjax"
        v-html="html"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { renderMathJaxIn } from '@/utils/mathjax'
import type { RealImageIndexItem } from '@/api/realPapers'
import { renderQuestionPreviewContent } from '@question-block-shared/question-preview-renderer.js'
import { applyQuestionImageFallbackSizes } from '@question-block-shared/image-policy.js'

const props = defineProps<{
  stem: string
  options?: string[]
  compact?: boolean
  imagesIndex?: RealImageIndexItem[]
  imagesMapFull?: Record<string, string>
  imagesMap?: Record<string, string>
  assetsBase?: string
  paperId?: string
  assetQuery?: Record<string, string | number | undefined>
}>()

const rootEl = ref<HTMLElement | null>(null)
const compact = computed(() => props.compact === true)
// v3 曾与错误的 SVG MIME 响应一起被浏览器长期缓存。切换版本可立即
// 淘汰旧缓存；后端同时要求公式资源每次用 ETag 重新验证，避免再次发生。
const FORMULA_ASSET_VERSION = '4'

function proxyQuestionAsset(src: string): string {
  if (/^https?:/i.test(src) && props.paperId) {
    try {
      const url = new URL(src)
      const pathname = decodeURIComponent(url.pathname).replace(/\\/g, '/')
      // Private material assets already have an owner-checked route. Keep it
      // so appendAssetQuery can attach the student's identity below.
      if (url.origin === window.location.origin && pathname.startsWith('/api/student/question-bank/nodes/')) return src
      const match = pathname.match(/\/(question_images|options_images)\/(.+)$/i)
      if (match) {
        const resourcePath = `${match[1]}/${match[2]}`
          .split('/')
          .map((part) => encodeURIComponent(part))
          .join('/')
        return `/api/real-papers/${encodeURIComponent(props.paperId)}/assets/${resourcePath}`
      }
    } catch {
      // Keep the original URL if it cannot be normalized.
    }
  }
  return src
}

function appendAssetQuery(src: string): string {
  const query = props.assetQuery
  if (!src || !query || !Object.keys(query).length || src.startsWith('data:')) return src
  try {
    const url = new URL(src, window.location.origin)
    if (url.origin !== window.location.origin) return src
    if (!url.pathname.startsWith('/api/student/question-bank/nodes/')) return src
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== null && String(value) !== '') url.searchParams.set(key, String(value))
    })
    return url.origin === window.location.origin ? `${url.pathname}${url.search}${url.hash}` : url.toString()
  } catch {
    return src
  }
}

function normalizeImgSrc(relative: string): string {
  let source = String(relative || '').replace(/\\/g, '/')
  if (!source) return source
  if (/^(?:https?:|data:)/i.test(source) || source.startsWith('/') || source.startsWith('file:///')) {
    return appendAssetQuery(proxyQuestionAsset(source))
  }
  let base = String(props.assetsBase || '').replace(/\\/g, '/').trim()
  if (!base) return source
  if (!base.endsWith('/')) base += '/'
  while (source.startsWith('../')) {
    base = base.replace(/\/[^/]+\/$/, '/')
    source = source.slice(3)
  }
  if (source.startsWith('./')) source = source.slice(2)
  if (/\/out\/$/i.test(base) && source.startsWith('assets/')) base = base.replace(/\/out\/$/i, '/')
  try {
    const absoluteBase = new URL(base, window.location.origin)
    return appendAssetQuery(proxyQuestionAsset(new URL(source, absoluteBase).toString()))
  } catch {
    return appendAssetQuery(base + source)
  }
}

const rendered = computed(() => renderQuestionPreviewContent({
  stem: props.stem,
  options: props.options,
  imagesIndex: props.imagesIndex,
  imagesMapFull: props.imagesMapFull,
  imagesMap: props.imagesMap,
  resolveAssetUrl: normalizeImgSrc,
  versionFormulaAsset: (src: string, isFormula: boolean) => {
    if (!isFormula || !src || src.startsWith('data:')) return src
    try {
      const url = new URL(src, window.location.origin)
      url.searchParams.set('formula_asset_v', FORMULA_ASSET_VERSION)
      return url.origin === window.location.origin
        ? `${url.pathname}${url.search}${url.hash}`
        : url.toString()
    } catch {
      return `${src}${src.includes('?') ? '&' : '?'}formula_asset_v=${FORMULA_ASSET_VERSION}`
    }
  },
}))

const safeStem = computed(() => rendered.value.stemHtml)
const normOptions = computed(() => rendered.value.optionsHtml)
const hasImageOptions = computed(() => rendered.value.hasImageOptions)
const hasLongOptions = computed(() => rendered.value.hasLongOptions)

async function rerender() {
  await nextTick()
  applyQuestionImageFallbackSizes(rootEl.value)
  await renderMathJaxIn(rootEl.value)
}
watch(rendered, rerender, { immediate: true })
</script>

<style scoped>
.question-preview {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  overflow-wrap: anywhere;
  word-break: break-word;
  /* 大量题目列表时，浏览器可跳过屏幕外题目的绘制，减少首屏卡顿 */
  content-visibility: auto;
  contain-intrinsic-size: 120px;
}

.question-preview > .mathjax {
  max-width: 100%;
  min-width: 0;
}

.question-preview :deep(*) {
  max-width: 100%;
  box-sizing: border-box;
}

.question-preview :deep(p),
.question-preview :deep(div),
.question-preview :deep(span) {
  overflow-wrap: anywhere;
  word-break: break-word;
}

/* 优先使用题目资产自带的尺寸，只在超出题块时等比缩小。 */
.question-preview :deep(img){
  max-width: 100% !important;
  max-height: none !important;
  width: auto;
  height: auto;
  object-fit: contain !important;
}

.question-preview > .mathjax :deep(img:not([src*="formula"])) {
  display: block;
  margin: 10px auto 4px;
  border: 1px solid #edf1f7;
  border-radius: 4px;
  background: #fff;
}

.question-preview > .mathjax :deep(img:not([src*="formula"]) ~ img:not([src*="formula"])) {
  max-width: 100% !important;
  max-height: none !important;
}

.question-preview :deep(img[src*="formula"]) {
  display: inline-block;
  max-width: 100% !important;
  max-height: none !important;
  margin: 0 2px;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.question-preview :deep(img[data-image-type="formula"]) {
  display: inline-block;
  max-width: 100% !important;
  max-height: none !important;
  margin: 0 2px;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.question-preview > .mathjax :deep(img[data-image-type="image"][data-image-part="stem"]) {
  max-width: 100% !important;
  max-height: none !important;
}

.question-preview--compact > .mathjax :deep(img:not([src*="formula"])) {
  display: inline-block;
  margin: 4px 6px;
  vertical-align: middle;
}

.question-preview--compact > .mathjax :deep(img[data-image-type="image"][data-image-part="stem"]),
.question-preview--compact > .mathjax :deep(img:not([src*="formula"])) {
  max-width: min(100%, 180px) !important;
  max-height: 135px !important;
}

.question-preview--compact > .mathjax :deep(img[data-image-type="image"][data-image-part^="opt"]),
.question-preview--compact .question-option :deep(img:not([src*="formula"])) {
  max-width: min(100%, 120px) !important;
  max-height: 90px !important;
}

.question-preview > .mathjax :deep(img[data-image-type="image"][data-image-part^="opt"]) {
  max-width: 100% !important;
  max-height: none !important;
}

.question-preview :deep(img[data-qb-render-w]) {
  width: var(--qb-image-width) !important;
  max-width: 100% !important;
  height: auto !important;
  max-height: none !important;
}

.question-preview :deep(mjx-container:not([display="true"])) {
  vertical-align: -0.12em;
  max-width: 100%;
  overflow-x: auto;
  overflow-y: hidden;
}

.question-preview :deep(.physics-sub-no) {
  display: inline-block;
  min-width: 2.4em;
  margin-top: 8px;
  margin-right: 4px;
  font-weight: 500;
}

.question-options,
.question-preview :deep(.embedded-question-options) {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  column-gap: 34px;
  row-gap: 10px;
  margin-top: 10px;
  align-items: start;
}

.question-options--long,
.question-preview :deep(.embedded-question-options.question-options--long) {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.question-options--image,
.question-preview :deep(.embedded-question-options.question-options--image) {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px 28px;
}

.question-option,
.question-preview :deep(.embedded-question-option) {
  min-width: 0;
  max-width: 100%;
  line-height: 1.8;
  break-inside: avoid;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.question-option :deep(img),
.question-preview :deep(.embedded-question-option img) {
  display: block;
  max-width: calc(100% - 4px) !important;
  max-height: none !important;
  width: auto;
  height: auto;
  object-fit: contain !important;
  margin-top: 8px;
}

.question-option :deep(img[src*="formula"]),
.question-option :deep(img[data-image-type="formula"]),
.question-preview :deep(.embedded-question-option img[src*="formula"]),
.question-preview :deep(.embedded-question-option img[data-image-type="formula"]) {
  max-width: calc(100% - 16px) !important;
  margin-right: 0;
  margin-left: 0;
}

.question-option :deep(mjx-container),
.question-preview :deep(.embedded-question-option mjx-container) {
  max-width: 100%;
  overflow-x: auto;
  overflow-y: hidden;
}
/* 表格可见且不撑破布局 */
.question-preview :deep(table){
  border-collapse: collapse;
  margin: 8px 0;
  max-width: 100%;
  display: block;
  overflow-x: auto;
  table-layout: auto;
}
.question-preview :deep(td),
.question-preview :deep(th){
  border: 1px solid #000;
  padding: 4px 6px;
  vertical-align: middle;
}
/* 不强制 $$→行内，仅去外边距保证紧凑 */
.question-preview :deep(mjx-container[display="true"]){
  display: block;
  margin: 0;
  max-width: 100%;
  overflow-x: auto;
  overflow-y: hidden;
}

@media (max-width: 900px) {
  .question-options,
  .question-options--long,
  .question-options--image,
  .question-preview :deep(.embedded-question-options) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 560px) {
  .question-options,
  .question-options--long,
  .question-options--image,
  .question-preview :deep(.embedded-question-options) {
    grid-template-columns: 1fr;
  }
}
</style>
