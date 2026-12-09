// src/api/leafKps.ts
import request from './request'   // 同目录

/** 后端 item 结构 */
export type LeafItem = {
  leafKpId: number
  leafKpName: string | null
  masteryScore: number | null
  parentPath: string | null
  parentIdsPath: string | null
  /** 从根到叶的父链，不含叶子本身 */
  levels: string[]
  /** 新增：所属课本 */
  bookId?: number | null
  bookName?: string | null
}

/** 后端 data 结构 */
export type LeafKpsData = {
  studentId: number
  examId: number | null          // 兼容按 snapshot 取数时后端可能暂无 examId
  snapshot?: string              // 按 snapshot 查询时回填
  bottom: number | null
  meta: {
    mode: string
    counts?: {
      /** 兼容后端的新字段命名 */
      total_all?: number
      total?: number
      /** 兼容旧调用约定（有分数的数量） */
      withScore?: number
    }
  }
  items: LeafItem[]
}

function normalizeCounts(counts: any, items: any[]): NonNullable<LeafKpsData['meta']['counts']> {
  const total_all = Number(counts?.total_all ?? counts?.totalAll ?? items.length) || 0
  const total     = Number(counts?.total     ?? counts?.withScore ?? items.filter((i:any) => i?.masteryScore != null).length) || 0
  return { total_all, total, withScore: total }
}

/**
 * ① 按 examId 查询（保留旧用法）
 * 取叶子知识点（含父链）。后端若返回 {ok,data} 或直接返回 data，这里都兼容。
 * @param studentId 学生ID
 * @param examId    考试ID
 * @param opts      { bottom?: number }  仅保留掌握度底部X%
 */
export async function fetchLeafKps(
  studentId: number | string,
  examId: number | string,
  opts?: { bottom?: number }
): Promise<LeafKpsData> {
  const bottom = opts?.bottom

  const { data } = await request.get(`/students/${studentId}/exams/${examId}/leaf-kps`, {
    params: bottom != null ? { bottom } : undefined,
  })

  // 兼容 {ok, data} 与直接 data 两种形态
  const payload: any = (data && data.data) ? data.data : (data || {})
  const items = Array.isArray(payload.items) ? payload.items : []
  const metaCounts = normalizeCounts(payload.meta?.counts, items)

  return {
    studentId: Number(payload.studentId ?? studentId),
    examId: payload.examId != null ? Number(payload.examId) : Number(examId),
    snapshot: payload.snapshot,
    bottom: (payload.bottom ?? bottom ?? null) as number | null,
    meta: { mode: payload.meta?.mode ?? 'unknown', counts: metaCounts },
    items: items.map((it: any) => ({
      leafKpId: Number(it.leafKpId),
      leafKpName: it.leafKpName ?? null,
      masteryScore: (it.masteryScore ?? null) as number | null,
      parentPath: it.parentPath ?? null,
      parentIdsPath: it.parentIdsPath ?? null,
      levels: Array.isArray(it.levels) ? it.levels : [],
      // 课本信息（后端已返回）
      bookId: it.bookId != null ? Number(it.bookId) : null,
      bookName: it.bookName ?? null,
    })),
  }
}

/**
 * ② 按 snapshot 查询（与 grade_levels/distribution 的参数风格一致）
 * GET /api/leaf_kps/by_snapshot?student_id=&snapshot_name=&subject=&bottom=
 * @param studentId 学生ID
 * @param snapshotName 快照名（如“2024年高一上考试2”）
 * @param opts { subject?: string; bottom?: number }
 */
export async function fetchLeafKpsBySnapshot(
  studentId: number | string,
  snapshotName: string,
  opts?: { subject?: string; bottom?: number }
): Promise<LeafKpsData> {
  const subject = opts?.subject ?? 'ALL'
  const bottom  = opts?.bottom

  const { data } = await request.get('/leaf_kps/by_snapshot', {
    params: {
      student_id: studentId,
      snapshot_name: snapshotName,
      subject,
      ...(bottom != null ? { bottom } : {})
    }
  })

  // 兼容 {ok, data} 与直接 data 两种形态
  const payload: any = (data && data.data) ? data.data : (data || {})
  const items = Array.isArray(payload.items) ? payload.items : []
  const metaCounts = normalizeCounts(payload.meta?.counts, items)

  return {
    studentId: Number(payload.studentId ?? studentId),
    examId: payload.examId != null ? Number(payload.examId) : null,
    snapshot: payload.snapshot ?? snapshotName,
    bottom: (payload.bottom ?? bottom ?? null) as number | null,
    meta: { mode: payload.meta?.mode ?? 'unknown', counts: metaCounts },
    items: items.map((it: any) => ({
      leafKpId: Number(it.leafKpId),
      leafKpName: it.leafKpName ?? null,
      masteryScore: (it.masteryScore ?? null) as number | null,
      parentPath: it.parentPath ?? null,
      parentIdsPath: it.parentIdsPath ?? null,
      levels: Array.isArray(it.levels) ? it.levels : [],
      // 课本信息（后端已返回）
      bookId: it.bookId != null ? Number(it.bookId) : null,
      bookName: it.bookName ?? null,
    })),
  }
}

/** ========== 可选：把扁平 items 组装成“从顶层到叶子”的树结构 ========== */

export type LeafTreeNode = {
  id: string            // 层级唯一键
  name: string          // 节点显示名（父级名或叶子名）
  depth: number         // 根从1开始
  children: LeafTreeNode[]
  isLeaf: boolean
  // 叶子额外信息
  leafKpId?: number
  leafKpName?: string | null
  masteryScore?: number | null
  // 新增：课本信息（便于前端直接展示“必修一 ……”）
  bookId?: number | null
  bookName?: string | null
  // 聚合指标（对后代叶子）
  aggLeafCount: number
  aggAvgMastery: number | null
}

/**
 * 把后端 items 转为可逐层展开的树；首屏仅显示顶层父级。
 * 同层排序：平均掌握度更低的在前，其次按名称。
 */
export function buildLeafTree(items: LeafItem[]): LeafTreeNode[] {
  const root = new Map<string, LeafTreeNode>()

  // 逐条塞入
  for (const it of items) {
    const levels = it.levels || []
    let parentMap = root
    let parentId = ''

    // 依次创建父节点
    levels.forEach((lvl, idx) => {
      const key = `${parentId}>${lvl}`
      let node = (parentMap as any).get?.(key) as LeafTreeNode | undefined
      if (!node) {
        node = {
          id: key,
          name: lvl,
          depth: idx + 1,
          children: [],
          isLeaf: false,
          aggLeafCount: 0,
          aggAvgMastery: null,
        }
        ;(parentMap as any).set(key, node)
      }
      // 为下一层准备子Map
      if (!(node as any)._childMap) (node as any)._childMap = new Map<string, LeafTreeNode>()
      parentMap = (node as any)._childMap
      parentId = key
    })

    // 追加叶子
    const leafKey = `${parentId}>${it.leafKpId}`
    const leaf: LeafTreeNode = {
      id: leafKey,
      name: it.leafKpName ?? String(it.leafKpId),
      depth: levels.length + 1,
      children: [],
      isLeaf: true,
      leafKpId: it.leafKpId,
      leafKpName: it.leafKpName,
      masteryScore: it.masteryScore ?? null,
      // 回填课本信息
      bookId: it.bookId ?? null,
      bookName: it.bookName ?? null,
      aggLeafCount: 1,
      aggAvgMastery: it.masteryScore ?? null,
    }
    ;(parentMap as any).set(leafKey, leaf)
  }

  // 拍平 + 计算聚合
  function finalize(map: Map<string, LeafTreeNode>): LeafTreeNode[] {
    const arr: LeafTreeNode[] = []
    for (const [, n] of map) {
      const childMap: Map<string, LeafTreeNode> | undefined = (n as any)._childMap
      if (childMap) {
        n.children = finalize(childMap)
        delete (n as any)._childMap
      }
      if (!n.isLeaf) {
        let cnt = 0
        let sum = 0
        const walk = (x: LeafTreeNode) => {
          if (x.isLeaf) {
            cnt++
            if (typeof x.masteryScore === 'number') sum += x.masteryScore
          }
          x.children.forEach(walk)
        }
        n.children.forEach(walk)
        n.aggLeafCount = cnt
        n.aggAvgMastery = cnt > 0 ? +(sum / cnt).toFixed(4) : null
      }
      arr.push(n)
    }
    arr.sort((a, b) => {
      const aa = a.aggAvgMastery ?? Number.POSITIVE_INFINITY
      const bb = b.aggAvgMastery ?? Number.POSITIVE_INFINITY
      if (aa !== bb) return aa - bb
      return a.name.localeCompare(b.name, 'zh-CN')
    })
    return arr
  }

  return finalize(root)
}
