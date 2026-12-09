export type PaperTypeCount = { question_type: string; count: number }

export type AIPaperFormat = {
  label: string
  total: number
  typeCounts: PaperTypeCount[]
  reference?: boolean
  note?: string
}

export const AI_PAPER_FORMATS: Record<number, Record<string, AIPaperFormat>> = {
  82: {
    beijing: { label: '北京卷', total: 21, typeCounts: [
      { question_type: '单选题', count: 10 }, { question_type: '填空题', count: 5 }, { question_type: '解答题', count: 6 },
    ] },
    national1: { label: '全国1卷', total: 19, typeCounts: [
      { question_type: '单选题', count: 8 }, { question_type: '多选题', count: 3 }, { question_type: '填空题', count: 3 }, { question_type: '解答题', count: 5 },
    ] },
    national2: { label: '全国2卷', total: 19, typeCounts: [
      { question_type: '单选题', count: 8 }, { question_type: '多选题', count: 3 }, { question_type: '填空题', count: 3 }, { question_type: '解答题', count: 5 },
    ] },
    shanghai: { label: '上海卷', total: 21, typeCounts: [
      { question_type: '单选题', count: 4 }, { question_type: '填空题', count: 12 }, { question_type: '解答题', count: 5 },
    ] },
    tianjin: { label: '天津卷', total: 20, typeCounts: [
      { question_type: '单选题', count: 9 }, { question_type: '填空题', count: 6 }, { question_type: '解答题', count: 5 },
    ] },
  },
  84: {
    beijing: { label: '北京物理卷', total: 20, reference: true, typeCounts: [
      { question_type: '单选题', count: 14 }, { question_type: '实验题', count: 2 }, { question_type: '解答题', count: 4 },
    ] },
    tianjin: { label: '天津物理卷', total: 12, reference: true, typeCounts: [
      { question_type: '单选题', count: 5 }, { question_type: '多选题', count: 3 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 3 },
    ] },
    shanghai: { label: '上海物理卷', total: 20, reference: true, typeCounts: [
      { question_type: '单选题', count: 12 }, { question_type: '填空题', count: 5 }, { question_type: '解答题', count: 3 },
    ] },
    national1: { label: '新高考物理通用卷（参考）', total: 15, reference: true, typeCounts: [
      { question_type: '单选题', count: 7 }, { question_type: '多选题', count: 3 }, { question_type: '实验题', count: 2 }, { question_type: '解答题', count: 3 },
    ] },
    national2: { label: '新高考物理通用卷（参考二）', total: 15, reference: true, typeCounts: [
      { question_type: '单选题', count: 7 }, { question_type: '多选题', count: 3 }, { question_type: '实验题', count: 2 }, { question_type: '解答题', count: 3 },
    ] },
  },
  85: {
    beijing: { label: '北京化学卷', total: 19, reference: true, typeCounts: [
      { question_type: '单选题', count: 14 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 4 },
    ] },
    tianjin: { label: '天津化学卷', total: 16, reference: true, typeCounts: [
      { question_type: '单选题', count: 12 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 3 },
    ] },
    shanghai: { label: '上海化学卷', total: 24, reference: true, note: '20道选择题 + 4个综合题组', typeCounts: [
      { question_type: '单选题', count: 20 }, { question_type: '解答题', count: 4 },
    ] },
    national1: { label: '新高考化学通用卷（参考）', total: 18, reference: true, typeCounts: [
      { question_type: '单选题', count: 13 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 4 },
    ] },
    national2: { label: '新高考化学通用卷（参考二）', total: 18, reference: true, typeCounts: [
      { question_type: '单选题', count: 13 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 4 },
    ] },
  },
  86: {
    beijing: { label: '北京生物卷', total: 21, reference: true, typeCounts: [
      { question_type: '单选题', count: 15 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 5 },
    ] },
    tianjin: { label: '天津生物卷', total: 17, reference: true, typeCounts: [
      { question_type: '单选题', count: 12 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 4 },
    ] },
    shanghai: { label: '上海生物卷', total: 26, reference: true, note: '按选择题与六个情境化综合主题展示', typeCounts: [
      { question_type: '单选题', count: 20 }, { question_type: '解答题', count: 6 },
    ] },
    national1: { label: '新高考生物通用卷（参考）', total: 21, reference: true, typeCounts: [
      { question_type: '单选题', count: 15 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 5 },
    ] },
    national2: { label: '新高考生物通用卷（参考二）', total: 21, reference: true, typeCounts: [
      { question_type: '单选题', count: 15 }, { question_type: '实验题', count: 1 }, { question_type: '解答题', count: 5 },
    ] },
  },
}

export function aiPaperFormat(subjectId: number, regionRule: string): AIPaperFormat {
  const formats = AI_PAPER_FORMATS[Number(subjectId)] || AI_PAPER_FORMATS[82]
  return formats[regionRule] || formats.national1 || Object.values(formats)[0]
}

export function aiPaperRegionOptions(subjectId: number) {
  const formats = AI_PAPER_FORMATS[Number(subjectId)] || AI_PAPER_FORMATS[82]
  return Object.entries(formats).map(([value, format]) => ({
    value,
    label: `${format.label} ${format.total}题`,
  }))
}
