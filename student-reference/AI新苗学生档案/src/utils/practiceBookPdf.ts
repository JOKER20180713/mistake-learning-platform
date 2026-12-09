import { fetchGeneratedPracticeBookPdf } from '@/api/realPapers'

function safePdfName(value: unknown): string {
  const stem = String(value || '每日练习')
    .replace(/[\\/:*?"<>|]/g, '-')
    .replace(/\s+/g, ' ')
    .trim()
  return `${stem || '每日练习'}.pdf`
}

export async function downloadPracticeBookPdf(bookId: string | number, title?: string) {
  const blob = await fetchGeneratedPracticeBookPdf(bookId)
  const url = window.URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = safePdfName(title)
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.URL.revokeObjectURL(url)
}

export async function practiceBookPdfErrorMessage(error: any): Promise<string> {
  const data = error?.response?.data
  if (data instanceof Blob) {
    try {
      const payload = JSON.parse(await data.text())
      return payload?.detail || payload?.error || 'PDF生成失败'
    } catch {}
  }
  return data?.detail || data?.error || error?.message || 'PDF生成失败'
}
