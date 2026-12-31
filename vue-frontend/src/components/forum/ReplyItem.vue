<script setup lang="ts">
import { computed } from 'vue'
import type { ForumReply } from '@/types/forum'

const props = defineProps<{
  reply: ForumReply
  postUserId: number
  currentUserId?: number
}>()

const emit = defineEmits<{
  reply: [replyId: number, username: string]
  like: [replyId: number]
  delete: [replyId: number]
}>()

const isReplyToReply = computed(() => !!props.reply.parent_reply_id)
const isAuthor = computed(() => props.currentUserId != null && props.reply.user_id === props.currentUserId)

function onReply() {
  emit('reply', props.reply.id, props.reply.username || '匿名')
}
function onLike() {
  emit('like', props.reply.id)
}
function onDelete() {
  emit('delete', props.reply.id)
}
</script>

<template>
  <div class="reply-item py-3" :class="{ 'ml-10 pl-4 border-l-2 border-gray-100': isReplyToReply }">
    <div class="flex items-center gap-2 mb-1">
      <span class="text-sm font-medium text-gray-700">{{ reply.username || '匿名' }}</span>
      <span class="text-xs text-gray-400">{{ new Date(reply.created_at).toLocaleString() }}</span>
      <span v-if="isAuthor" class="text-xs text-gray-300">（作者）</span>
    </div>
    <p class="text-sm text-gray-600 mb-2 whitespace-pre-wrap">{{ reply.content }}</p>
    <div class="flex gap-3 text-xs text-gray-400">
      <span class="cursor-pointer hover:text-blue-500" @click="onReply">💬 回复</span>
      <span class="cursor-pointer hover:text-red-400" @click="onLike">👍 {{ reply.like_count }}</span>
      <span v-if="isAuthor" class="cursor-pointer hover:text-red-500 text-red-300" @click="onDelete">🗑 删除</span>
    </div>
    <!-- 递归渲染子回复（楼中楼） -->
    <ReplyItem
      v-for="child in reply.children"
      :key="child.id"
      :reply="child"
      :post-user-id="postUserId"
      :current-user-id="currentUserId"
      @reply="(rid, uname) => emit('reply', rid, uname)"
      @like="(rid) => emit('like', rid)"
      @delete="(rid) => emit('delete', rid)"
    />
  </div>
</template>


