// src/api/gradeLevels.ts
import request from './request'

// 固定 25 档顺序：A/B/C/D 各 1..5 + E
export const STD_BUCKETS = [
  'A1','A2','A3','A4','A5',
  'B1','B2','B3','B4','B5',
  'C1','C2','C3','C4','C5',
  'D1','D2','D3','D4','D5',
  'E',
]

/**
 * 取等级分布（兼容 countsMap / buckets+counts / buckets+“计数”）。
 * 统一返回：{ buckets, counts, countsMap, myLevel }
 */
export async function fetchGradeLevelDistribution(
  studentId: string | number,
  snapshotName: string,
  opts?: { subject?: string; scope?: string }
): Promise<{
  buckets: string[];
  counts: number[];                     // 与 buckets 对齐
  countsMap: Record<string, number>;    // 便于按键访问
  myLevel: string | null;
}> {
  const subject = opts?.subject ?? 'ALL'
  const scope   = opts?.scope   ?? 'class'

  // 你的拦截器会自动附加 student_id，这里显式传也没问题
  const resp = await request.get('/grade_levels/distribution', {
    params: {
      student_id: studentId,
      // 后端已兼容 snapshot / snapshot_name，这里用 snapshot_name 以保持向后兼容
      snapshot_name: snapshotName,
      subject,
      scope,
    },
  })

  // 兼容：resp -> { ok, data } 或直接是 data
  const payload = (resp?.data && resp.data.data) ? resp.data.data : (resp?.data || resp || {})

  // 1) 取 buckets（没有就用固定顺序）
  const buckets: string[] = Array.isArray(payload.buckets)
    ? payload.buckets.slice()
    : STD_BUCKETS.slice()

  // 2) 取 counts：优先 payload.counts (数组)；其次中文“计数”；最后把对象映射转成数组
  let countsArr: number[] | undefined
  if (Array.isArray(payload.counts)) {
    countsArr = payload.counts.map((n: any) => Number(n) || 0)
  } else if (Array.isArray(payload['计数'])) {
    countsArr = payload['计数'].map((n: any) => Number(n) || 0)
  }

  // 3) countsMap：优先用后端给的；如果没有，用 buckets+counts 组装
  let countsMap: Record<string, number> = {}
  if (payload.countsMap && typeof payload.countsMap === 'object') {
    // 标准化为 number
    countsMap = Object.fromEntries(
      Object.entries(payload.countsMap).map(([k, v]) => [String(k), Number(v) || 0])
    )
  } else {
    // 用 buckets + countsArr 拼一个 map（若 countsArr 缺失则全部置 0）
    const safeCounts = countsArr && countsArr.length === buckets.length
      ? countsArr
      : new Array(buckets.length).fill(0)
    countsMap = {}
    buckets.forEach((k, i) => { countsMap[String(k)] = Number(safeCounts[i]) || 0 })
  }

  // 4) 保证返回的 counts 与 buckets 对齐（用 countsMap 生成，最稳）
  const counts = buckets.map(k => Number(countsMap[String(k)] || 0))

  // 5) 规范化 myLevel（大写、去空白）
  let myLevel: string | null = null
  if (payload.myLevel != null) {
    const s = String(payload.myLevel).trim().toUpperCase()
    myLevel = s || null
  }

  return { buckets, counts, countsMap, myLevel }
}
