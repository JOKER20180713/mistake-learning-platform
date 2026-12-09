import { defineStore } from 'pinia'
import { getStudents, type Student } from '../api'

export const useStudentStore = defineStore('student', {
  state: () => ({
    students: [] as Student[],
    currentStudentId: localStorage.getItem('student_id') || '',
  }),
  actions: {
    async init() {
      const res = await getStudents()
      if (res?.ok && res.data?.length) {
        this.students = res.data
        if (!this.currentStudentId) this.currentStudentId = String(res.data[0].id)
        localStorage.setItem('student_id', this.currentStudentId)
      }
    },
    setCurrent(id: string) {
      this.currentStudentId = id
      localStorage.setItem('student_id', id)
    },
  },
})
