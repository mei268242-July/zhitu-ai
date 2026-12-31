<template>
  <div
    class="group flex items-start gap-2 px-2 py-2 rounded cursor-pointer mb-0.5 hover:bg-gray-50"
    :class="isActive ? 'bg-blue-50 ring-1 ring-blue-200' : ''"
    @click="$emit('click')"
  >
    <div class="flex-1 min-w-0">
      <div class="flex items-center gap-1">
        <span class="text-sm font-medium truncate text-gray-800">
          {{ conv.title || '新对话' }}
        </span>
        <span
          v-if="conv.status === 'active'"
          class="text-[10px] text-green-500 shrink-0"
          title="进行中"
        >●</span>
      </div>
      <div
        v-if="conv.category && !isHistory"
        class="mt-0.5 text-[11px] text-blue-500 truncate"
      ># {{ conv.category }}</div>
      <div class="mt-0.5 text-[11px] text-gray-400 truncate">
        {{ conv.preview || '（暂无内容）' }}
      </div>
      <div class="mt-0.5 text-[10px] text-gray-300">
        {{ conv.message_count }} 条 · {{ formatTime(conv.updated_at) }}
      </div>
    </div>
    <span
      class="hidden group-hover:inline-flex items-center justify-center w-5 h-5 text-blue-400 hover:text-blue-600 shrink-0 mt-1"
      title="重命名会话"
      @click.stop="$emit('rename')"
    >✎</span>
    <span
      class="hidden group-hover:inline-flex items-center justify-center w-5 h-5 text-red-400 hover:text-red-600 shrink-0 mt-1"
      title="删除会话"
      @click.stop="$emit('delete')"
    >×</span>
  </div>
</template>

<script setup lang="ts">
import type { ServerConversation } from '@/types/chat'

defineProps<{
  conv: ServerConversation
  isActive: boolean
  isHistory?: boolean
}>()

defineEmits<{
  click: []
  delete: []
  rename: []
}>()

function formatTime(ts: string): string {
  if (!ts) return ''
  const d = new Date(ts)
  const now = new Date()
  if (d.toDateString() === now.toDateString()) {
    return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  }
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}
</script>
