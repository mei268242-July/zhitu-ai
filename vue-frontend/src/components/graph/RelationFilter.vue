<template>
  <!-- 方案 A：关系类型筛选器。
       默认仅 CONTAINS 树形骨架，用户按需勾选其他关系，
       从源头减少同屏跨层边数，解决“4 种关系叠加导致边交叉混乱”问题。 -->
  <div class="flex items-center gap-2 flex-wrap">
    <span class="text-xs text-gray-400 shrink-0">关系：</span>
    <div
      v-for="rel in relations"
      :key="rel.value"
      class="rel-chip"
      :class="{ 'rel-chip--active': enabled.has(rel.value) }"
      @click="graphStore.toggleRelation(rel.value)"
    >
      <span class="rel-dot" :style="{ backgroundColor: rel.color }"></span>
      <span class="rel-label">{{ rel.label }}</span>
    </div>
    <el-button
      size="small"
      link
      class="text-xs"
      @click="graphStore.setAllRelations(false)"
    >仅骨架</el-button>
    <el-button
      size="small"
      link
      class="text-xs"
      @click="graphStore.setAllRelations(true)"
    >全部</el-button>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useGraphStore } from '@/stores/graph'
import { getEdgeStyle, getRelationLabel } from '@/utils/colors'
import type { RelationType } from '@/types/graph'

const graphStore = useGraphStore()

/** 图谱支持的关系类型及对应颜色。 */
const relations = computed(() => {
  const list: RelationType[] = ['CONTAINS', 'SUB_CONCEPT', 'PREREQUISITE', 'RELATED', 'APPLICATION']
  return list.map(value => ({
    value,
    label: getRelationLabel(value),
    color: getEdgeStyle(value).stroke,
  }))
})

/** store 中的启用集合 */
const enabled = computed(() => graphStore.enabledRelations)
</script>

<style scoped>
.rel-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 4px;
  border: 1px solid #e5e7eb;
  background: #fff;
  cursor: pointer;
  user-select: none;
  transition: all 0.15s;
  font-size: 12px;
  color: #9ca3af;
}
.rel-chip:hover {
  border-color: #93C5FD;
}
.rel-chip--active {
  background: #EFF6FF;
  border-color: #60A5FA;
  color: #1E40AF;
}
.rel-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.rel-label {
  line-height: 1;
}
</style>
