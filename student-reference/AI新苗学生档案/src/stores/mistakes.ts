import { defineStore } from 'pinia'
import { listMistakes, createMistake, updateMistake, type Mistake } from '../api'

const KEY = (sid: string) => `mistakes_${sid}`

export const useMistakeStore = defineStore('mistakes', {
  state: () => ({
    items: [] as Mistake[],
    loading: false,
  }),
  actions: {
    async reload(studentId: string) {
      this.loading = true
      try {
        const res = await listMistakes(studentId)
        if (res?.ok && res.data?.length) this.items = res.data
        else this.items = JSON.parse(localStorage.getItem(KEY(studentId)) || '[]')
      } finally { this.loading = false }
    },
    async add(m: Mistake) {
      const res = await createMistake(m)
      if (!res?.ok) return
      this.items.unshift(m)
      localStorage.setItem(KEY(m.student_id), JSON.stringify(this.items))
    },
    async patch(studentId: string, id: string, patch: Partial<Mistake>) {
      await updateMistake(id, patch)
      const idx = this.items.findIndex(i => i.id === id)
      if (idx >= 0) { this.items[idx] = { ...this.items[idx], ...patch } }
      localStorage.setItem(KEY(studentId), JSON.stringify(this.items))
    },
  }
})
