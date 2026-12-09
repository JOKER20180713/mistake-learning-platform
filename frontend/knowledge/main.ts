import {createApp,h} from 'vue'
import Antd from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import Knowledge from './pages/Knowledge.vue'
import {initializeSession} from './stores/session'
import './style.css'
async function start() {
  try {
    const s=await initializeSession()
    createApp({render:()=>h('main',{class:'graph-page'},[
      h('header',{class:'graph-heading'},[
        h('div',[h('p',s.student.organization),h('h1',s.student.name+' · 知识图谱'),h('span',s.student.classes.map((c:any)=>c.grade+' · '+c.name).join(' / '))]),
        h('a',{href:'/students/'+s.student.id},'返回学生材料 →')]),
      h('p',{class:'graph-note'},'按教材末级节点归档。AI初审允许人工复核；核验统计与AI初审分别展示，单次正误不代表已经掌握。'),h(Knowledge)])}).use(Antd).mount('#knowledge-root')
  } catch(e:any) {
    const root=document.querySelector('#knowledge-root')!; root.textContent='无法读取该学生知识图谱：'+e.message+'。'
    const link=document.createElement('a');link.href='/';link.textContent='返回登录';root.append(link)
  }
}
start()
