import { defineStore } from 'pinia'
import dayjs from 'dayjs'
import { getAiPlan, type PlanItem } from '../api'

export const usePlannerStore = defineStore('planner', {
  state: () => ({
    items: [] as PlanItem[],
    loading: false,
  }),
  actions: {
    generateLocal(params: { start: string; end: string; dailyMinutes: number; subjects: string[]; weakTopics: string[] }) {
      const { start, end, dailyMinutes, subjects, weakTopics } = params
      const startD = dayjs(start), endD = dayjs(end)
      const days = endD.diff(startD, 'day') + 1
      const per = Math.max(20, Math.min(90, Math.floor(dailyMinutes / 3)))
      const out: PlanItem[] = []
      for (let d = 0; d < days; d++) {
        const date = startD.add(d, 'day').format('YYYY-MM-DD')
        const subj = subjects[d % subjects.length] || subjects[0]
        const topic = weakTopics[(d + Math.floor(d/subjects.length)) % Math.max(1, weakTopics.length)] || '综合复习'
        out.push({ date, subject: subj, topic, minutes: per, type: '复习' })
        out.push({ date, subject: subj, topic: '针对性练习', minutes: per, type: '练习' })
        out.push({ date, subject: subj, topic: '错题回顾', minutes: Math.max(15, dailyMinutes - 2*per), type: '错题' })
      }
      this.items = out
    },
    async fetchFromServer(studentId: string, payload: any) {
      this.loading = true
      try {
        const res = await getAiPlan(studentId, payload)
        if (res?.ok) this.items = res.data
      } finally { this.loading = false }
    },
  },
})
