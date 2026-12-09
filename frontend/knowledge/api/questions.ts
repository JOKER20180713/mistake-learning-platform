import {request} from './report'
const escape=(v:string)=>String(v||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!))
export function clearQuestionCache() {}
export async function getQuestionByQid(qid:string,...rest:any[]) {
  const data=await request('/graph/questions/'+encodeURIComponent(qid))
  // The legacy renderer accepts HTML, so escape twice across its decode/render boundary.
  return {...data,stem:escape(escape(data.stem+'\n\n学生原答：'+(data.student_answer||'未提供'))).replace(/\n/g,'<br/>')}
}
