// Reuse the teacher application's loginView (unchanged file) and shell/component classes.
// Integration code below connects only the implemented local identity and resource APIs.
const app = document.querySelector('#app');
const LAST_LOGIN_ACCOUNT_KEY = 'mistake-demo-last-account';
const state = {authMode:'login', role:'student', loading:false, error:'', user:null, csrf:'', classes:[], students:[], materials:[], total:0, selected:0, q:'', profile:null};
function esc(value) { return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

async function api(path, options={}) {
  const res = await fetch('/api/v1' + path, {...options,credentials:'same-origin',headers:{'Content-Type':'application/json',...(state.csrf ? {'X-CSRF-Token':state.csrf}:{}),...(options.headers||{})}});
  const body = await res.json();
  if (!res.ok) {
    const error = new Error(`${body.message}（请求编号 ${body.request_id}）`);
    error.status = res.status;
    if (res.status === 401 && path !== '/auth/login') { state.user=null;state.csrf=''; }
    throw error;
  }
  return body.data;
}

function renderLogin() {
  app.innerHTML = loginView().replace('/ai-xinmiao-logo.png','/assets/ai-xinmiao-logo.png');
  const teacher = state.role === 'teacher';
  app.querySelector('.auth-brand-lockup h1 span:last-child').textContent = teacher ? '教师端' : '学生端';
  app.querySelector('.auth-hero').setAttribute('aria-label','AI新苗错题学习平台介绍');
  app.querySelector('.auth-brand-logo img').alt = 'AI新苗';
  app.querySelector('.auth-hero > p').textContent = teacher ? '使用教师账号查看已授权班级与学生资料。' : '使用学生账号查看和检索自己的学习资料。';
  app.querySelector('.auth-hero-points').innerHTML = '<span>个人资料</span><span>班级授权</span><span>资料检索</span><span>安全下载</span>';
  app.querySelector('.auth-panel-head p').textContent = teacher ? '进入已授权班级，查看学生资料。' : '登录后查看本人的资料与练习附件。';
  app.querySelector('.auth-mode-switch').setAttribute('aria-label','登录身份');
  const tabs = app.querySelectorAll('[role=tab]');
  tabs.forEach((tab,i) => {
    const role = i ? 'teacher':'student';
    tab.textContent = i ? '教师':'学生';
    tab.classList.toggle('is-active',state.role === role);
    tab.setAttribute('aria-selected',String(state.role === role));
    tab.disabled = state.loading;
    tab.onclick = () => {state.role=role;state.error='';renderLogin();};
  });
  const username = app.querySelector('[name=username]');
  username.parentElement.firstChild.textContent = teacher ? '教师账号' : '学生账号';
  username.placeholder = teacher ? '请输入教师账号' : '请输入学生账号';
  username.maxLength=80;
  app.querySelector('[name=password]').maxLength=128;
  const example = teacher ? 'teacher_a / TeacherDemo123!' : 'student_a1 / StudentDemo123!';
  app.querySelector('.auth-linkline').textContent = '本地演示账号：' + example;
  const errorBox = app.querySelector('.alert');
  if (errorBox) errorBox.setAttribute('role','alert');
  app.querySelector('#loginForm').onsubmit = async event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const credentials = {role:state.role,username:String(form.get('username')).trim(),password:String(form.get('password'))};
    if (form.get('remember')) localStorage.setItem(LAST_LOGIN_ACCOUNT_KEY,credentials.username);
    else localStorage.removeItem(LAST_LOGIN_ACCOUNT_KEY);
    state.loading=true;state.error='';renderLogin();
    try {
      const data=await api('/auth/login',{method:'POST',body:JSON.stringify(credentials)});
      state.user=data.user;state.csrf=data.csrf_token;state.selected=0;state.q='';
      await loadHome();
    } catch(error) {state.error=error.message;}
    finally {state.loading=false;render();}
  };
}

async function loadHome() {
  state.profile=null;state.classes=[];state.students=[];
  if (state.user.role==='teacher') {
    state.classes=(await api('/classes')).items;
    for (const c of state.classes) {
      const people=(await api(`/classes/${c.id}/students`)).items;
      state.students.push(...people.map(p=>({...p,class_name:c.name})));
    }
  } else {
    state.profile=await api(`/students/${state.user.student_id}`);
  }
  await loadMaterials();
}

async function loadMaterials() {
  const params=new URLSearchParams({q:state.q});
  if (state.selected) params.set('student_id',state.selected);
  const data=await api('/materials?'+params);
  state.materials=data.items;state.total=data.total;
}

function render() {
  if (!state.user) return renderLogin();
  const teacher=state.user.role==='teacher';
  const profile=state.profile;
  app.innerHTML=`<div class="app-shell">
    <aside class="sidebar"><div class="sidebar-brand"><div class="brand-mark small">${teacher?'师':'学'}</div><div><strong>AI新苗 · 错题学习</strong><span>${esc(state.user.name)} · ${teacher?'教师':'学生'}</span></div></div>
      <nav><button class="is-active">${teacher?'班级与学生资料':'我的学习资料'}</button><a class="btn" href="/learning">整图审核与学习练习 →</a></nav>
      <p class="demo-note">本地演示 · 合成账号与资料</p></aside>
    <main class="main"><header class="topbar"><div class="topbar-copy"><h1>${teacher?'班级与学生资料':'我的学习资料'}</h1><p>${teacher?'查看授权班级学生的学习资料':'查看、检索和下载本人的学习资料'}</p></div><div class="top-actions"><span class="top-school-name">${esc(state.user.school_name)}</span><button class="btn" id="logoutBtn">退出</button></div></header>
    ${state.error?`<div class="page-alert danger" role="alert">${esc(state.error)}</div>`:''}
    ${state.loading?'<div class="page-alert" role="status">正在加载，请稍候……</div>':''}
    <section class="content-grid cols-2 identity-grid"><article class="panel"><div class="panel-head"><h2>${teacher?'授权班级与学生':'我的身份'}</h2></div>
    ${teacher?`<p class="muted">${state.classes.length} 个班级 · ${state.students.length} 位学生</p><div class="student-choices"><button class="btn ${!state.selected?'primary':''}" data-student="0">全部授权资料</button>${state.students.map(s=>`<button class="btn ${state.selected===s.id?'primary':''}" data-student="${s.id}">${esc(s.name)} · ${esc(s.class_name)}</button>`).join('')}</div>${!state.classes.length?'<p class="empty">暂无授权班级，请联系机构管理员。</p>':''}`:
    `<dl class="identity-details"><dt>姓名</dt><dd>${esc(profile?.name||state.user.name)}</dd><dt>账号</dt><dd>${esc(state.user.username)}</dd><dt>班级</dt><dd>${esc(state.user.class_name)}</dd></dl>`}
    </article><article class="panel"><div class="panel-head"><h2>${teacher&&profile?'所选学生':'资料说明'}</h2></div>${teacher&&profile?`<p>${esc(profile.name)} · ${esc(profile.class_name)}</p>`:'<p>图片和练习附件与所属学生关联，登录后按当前权限读取。</p>'}<p class="muted">当前提供基础关键词检索。此处的合成资料用于本轮权限验证。</p></article></section>
    <section class="panel material-panel"><div class="panel-head"><h2>学习资料 <span class="muted">${state.total} 条</span></h2></div>
      <form class="search-row" id="searchForm"><label for="query">关键词</label><input id="query" name="q" maxlength="100" placeholder="搜索标题或资料内容" value="${esc(state.q)}"><button class="btn primary" ${state.loading?'disabled':''}>搜索</button></form>
      <div class="material-grid">${state.materials.map(m=>`<article class="resource-card"><img src="/api/v1/materials/${m.id}/image" alt="${esc(m.student_name)}资料配图（演示）"><div><h3>${esc(m.title)}</h3><p>${esc(m.body)}</p><a class="btn" href="/api/v1/materials/${m.id}/file" download>下载练习附件</a></div></article>`).join('')||'<p class="empty">没有找到符合条件的资料，可更换关键词后重试。</p>'}</div>
    </section></main></div>`;
  document.querySelector('#logoutBtn').onclick=async()=>{
    try {await api('/auth/logout',{method:'POST',body:'{}'});state.user=null;state.csrf='';state.error='';render();}
    catch(error){state.error=error.message;render();}
  };
  document.querySelectorAll('[data-student]').forEach(button=>button.onclick=async()=>{
    state.selected=Number(button.dataset.student);state.error='';state.loading=true;render();
    try {state.profile=state.selected?await api(`/students/${state.selected}`):null;await loadMaterials();}
    catch(error){state.error=error.message;state.materials=[];state.total=0;}
    finally {state.loading=false;render();}
  });
  document.querySelector('#searchForm').onsubmit=async event=>{
    event.preventDefault();state.q=String(new FormData(event.currentTarget).get('q')).trim();state.loading=true;state.error='';render();
    try {await loadMaterials();}catch(error){state.error=error.message;state.materials=[];state.total=0;}
    finally {state.loading=false;render();}
  };
}

async function boot() {
  try {const data=await api('/auth/me');state.user=data.user;state.csrf=data.csrf_token;await loadHome();}
  catch(error) {if(error.status!==401) state.error=error.message;}
  render();
}
boot();
