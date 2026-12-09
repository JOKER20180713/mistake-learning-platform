<template>
  <a-spin :spinning="loading">
    <a-tree
      class="knowledge-tree"
      :tree-data="treeData"
      :expandedKeys="expandedKeys"
      :selectedKeys="selected ? [selected] : []"
      show-line
      @expand="onExpand"
      @select="onSelect"
    >
      <template #title="{ dataRef }">
        <div
          class="tree-title"
          :class="{
            'tree-title--selected': selected === String(dataRef.key),
            'tree-title--leaf': !dataRef.children?.length,
          }"
        >
          <span class="tree-name" :title="dataRef.rawTitle">{{ dataRef.rawTitle }}</span>
          <span class="tree-meta">
            <span class="score-chip score-chip--mine" :class="masteryClass(dataRef.masteryTone)">核验 {{ mineText(dataRef.rate, dataRef.practiceCount) }}</span>
            <span class="score-chip score-chip--avg" :class="masteryClass(dataRef.classMasteryTone)">班均 {{ classText(dataRef.avg) }}</span>
          </span>
        </div>
      </template>
    </a-tree>
  </a-spin>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { KNode } from '@/api/report'

const props = defineProps<{
  nodes: KNode[]
  loading?: boolean
  selected?: string
}>()

const emit = defineEmits<{ (e: 'select', id: string): void }>()

const expandedKeys = ref<string[]>([])

/** 百分比（兼容 0~1 与 0~100，异常返回 '—'） */
function pct(x: unknown) {
  const n = typeof x === 'number' ? x : Number(x)
  if (!Number.isFinite(n)) return '—'
  const v = n >= 0 && n <= 1 ? n * 100 : n
  const c = Math.max(0, Math.min(100, v))
  return `${Math.round(c)}%`
}

function mineText(rate: unknown, practiceCount: unknown) {
  const count = Number(practiceCount)
  if (!Number.isFinite(count) || count <= 0) return '未评定'
  return pct(rate)
}

function classText(avg: unknown) {
  if (avg == null || avg === '') return '暂无数据'
  const n = typeof avg === 'number' ? avg : Number(avg)
  return Number.isFinite(n) ? pct(n) : '暂无数据'
}

function masteryClass(tone: unknown) {
  if (tone === 'strong') return 'score-chip--strong'
  if (tone === 'risk') return 'score-chip--risk'
  if (tone === 'weak') return 'score-chip--weak'
  return 'score-chip--none'
}

/** 节点标题：名称 + 我的/班均 */
function titleOf(n: KNode) {
  const my = mineText(n.rate, n.practice_count)
  const avg = classText(n.avg)
  return `${n.title}   核验：${my}   班均：${avg}`
}

/** KNode[] -> Ant Tree 数据 */
function toTree(ns: KNode[], level = 1): any[] {
  return (ns || []).map((n) => ({
    key: String(n.id),
    title: titleOf(n),
    rawTitle: n.title,
    rate: n.rate,
    avg: n.avg,
    practiceCount: n.practice_count,
    masteryTone: n.mastery_tone,
    classMasteryTone: n.class_mastery_tone,
    level,
    children: n.children?.length ? toTree(n.children as KNode[], level + 1) : undefined,
  }))
}
const treeData = computed(() => toTree(props.nodes || []))

/** 在整棵树里寻找某节点的“祖先路径”（用于联动展开） */
function findPath(nodes: KNode[] | undefined, id: string, path: string[] = []): string[] | null {
  if (!nodes || !nodes.length) return null
  for (const n of nodes) {
    const curPath = [...path, String(n.id)]
    if (String(n.id) === id) return curPath
    const hit = findPath(n.children || undefined, id, curPath)
    if (hit) return hit
  }
  return null
}

/** 新数据时：默认展开第一层 */
watch(
  () => props.nodes,
  (ns) => {
    expandedKeys.value = (ns || []).map((n) => String(n.id))
  },
  { immediate: true }
)

/** 选中变化时：自动展开到该节点 */
watch(
  () => props.selected,
  (id) => {
    if (!id) return
    const path = findPath(props.nodes, String(id)) || []
    expandedKeys.value = Array.from(new Set([...expandedKeys.value, ...path.slice(0, -1)]))
  },
  { immediate: true }
)

/** 处理展开事件（Antd 会给 (expandedKeys, info)，这里统一成 string[]） */
function onExpand(keys: (string | number)[] | any) {
  const arr = Array.isArray(keys) ? keys : keys?.expandedKeys
  expandedKeys.value = (arr || []).map((k: any) => String(k))
}

/** 选择事件 */
function onSelect(keys: (string | number)[] | any) {
  const arr = Array.isArray(keys) ? keys : keys?.selectedKeys
  const id = String(arr?.[0] ?? '')
  if (id) emit('select', id)
}
</script>

<style scoped>
.knowledge-tree {
  --tree-title-height: 44px;
  padding: 4px 0;
}

.knowledge-tree :deep(.ant-tree-treenode) {
  width: 100%;
  padding: 4px 0;
  align-items: center;
}

.knowledge-tree :deep(.ant-tree-indent),
.knowledge-tree :deep(.ant-tree-switcher),
.knowledge-tree :deep(.ant-tree-iconEle) {
  align-self: center;
  flex: 0 0 auto;
}

.knowledge-tree :deep(.ant-tree-switcher),
.knowledge-tree :deep(.ant-tree-iconEle) {
  width: 22px;
  min-width: 22px;
  height: var(--tree-title-height);
  line-height: var(--tree-title-height);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.knowledge-tree :deep(.ant-tree-switcher .ant-tree-switcher-icon),
.knowledge-tree :deep(.ant-tree-switcher .anticon),
.knowledge-tree :deep(.ant-tree-iconEle .anticon) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
}

.knowledge-tree :deep(.ant-tree-indent-unit) {
  width: 22px;
}

.knowledge-tree :deep(.ant-tree-node-content-wrapper) {
  display: inline-flex;
  align-items: center;
  flex: 1;
  min-width: 0;
  border-radius: 6px;
  padding: 0;
  line-height: normal;
}

.knowledge-tree :deep(.ant-tree-title) {
  display: block;
  flex: 1;
  min-width: 0;
  width: 100%;
}

.knowledge-tree :deep(.ant-tree-node-content-wrapper:hover) {
  background: transparent;
}

.knowledge-tree :deep(.ant-tree-node-selected) {
  background: transparent !important;
}

.tree-title {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  min-width: 0;
  height: var(--tree-title-height);
  padding: 0 14px;
  border-radius: 8px;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.tree-title:hover {
  background: #f5f8ff;
}

.tree-title--selected {
  background: #eaf3ff;
  color: #145fd7;
}

.tree-title--leaf .tree-name {
  font-weight: 500;
}

.tree-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15.5px;
  line-height: 24px;
}

.tree-meta {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
}

.score-chip {
  display: inline-flex;
  align-items: center;
  min-width: 68px;
  justify-content: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 13px;
  line-height: 22px;
  white-space: nowrap;
}

.score-chip--none {
  color: #64748b;
  background: #f1f5f9;
}

.score-chip--weak {
  color: #b42318;
  background: #fff1f0;
}

.score-chip--risk {
  color: #b45309;
  background: #fff7e6;
}

.score-chip--good {
  color: #145fd7;
  background: #eaf3ff;
}

.score-chip--strong {
  color: #15803d;
  background: #ecfdf3;
}

@media (max-width: 720px) {
  .tree-title {
    align-items: flex-start;
    flex-direction: column;
    gap: 4px;
  }
}
</style>
