import http from './http'

export interface VideoExplanation {
  id: string
  collection: string
  chapter: string
  lesson_type: string
  item_no: string
  title: string
  filename: string
  size: number
  url: string
}

export interface VideoChapter {
  index: number
  start: number
  title: string
}

interface StudentVideoIdentity {
  student_id: number
  account_key: string
}

export async function getVideoExplanations(identity: StudentVideoIdentity): Promise<VideoExplanation[]> {
  const payload = await http.get('/api/video-explanations', { params: identity, __skipStudentId: true } as any) as any
  return Array.isArray(payload?.data?.videos) ? payload.data.videos : []
}

export async function getVideoChapters(videoId: string, identity: StudentVideoIdentity): Promise<VideoChapter[]> {
  const encodedPath = videoId.split('/').map(encodeURIComponent).join('/')
  const payload = await http.get(`/api/video-explanations/chapters/${encodedPath}`, { params: identity, __skipStudentId: true } as any) as any
  return Array.isArray(payload?.data?.chapters) ? payload.data.chapters : []
}
