export type Book = { id: string; name: string }
export type KNode = { id:string; title:string; rate:number|null; avg:number|null; children?:KNode[]; [key:string]:any }
export type PracticeItem = { qid:string; correct:boolean|null; result:string; [key:string]:any }
export const SUBJECTS = [{id:82,key:'math',name:'数学'}]
export async function request(path:string) {
  const response = await fetch('/api/v1'+path,{credentials:'same-origin'})
  const body=await response.json()
  if(!response.ok) throw Error(body.message || '请求失败')
  return body.data
}
export async function getReportBooks(subject:unknown):Promise<Book[]> {
  const data=await request('/graph/catalog')
  return data.trees.map((n:KNode)=>({id:n.id.slice(5),name:n.title}))
}
export const getReportTree=(sid:string,opts:any)=>request(`/graph/tree/${sid}?book_id=${encodeURIComponent(opts.book_id)}`)
export const getNodePractice=(sid:string,nid:string)=>request(`/graph/practice/${sid}?node_id=${encodeURIComponent(nid)}`)
export async function getBookPracticeSummary(sid:string,bid:string) {
  const rows:PracticeItem[]=await getNodePractice(sid,'book:'+bid)
  return {total:rows.filter(r=>r.correct!==null).length,correct:rows.filter(r=>r.correct===true).length}
}
