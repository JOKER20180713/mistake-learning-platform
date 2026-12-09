// src/router/index.ts
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { setupRouterGuards } from '@/guards'   // ✅ 指向 src/guards

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: { name: 'knowledge' } },

  // 公开路由：登录（无壳、无需鉴权）
  {
    name: 'login',
    path: '/login',
    component: () => import('@/pages/Login.vue'),
    meta: { hideLayout: true, auth: false },
  },

  // 业务页（需要已绑定 studentId）
  { name: 'home', path: '/home', redirect: { name: 'knowledge' } },
  { name: 'dashboard', path: '/dashboard', redirect: { name: 'knowledge' } },
  { name: 'knowledge', path: '/knowledge', component: () => import('@/pages/Knowledge.vue') },
  { name: 'feedback', path: '/feedback', component: () => import('@/pages/PhotoFeedback.vue') },
  // ✅ 已移除：practice
  { name: 'mistakes',  path: '/mistakes',  component: () => import('@/pages/Mistakes.vue') },
  { name: 'question-bank', path: '/question-bank', component: () => import('@/pages/QuestionBank.vue') },
  {
    name: 'generated-paper-detail',
    path: '/materials/generated/:bookId',
    redirect: (to) => ({
      name: 'question-bank',
      query: { source_category: 'ai_generated', book_id: String(to.params.bookId || '') },
    }),
  },
  { name: 'study-tasks', path: '/study-tasks', component: () => import('@/pages/StudyTasks.vue') },
  { name: 'planner',   path: '/planner',   component: () => import('@/pages/AIPlannerTest.vue') },
  { name: 'settings', path: '/settings', component: () => import('@/pages/Settings.vue') },
  {
    name: 'ai-stage-report-print',
    path: '/ai-learning/stage-report/print',
    component: () => import('@/pages/AIStageReportPrint.vue'),
    meta: { hideLayout: true },
  },

  // 404
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/pages/NotFound.vue'),
    meta: { hideLayout: true, auth: false },
  },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

// ✅ 全局守卫（auth、progress 等）
setupRouterGuards(router)

export default router
