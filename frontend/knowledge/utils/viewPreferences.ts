const key=(s:any)=>`student-graph-v1:${s.account?.id}:${s.student?.id}`
export function readStudentViewPreferences(s:any,view:string,defaults:any) {
  try {return {...defaults,...JSON.parse(localStorage.getItem(key(s))||'{}')}} catch{return defaults}
}
export function writeStudentViewPreferences(s:any,view:string,value:any) {
  try {localStorage.setItem(key(s),JSON.stringify(value))} catch{}
}
