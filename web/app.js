'use strict';
const root = document.getElementById('app');
let csrf = '';
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(path, options = {}) {
  const response = await fetch('/api/v1' + path, {...options, headers: {'Content-Type':'application/json','X-CSRF-Token':csrf,...options.headers}});
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || '请求失败');
  return result.data;
}
function login() {
  root.innerHTML = `<main class="login-shell"><section class="auth-hero"><h1>AI新苗</h1><p>错题学习平台 · 本地演示</p><p>登录后查看本人或授权班级的材料，进入识别与复核。</p></section><section class="login-panel"><h2>账号登录</h2><form id="login"><label>身份<select name="role"><option value="student">学生</option><option value="teacher">教师</option></select></label><label>账号<input name="username" autocomplete="username" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><button type="submit">登录</button><p role="alert" id="error"></p></form></section></main>`;
  root.querySelector('form').onsubmit = async event => {
    event.preventDefault(); const button = event.target.querySelector('button'); button.disabled = true;
    try { const data = await api('/auth/login', {method:'POST',body:JSON.stringify(Object.fromEntries(new FormData(event.target)))}); csrf = data.csrf_token; await home(data.user); }
    catch(error) { document.getElementById('error').textContent = error.message; button.disabled = false; }
  };
}
async function home(user) {
  const data = await api('/materials');
  root.innerHTML = `<main class="local-home"><header><h1>AI新苗 · 学习材料</h1><p>${escapeHtml(user.name)} · ${escapeHtml(user.school_name)}</p><a href="/learning">进入错题识别与复核 →</a> <button id="logout">退出登录</button></header><p>此入口为合成账号的权限演示。完整学生档案使用 run_student_workspace.py。</p>${data.items.map(item => `<article><h2>${escapeHtml(item.title)}</h2><a href="/api/v1/materials/${encodeURIComponent(item.id)}/file">下载材料</a></article>`).join('')}</main>`;
  document.getElementById('logout').onclick = async () => { await api('/auth/logout',{method:'POST',body:'{}'}); csrf=''; login(); };
}
api('/auth/me').then(data => { csrf=data.csrf_token; return home(data.user); }).catch(login);
