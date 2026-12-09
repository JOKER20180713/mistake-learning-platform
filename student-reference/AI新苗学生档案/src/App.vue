<!-- src/App.vue -->
<template>
  <!-- 裸页（如登录）只渲染页面本身 -->
  <RouterView v-if="hideLayout" />

  <!-- 业务页：渲染统一布局，布局内部再 <router-view/> 出页面 -->
  <DefaultLayout v-else />
</template>

<script setup lang="ts">
import { useRoute } from 'vue-router'
import { computed } from 'vue'
import DefaultLayout from '@/layouts/DefaultLayout.vue'

const route = useRoute()
const hideLayout = computed(() => route.meta?.hideLayout === true)
</script>
