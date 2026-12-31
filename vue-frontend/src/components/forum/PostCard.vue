<script setup lang="ts">
import { computed } from 'vue'
import type { ForumPost } from '@/types/forum'

const props = defineProps<{
  post: ForumPost
  currentUserId?: number
}>()

const emit = defineEmits<{
  click: [postId: number]
  delete: [postId: number]
  favorite: [postId: number, isFavorited: boolean]
}>()

const isAuthor = computed(() => props.post.user_id === props.currentUserId)
const isFavorited = computed(() => !!props.post.is_favorited)

// 关联知识点标签（逗号分隔）
const topics = computed(() =>
  (props.post.topic_tag || '')
    .split(',')
    .map(t => t.trim())
    .filter(Boolean)
)
</script>

<template>
  <div
    class="post-card p-4 bg-white rounded-lg border cursor-pointer hover:shadow-md transition-shadow"
    :class="isFavorited ? 'border-amber-300 bg-amber-50/30' : 'border-gray-100'"
    @click="emit('click', post.id)"
  >
    <div class="flex items-start justify-between mb-2 gap-3">
      <h3 class="text-base font-medium text-gray-800 flex-1 min-w-0 line-clamp-1">
        <el-tag v-if="post.is_pinned" size="small" type="danger" class="mr-1">置顶</el-tag>
        <el-tag v-if="post.is_essence" size="small" type="warning" class="mr-1">精华</el-tag>
        <span v-if="isFavorited" class="text-amber-500 mr-0.5">★</span>
        {{ post.title }}
      </h3>
      <button
        type="button"
        class="fav-btn shrink-0"
        :class="isFavorited ? 'fav-btn--active' : ''"
        @click.stop="emit('favorite', post.id, !isFavorited)"
      >
        {{ isFavorited ? '★ 已收藏' : '☆ 收藏' }}
      </button>
    </div>
    <div class="flex items-center text-xs text-gray-400 gap-4 mb-3">
      <span>{{ post.username || '匿名' }}</span>
      <span>{{ new Date(post.created_at).toLocaleDateString() }}</span>
    </div>
    <div v-if="topics.length" class="flex flex-wrap gap-2 mb-3">
      <span v-for="tag in topics" :key="tag" class="topic-tag">📚 {{ tag }}</span>
    </div>
    <div class="flex items-center gap-4 text-sm">
      <span class="action-btn text-gray-400">💬 回复 {{ post.reply_count }}</span>
      <span v-if="isAuthor" class="action-btn text-red-400 hover:text-red-500" @click.stop="emit('delete', post.id)">🗑 删除</span>
      <span class="ml-auto text-xs text-gray-400">👍 {{ post.like_count }} · 👁 {{ post.view_count }}</span>
    </div>
  </div>
</template>

<style scoped>
.action-btn { cursor: pointer; transition: color 0.15s; user-select: none; }

/* 帖子关联知识点标签 */
.topic-tag {
  display: inline-flex;
  align-items: center;
  background: #DBEAFE;
  color: #2563EB;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
}
.action-btn:hover { opacity: 0.8; }

.fav-btn {
  background: #DBEAFE;
  border: 1px solid #2563EB;
  color: #2563EB;
  border-radius: 8px;
  font-size: 16px;
  font-weight: 600;
  padding: 6px 16px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
  white-space: nowrap;
}
.fav-btn:hover { background: #BFDBFE; }
.fav-btn--active {
  background: #2563EB;
  border-color: #2563EB;
  color: #ffffff;
}
.fav-btn--active:hover { background: #1D4ED8; }
</style>


