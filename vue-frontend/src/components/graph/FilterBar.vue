<template>
  <div class="flex items-center gap-2">
    <span class="text-xs text-gray-400 shrink-0">筛选：</span>
    <el-select
      :model-value="modelValue"
      size="small"
      class="w-30"
      @update:model-value="$emit('update:modelValue', $event)"
    >
      <el-option
        v-for="opt in filterOptions"
        :key="opt.value"
        :label="opt.label"
        :value="opt.value"
      />
    </el-select>
    <el-select
      v-if="typeOptions.length > 1"
      :model-value="typeFilter"
      size="small"
      class="w-24"
      placeholder="类型"
      clearable
      @update:model-value="$emit('update:typeFilter', $event || 'all')"
    >
      <el-option
        v-for="t in typeOptions"
        :key="t"
        :label="t"
        :value="t"
      />
    </el-select>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useGraphStore } from '@/stores/graph'
import type { GraphFilter } from '@/types/graph'

defineProps<{
  modelValue: GraphFilter
  typeFilter?: string
}>()

defineEmits<{
  'update:modelValue': [val: GraphFilter]
  'update:typeFilter': [val: string]
}>()

const graphStore = useGraphStore()

const filterOptions: Array<{ value: GraphFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'mastered', label: '已掌握' },
  { value: 'learning', label: '学习中' },
  { value: 'unfamiliar', label: '未掌握·考' },
  { value: 'unmarked', label: '未标记' },
  { value: 'not_exam', label: '不考' },
  { value: 'recommended', label: '推荐学习' },
]

/** 从当前图谱数据中提取所有节点类型 */
const typeOptions = computed(() => {
  const types = new Set(graphStore.nodes.map(n => n.type).filter(Boolean))
  return Array.from(types)
})
</script>
