<template>
  <section class="photo-feedback">
    <p v-if="loading" role="status">正在打开本人的批改材料……</p>
    <div v-else-if="error" class="feedback-error" role="alert">
      <h2>暂时无法打开批改反馈</h2><p>{{ error }}</p>
      <a-button v-if="needsLogin" type="primary" @click="login">重新登录</a-button>
      <a-button v-else @click="open">重试</a-button>
    </div>
    <iframe v-else :src="url" title="本人照片上传与批改反馈" />
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useSession } from '@/stores/session'
const router = useRouter()
const session = useSession()
const loading = ref(true), error = ref(''), url = ref(''), needsLogin = ref(false)
async function open() {
  loading.value = true; error.value = ''; needsLogin.value = false
  try {
    const response = await fetch('/api/photo-feedback/session', {
      signal: AbortSignal.timeout(15000), method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role: 'student' }),
    })
    const result = await response.json()
    needsLogin.value = response.status === 401
    if (!response.ok) throw new Error(result.message || '无法打开批改档案，请稍后重试。')
    url.value = result.url
  } catch (e) { error.value = e instanceof Error && e.name !== 'TimeoutError' && e.name !== 'TypeError' ? e.message : '批改页面连接失败，可能是网络或服务暂不可用，请重试。' }
  finally { loading.value = false }
}
async function login() {
  await session.logout()
  router.push({ name: 'login', query: { redirect: '/feedback' } })
}
onMounted(open)
</script>

<style scoped>
.photo-feedback { min-height: calc(100vh - 130px); }
.photo-feedback iframe { width: 100%; height: calc(100vh - 130px); min-height: 650px; border: 0; border-radius: 12px; background: #fff; }
.feedback-error { padding: 28px; background: #fff; border: 1px solid #dbe5f2; border-radius: 12px; }
</style>
