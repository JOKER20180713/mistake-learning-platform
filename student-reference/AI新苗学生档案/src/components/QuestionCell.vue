<template>
  <div class="question-cell">
    <div class="inline-flex items-start gap-2">
      <a-button type="text" size="small" class="!px-1" @click="toggle">
        {{ expanded ? '－' : '＋' }}
      </a-button>
      <a
        role="button"
        tabindex="0"
        @click.prevent="toggle"
        @keydown.enter.prevent="toggle"
        @keydown.space.prevent="toggle"
      >
        {{ qid }}
      </a>
    </div>

    <transition name="fade">
      <div v-show="expanded" class="mt-2 pl-6" @click.stop @keydown.stop>
        <a-card size="small" :loading="loading" :bordered="true" class="!bg-white">
          <template v-if="error">
            <a-alert type="error" :message="error" show-icon />
          </template>
          <template v-else>
            <QuestionPreview
              v-if="question"
              :key="String(qid)"
              :stem="question.stem"
              :options="question.options"
              :images-map="question.imagesMap"
              :images-map-full="question.imagesMapFull"
              :assets-base="question.assetsBase"
              :paper-id="question.paperId"
            />
            <a-empty v-else description="暂无题面数据" />
          </template>
        </a-card>
      </div>
    </transition>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import QuestionPreview from '@/components/QuestionPreview.vue'
import { getQuestionByQid } from '@/api/questions'
import { useSession } from '@/stores/session'

const props = defineProps<{ qid: string | number }>()
const session = useSession()

const expanded = ref(false)
const loading = ref(false)
const error = ref<string | null>(null)
const question = ref<{
  stem: string
  options: string[]
  imagesMap?: Record<string, string>
  imagesMapFull?: Record<string, string>
  assetsBase?: string
  paperId?: string
} | null>(null)

/** 统一末尾斜杠 + 反斜杠为正斜杠（仅轻量规范，不做路径推导） */
function normalizeBase(base?: string): string | undefined {
  if (!base) return undefined
  let b = String(base).replace(/\\/g, '/').trim()
  if (!b.endsWith('/')) b += '/'
  return b
}

/** 统一 images_map 的路径分隔符为正斜杠（仅清洗，不参与拼接） */
function normalizeImagesMap(map?: Record<string, string>): Record<string, string> | undefined {
  if (!map) return undefined
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(map)) out[k] = String(v || '').replace(/\\/g, '/').trim()
  return out
}

async function fetchQuestion() {
  if (!props.qid) return
  loading.value = true
  error.value = null
  try {
    const sid = session.student?.id ? String(session.student.id) : undefined

    // getQuestionByQid 返回拍平后的对象（stem / options 已可直接 v-html 渲染）
    const data = await getQuestionByQid(String(props.qid), sid)

    question.value = {
      stem: data.stem || '',
      options: Array.isArray(data.options) ? data.options : [],
      imagesMap: normalizeImagesMap(data.images_map) || {},
      imagesMapFull: normalizeImagesMap(data.images_map_full),
      // ★ 仅使用后端的 assets_base，不做任何兜底推导
      assetsBase: normalizeBase((data as any).assets_base),
      paperId: String(data.paper_id || ''),
    }
  } catch (e) {
    console.error('[QuestionCell] fetch error:', e)
    error.value = '题目获取失败'
    message.error('题目获取失败')
  } finally {
    loading.value = false
  }
}

function toggle() {
  expanded.value = !expanded.value
  if (expanded.value && !question.value) fetchQuestion()
}

watch(
  () => props.qid,
  () => {
    expanded.value = false
    question.value = null
    error.value = null
    loading.value = false
  }
)
</script>

<style scoped>
.fade-enter-active, .fade-leave-active { transition: opacity .15s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
