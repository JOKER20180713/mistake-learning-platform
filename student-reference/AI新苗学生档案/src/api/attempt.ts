
import request from './request'

export function submitPaperAttempt(data:any){
  return request.post('/api/attempt/submit-paper', data)
}
