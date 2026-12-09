import { ref, onMounted, onUnmounted } from 'vue'

/**
 * 与全局样式、媒体查询统一：视口宽度 ≤767.98px 视为窄屏（移动端优先布局）。
 * 常见设计参考：390×844（iPhone 12/13/14 逻辑分辨率）。
 */
export const BREAKPOINT_768_MAX = '(max-width: 767.98px)'

export function useIsNarrow768() {
  const isNarrow = ref(false)
  let mq: MediaQueryList | null = null

  function sync() {
    if (mq) isNarrow.value = mq.matches
  }

  onMounted(() => {
    mq = window.matchMedia(BREAKPOINT_768_MAX)
    isNarrow.value = mq.matches
    mq.addEventListener('change', sync)
  })

  onUnmounted(() => {
    mq?.removeEventListener('change', sync)
    mq = null
  })

  return { isNarrow }
}
