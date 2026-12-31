<template>
  <teleport to="body">
    <div
      v-if="visible"
      class="fixed z-50 min-w-140px bg-white border border-gray-200 rounded-lg shadow-lg py-1"
      :style="{ left: x + 'px', top: y + 'px' }"
    >
      <div
        v-for="item in menuItems"
        :key="item.key"
        class="px-3 py-2 text-sm cursor-pointer hover:bg-gray-50 flex items-center gap-2"
        :class="{ 'text-red-500': item.danger }"
        @click="handleClick(item.key)"
      >
        <el-icon><component :is="item.icon" /></el-icon>
        {{ item.label }}
      </div>
    </div>
  </teleport>
</template>

<script setup lang="ts">
import { computed, markRaw } from 'vue'
import { Checked, Connection, Delete, Edit, Expand } from '@element-plus/icons-vue'

const props = defineProps<{
  visible: boolean
  x: number
  y: number
  nodeId?: string
  readOnly?: boolean
  expanded?: boolean
}>()

const emit = defineEmits<{
  'close': []
  'edit': []
  'delete': []
  'add-relation': []
  'mark': []
  'toggle-expand': [nodeId: string]
}>()

const menuItems = computed(() => [
  { key: 'edit',          label: '编辑属性', icon: markRaw(Edit),       danger: false },
  { key: 'add-relation',  label: '添加关系', icon: markRaw(Connection), danger: false },
  { key: 'toggle-expand', label: props.expanded ? '收起下级知识点' : '展开下级知识点', icon: markRaw(Expand), danger: false },
  { key: 'mark',          label: '标记状态', icon: markRaw(Checked),    danger: false },
  { key: 'delete',        label: '删除节点', icon: markRaw(Delete),     danger: true },
])

function handleClick(key: string) {
  if (key === 'toggle-expand') {
    emit('toggle-expand', props.nodeId || '')
  } else {
    emit(key as any)
  }
  emit('close')
}
</script>
