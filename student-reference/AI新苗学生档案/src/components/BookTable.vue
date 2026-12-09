<template>
  <a-table
    :data-source="data"
    :loading="loading"
    row-key="id"
    :pagination="false"
    size="small"
    :customRow="onCustomRow"
    class="clickable-rows"
  >
    <a-table-column key="name"    title="名称"      data-index="name" />
    <a-table-column key="subject" title="学科"      :customRender="(o:any)=>o.record.subject || '-'" />
    <a-table-column key="term"    title="学期"      :customRender="(o:any)=>o.record.term_label || '-'" />
    <a-table-column key="source"  title="来源"      data-index="source" />
    <a-table-column key="status"  title="状态"      data-index="status" />
    <a-table-column key="time"    title="时间"      :customRender="renderTime" />
  </a-table>
</template>

<script setup lang="ts">
import type { BookRow } from '@/utils/book'

const props = defineProps<{
  data: BookRow[]
  loading?: boolean
}>()
const emit = defineEmits<{
  (e: 'select', row: BookRow): void
}>()

function onCustomRow(record: BookRow) {
  return { onClick: () => emit('select', record) }
}

function renderTime(o: any) {
  const r: BookRow = o.record
  return r.assigned_at || r.created_at || r.updated_at || '-'
}
</script>

<style scoped>
.clickable-rows :deep(.ant-table-tbody > tr){ cursor:pointer; }
.clickable-rows :deep(.ant-table-tbody > tr:hover){
  background: var(--ant-color-fill-tertiary) !important;
}
</style>
