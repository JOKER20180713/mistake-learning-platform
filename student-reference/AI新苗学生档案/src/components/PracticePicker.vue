<template>
  <a-modal
    v-model:open="visible"
    width="860px"
    :footer="null"
    :maskClosable="false"
    title="生成练习"
  >
    <a-tabs v-model:activeKey="tab" size="large">
      <!-- ============ 追加到已有生成练习 ============ -->
      <a-tab-pane key="append" tab="追加到已有生成练习">
        <div class="toolbar">
          <a-input-search
            v-model:value="keyword"
            placeholder="搜索生成练习名称/来源"
            style="width: 360px"
            allow-clear
          />
          <div class="meta">
            将追加题目：<b>{{ qids.length }}</b> 道
          </div>
        </div>

        <a-table
          :data-source="filteredBooks"
          :loading="loading"
          row-key="id"
          size="small"
          :pagination="false"
          :row-selection="rowSelection"
          :customRow="customRow"
        >
          <a-table-column title="名称" data-index="name" />
          <a-table-column title="学科">
            <template #default="{ record }">{{ record.subject || record.subject_text || '-' }}</template>
          </a-table-column>
          <a-table-column title="学期">
            <template #default="{ record }">{{ record.term_label || record.term || '-' }}</template>
          </a-table-column>
          <a-table-column title="创建时间" data-index="created_at" width="180" />
          <template #emptyText>
            <a-empty description="该学生暂无生成练习">
              <a-button type="link" @click="tab='create'">去新建一个</a-button>
            </a-empty>
          </template>
        </a-table>

        <div class="footer">
          <a-checkbox v-model:checked="dedupe">
            去重（已在本中出现的 QID 将跳过）
          </a-checkbox>
          <div class="spacer" />
          <a-button @click="close">取 消</a-button>
          <a-button
            type="primary"
            :disabled="!selectedBookId || qids.length===0"
            :loading="submitting"
            @click="doAppend"
          >
            添加到选中练习
          </a-button>
        </div>
      </a-tab-pane>

      <!-- ============ 新建自命名生成练习 ============ -->
      <a-tab-pane key="create" tab="新建生成练习">
        <a-form :model="createForm" layout="vertical" style="max-width:520px">
          <a-form-item label="练习名称" required>
            <a-input v-model:value="createForm.name" maxlength="50" show-count placeholder="请输入练习名称" />
          </a-form-item>
          <a-form-item label="学科（可选）">
            <a-input v-model:value="createForm.subject" placeholder="如：数学（可留空）" />
          </a-form-item>
          <a-form-item label="学期（可选）">
            <a-input v-model:value="createForm.term" placeholder="如：高一下（可留空）" />
          </a-form-item>
        </a-form>

        <div class="footer">
          <div class="spacer" />
          <a-button @click="close">取 消</a-button>
          <a-button type="primary" :disabled="!createForm.name.trim()" :loading="submitting" @click="doCreate">
            生成并加入当前题目（{{ qids.length }}）
          </a-button>
        </div>
      </a-tab-pane>
    </a-tabs>
  </a-modal>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { message } from 'ant-design-vue'
import {
  listPracticeBooks,
  appendItemsToPracticeBook,
  createPracticeBook,
  toItemsFromQids
} from '@/api/practice'

const props = defineProps<{
  studentId: string | number
  qids: string[]
  subject?: string
  termNo?: number
}>()

const emit = defineEmits<{ (e: 'done', payload: { type: 'append'|'create', bookId?: number|string }): void }>()

/* ---------- UI state ---------- */
const visible = ref(false)
const tab = ref<'append'|'create'>('append')
const loading = ref(false)
const submitting = ref(false)
const keyword = ref('')
const dedupe = ref(true)

const books = ref<any[]>([])

/* 使用 rowSelection 单选：选中行 keys 存在这里 */
const selectedRowKeys = ref<Array<number|string>>([])
const selectedBookId = computed(() => selectedRowKeys.value[0])

/* 仅关键词过滤 + 按 id 倒序（新建的在前） */
const filteredBooks = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  let list = books.value.slice().sort((a,b) => (Number(b.id)||0) - (Number(a.id)||0))
  if (!kw) return list
  const hit = (s?: string) => String(s ?? '').toLowerCase().includes(kw)
  return list.filter(b => hit(b.name) || hit(b.source) || hit(b.subject) || hit(b.term_label) || hit(b.term))
})

const createForm = ref({
  name: '',
  subject: props.subject || '',
  term: '',
})

/* ---------- rowSelection & 行点击 ---------- */
const rowSelection = computed(() => ({
  type: 'radio' as const,
  selectedRowKeys: selectedRowKeys.value,
  onChange: (keys: any[]) => { selectedRowKeys.value = keys },
}))

function customRow(record: any) {
  return {
    onClick: () => { selectedRowKeys.value = [record.id] },
  }
}

/* ---------- methods ---------- */
function open(mode: 'append'|'create' = 'append') {
  tab.value = mode
  visible.value = true
}
function close() { visible.value = false }
defineExpose({ open })

async function fetchBooks() {
  if (!props.studentId) return
  loading.value = true
  try {
    const list = await listPracticeBooks({ student_id: String(props.studentId) })
    books.value = Array.isArray(list) ? list : []
    // 默认选中第一条（按 id 倒序后会是最新建的）
    selectedRowKeys.value = books.value[0]?.id ? [books.value[0].id] : []
  } catch (e:any) {
    books.value = []
    selectedRowKeys.value = []
    message.error(e?.message || '生成练习列表加载失败')
  } finally {
    loading.value = false
  }
}

function prepareCreateForm() {
  createForm.value.subject = props.subject || ''
  createForm.value.term = ''
}

/* 弹窗打开 / 切换到“追加”页签时加载列表 */
watch(visible, (v) => { if (v) { fetchBooks(); prepareCreateForm() } })
watch(tab, (k) => { if (visible.value && k === 'append') fetchBooks() })
watch(() => props.studentId, (v) => { if (visible.value && v) fetchBooks() })

async function doAppend() {
  if (!selectedBookId.value) { message.info('请先选择一个生成练习'); return }
  if (!props.qids?.length) { message.info('没有可追加的题目'); return }
  submitting.value = true
  try {
    await appendItemsToPracticeBook(
      selectedBookId.value,
      toItemsFromQids(props.qids),
      { student_id: String(props.studentId), dedupe: dedupe.value }
    )
    message.success('已追加，可在“学习资料 → AI生成”中查看')
    emit('done', { type: 'append', bookId: selectedBookId.value })
    close()
  } catch (e:any) {
    message.error(e?.message || '追加失败')
  } finally {
    submitting.value = false
  }
}

async function doCreate() {
  const name = createForm.value.name.trim()
  if (!name) return
  submitting.value = true
  try {
    const res = await createPracticeBook({
      student_id: String(props.studentId),
      name,
      subject: createForm.value.subject?.trim() || undefined,
      term: createForm.value.term?.trim() || undefined,
      status: '未复习',
      items: toItemsFromQids(props.qids),
    })
    const bookId = res?.book_id ?? res?.data?.book_id
    message.success('已生成练习，可在“学习资料 → AI生成”中查看')
    emit('done', { type: 'create', bookId })
    close()
  } catch (e:any) {
    message.error(e?.message || '创建失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.toolbar{ display:flex; align-items:center; gap:12px; margin-bottom:12px; }
.meta{ margin-left:auto; color:rgba(0,0,0,.65); }
.footer{ display:flex; align-items:center; gap:12px; margin-top:16px; }
.footer .spacer{ flex:1 1 auto; }
</style>
