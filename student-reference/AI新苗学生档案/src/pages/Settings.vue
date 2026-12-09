<template>
  <div class="settings-page">
    <section class="settings-card account-card">
      <div class="card-head">
        <div>
          <h2>账号信息</h2>
          <p>账号用于进入系统；学生档案通过学校发放的唯一绑定密钥关联。</p>
        </div>
        <span class="status-pill">已登录</span>
      </div>
      <div class="account-row">
        <div class="avatar">{{ accountInitial }}</div>
        <div>
          <div class="account-name">{{ session.account?.username || '-' }}</div>
          <div class="account-meta">{{ createdText }}</div>
        </div>
      </div>
    </section>

    <section class="settings-card bind-card">
      <div class="card-head">
        <div>
          <h2>学生档案绑定</h2>
          <p>输入学校发放的唯一绑定密钥后，可读取对应学生的班级、年级、考试分析、错题本等数据。</p>
        </div>
        <span :class="['status-pill', session.isBound ? 'status-pill--ok' : 'status-pill--warn']">
          {{ session.isBound ? '已绑定' : session.isDemo ? '虚拟体验中' : '未绑定' }}
        </span>
      </div>

      <div v-if="session.student" class="student-panel">
        <div class="student-main">
          <div class="student-avatar">{{ studentInitial }}</div>
          <div>
            <div class="student-name">{{ session.student.name || `学生 ${session.student.id}` }}</div>
            <div class="student-meta">
              {{ session.isDemo ? '当前为虚拟学生，数据仅用于体验；重新登录后会恢复初始状态。' : [session.student.school_name, session.student.grade_name, session.student.class_name].filter(Boolean).join('  ') || '暂无班级信息' }}
            </div>
          </div>
        </div>
        <a-button v-if="session.isBound" danger ghost @click="onUnbind">解除绑定</a-button>
      </div>

      <a-form class="bind-form" layout="vertical" :model="bindForm" @finish="onBind">
        <a-form-item label="绑定密钥" name="bindKey" :rules="[{ required: true, message: '请输入绑定密钥' }]">
          <a-input v-model:value="bindForm.bindKey" size="large" placeholder="例如：XM-K7QD-3F9A-MN2P-8X6T" :disabled="binding" />
        </a-form-item>
        <a-button type="primary" size="large" :loading="binding" html-type="submit">
          {{ session.isBound ? '重新绑定' : '绑定学生档案' }}
        </a-button>
      </a-form>
    </section>

    <section class="settings-card note-card">
      <h2>未绑定时可继续体验</h2>
      <p>未绑定真实学生时，系统会使用虚拟学生展示完整功能；输入学校发放的唯一密钥后会切换到真实学生档案。</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { Modal, message } from 'ant-design-vue'
import { useSession } from '@/stores/session'

const session = useSession()
const binding = ref(false)
const bindForm = reactive({ bindKey: '' })

const accountInitial = computed(() => (session.account?.username || '账').slice(0, 1).toUpperCase())
const studentInitial = computed(() => (session.student?.name || '学').slice(0, 1))
const createdText = computed(() => {
  if (!session.account?.created_at) return '平台账号'
  const d = new Date(session.account.created_at)
  return Number.isNaN(d.getTime()) ? '平台账号' : `注册于 ${d.toLocaleDateString()}`
})

async function onBind() {
  binding.value = true
  try {
    await session.bindStudentByKey(bindForm.bindKey)
    bindForm.bindKey = ''
    message.success('学生档案绑定成功')
  } catch (e: any) {
    message.error(e?.message || '绑定失败，请检查密钥')
  } finally {
    binding.value = false
  }
}

function onUnbind() {
  Modal.confirm({
    title: '解除学生档案绑定？',
    content: '解除后账号仍可登录，但班级和学生相关数据将不再关联。',
    okText: '解除绑定',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      try {
        await session.unbindStudent()
        message.success('已解除绑定')
      } catch (e: any) {
        message.error(e?.message || '解除绑定失败')
      }
    },
  })
}
</script>

<style scoped>
.settings-page {
  display: grid;
  gap: 16px;
}

.settings-card {
  padding: 22px 24px;
  border: 1px solid #e3edf8;
  border-radius: 8px;
  background: #fff;
  box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}

.card-head h2,
.note-card h2 {
  margin: 0;
  color: #00152f;
  font-size: 20px;
  font-weight: 900;
}

.card-head p,
.note-card p {
  margin: 6px 0 0;
  color: #64748b;
  font-size: 14px;
  line-height: 22px;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  padding: 0 12px;
  border: 1px solid #bfdbfe;
  border-radius: 7px;
  background: #eff6ff;
  color: #1677ff;
  font-weight: 800;
  white-space: nowrap;
}

.status-pill--ok {
  border-color: #b7eb8f;
  background: #f6ffed;
  color: #389e0d;
}

.status-pill--warn {
  border-color: #ffd591;
  background: #fff7e6;
  color: #d46b08;
}

.account-row,
.student-main {
  display: flex;
  align-items: center;
  gap: 14px;
}

.avatar,
.student-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  border-radius: 12px;
  background: linear-gradient(135deg, #1677ff 0%, #0f5ecb 100%);
  color: #fff;
  font-size: 20px;
  font-weight: 900;
}

.account-name,
.student-name {
  color: #00152f;
  font-size: 18px;
  font-weight: 900;
}

.account-meta,
.student-meta {
  margin-top: 4px;
  color: #64748b;
}

.student-panel {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
  padding: 16px;
  border: 1px solid #e3edf8;
  border-radius: 8px;
  background: #f8fbff;
}

.bind-form {
  display: grid;
  grid-template-columns: minmax(260px, 480px) auto;
  align-items: end;
  gap: 14px;
}

.bind-form :deep(.ant-form-item) {
  margin-bottom: 0;
}

.bind-form :deep(.ant-input),
.bind-form :deep(.ant-btn) {
  border-radius: 8px;
}

@media (max-width: 820px) {
  .card-head,
  .student-panel,
  .bind-form {
    align-items: stretch;
    grid-template-columns: 1fr;
    flex-direction: column;
  }
}
</style>
