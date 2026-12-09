// src/stores/knowledge.ts
import { defineStore } from 'pinia'
import { getOverview, getKnowledgeTree, type Overview, type KNode } from '../api'

export const useKnowledgeStore = defineStore('knowledge', {
  state: () => ({
    overview: null as Overview | null,
    tree: [] as KNode[],
    loading: false,
    // 当前知识树上下文（与 /report/tree 对齐）
    subject: null as string | number | null,
    bookId: null as string | number | null,
  }),

  actions: {
    /** 设置知识树上下文（学科/课本） */
    setContext(subject: string | number | null, bookId: string | number | null) {
      this.subject = subject
      this.bookId = bookId
    },

    /**
     * 刷新概览与知识树
     * @param studentId 学生ID
     * @param subject   学科（可选；不传则使用 state.subject）
     * @param bookId    课本ID（可选；不传则使用 state.bookId）
     */
    async reload(studentId: string | number, subject?: string | number | null, bookId?: string | number | null) {
      this.loading = true
      try {
        // 1) 概览
        this.overview = await getOverview(String(studentId))

        // 2) 知识树（/report/tree 需要 subject 和 book_id）
        const subj = subject ?? this.subject
        const bid  = bookId ?? this.bookId

        if (subj && bid) {
          const kt = await getKnowledgeTree(String(studentId), { subject: subj, book_id: bid })
          this.tree = kt?.data ?? []
        } else {
          // 若上下文未就绪，清空树，等待页面设置后再调 reload
          this.tree = []
        }

        // 同步保存上下文（若本次传入了）
        if (subject !== undefined) this.subject = subject ?? null
        if (bookId  !== undefined) this.bookId  = bookId ?? null
      } finally {
        this.loading = false
      }
    },
  },
})
