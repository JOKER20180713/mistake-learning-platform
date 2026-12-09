// src/router/guards/auth.ts
import type { Router } from 'vue-router'
import { useSession } from '@/stores/session'

export function installAuthGuard(router: Router) {
  router.beforeEach(async (to) => {
    const session = useSession()
    if (!session.inited) await session.init()

    if (to.name === 'login' && session.isLoggedIn) {
      return (to.query.redirect as string) || '/home'
    }

    const needAuth = to.meta?.auth !== false
    if (needAuth && !session.isLoggedIn) {
      return { name: 'login', query: { redirect: to.fullPath } }
    }

    return true
  })
}
