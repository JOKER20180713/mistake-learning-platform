<template>
  <a-layout class="layout-root" style="min-height: 100vh">
    <a-layout-sider v-if="!isNarrow" collapsible :width="204" :collapsed-width="64" class="layout-sider-pc">
      <div class="logo">
        <span class="logo-mark">档</span>
        <span class="logo-text">学生档案</span>
      </div>
      <a-menu class="app-menu" theme="dark" mode="inline" :selectedKeys="[activeMenuKey]">
        <a-menu-item key="knowledge" @click="go('knowledge')">知识图谱</a-menu-item>
        <a-menu-item key="feedback" @click="go('feedback')">上传批改</a-menu-item>
        <a-menu-item key="mistakes" @click="go('mistakes')">错题本</a-menu-item>
        <a-menu-item key="question-bank" @click="go('question-bank')">学习资料</a-menu-item>
        <a-menu-item key="study-tasks" @click="go('study-tasks')">学业规划</a-menu-item>
        <a-menu-item key="planner" @click="go('planner')">AI规划</a-menu-item>
        <a-menu-item key="settings" @click="go('settings')">个人设置</a-menu-item>
      </a-menu>
    </a-layout-sider>

    <a-layout>
      <a-layout-header :class="['header', { 'header--narrow': isNarrow }]">
        <div class="header-left">
          <button v-if="isNarrow" type="button" class="menu-trigger" aria-label="打开菜单" @click="drawerOpen = true">
            <span class="menu-trigger__bar" />
            <span class="menu-trigger__bar" />
            <span class="menu-trigger__bar" />
          </button>
          <span class="title">{{ isNarrow && route.name === 'home' ? '学生档案' : pageTitle }}</span>
          <span v-if="pageSubtitle" class="header-subtitle">{{ pageSubtitle }}</span>
        </div>

        <div class="header-right">
          <div class="student-block" v-if="displayName">
            <a-avatar :size="isNarrow ? 32 : 36" class="avatar">{{ displayInitial }}</a-avatar>
            <div class="student-info">
              <div class="name-line">
                <span class="name">{{ displayName }}</span>
                <span v-if="displayRole" class="role">{{ displayRole }}</span>
              </div>
            </div>
            <div v-if="session.student" class="student-tags">
              <span v-if="studentSchool" class="student-tag student-tag--school" :title="studentSchool">{{ studentSchool }}</span>
              <span v-if="studentGrade" class="student-tag student-tag--grade" :title="studentGrade">{{ studentGrade }}</span>
              <span v-if="studentClassName" class="student-tag student-tag--class" :title="studentClassName">{{ studentClassName }}</span>
            </div>
            <a-button v-if="!session.isBound" class="bind-tip" size="small" @click="go('settings')">绑定真实学生</a-button>
          </div>

          <a-button class="logout-btn" type="default" :size="isNarrow ? 'middle' : 'large'" v-if="session.isLoggedIn" @click="onLogout">
            {{ isNarrow ? '退出' : '退出登录' }}
          </a-button>
        </div>
      </a-layout-header>

      <a-layout-content :class="['content', { 'content--narrow': isNarrow }]">
        <router-view />
      </a-layout-content>

      <nav v-if="isNarrow" class="bottom-nav" aria-label="主要导航">
        <button v-for="item in bottomNav" :key="item.key" type="button" :class="{ active: item.match.includes(String(route.name || '')) }" @click="go(item.route)">
          <AppIcon :name="item.icon" /><span>{{ item.label }}</span>
        </button>
      </nav>
    </a-layout>

    <a-drawer v-model:open="drawerOpen" placement="left" :width="280" :closable="true" title="学生档案">
      <a-menu :selectedKeys="[activeMenuKey]" mode="inline">
        <a-menu-item key="knowledge" @click="go('knowledge')">知识图谱</a-menu-item>
        <a-menu-item key="feedback" @click="go('feedback')">上传批改</a-menu-item>
        <a-menu-item key="mistakes" @click="go('mistakes')">错题本</a-menu-item>
        <a-menu-item key="question-bank" @click="go('question-bank')">学习资料</a-menu-item>
        <a-menu-item key="study-tasks" @click="go('study-tasks')">学业规划</a-menu-item>
        <a-menu-item key="planner" @click="go('planner')">AI规划</a-menu-item>
        <a-menu-item key="settings" @click="go('settings')">个人设置</a-menu-item>
      </a-menu>
    </a-drawer>
  </a-layout>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSession } from '@/stores/session'
import { useIsNarrow768 } from '@/composables/useBreakpoint768'
import AppIcon from '@/components/AppIcon.vue'

const route = useRoute()
const router = useRouter()
const session = useSession()
const { isNarrow } = useIsNarrow768()
const drawerOpen = ref(false)
const bottomNav = [
  { key: 'home', label: '首页', icon: 'home', route: 'home', match: ['home'] },
  { key: 'learn', label: '学习', icon: 'book', route: 'knowledge', match: ['knowledge', 'question-bank'] },
  { key: 'analyse', label: '分析', icon: 'chart', route: 'dashboard', match: ['dashboard'] },
  { key: 'practice', label: '练习', icon: 'paper', route: 'mistakes', match: ['mistakes', 'study-tasks', 'planner'] },
  { key: 'mine', label: '我的', icon: 'user', route: 'settings', match: ['settings'] },
]

watch(() => route.name, () => { drawerOpen.value = false })

const pageTitle = computed(() => ({
  home: 'AI新苗学生档案',
  dashboard: '考试分析',
  knowledge: '知识图谱',
  feedback: '上传批改与反馈',
  mistakes: '错题本',
  'study-tasks': '学业规划',
  planner: 'AI规划',
  settings: '个人设置',
  'question-bank': '学习资料',
} as Record<string, string>)[String(route.name || '')] || '学生档案')

const pageSubtitle = computed(() =>
  route.name === 'feedback'
    ? '上传整张作答照片，查看批改结果与反馈 PDF。'
    : route.name === 'dashboard'
    ? '查看历次考试表现、班级对比和薄弱知识点。'
    : route.name === 'knowledge'
    ? '按教材结构查看掌握情况，定位薄弱知识点和历史练习。'
    : route.name === 'mistakes'
      ? '集中管理考试和练习中的错题，按题组复习、生成练习与导出。'
      : route.name === 'question-bank'
        ? '查看教师分发资料，并管理自己上传的学习资料。'
        : route.name === 'study-tasks'
          ? '查看教师发布或自主创建的每日、每周学习计划。'
        : route.name === 'planner'
          ? '根据掌握情况生成测试、补差训练和学习报告，辅助规划下一步练习。'
            : route.name === 'settings'
              ? '管理账号登录状态，使用绑定密钥关联学生档案。'
              : ''
)

const activeMenuKey = computed(() => {
  return String(route.name || '')
})
const studentName = computed(() => session.student?.name || '')
const studentSchool = computed(() => session.student?.school_name || '')
const studentGrade = computed(() => session.student?.grade_name || '')
const studentClassName = computed(() => session.student?.class_name || '')
const displayName = computed(() => studentName.value || session.account?.username || '')
const displayInitial = computed(() => (displayName.value || '学').slice(0, 1))
const displayRole = computed(() => {
  return session.isDemo || session.isBound ? '学生' : '账号'
})

function go(name: string) {
  if (route.name === name) return
  drawerOpen.value = false
  router.push({ name })
}

async function onLogout() {
  await session.logout()
  router.replace({ name: 'login' })
}
</script>

<style scoped>
.layout-sider-pc { position:sticky; top:0; align-self:flex-start; height:100vh; overflow:hidden; background:linear-gradient(180deg,#06182b 0%,#031322 100%) !important; box-shadow:4px 0 18px rgba(15,23,42,.08); }
.layout-sider-pc :deep(.ant-layout-sider-children){ display:flex; flex-direction:column; height:100%; min-height:0; }
.layout-sider-pc :deep(.ant-layout-sider-trigger){ position:static; flex:0 0 60px; width:100% !important; height:60px; border-top:1px solid rgba(148,163,184,.12); background:rgba(8,42,73,.78); color:#dbeafe; font-size:16px; line-height:60px; }
.logo{ height:70px; margin:0 10px 12px; padding:0 10px; color:#fff; display:flex; align-items:center; gap:12px; border-bottom:1px solid rgba(148,163,184,.12); font-weight:800; }
.logo-mark{ display:inline-flex; align-items:center; justify-content:center; width:32px; height:32px; flex:0 0 32px; border-radius:10px; background:linear-gradient(135deg,#1677ff 0%,#0f5ecb 100%); color:#fff; font-size:16px; font-weight:900; box-shadow:0 10px 20px rgba(22,119,255,.24); }
.logo-text{ color:#f8fafc; font-size:16px; line-height:24px; white-space:nowrap; }
.layout-sider-pc.ant-layout-sider-collapsed .logo{ justify-content:center; margin-inline:8px; padding-inline:0; }
.layout-sider-pc.ant-layout-sider-collapsed .logo-text{ display:none; }
.layout-sider-pc :deep(.ant-menu){ flex:1 1 auto; min-height:0; overflow-y:auto; overflow-x:hidden; padding:4px 7px 18px; border-inline-end:0 !important; background:transparent !important; user-select:none; caret-color:transparent; }
.layout-sider-pc :deep(.ant-menu-item){ width:auto; height:48px; margin:4px 0; padding-inline:22px !important; border-radius:9px; color:#cbd5e1; font-size:15px; font-weight:700; line-height:48px; border-inline-end:0 !important; outline:none; }
.layout-sider-pc :deep(.ant-menu-item:hover){ background:rgba(148,163,184,.12) !important; color:#fff !important; }
.layout-sider-pc :deep(.ant-menu-item-selected){ background:#1677ff !important; color:#fff !important; box-shadow:0 10px 24px rgba(22,119,255,.28); }
.layout-sider-pc :deep(.ant-menu-item::after){ display:none !important; }
.layout-sider-pc.ant-layout-sider-collapsed :deep(.ant-menu){ padding-inline:7px; }
.layout-sider-pc.ant-layout-sider-collapsed :deep(.ant-menu-item){ display:flex; align-items:center; justify-content:center; padding-inline:0 !important; font-size:13px; }
.header{ background:#fff; padding:0 20px; height:64px; display:flex; align-items:center; justify-content:space-between; border-bottom:1px solid #eef2f7; box-shadow:0 1px 0 rgba(15,23,42,.02); flex-shrink:0; }
.header--narrow{ height:56px; padding:0 12px; }
.header-left{ display:flex; align-items:center; gap:10px; min-width:0; flex:1 1 auto; }
.title{ font-size:18px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.header-subtitle{ min-width:0; color:#64748b; font-size:14px; font-weight:600; line-height:22px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.header-right{ display:flex; align-items:center; justify-content:flex-end; gap:12px; flex-shrink:0; min-width:0; }
.student-block{ display:flex; align-items:center; gap:10px; min-width:0; max-width:720px; }
.avatar{ background:linear-gradient(135deg,#1677ff 0%,#145fd7 100%); color:#fff; font-weight:800; box-shadow:0 0 0 3px #eef6ff; }
.student-info{ display:flex; align-items:center; min-width:0; }
.name-line{ display:inline-flex; align-items:center; gap:10px; min-width:0; height:34px; }
.name,.role,.student-tag{ height:34px; color:#334155; font-weight:700; font-size:14px; line-height:34px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.role{ color:#64748b; }
.student-tags{ display:flex; align-items:center; gap:14px; min-width:0; }
.student-tag--school{ max-width:240px; }
.bind-tip{ height:30px; border-radius:8px; font-weight:700; }
.logout-btn{ height:34px; padding:0 14px; border-radius:8px; font-size:14px; font-weight:700; border-color:#dbe3ef; color:#334155; background:#fff; box-shadow:none; }
.logout-btn:hover{ color:#145fd7; border-color:#93c5fd; background:#f8fbff; }
.menu-trigger{ display:flex; flex-direction:column; justify-content:center; gap:5px; width:40px; height:40px; padding:0; border:none; background:transparent; cursor:pointer; flex-shrink:0; border-radius:8px; }
.menu-trigger:hover{ background:rgba(0,0,0,.04); }
.menu-trigger__bar{ height:2px; width:22px; background:#262626; border-radius:1px; }
.content{ margin:20px; min-height:calc(100vh - 112px); }
.content--narrow{ width:calc(100% - 20px); max-width:calc(100% - 20px); margin:10px; min-height:calc(100dvh - 150px); padding-bottom:calc(76px + env(safe-area-inset-bottom)); box-sizing:border-box; overflow-x:hidden; }
.bottom-nav{position:fixed;z-index:900;left:0;right:0;bottom:0;height:calc(64px + env(safe-area-inset-bottom));padding:5px 8px env(safe-area-inset-bottom);display:grid;grid-template-columns:repeat(5,1fr);border-top:1px solid #dce6f2;background:rgba(255,255,255,.96);box-shadow:0 -8px 30px rgba(21,54,91,.08);backdrop-filter:blur(16px)}
.bottom-nav button{min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;border:0;border-radius:11px;background:transparent;color:#738398;font-family:inherit;font-size:11px;font-weight:700}.bottom-nav .app-icon{font-size:22px}.bottom-nav button.active{color:#176fe5;background:#f0f6ff}
@media (max-width:1120px){ .student-tag--school{ max-width:180px; } }
@media (max-width:940px){ .student-tag--school{ max-width:140px; } }
@media (max-width:767.98px){ .header-subtitle,.header--narrow .student-tags{ display:none; } .header--narrow .student-block{ max-width:44vw; } .header--narrow .student-info{ max-width:26vw; } }
@media (max-width:560px){
  .header--narrow .avatar,.header--narrow .student-info{ display:none; }
  .header--narrow .header-right{ gap:8px; }
  .header--narrow .title{ font-size:16px; }
}
</style>
