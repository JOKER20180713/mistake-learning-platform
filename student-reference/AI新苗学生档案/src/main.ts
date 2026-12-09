// src/main.ts
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

// 路由
import router from './router'

// UI：Ant Design Vue
import Antd from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import 'mathjax-full/es5/tex-chtml.js'

// 全局会话
import { useSession } from '@/stores/session'
import { setupNativeApp } from '@/native'

const app = createApp(App)

// 1) 先装 Pinia
const pinia = createPinia()
app.use(pinia)

// 2) 取会话 store（要在 use(pinia) 之后）
const session = useSession()

// 3) 路由：首个导航时确保会话就绪（避免组件挂载时 studentId 为空）
let ensuredOnce = false
router.beforeEach(async (to, from, next) => {
  try {
    if (!ensuredOnce) {
      ensuredOnce = true
      await session.ensureReady()  // 等待本地恢复 / URL直登 / 开发兜底
    }
    next()
  } catch (e) {
    // 出错也放行，页面内部可给出友好提示
    next()
  }
})

// 4) 装路由与 UI
app.use(router)
app.use(Antd)

// 5) 触发一次非阻塞的初始化（与守卫互为补充，避免某些无需路由的场景）
session.init().catch(() => {})

// 6) 挂载
app.mount('#app')
setupNativeApp(router).catch(() => {})
