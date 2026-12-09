<template>
  <a-card :title="header" :extra="extra">
    <p v-if="m.title" class="mb-2">{{ m.title }}</p>
    <div v-if="m.images?.length" class="imgs">
      <img v-for="(src,i) in m.images" :key="i" :src="src" />
    </div>
    <a-typography-paragraph v-if="m.note">{{ m.note }}</a-typography-paragraph>
    <div class="muted">标签：{{ (m.kpIds||[]).join(', ') || '—' }}</div>
  </a-card>
</template>
<script setup lang="ts">
import type { Mistake } from '../api'
const props = defineProps<{ m: Mistake }>()
const header = computed(() => `题目 ${props.m.qid || props.m.id}`)
const extra = computed(() => props.m.status === 'fixed' ? '✅ 已解决' : '🟥 待巩固')
</script>
<style scoped>
.imgs{ display:flex; gap:8px; flex-wrap:wrap }
img{ max-height:120px; border-radius:6px }
.muted{ color:#999 }
</style>
