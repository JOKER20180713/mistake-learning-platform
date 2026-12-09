import type { Router } from 'vue-router'

export async function setupNativeApp(router: Router) {
  if (!(window as any).Capacitor?.isNativePlatform?.()) return
  const [{ App }, { StatusBar, Style }] = await Promise.all([
    import('@capacitor/app'),
    import('@capacitor/status-bar'),
  ])

  await StatusBar.setStyle({ style: Style.Light }).catch(() => {})
  await StatusBar.setBackgroundColor({ color: '#f4f8fd' }).catch(() => {})
  App.addListener('backButton', ({ canGoBack }) => {
    const closable = document.querySelector<HTMLElement>('.ant-drawer-open .ant-drawer-close, .ant-modal-wrap:not([style*="display: none"]) .ant-modal-close')
    if (closable) { closable.click(); return }
    if (canGoBack && window.history.length > 1 && router.currentRoute.value.name !== 'home') router.back()
    else App.exitApp()
  })
}
