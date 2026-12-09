// src/router/guards/index.ts
import type { Router } from 'vue-router'
import { installAuthGuard } from './auth'
import { installProgressGuard } from './progress' // 如果不用，注释掉即可

export function setupRouterGuards(router: Router) {
  installAuthGuard(router)
  installProgressGuard(router) // 可选
}
