<template>
  <div class="auth-shell">
    <section class="auth-hero">
      <div class="brand-lockup">
        <h1>
          <span>AI新苗</span>
          <span>学生档案</span>
        </h1>
        <div class="brand-mark">
          <img :src="logoUrl" alt="AI新苗学生档案" />
        </div>
      </div>
      <p>用独立账号进入系统；绑定学生密钥后，可同步班级与学情数据。</p>
      <div class="hero-points">
        <span>错题管理</span>
        <span>知识图谱</span>
        <span>AI规划</span>
      </div>
    </section>

    <a-card class="auth-panel" :bordered="false">
      <div class="panel-head">
        <h2>{{ mode === 'login' ? '账号登录' : '注册账号' }}</h2>
        <p>{{ mode === 'login' ? '登录后可在个人设置中绑定学生密钥。' : '创建账号后，返回登录页进入系统。' }}</p>
      </div>

      <a-segmented v-model:value="mode" class="mode-switch" block :options="modeOptions" />

      <a-alert
        v-if="err"
        type="error"
        :message="err"
        show-icon
        closable
        class="form-alert"
        @close="err = ''"
      />

      <a-form v-if="mode === 'login'" layout="vertical" :model="loginForm" :rules="loginRules" @finish="onLogin">
        <a-form-item name="username" label="账号">
          <a-input v-model:value="loginForm.username" size="large" placeholder="请输入账号" :disabled="loading" />
        </a-form-item>
        <a-form-item name="password" label="密码">
          <a-input-password v-model:value="loginForm.password" size="large" placeholder="请输入密码" :disabled="loading" />
        </a-form-item>
        <div class="form-row">
          <a-checkbox v-model:checked="remember" :disabled="loading">记住账号</a-checkbox>
        </div>
        <a-button type="primary" size="large" block :loading="loading" html-type="submit">登录</a-button>
      </a-form>

      <a-form v-else layout="vertical" :model="registerForm" :rules="registerRules" @finish="onRegister">
        <a-form-item name="username" label="账号">
          <a-input v-model:value="registerForm.username" size="large" placeholder="请输入手机号" :disabled="loading" />
        </a-form-item>
        <a-form-item name="password" label="密码">
          <a-input-password v-model:value="registerForm.password" size="large" placeholder="至少 6 位" :disabled="loading" />
        </a-form-item>
        <a-form-item name="confirmPassword" label="确认密码">
          <a-input-password v-model:value="registerForm.confirmPassword" size="large" placeholder="请再次输入密码" :disabled="loading" />
        </a-form-item>
        <a-button type="primary" size="large" block :loading="loading" html-type="submit">注册</a-button>
      </a-form>

      <div class="panel-foot">
        {{ mode === 'login' ? '还没有账号？' : '已有账号？' }}
        <a-button type="link" class="inline-link" @click="toggleMode">
          {{ mode === 'login' ? '立即注册' : '返回登录' }}
        </a-button>
      </div>
    </a-card>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { message } from 'ant-design-vue'
import { useSession } from '@/stores/session'

const router = useRouter()
const logoUrl = `${import.meta.env.BASE_URL}ai-xinmiao-logo.png`
const route = useRoute()
const session = useSession()

const mode = ref<'login' | 'register'>('login')
const modeOptions = [
  { label: '登录', value: 'login' },
  { label: '注册', value: 'register' },
]
const remember = ref(true)
const loading = ref(false)
const err = ref('')

const loginForm = reactive({ username: '', password: '' })
const registerForm = reactive({ username: '', password: '', confirmPassword: '' })

const loginRules = {
  username: [{ required: true, message: '请输入账号' }],
  password: [{ required: true, message: '请输入密码' }],
}

const registerRules = {
  username: [
    { required: true, message: '请输入手机号' },
    { min: 3, message: '手机号至少 3 个字符' },
  ],
  password: [
    { required: true, message: '请输入密码' },
    { min: 6, message: '密码至少 6 位' },
  ],
  confirmPassword: [
    { required: true, message: '请再次输入密码' },
    {
      validator: async (_rule: any, value: string) => {
        if (value !== registerForm.password) throw new Error('两次输入的密码不一致')
      },
    },
  ],
}

function toggleMode() {
  err.value = ''
  mode.value = mode.value === 'login' ? 'register' : 'login'
}

async function onLogin() {
  err.value = ''
  loading.value = true
  try {
    await session.login(loginForm.username, loginForm.password)
    if (remember.value) localStorage.setItem('last_login_account', loginForm.username.trim())
    else localStorage.removeItem('last_login_account')
    message.success('登录成功')
    router.replace((route.query.redirect as string) || '/knowledge')
  } catch (e: any) {
    err.value = e?.message || '登录失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

async function onRegister() {
  err.value = ''
  loading.value = true
  try {
    await session.register(registerForm.username, registerForm.password)
    localStorage.setItem('last_login_account', registerForm.username.trim())
    loginForm.username = registerForm.username.trim()
    loginForm.password = ''
    registerForm.password = ''
    registerForm.confirmPassword = ''
    mode.value = 'login'
    message.success('注册成功，请登录')
  } catch (e: any) {
    err.value = e?.message || '注册失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

const last = localStorage.getItem('last_login_account')
if (last) loginForm.username = last
</script>

<style scoped>
.auth-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(360px, 0.9fr) minmax(380px, 460px);
  align-items: center;
  gap: 56px;
  padding: 48px clamp(32px, 8vw, 120px);
  background: linear-gradient(135deg, #eef6ff 0%, #f7fafc 46%, #ffffff 100%);
}

.brand-lockup {
  display: inline-flex;
  align-items: center;
  gap: 112px;
  margin-bottom: 14px;
}

.auth-hero h1 {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  color: #00152f;
  font-size: 42px;
  font-weight: 900;
  line-height: 1.08;
}

.auth-hero p {
  max-width: 520px;
  margin: 0;
  color: #52677f;
  font-size: 17px;
  line-height: 30px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 98px;
  height: 98px;
  border: 1px solid #d9f4ee;
  border-radius: 24px;
  background: #fff;
  box-shadow: 0 18px 34px rgba(20, 184, 166, 0.16);
}

.brand-mark img {
  display: block;
  width: 74px;
  height: 74px;
  object-fit: contain;
}

.hero-points {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 28px;
}

.hero-points span {
  height: 34px;
  padding: 0 14px;
  border: 1px solid #d7e6f7;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.72);
  color: #334155;
  font-weight: 700;
  line-height: 32px;
}

.auth-panel {
  border-radius: 10px;
  box-shadow: 0 18px 45px rgba(15, 23, 42, 0.09);
}

.auth-panel :deep(.ant-card-body) {
  padding: 30px;
}

.panel-head {
  margin-bottom: 18px;
}

.panel-head h2 {
  margin: 0;
  color: #00152f;
  font-size: 24px;
  font-weight: 900;
}

.panel-head p {
  margin: 8px 0 0;
  color: #64748b;
  font-size: 14px;
}

.mode-switch {
  margin-bottom: 18px;
  padding: 4px;
  background: #f3f7fb;
}

.form-alert {
  margin-bottom: 16px;
}

.form-row {
  display: flex;
  justify-content: space-between;
  margin-bottom: 14px;
}

.panel-foot {
  margin-top: 16px;
  text-align: center;
  color: #64748b;
}

.inline-link {
  padding: 0 0 0 4px;
  font-weight: 700;
}

.auth-panel :deep(.ant-input),
.auth-panel :deep(.ant-input-password),
.auth-panel :deep(.ant-btn) {
  border-radius: 8px;
}

@media (max-width: 900px) {
  .auth-shell {
    grid-template-columns: 1fr;
    gap: 24px;
    padding: 28px 16px;
  }

  .auth-hero {
    text-align: center;
  }

  .brand-lockup {
    align-items: center;
    justify-content: center;
    gap: 20px;
  }

  .auth-hero h1 {
    font-size: 34px;
  }

  .brand-mark {
    width: 76px;
    height: 76px;
    border-radius: 18px;
  }

  .brand-mark img {
    width: 58px;
    height: 58px;
  }

  .auth-hero p {
    margin-inline: auto;
  }

  .hero-points {
    justify-content: center;
  }
}
</style>
