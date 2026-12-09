<template>
  <a-card title="学习计划预览">
    <a-table :dataSource="items" :pagination="{ pageSize: 14 }" rowKey="rkey">
      <a-table-column title="日期" dataIndex="date" key="date"/>
      <a-table-column title="科目" dataIndex="subject" key="subject"/>
      <a-table-column title="任务类型" dataIndex="type" key="type"/>
      <a-table-column title="主题/知识点" dataIndex="topic" key="topic"/>
      <a-table-column title="时长(分钟)" dataIndex="minutes" key="minutes"/>
    </a-table>
  </a-card>
</template>
<script setup lang="ts">
import type { PlanItem } from '../api'
const props = defineProps<{ items: PlanItem[] }>()
const items = computed(() => (props.items||[]).map((x,i) => ({...x, rkey: i+1})))
</script>
