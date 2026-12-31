<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { forumApi } from '@/api/forum'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { ForumSection, ForumPost, KnowledgeNode } from '@/types/forum'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const userId = authStore.userId!
const courseId = computed(() => Number(route.params.id))

const sections = ref<ForumSection[]>([])
const sectionPostCounts = ref<Record<number, number>>({})
const sectionRecent = ref<Record<number, { username: string; created_at: string }>>({})
const essenceCount = ref(0)
const todayCount = ref(0)
const todayPosts = ref<ForumPost[]>([])
const showAllToday = ref(false)
const visibleTodayPosts = computed(() => showAllToday.value ? todayPosts.value : todayPosts.value.slice(0, 5))
const totalPosts = computed(() => Object.values(sectionPostCounts.value).reduce((a, b) => a + b, 0))
const totalSections = computed(() => sections.value.length)
const sectionName = ref('')
const sectionDesc = ref('')
const loading = ref(true)
const currentSection = ref<ForumSection | null>(null)
const posts = ref<ForumPost[]>([])
const postsLoading = ref(false)
const showCreateDialog = ref(false)
const newTitle = ref('')
const newContent = ref('')
const attachment = ref<File | null>(null)
const creating = ref(false)
const showImportDialog = ref(false)
const importFile = ref<File | null>(null)
const importing = ref(false)

// 关联知识点（发帖用，最多 5 个）
const MAX_TOPICS = 5
const selectedTopics = ref<string[]>([])
const topicQuery = ref('')
const topicResults = ref<KnowledgeNode[]>([])
const topicSearching = ref(false)
let topicTimer: ReturnType<typeof setTimeout> | null = null

// 顶部帖子搜索
const searchMode = ref(false)
const searchKeyword = ref('')
const searchResults = ref<ForumPost[]>([])
const searchTotal = ref(0)
const searching = ref(false)

onMounted(loadSections)

async function loadSections() {
  loading.value = true
  try {
    const res = await forumApi.getSections(courseId.value)
    sections.value = res.data || []
    let essence = 0
    let today = 0
    const recent: Record<number, { username: string; created_at: string }> = {}
    const todayStr = new Date().toDateString()
    const todayList: ForumPost[] = []
    const countEntries = await Promise.all(sections.value.map(async section => {
      try {
        const response = await forumApi.getPosts(section.id, 'latest', 1, 100)
        const items = response.data?.items || []
        const total = response.data?.total || items.length
        essence += items.filter(p => p.is_essence).length
        const todayItems = items.filter(p => new Date(p.created_at).toDateString() === todayStr)
        today += todayItems.length
        todayItems.forEach(p => {
          todayList.push({ ...p, section_name: p.section_name || section.name })
        })
        if (items.length) recent[section.id] = { username: items[0].username ?? '', created_at: items[0].created_at }
        return [section.id, total] as const
      } catch {
        return [section.id, 0] as const
      }
    }))
    sectionPostCounts.value = Object.fromEntries(countEntries)
    sectionRecent.value = recent
    essenceCount.value = essence
    todayCount.value = today
    todayList.sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
    todayPosts.value = todayList
    showAllToday.value = false
  } catch { /* ignore */ }
  finally { loading.value = false }
}

function formatDate(value: string) {
  const d = new Date(value)
  if (isNaN(d.getTime())) return value
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// 帖子内容摘要：取前 120 字，超出加省略号
function summary(content: string, max = 120) {
  if (!content) return ''
  const text = content.replace(/\s+/g, ' ').trim()
  return text.length > max ? text.slice(0, max) + '…' : text
}

// 进入帖子详情页（复用学生端 ForumPostPage，教师端新增同名路由）
function goPostDetail(postId: number) {
  router.push(`/teacher/course/${courseId.value}/forum/post/${postId}`)
}

// 关联知识点标签（逗号分隔 → 数组）
function splitTags(tag?: string): string[] {
  return (tag || '').split(',').map(t => t.trim()).filter(Boolean)
}

async function viewSection(section: ForumSection) {
  currentSection.value = section
  postsLoading.value = true
  try {
    const res = await forumApi.getPosts(section.id, 'latest')
    posts.value = res.data?.items || []
  } catch {
    ElMessage.error('帖子列表加载失败')
  } finally {
    postsLoading.value = false
  }
}

function backToSections() {
  currentSection.value = null
  posts.value = []
  loadSections()
}

function openCreateDialog() {
  newTitle.value = ''
  newContent.value = ''
  attachment.value = null
  selectedTopics.value = []
  topicQuery.value = ''
  topicResults.value = []
  showCreateDialog.value = true
}

// ── 知识点搜索（发帖挂载） ──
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
  if (!name || selectedTopics.value.includes(name)) return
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

// ── 帖子搜索 ──
async function doSearch() {
  const kw = searchKeyword.value.trim()
  if (!kw) return
  searching.value = true
  searchMode.value = true
  try {
    const res = await forumApi.search(courseId.value, kw, 1, 50)
    searchResults.value = res.data?.items || []
    searchTotal.value = res.data?.total || 0
  } catch {
    ElMessage.error('搜索失败')
    searchResults.value = []
    searchTotal.value = 0
  } finally {
    searching.value = false
  }
}

function clearSearch() {
  searchKeyword.value = ''
  searchResults.value = []
  searchTotal.value = 0
  searchMode.value = false
}

onBeforeUnmount(() => {
  if (topicTimer) clearTimeout(topicTimer)
})

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const lowerName = file.name.toLowerCase()
  if (!lowerName.endsWith('.json') && !lowerName.endsWith('.cypher')) {
    ElMessage.warning('仅支持 .json 或 .cypher 文件')
    input.value = ''
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.warning('附件不能超过 10MB')
    input.value = ''
    return
  }
  attachment.value = file
}

async function submitPost() {
  if (!currentSection.value || !newTitle.value.trim() || !newContent.value.trim()) return
  creating.value = true
  try {
    await forumApi.createPost(
      currentSection.value.id,
      userId,
      newTitle.value,
      newContent.value,
      attachment.value || undefined,
      selectedTopics.value,
    )
    showCreateDialog.value = false
    await viewSection(currentSection.value)
    ElMessage.success('发帖成功')
  } catch {
    ElMessage.error('发帖失败')
  } finally {
    creating.value = false
  }
}

async function deletePost(postId: number) {
  try {
    await ElMessageBox.confirm('确定要删除该帖子吗？', '删除确认', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  try {
    await forumApi.deletePost(postId)
    posts.value = posts.value.filter(post => post.id !== postId)
    const before = todayPosts.value.length
    todayPosts.value = todayPosts.value.filter(post => post.id !== postId)
    if (todayPosts.value.length < before) todayCount.value -= 1
    ElMessage.success('删除成功')
  } catch {
    ElMessage.error('删除失败')
  }
}

function onImportFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.json')) {
    ElMessage.warning('导入公共图谱仅支持 JSON 文件')
    input.value = ''
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.warning('图谱文件不能超过 10MB')
    input.value = ''
    return
  }
  importFile.value = file
}

async function submitGraphImport() {
  if (!importFile.value) return
  importing.value = true
  try {
    const response = await forumApi.importGraph(courseId.value, importFile.value)
    ElMessage.success(response.data?.message || '已导入教师图谱草稿')
    showImportDialog.value = false
    importFile.value = null
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '图谱导入失败')
  } finally {
    importing.value = false
  }
}

async function createSection() {
  if (!sectionName.value.trim()) return
  try {
    await forumApi.createSection(courseId.value, sectionName.value, sectionDesc.value)
    ElMessage.success('版块已创建')
    sectionName.value = ''
    sectionDesc.value = ''
    await loadSections()
  } catch { ElMessage.error('创建失败') }
}

async function deleteSection(section: ForumSection) {
  try {
    await ElMessageBox.confirm(
      `确定要删除“${section.name}”吗？该版块下的所有帖子也将被删除，此操作不可恢复！`,
      '删除版块',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }
  try {
    await forumApi.deleteSection(section.id)
    ElMessage.success('版块已删除')
    // 若当前正在浏览被删除的版块，退回列表
    if (currentSection.value?.id === section.id) {
      currentSection.value = null
      posts.value = []
    }
    await loadSections()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '删除失败')
  }
}

async function togglePin(postId: number) {
  try {
    const res = await forumApi.togglePin(postId)
    const post = posts.value.find(item => item.id === postId)
    if (post) post.is_pinned = res.data?.is_pinned ?? !post.is_pinned
    const todayPost = todayPosts.value.find(item => item.id === postId)
    if (todayPost) todayPost.is_pinned = res.data?.is_pinned ?? !todayPost.is_pinned
    ElMessage.success((post ?? todayPost)?.is_pinned ? '已置顶' : '已取消置顶')
  } catch { ElMessage.error('操作失败') }
}

async function toggleEssence(postId: number) {
  try {
    const res = await forumApi.toggleEssence(postId)
    const post = posts.value.find(item => item.id === postId)
    if (post) post.is_essence = res.data?.is_essence ?? !post.is_essence
    const todayPost = todayPosts.value.find(item => item.id === postId)
    if (todayPost) todayPost.is_essence = res.data?.is_essence ?? !todayPost.is_essence
    ElMessage.success((post ?? todayPost)?.is_essence ? '已加精' : '已取消加精')
  } catch { ElMessage.error('操作失败') }
}
</script>

<template>
  <div class="page-container">
    <div class="flex items-center justify-between mb-5">
      <h2 class="page-title">💬 论坛管理</h2>
      <div class="flex items-center gap-2">
        <el-input
          v-model="searchKeyword"
          placeholder="搜索帖子标题或内容..."
          size="small"
          class="mgr-search-box"
          clearable
          @keyup.enter="doSearch"
          @clear="clearSearch"
        />
        <el-button size="small" type="primary" @click="doSearch">搜索</el-button>
        <el-button size="small" type="primary" plain @click="showImportDialog = true">导入图谱到教师草稿</el-button>
      </div>
    </div>

    <!-- 管理概览 -->
    <div class="overview-grid">
      <div class="stat-card">
        <div class="stat-body">
          <div class="stat-label">总帖子数</div>
          <div class="stat-value">{{ totalPosts }}</div>
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-body">
          <div class="stat-label">今日新增</div>
          <div class="stat-value">{{ todayCount }}</div>
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-body">
          <div class="stat-label">精华帖子</div>
          <div class="stat-value">{{ essenceCount }}</div>
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-body">
          <div class="stat-label">总版块数</div>
          <div class="stat-value">{{ totalSections }}</div>
        </div>
      </div>
    </div>

    <!-- 帖子搜索结果 -->
    <div v-if="searchMode" class="panel-card post-card-list">
      <div class="flex items-center justify-between mb-3">
        <h3 class="panel-title">搜索“{{ searchKeyword }}” · 共 {{ searchTotal }} 条</h3>
        <el-button size="small" @click="clearSearch">清除搜索</el-button>
      </div>
      <div v-if="searching" class="flex-center py-10">
        <el-icon class="is-loading" :size="24"><Loading /></el-icon>
      </div>
      <div v-else-if="searchResults.length === 0" class="empty-hint py-20">未找到相关帖子</div>
      <article
        v-for="post in searchResults"
        :key="post.id"
        class="post-card"
        @click="goPostDetail(post.id)"
      >
        <div class="post-card-tags">
          <span v-if="post.is_pinned" class="mini-tag tag-pin">📌 置顶</span>
          <span v-if="post.is_essence" class="mini-tag tag-essence">⭐ 精华</span>
        </div>
        <h4 class="post-card-title">{{ post.title }}</h4>
        <p class="post-summary">{{ summary(post.content) }}</p>
        <div v-if="splitTags(post.topic_tag).length" class="post-tags">
          <span v-for="t in splitTags(post.topic_tag)" :key="t" class="topic-tag">📚 {{ t }}</span>
        </div>
        <div class="post-meta">
          {{ post.username || '匿名' }} · {{ post.section_name || '' }} · {{ formatDate(post.created_at) }}
        </div>
      </article>
    </div>

    <template v-else-if="!currentSection">
      <!-- 今日新增帖子 -->
      <div class="today-panel">
        <div class="today-header">
          <h3 class="today-title">📅 今日新增帖子</h3>
          <span class="today-count">共 {{ todayPosts.length }} 篇</span>
        </div>

        <div v-if="todayPosts.length === 0" class="today-empty">
          <div class="today-empty-icon">📭</div>
          <div class="today-empty-title">今天没有新帖子</div>
          <div class="today-empty-desc">去其他版块看看吧</div>
        </div>

        <template v-else>
          <div class="today-list">
            <article
              v-for="post in visibleTodayPosts"
              :key="post.id"
              class="today-card"
              @click="goPostDetail(post.id)"
            >
              <div class="today-card-tags">
                <span v-if="post.is_pinned" class="mini-tag tag-pin">📌 置顶</span>
                <span v-if="post.is_essence" class="mini-tag tag-essence">⭐ 精华</span>
              </div>
              <h4 class="today-card-title">📝 {{ post.title }}</h4>
              <p class="today-summary">{{ summary(post.content, 100) }}</p>
              <div class="today-meta">
                {{ post.username || '匿名' }} · {{ post.section_name || '' }} · {{ formatDate(post.created_at) }}
              </div>
              <div class="today-actions" @click.stop>
                <el-button
                  size="small"
                  :type="post.is_pinned ? 'primary' : 'default'"
                  :title="post.is_pinned ? '取消置顶' : '置顶'"
                  @click="togglePin(post.id)"
                >📌 置顶</el-button>
                <el-button
                  size="small"
                  :type="post.is_essence ? 'warning' : 'default'"
                  :title="post.is_essence ? '取消加精' : '加精'"
                  @click="toggleEssence(post.id)"
                >⭐ 加精</el-button>
                <el-button size="small" type="danger" plain @click="deletePost(post.id)">🗑 删除</el-button>
              </div>
            </article>
          </div>
          <div v-if="todayPosts.length > 5" class="today-more">
            <el-button size="small" text type="primary" @click="showAllToday = !showAllToday">
              {{ showAllToday ? '收起' : `查看全部今日帖子（共 ${todayPosts.length} 篇）` }}
            </el-button>
          </div>
        </template>
      </div>

      <div class="panel-card mb-4">
        <h3 class="panel-title">新建版块</h3>
          <div class="flex gap-2">
            <el-input v-model="sectionName" placeholder="版块名称" size="small" class="w-40" />
            <el-input v-model="sectionDesc" placeholder="简介（可选）" size="small" class="w-60" />
            <el-button size="small" type="primary" @click="createSection">创建</el-button>
          </div>
        </div>

        <div v-if="loading" class="flex-center py-10">
          <el-icon class="is-loading" :size="24"><Loading /></el-icon>
        </div>
        <div v-else class="section-grid">
          <div
            v-for="section in sections"
            :key="section.id"
            class="section-card"
          >
            <div class="section-main" @click="viewSection(section)">
              <h3 class="section-name">{{ section.name }}</h3>
              <p class="section-desc">{{ section.description }}</p>
              <div class="section-meta">{{ sectionPostCounts[section.id] || 0 }} 篇帖子</div>
              <div v-if="sectionRecent[section.id]" class="section-recent">
                最近：{{ sectionRecent[section.id].username || '匿名' }} · {{ formatDate(sectionRecent[section.id].created_at) }}
              </div>
            </div>
            <div class="section-actions">
              <el-button size="small" type="primary" plain @click="viewSection(section)">管理 →</el-button>
              <el-button size="small" type="danger" plain class="del-section-btn" @click="deleteSection(section)">🗑 删除板块</el-button>
            </div>
          </div>
          <div v-if="sections.length === 0" class="empty-hint py-10">暂无版块，请先创建</div>
        </div>
      </template>

      <template v-else>
      <div class="flex items-center justify-between mb-4">
        <div class="flex items-center gap-3">
          <el-button size="small" @click="backToSections">← 返回版块</el-button>
          <h3 class="view-title">{{ currentSection?.name }} · 帖子管理</h3>
        </div>
        <el-button type="primary" size="small" @click="openCreateDialog">发布帖子</el-button>
      </div>

      <div v-if="postsLoading" class="flex-center py-10">
        <el-icon class="is-loading" :size="24"><Loading /></el-icon>
      </div>
      <div v-else-if="posts.length === 0" class="empty-hint py-20">该版块暂无帖子</div>
      <div v-else class="panel-card post-card-list">
        <article
          v-for="post in posts"
          :key="post.id"
          class="post-card"
          @click="goPostDetail(post.id)"
        >
          <div class="post-card-tags">
            <span v-if="post.is_pinned" class="mini-tag tag-pin">📌 置顶</span>
            <span v-if="post.is_essence" class="mini-tag tag-essence">⭐ 精华</span>
          </div>
          <h4 class="post-card-title">{{ post.title }}</h4>
          <p class="post-summary">{{ summary(post.content) }}</p>
          <div class="post-meta">
            {{ post.username || '匿名' }} · {{ currentSection?.name }} · {{ formatDate(post.created_at) }}
          </div>
          <div class="post-actions" @click.stop>
            <el-button
              size="small"
              circle
              :type="post.is_pinned ? 'primary' : 'default'"
              :title="post.is_pinned ? '取消置顶' : '置顶'"
              @click="togglePin(post.id)"
            >📌</el-button>
            <el-button
              size="small"
              circle
              :type="post.is_essence ? 'warning' : 'default'"
              :title="post.is_essence ? '取消加精' : '加精'"
              @click="toggleEssence(post.id)"
            >⭐</el-button>
            <el-button size="small" type="primary" plain @click="goPostDetail(post.id)">查看详情</el-button>
            <el-button size="small" type="danger" plain @click="deletePost(post.id)">删除</el-button>
          </div>
        </article>
        <div class="post-count-hint">共 {{ posts.length }} 篇帖子</div>
      </div>
    </template>

    <el-dialog v-model="showCreateDialog" title="发布帖子" width="520px" :close-on-click-modal="false">
      <div class="space-y-4">
        <el-input :model-value="currentSection?.name" disabled />
        <el-input v-model="newTitle" placeholder="帖子标题" maxlength="200" show-word-limit />
        <div>
          <label class="block text-sm text-gray-600 mb-1">关联知识点（可选，最多 {{ MAX_TOPICS }} 个）</label>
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
            </div>
            <div v-if="selectedTopics.length" class="topic-chips">
              <span v-for="tag in selectedTopics" :key="tag" class="topic-chip">
                {{ tag }}
                <button type="button" class="topic-chip-x" @click="removeTopic(tag)">×</button>
              </span>
            </div>
          </div>
        </div>
        <el-input v-model="newContent" type="textarea" :rows="6" placeholder="帖子内容" />
        <div>
          <label class="block text-sm text-gray-600 mb-1">附件（可选，.json / .cypher，最大 10MB）</label>
          <input type="file" accept=".json,.cypher" @change="onFileChange" />
          <div v-if="attachment" class="text-xs text-blue-600 mt-1">已选择：{{ attachment.name }}</div>
        </div>
      </div>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" :disabled="!newTitle.trim() || !newContent.trim()" @click="submitPost">发布</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showImportDialog" title="导入知识图谱到教师草稿" width="480px">
      <el-alert
        type="warning"
        :closable="false"
        title="导入内容只写入教师草稿，不会自动发布给学生。请回到知识图谱页面审核后再发布。"
        class="mb-4"
      />
      <input type="file" accept=".json,application/json" @change="onImportFileChange" />
      <div v-if="importFile" class="text-sm text-blue-600 mt-2">已选择：{{ importFile.name }}</div>
      <template #footer>
        <el-button @click="showImportDialog = false">取消</el-button>
        <el-button type="primary" :loading="importing" :disabled="!importFile" @click="submitGraphImport">导入草稿</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 页面：浅蓝背景（与整体蓝白主色调统一） */
.page-container {
  background: #EFF6FF;
  min-height: 100vh;
  padding: 24px 32px;
}
.page-title {
  font-size: 24px;
  font-weight: 700;
  color: #1E293B;
}

/* 概览卡片 */
.overview-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 24px;
}
.stat-card {
  background: #F8FAFF;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 20px 24px;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.12);
}
.stat-card:nth-child(even) { background: #EFF6FF; }
.stat-body { display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 16px; font-weight: 600; color: #475569; }
.stat-value { font-size: 28px; font-weight: 700; color: #2563EB; line-height: 1.15; }

/* 通用白卡片 */
.panel-card {
  background: #fff;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 20px;
  box-shadow: 0 1px 4px rgba(37, 99, 235, 0.12);
}
.panel-title {
  font-size: 16px;
  font-weight: 700;
  color: #1E293B;
  margin-bottom: 12px;
}

/* 版块卡片网格 */
.section-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
}
.section-card {
  background: #fff;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 16px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  box-shadow: 0 1px 4px rgba(37, 99, 235, 0.12);
  transition: box-shadow 0.2s ease;
}
.section-card:hover { box-shadow: 0 3px 12px rgba(37, 99, 235, 0.18); }
.section-main { cursor: pointer; min-width: 0; }
.section-name { font-size: 18px; font-weight: 700; color: #1E293B; margin-bottom: 4px; }
.section-desc {
  font-size: 13px;
  color: #94A3B8;
  margin-bottom: 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 360px;
}
.section-meta { font-size: 13px; color: #2563EB; }
.section-recent { font-size: 12px; color: #94A3B8; margin-top: 4px; }
.section-actions { flex-shrink: 0; }

/* 帖子视图标题 */
.view-title { font-size: 18px; font-weight: 700; color: #1E293B; }

/* 帖子卡片列表 */
.post-card-list {
  padding: 16px;
  max-height: calc(100vh - 210px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.post-card {
  background: #fff;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 16px 18px;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.12);
  cursor: pointer;
  transition: box-shadow 0.2s ease, transform 0.2s ease;
}
.post-card:hover {
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.18);
  transform: translateY(-1px);
}
.post-card-tags { margin-bottom: 8px; }
.post-card-title {
  font-size: 18px;
  font-weight: 700;
  color: #1E293B;
  margin-bottom: 8px;
  line-height: 1.35;
}
.post-summary {
  font-size: 14px;
  color: #475569;
  line-height: 1.6;
  margin-bottom: 10px;
  white-space: pre-wrap;
  word-break: break-word;
}
.post-meta {
  font-size: 13px;
  color: #94A3B8;
  margin-bottom: 12px;
}
.post-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.mini-tag {
  display: inline-block;
  font-size: 12px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 12px;
  margin-right: 6px;
}
.tag-pin { background: #DBEAFE; color: #2563EB; }
.tag-essence { background: #FEF3C7; color: #D97706; }

.post-count-hint {
  text-align: center;
  color: #94A3B8;
  font-size: 13px;
  padding: 8px 0 2px;
}

.empty-hint { text-align: center; color: #94A3B8; }

/* 深蓝强调：本页 primary 按钮统一为 #2563EB */
.page-container :deep(.el-button--primary) {
  background: #2563EB;
  border-color: #2563EB;
  color: #fff;
}
.page-container :deep(.el-button--primary:hover) {
  background: #1D4ED8;
  border-color: #1D4ED8;
}
.page-container :deep(.el-button--primary.is-plain) {
  background: #DBEAFE;
  border-color: #2563EB;
  color: #2563EB;
}
.page-container :deep(.el-button--primary.is-plain:hover) {
  background: #BFDBFE;
  border-color: #1D4ED8;
  color: #1D4ED8;
}

/* 顶部搜索框 */
.mgr-search-box {
  width: 260px;
}

/* 关联知识点选择器 */
.topic-select { position: relative; }
.topic-input-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #F8FAFF;
  border: 1px solid #93C5FD;
  border-radius: 12px;
  padding: 0 14px;
}
.topic-input-wrap:focus-within {
  border-color: #2563EB;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
}
.topic-icon { font-size: 15px; }
.topic-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #1E293B;
  padding: 12px 0;
}
.topic-dropdown {
  position: absolute;
  z-index: 10;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  background: #fff;
  border: 1px solid #93C5FD;
  border-radius: 12px;
  box-shadow: 0 4px 16px rgba(37, 99, 235, 0.14);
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
  color: #475569;
}
.topic-option:hover { background: #F8FAFF; }
.topic-option-type {
  font-size: 12px;
  color: #94A3B8;
  background: #DBEAFE;
  border-radius: 10px;
  padding: 1px 8px;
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
  background: #DBEAFE;
  color: #2563EB;
  border: 1px solid #93C5FD;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 13px;
  font-weight: 500;
}
.topic-chip-x {
  border: none;
  background: transparent;
  color: #2563EB;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  padding: 0;
}
.topic-chip-x:hover { color: #1D4ED8; }

/* 帖子卡片内的知识点标签 */
.post-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.topic-tag {
  display: inline-flex;
  align-items: center;
  background: #DBEAFE;
  color: #2563EB;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

/* 今日新增帖子板块 */
.today-panel {
  background: #FFFFFF;
  border: 1px solid #DBEAFE;
  border-radius: 16px;
  padding: 20px 24px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  margin-bottom: 24px;
}
.today-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.today-title {
  font-size: 20px;
  font-weight: 700;
  color: #1E293B;
  margin: 0;
}
.today-count {
  font-size: 13px;
  color: #94A3B8;
}

/* 空状态 */
.today-empty {
  text-align: center;
  padding: 32px 0;
}
.today-empty-icon { font-size: 40px; }
.today-empty-title {
  font-size: 16px;
  font-weight: 600;
  color: #1E293B;
  margin-top: 8px;
}
.today-empty-desc {
  font-size: 13px;
  color: #94A3B8;
  margin-top: 4px;
}

/* 今日帖子卡片列表 */
.today-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.today-card {
  background: #FFFFFF;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 16px 20px;
  cursor: pointer;
  transition: box-shadow 0.2s ease, transform 0.2s ease;
}
.today-card:hover {
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.14);
  transform: translateY(-2px);
}
.today-card-tags { margin-bottom: 8px; }
.today-card-title {
  font-size: 17px;
  font-weight: 700;
  color: #1E293B;
  margin-bottom: 6px;
  line-height: 1.4;
}
.today-summary {
  font-size: 14px;
  color: #475569;
  line-height: 1.6;
  margin-bottom: 8px;
}
.today-meta {
  font-size: 13px;
  color: #94A3B8;
  margin-bottom: 10px;
}
.today-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.today-more {
  text-align: center;
  margin-top: 12px;
}
</style>


