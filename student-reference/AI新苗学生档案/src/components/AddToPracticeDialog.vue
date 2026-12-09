<template>
  <a-modal
    :open="open"
    title="添加到自主练习"
    @ok="onOk"
    @cancel="onClose"
    :confirm-loading="submitting"
    ok-text="确定"
    cancel-text="取消"
  >
    <a-form layout="vertical">
      <a-form-item label="选择目标练习本">
        <a-select
          v-model:value="targetId"
          :options="bookOptions"
          :loading="loadingBooks"
          placeholder="请选择已有练习本，或新建一个"
          style="width:100%"
          allow-clear
        />
      </a-form-item>
      <a-form-item label="或新建（输入名称）">
        <a-input v-model:value="newName" placeholder="例如：我的专项训练 2025-10-10" />
      </a-form-item>
      <a-alert
        type="info"
        show-icon
        :message="`本次将处理题目 ${qids.length} 道`"
      />
    </a-form>
  </a-modal>
</template>

<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { message } from 'ant-design-vue'
import { listPracticeBooks, createPracticeBook, appendItemsToPracticeBook, toItemsFromQids } from '@/api/practice'

type PB = { id:number; name:string; subject?:string; term_no?:number; term_label?:string }

const props = defineProps<{
  open: boolean
  studentId: string | number
  qids: Array<string | number>
}>()
const emit = defineEmits<{
  (e:'close'): void
  (e:'done', payload:{ book_id:number|string; appended:number }): void
}>()

const loadingBooks = ref(false)
const submitting = ref(false)
const books = ref<PB[]>([])
const targetId = ref<number | string | undefined>(undefined)
const newName = ref('')

const bookOptions = computed(() =>
  books.value.map(b => ({
    label: `${b.name}${b.term_label ? '｜'+b.term_label : ''}`,
    value: b.id
  }))
)

async function loadBooks() {
  if (!props.studentId) return
  loadingBooks.value = true
  try {
    const list = await listPracticeBooks({ student_id: props.studentId })
    books.value = list as any
  } catch (e:any) {
    message.error(e?.message || '获取练习本失败')
    books.value = []
  } finally {
    loadingBooks.value = false
  }
}

async function onOk() {
  if (!props.qids?.length) {
    message.warning('没有可添加的题目')
    return
  }
  submitting.value = true
  try {
    let bookId = targetId.value
    // 若未选择现有练习本，则新建空练习本（自命名）
    if (!bookId) {
      const name = (newName.value || '').trim()
      if (!name) {
        message.warning('请输入新练习本名称或选择一个已有练习本')
        submitting.value = false
        return
      }
      const resp = await createPracticeBook({
        student_id: props.studentId,
        name,            // 自命名
        items: [],       // 空练习本
        status: '未复习'
      })
      if (!resp?.ok || !resp?.book_id) throw new Error('创建练习本失败')
      bookId = resp.book_id
    }

    // 统一把 qids 变成 items 追加
    const items = toItemsFromQids(props.qids)
    const res2 = await appendItemsToPracticeBook(bookId!, items, { student_id: props.studentId })
    if (res2?.ok === false) throw new Error(res2?.error || '追加失败')

    message.success('已添加到自主练习')
    emit('done', { book_id: String(bookId!), appended: items.length })
    onClose()
  } catch (e:any) {
    message.error(e?.message || '操作失败')
  } finally {
    submitting.value = false
  }
}

function onClose() {
  emit('close')
}

watch(() => props.open, (v) => { if (v) loadBooks() })
</script>
