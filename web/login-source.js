function loginView() {
  const isRegister = state.authMode === "register";
  const rememberedUsername = localStorage.getItem(LAST_LOGIN_ACCOUNT_KEY) || "";
  return `
    <main class="login-shell">
      <section class="auth-hero" aria-label="AI新苗教师端介绍">
        <div class="auth-brand-lockup">
          <h1><span>AI新苗</span><span>教师端</span></h1>
          <div class="auth-brand-logo">
            <img src="/ai-xinmiao-logo.png" alt="AI新苗教师端">
          </div>
        </div>
        <p>用独立教师账号进入系统；关联学校和班级后，可同步学生与学情数据。</p>
        <div class="auth-hero-points" aria-label="教师端功能">
          <span>班级学情</span>
          <span>知识图谱</span>
          <span>考试分析</span>
          <span>AI 组卷</span>
          <span>自建题库</span>
        </div>
      </section>
      <section class="login-panel">
        <div class="auth-panel-head">
          <h2>${isRegister ? "注册账号" : "账号登录"}</h2>
          <p>${isRegister ? "创建教师账号后即可进入系统。" : "登录后可关联学校、班级与学生数据。"}</p>
        </div>
        <div class="auth-mode-switch" role="tablist" aria-label="教师账号登录与注册">
          <button type="button" role="tab" aria-selected="${!isRegister}" class="${!isRegister ? "is-active" : ""}" data-auth-mode="login">登录</button>
          <button type="button" role="tab" aria-selected="${isRegister}" class="${isRegister ? "is-active" : ""}" data-auth-mode="register">注册</button>
        </div>
        ${state.error ? `<div class="alert danger">${esc(state.error)}</div>` : ""}
        <form class="login-form" id="${isRegister ? "registerForm" : "loginForm"}">
          ${isRegister ? `<label>显示名称<input name="name" autocomplete="name" placeholder="可填真实姓名或昵称"></label>` : ""}
          <label class="required-field">${isRegister ? "账号" : "教师账号"}<input name="username" autocomplete="username" value="${isRegister ? "" : esc(rememberedUsername)}" placeholder="${isRegister ? "请输入手机号或自定义账号" : "教师编号、手机号或自定义账号"}" required></label>
          <label class="required-field">密码<input name="password" type="password" autocomplete="${isRegister ? "new-password" : "current-password"}" placeholder="${isRegister ? "至少 6 位" : "请输入密码"}" required></label>
          ${isRegister ? `<p class="auth-note">注册后系统会先创建一个默认学校；后续可在学校设置中关联真实学校。</p>` : ""}
          ${isRegister ? "" : `<label class="auth-remember"><input name="remember" type="checkbox" checked>记住账号</label>`}
          <button class="btn primary wide" type="submit" ${state.loading ? "disabled" : ""}>${state.loading ? "处理中..." : isRegister ? "注册并进入" : "登录"}</button>
        </form>
        <div class="auth-linkline">
          ${isRegister ? `已有账号？<button type="button" data-auth-mode="login">返回登录</button>` : `还没有账号？<button type="button" data-auth-mode="register">立即注册</button>`}
        </div>
      </section>
    </main>
  `;
}
