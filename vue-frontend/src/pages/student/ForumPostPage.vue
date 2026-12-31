<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { forumApi } from '@/api/forum'
import ReplyItem from '@/components/forum/ReplyItem.vue'
import type { ForumPostDetail, ForumReply } from '@/types/forum'
import { ElMessage, ElMessageBox } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const courseId = computed(() => Number(route.params.id))
const postId = computed(() => Number(route.params.pid))
const userId = authStore.userId!

const post = ref<ForumPostDetail | null>(null)
const replyContent = ref('')
const replyToId = ref<number | undefined>(undefined)
const replyToUser = ref('')
const loading = ref(true)
const submitting = ref(false)
const exporting = ref(false)
const isFavorited = ref(false)
const replySort = ref<'likes' | 'time'>('likes')

const isAuthor = computed(() => post.value?.user_id === userId)

// 关联知识点标签（逗号分隔）
const topics = computed(() =>
  (post.value?.topic_tag || '')
    .split(',')
    .map(t => t.trim())
    .filter(Boolean)
)

async function loadPost() {
  const res = await forumApi.getPost(postId.value, replySort.value)
  post.value = res.data
  isFavorited.value = !!res.data?.is_favorited
}

onMounted(async () => {
  try {
    await loadPost()
  } catch { ElMessage.error('帖子不存在') }
  finally { loading.value = false }
})

async function submitReply() {
  if (!replyContent.value.trim()) return
  submitting.value = true
  try {
    await forumApi.createReply(postId.value, userId, replyContent.value, replyToId.value)
    replyContent.value = ''
    replyToId.value = undefined
    replyToUser.value = ''
    // 刷新帖子
    await loadPost()
    ElMessage.success('回复成功')
  } catch { ElMessage.error('回复失败') }
  finally { submitting.value = false }
}

function onReplyClick(replyId: number, username: string) {
  replyToId.value = replyId
  replyToUser.value = username
  replyContent.value = `@${username} `
}

async function onLike(replyId: number) {
  try {
    await forumApi.toggleLike(userId, 'reply', replyId, false)
    await loadPost()
  } catch { /* ignore */ }
}

async function onPostLike() {
  if (!post.value) return
  try {
    await forumApi.toggleLike(userId, 'post', post.value.id, false)
    await loadPost()
  } catch { /* ignore */ }
}

async function onToggleFavorite() {
  if (!post.value) return
  try {
    const res = await forumApi.toggleFavorite(post.value.id, isFavorited.value ? 'remove' : 'add')
    isFavorited.value = res.data?.is_favorited ?? !isFavorited.value
    ElMessage.success(isFavorited.value ? '已收藏' : '已取消收藏')
  } catch {
    ElMessage.error('收藏操作失败')
  }
}

async function onDeletePost() {
  try {
    await ElMessageBox.confirm('确定删除这条帖子吗？相关回复也会一并删除。', '删除确认', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  try {
    await forumApi.deletePost(postId.value)
    ElMessage.success('删除成功')
    router.push(`/student/course/${courseId.value}/forum`)
  } catch {
    ElMessage.error('删除失败')
  }
}

async function handleDeleteReply(replyId: number) {
  try {
    await ElMessageBox.confirm('确定删除这条回复吗？其下级回复也会一并删除。', '删除确认', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  try {
    await forumApi.deleteReply(replyId)
    await loadPost()
    ElMessage.success('回复已删除')
  } catch {
    ElMessage.error('删除回复失败')
  }
}

async function changeSort() {
  try {
    await loadPost()
  } catch {
    ElMessage.error('回复排序加载失败')
  }
}

async function exportCurrentGraph() {
  exporting.value = true
  try {
    const response = await forumApi.exportGraph(courseId.value)
    const blob = new Blob([response.data], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `course_${courseId.value}_knowledge_graph.json`
    link.click()
    URL.revokeObjectURL(url)
    ElMessage.success('知识图谱已导出，可作为论坛附件分享')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '图谱导出失败')
  } finally {
    exporting.value = false
  }
}

async function downloadAttachment(attachmentId: number, filename: string) {
  try {
    const response = await forumApi.downloadAttachment(attachmentId)
    const url = URL.createObjectURL(response.data as Blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('附件下载失败')
  }
}

// 构建回复树（楼中楼嵌套）
function buildReplyTree(replies: ForumReply[]): ForumReply[] {
  const map = new Map<number, ForumReply>()
  const roots: ForumReply[] = []
  for (const r of replies) {
    r.children = []
    map.set(r.id, r)
  }
  for (const r of replies) {
    if (r.parent_reply_id && map.has(r.parent_reply_id)) {
      map.get(r.parent_reply_id)!.children!.push(r)
    } else {
      roots.push(r)
    }
  }
  return roots
}

const replyTree = computed(() =>
  post.value?.replies ? buildReplyTree(post.value.replies) : []
)
</script>

<template>
  <div class="page-container">
    <div v-if="loading" class="flex-center py-10">
      <el-icon class="is-loading" :size="24"><Loading /></el-icon>
    </div>

    <template v-else-if="post">
      <el-button class="mb-4" size="small" @click="router.back()">← 返回</el-button>

      <!-- 帖子内容 -->
      <div class="bg-white rounded-lg border p-5 mb-4">
        <h2 class="text-xl font-bold mb-2"><span v-if="isFavorited" class="text-amber-500 mr-1">★</span>{{ post.title }}</h2>
        <div class="flex items-center gap-3 text-sm text-gray-500 mb-4">
          <span>👤 {{ post.username }}</span>
          <span>{{ new Date(post.created_at).toLocaleString() }}</span>
          <span>👁 {{ post.view_count }}</span>
        </div>
        <div v-if="topics.length" class="flex flex-wrap gap-2 mb-4">
          <span v-for="tag in topics" :key="tag" class="topic-tag">📚 {{ tag }}</span>
        </div>
        <div class="text-gray-700 whitespace-pre-wrap mb-4">{{ post.content }}</div>
        <div v-if="post.attachments?.length" class="mb-4 p-3 bg-gray-50 rounded-lg border border-gray-200">
          <div v-for="attachment in post.attachments" :key="attachment.id" class="flex items-center gap-2">
            <span>📎</span>
            <span class="text-sm text-blue-600 font-medium">{{ attachment.filename }}</span>
            <span class="text-xs text-gray-400">{{ (attachment.file_size / 1024).toFixed(1) }} KB</span>
            <el-button size="small" type="primary" text @click="downloadAttachment(attachment.id, attachment.filename)">下载</el-button>
          </div>
        </div>
        <div class="flex gap-3">
          <el-button size="small" plain @click="onPostLike">👍 {{ post.like_count }}</el-button>
          <el-button size="small" plain :type="isFavorited ? 'warning' : ''" @click="onToggleFavorite">
            {{ isFavorited ? '★ 已收藏' : '☆ 收藏' }}
          </el-button>
          <el-button size="small" plain :loading="exporting" @click="exportCurrentGraph">📤 导出图谱</el-button>
          <el-button v-if="isAuthor" size="small" plain type="danger" @click="onDeletePost">🗑 删除</el-button>
        </div>
      </div>

      <!-- 回复列表 -->
      <div class="mb-4">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-sm font-bold text-gray-600">回复 ({{ replyTree.length }})</h3>
          <el-radio-group v-model="replySort" size="small" @change="changeSort">
            <el-radio-button value="likes">最热</el-radio-button>
            <el-radio-button value="time">最新</el-radio-button>
          </el-radio-group>
        </div>
        <div class="bg-white rounded-lg border p-4 space-y-3">
          <div v-if="replyTree.length === 0" class="text-center text-gray-400 py-6">
            暂无回复，来写第一条吧
          </div>
          <ReplyItem
            v-for="r in replyTree"
            :key="r.id"
            :reply="r"
            :post-user-id="post.user_id"
            :current-user-id="userId"
            @reply="onReplyClick"
            @like="onLike"
            @delete="handleDeleteReply"
          />
        </div>
      </div>

      <!-- 回复输入区 -->
      <div class="bg-white rounded-lg border p-4">
        <div v-if="replyToUser" class="text-sm text-blue-600 mb-2">
          回复 @{{ replyToUser }}
          <span class="text-gray-400 cursor-pointer ml-2" @click="replyToId = undefined; replyToUser = ''; replyContent = ''">取消</span>
        </div>
        <el-input
          v-model="replyContent"
          type="textarea"
          :rows="3"
          placeholder="写下你的回复..."
        />
        <div class="mt-3 text-right">
          <el-button
            type="primary"
            size="small"
            @click="submitReply"
            :loading="submitting"
            :disabled="!replyContent.trim()"
          >
            发表回复
          </el-button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* 帖子关联知识点标签 */
.topic-tag {
  display: inline-flex;
  align-items: center;
  background: #e8f5e9;
  color: #2e7d32;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 13px;
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
}
</style>


