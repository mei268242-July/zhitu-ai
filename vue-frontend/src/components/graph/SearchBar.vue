<template>
  <div class="relative">
    <el-input
      v-model="keyword"
      placeholder="搜索知识点..."
      :prefix-icon="Search"
      clearable
      size="default"
      @input="handleInput"
      @clear="$emit('clear')"
    >
      <template #append>
        <el-button @click="$emit('search', keyword)">
          <el-icon><Search /></el-icon>
        </el-button>
      </template>
    </el-input>

    <!-- 下拉搜索结果 -->
    <div
      v-if="results.length > 0 && keyword"
      class="absolute top-full left-0 right-0 z-50 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-60 overflow-auto"
    >
      <div
        v-for="node in results"
        :key="node.id"
        class="flex items-center gap-2 px-3 py-2 cursor-pointer hover:bg-blue-50 transition-colors"
        @click="selectResult(node)"
      >
        <div
          class="w-2.5 h-2.5 rounded-full shrink-0"
          :style="{ background: node.color || '#D1D5DB' }"
        />
        <span class="text-sm text-gray-700">{{ node.label }}</span>
        <el-tag size="small" class="ml-auto">{{ node.type }}</el-tag>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { useGraphStore } from '@/stores/graph'
import type { GraphNode } from '@/types/graph'

const emit = defineEmits<{
  search: [keyword: string]
  select: [nodeId: string]
  clear: []
}>()

const graphStore = useGraphStore()
const keyword = ref('')

// 本地搜索过滤
const results = computed(() => {
  if (!keyword.value.trim()) return []
  const kw = keyword.value.toLowerCase()
  return graphStore.nodes
    .filter(n =>
      n.label.toLowerCase().includes(kw) ||
      n.id.toLowerCase().includes(kw) ||
      (n.type || '').toLowerCase().includes(kw)
    )
    .slice(0, 10)
})

function handleInput() {
  if (keyword.value) {
    emit('search', keyword.value)
  } else {
    emit('clear')
  }
}

function selectResult(node: GraphNode) {
  emit('select', node.id)
  // 保留关键词但可以收起下拉
}
</script>
