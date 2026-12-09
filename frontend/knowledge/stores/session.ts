import {reactive} from 'vue'
import {request} from '../api/report'
const state=reactive<any>({student:null,account:null,isDemo:false,init:async()=>{}})
export async function initializeSession() {
  const me=await request('/auth/me')
  const sid=location.pathname.split('/')[2]
  const student=await request('/students/'+encodeURIComponent(sid))
  state.student=student;state.account=me.user
  return state
}
export const useSession=()=>state
