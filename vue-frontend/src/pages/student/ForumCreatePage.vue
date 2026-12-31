<script setup lang="ts">
import { ref, computed, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { forumApi } from '@/api/forum'
import { ElMessage } from 'element-plus'
import type { KnowledgeNode } from '@/types/forum'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const courseId = computed(() => Number(route.params.id))
const userId = authStore.userId!

const sectionId = ref<number>(Number(route.query.section) || 0)
const title = ref('')
const content = ref('')
const attachment = ref<File | null>(null)
const submitting = ref(false)

const canSubmit = computed(() => title.value.trim().length > 0 && content.value.trim().length > 0)

// 关联知识点（最多 5 个）
const MAX_TOPICS = 5
const selectedTopics = ref<string[]>([])
const topicQuery = ref('')
const topicResults = ref<KnowledgeNode[]>([])
const topicSearching = ref(false)
let topicTimer: ReturnType<typeof setTimeout> | null = null

async function runTopicSearch() {
  const q = topicQuery.value.trim()
  if (!q) {
    topicResults.value = []
    return
  }
  topicSearching.value = true
  try {
    const res = await forumApi.searchKnowledge(courseId.value, q)
    const picked = new Set(selectedTopics.value)
    topicResults.value = (res.data?.nodes || []).filter(n => !picked.has(n.name)).slice(0, 8)
  } catch {
    topicResults.value = []
  } finally {
    topicSearching.value = false
  }
}

function onTopicInput() {
  if (topicTimer) clearTimeout(topicTimer)
  topicTimer = setTimeout(runTopicSearch, 300)
}

function addTopic(name: string) {
  name = (name || '').trim()
  if (!name) return
  if (selectedTopics.value.includes(name)) return
  if (selectedTopics.value.length >= MAX_TOPICS) {
    ElMessage.warning(`最多关联 ${MAX_TOPICS} 个知识点`)
    return
  }
  selectedTopics.value.push(name)
  topicQuery.value = ''
  topicResults.value = []
}

function removeTopic(name: string) {
  selectedTopics.value = selectedTopics.value.filter(t => t !== name)
}

onBeforeUnmount(() => {
  if (topicTimer) clearTimeout(topicTimer)
})

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const lowerName = file.name.toLowerCase()
  if (!lowerName.endsWith('.json') && !lowerName.endsWith('.cypher')) {
    ElMessage.warning('仅支持上传 .json 或 .cypher 格式的附件')
    input.value = ''
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.warning('文件大小不能超过 10MB')
    input.value = ''
    return
  }
  attachment.value = file
}

function removeFile() {
  attachment.value = null
}

async function submit() {
  if (!title.value.trim() || !content.value.trim()) {
    ElMessage.warning('标题和内容不能为空')
    return
  }
  submitting.value = true
  try {
    // 如果未选版块，获取第一个版块
    if (!sectionId.value) {
      const res = await forumApi.getSections(courseId.value)
      if (res.data?.length) sectionId.value = res.data[0].id
    }
    if (!sectionId.value) {
      ElMessage.warning('论坛版块不存在')
      return
    }
    const res = await forumApi.createPost(
      sectionId.value,
      userId,
      title.value,
      content.value,
      attachment.value || undefined,
      selectedTopics.value,
    )
    const postId = res.data?.post_id
    if (postId) {
      router.push(`/student/course/${courseId.value}/forum/post/${postId}`)
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '发帖失败')
  }
  finally { submitting.value = false }
}
</script>

<template>
  <div class="page-container max-w-3xl mx-auto">
    <h2 class="page-title">✏️ 发布帖子</h2>
    <div class="create-card space-y-4">
      <div>
        <label class="form-label">标题</label>
        <el-input class="green-input" v-model="title" placeholder="输入帖子标题..." maxlength="200" show-word-limit />
      </div>
      <div>
        <label class="form-label">关联知识点（可选，最多 {{ MAX_TOPICS }} 个）</label>
        <div class="topic-select">
          <div class="topic-input-wrap">
            <span class="topic-icon">📚</span>
            <input
              v-model="topicQuery"
              class="topic-input"
              type="text"
              placeholder="输入知识点名称搜索..."
              @input="onTopicInput"
              @focus="onTopicInput"
            />
          </div>
          <div v-if="topicResults.length" class="topic-dropdown">
            <div
              v-for="node in topicResults"
              :key="node.id"
              class="topic-option"
              @mousedown.prevent="addTopic(node.name)"
            >
              <span class="topic-option-name">{{ node.name }}</span>
              <span v-if="node.type" class="topic-option-type">{{ node.type }}</span>
            </div>
            <div v-if="!topicResults.length && topicSearching" class="topic-option topic-empty">搜索中...</div>
          </div>
          <div v-if="selectedTopics.length" class="topic-chips">
            <span v-for="tag in selectedTopics" :key="tag" class="topic-chip">
              {{ tag }}
              <button type="button" class="topic-chip-x" @click="removeTopic(tag)">×</button>
            </span>
          </div>
        </div>
      </div>
      <div>
        <label class="form-label">内容</label>
        <el-input
          class="green-input"
          v-model="content"
          type="textarea"
          :rows="8"
          placeholder="写下你的帖子内容..."
        />
      </div>
      <div class="attach-zone">
        <label class="form-label">附件（可选，支持 .json / .cypher，最大 10MB）</label>
        <div v-if="!attachment" class="flex items-center gap-2">
          <label class="file-pick cursor-pointer inline-flex items-center px-3 py-1.5">
            选择文件
            <input type="file" accept=".json,.cypher" class="hidden" @change="onFileChange" />
          </label>
          <span class="text-xs text-gray-400">可上传导出的知识图谱供讨论和复用</span>
        </div>
        <div v-else class="flex items-center gap-2 bg-[#e8f5e9] border border-[#c5d9b0] rounded px-3 py-1.5">
          <span class="text-sm text-[#2e7d32] truncate max-w-xs">{{ attachment.name }}</span>
          <span class="text-xs text-gray-400">{{ (attachment.size / 1024).toFixed(1) }} KB</span>
          <el-button size="small" type="danger" text @click="removeFile">移除</el-button>
        </div>
      </div>
      <div class="flex gap-3 justify-end">
        <el-button class="cancel-btn" @click="router.back()">取消</el-button>
        <el-button
          class="publish-btn"
          @click="submit"
          :loading="submitting"
          :disabled="!canSubmit"
        >
          发布
        </el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 页面整体：暗浅绿背景铺满屏 */
.page-container {
  background: #e8f0e0;
  min-height: 100vh;
  padding: 32px 24px;
}
/* 页面标题 */
.page-title {
  font-size: 24px;
  font-weight: 700;
  color: #1a1a2e;
  margin-bottom: 20px;
}
/* 发帖卡片：浅绿背景 */
.create-card {
  background: #dcedc8;
  border: 1px solid #c5d9b0;
  border-radius: 16px;
  padding: 24px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.06);
}
/* 表单标签 */
.form-label {
  display: block;
  font-size: 18px;
  font-weight: 600;
  color: #1a1a2e;
  margin-bottom: 8px;
}
/* 输入框（标题 + 内容）：浅绿底、绿边、圆角 12px */
.green-input :deep(.el-input__wrapper) {
  background: #f4faf0;
  border-radius: 12px;
  box-shadow: 0 0 0 1px #c5d9b0 inset;
  padding-left: 16px;
  padding-right: 16px;
}
.green-input :deep(.el-input__inner) {
  font-size: 15px;
}
.green-input :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px #4caf50 inset, 0 0 0 3px rgba(76, 175, 80, 0.15);
}
.green-input :deep(.el-textarea__inner) {
  background: #f4faf0;
  border-radius: 12px;
  box-shadow: 0 0 0 1px #c5d9b0 inset;
  padding: 12px 16px;
  font-size: 15px;
}
.green-input :deep(.el-textarea__inner:focus) {
  box-shadow: 0 0 0 1px #4caf50 inset, 0 0 0 3px rgba(76, 175, 80, 0.15);
}
/* 关联知识点选择器 */
.topic-select {
  position: relative;
}
.topic-input-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #f4faf0;
  border: 1px solid #c5d9b0;
  border-radius: 12px;
  padding: 0 14px;
}
.topic-input-wrap:focus-within {
  border-color: #4caf50;
  box-shadow: 0 0 0 3px rgba(76, 175, 80, 0.15);
}
.topic-icon {
  font-size: 15px;
}
.topic-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #1a1a2e;
  padding: 12px 0;
}
.topic-dropdown {
  position: absolute;
  z-index: 10;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  background: #fff;
  border: 1px solid #c5d9b0;
  border-radius: 12px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.08);
  max-height: 240px;
  overflow-y: auto;
  padding: 6px;
}
.topic-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
  color: #4a4a5a;
}
.topic-option:hover {
  background: #f4faf0;
}
.topic-option-type {
  font-size: 12px;
  color: #8c8c9e;
  background: #e8f5e9;
  border-radius: 10px;
  padding: 1px 8px;
}
.topic-empty {
  color: #8c8c9e;
  justify-content: center;
  cursor: default;
}
.topic-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.topic-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #e8f5e9;
  color: #2e7d32;
  border: 1px solid #c5d9b0;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 13px;
  font-weight: 500;
}
.topic-chip-x {
  border: none;
  background: transparent;
  color: #2e7d32;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  padding: 0;
}
.topic-chip-x:hover {
  color: #388e3c;
}

/* 附件区域：虚线绿边浅绿底 */
.attach-zone {
  background: #f4faf0;
  border: 1px dashed #c5d9b0;
  border-radius: 12px;
  padding: 16px;
  color: #4a4a5a;
}
/* 选择文件按钮 */
.file-pick {
  background: #f4faf0;
  border: 1px solid #c5d9b0;
  border-radius: 8px;
  color: #4a4a5a;
  font-size: 14px;
  transition: border-color 0.2s ease, color 0.2s ease;
}
.file-pick:hover {
  border-color: #4caf50;
  color: #2e7d32;
}
/* 取消按钮：透明底、深灰字 */
.cancel-btn.el-button {
  background: transparent;
  color: #4a4a5a;
  border: none;
  font-size: 16px;
  font-weight: 600;
  padding: 10px 24px;
  border-radius: 8px;
}
.cancel-btn.el-button:hover {
  color: #1a1a2e;
  text-decoration: underline;
  background: transparent;
}
/* 发布按钮：绿色实心 */
.publish-btn.el-button {
  background: #4caf50;
  color: #ffffff;
  border: none;
  font-size: 16px;
  font-weight: 600;
  padding: 10px 32px;
  border-radius: 8px;
}
.publish-btn.el-button:hover {
  background: #388e3c;
}
.publish-btn.el-button:disabled {
  background: #a5d6a7;
  color: #ffffff;
}
</style>


