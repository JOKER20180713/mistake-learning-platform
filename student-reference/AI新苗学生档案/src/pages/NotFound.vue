<!-- src/pages/NotFound.vue -->
<template>
  <div class="nf-wrap">
    <div class="code">404</div>
    <div class="msg">页面不存在</div>
    <div class="ops">
      <a-button type="primary" @click="goHome">返回首页</a-button>
      <a-button class="ml8" @click="back">返回上页</a-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
const router = useRouter()
const goHome = () => router.replace({ name: 'dashboard' })
const back   = () => router.back()
</script>

<style scoped>
.nf-wrap { min-height: 60vh; display: grid; place-content: center; text-align: center; }
.code { font-size: 72px; font-weight: 800; line-height: 1; color: #1677ff; }
.msg  { margin-top: 8px; color: #666; }
.ops  { margin-top: 16px; }
.ml8  { margin-left: 8px; }
</style>
