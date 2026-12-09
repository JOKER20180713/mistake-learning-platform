<template>
  <a-tooltip :title="tooltip" placement="left">
    <a-button
      :type="type"
      :size="size"
      :loading="loading"
      :disabled="disabled"
      :ghost="ghost"
      @click="handleClick"
    >
      <slot>专项训练</slot>
    </a-button>
  </a-tooltip>
</template>

<script setup lang="ts">
import { message } from 'ant-design-vue'

type TrainPayload = {
  studentId?: number | string
  subject?: string
  kpId?: number | string
  kpName?: string | null
  examId?: number | string | null
  snapshot?: string | null
}

const props = withDefaults(defineProps<{
  // 业务上下文（可选，父级传多少用多少）
  studentId?: number | string
  subject?: string
  kpId?: number | string
  kpName?: string | null
  examId?: number | string | null
  snapshot?: string | null

  // UI
  type?: 'default' | 'primary' | 'dashed' | 'link' | 'text'
  size?: 'small' | 'middle' | 'large'
  ghost?: boolean
  loading?: boolean
  disabled?: boolean
  tooltip?: string
  // 是否直接在组件内提示“敬请期待”
  fallbackTip?: boolean
}>(), {
  type: 'primary',
  size: 'small',
  ghost: false,
  loading: false,
  disabled: false,
  tooltip: '围绕该知识点生成专项训练',
  fallbackTip: true,
})

const emit = defineEmits<{
  /** 父组件接这个事件去真正调题库 API */
  (e: 'train', payload: TrainPayload): void
}>()

function handleClick() {
  const payload: TrainPayload = {
    studentId: props.studentId,
    subject: props.subject,
    kpId: props.kpId,
    kpName: props.kpName,
    examId: props.examId ?? null,
    snapshot: props.snapshot ?? null,
  }
  emit('train', payload)

  // 如果父层暂时没对接 API，可以先看到一个默认提示
  if (props.fallbackTip) {
    message.info('专项训练功能即将上线，题库接口对接中～')
  }
}
</script>

<style scoped>
/* 留白由父容器控制；这里保持按钮本身简洁 */
</style>
