<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { forumApi } from '@/api/forum'
import PostCard from '@/components/forum/PostCard.vue'
import type { ForumSection, ForumPost } from '@/types/forum'
import { ElMessage, ElMessageBox } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const courseId = computed(() => Number(route.params.id))
const userId = authStore.userId!

const sections = ref<ForumSection[]>([])
const currentSection = ref<ForumSection | null>(null)
const posts = ref<ForumPost[]>([])
const loading = ref(true)
const sortBy = ref('latest')
const showFavorites = ref(false)
const favorites = ref<ForumPost[]>([])

// 左侧大卡片视图切换（精华帖子 / 我的收藏），复用已有的收藏接口
const leftTab = ref<'essence' | 'favorites'>('essence')
const favoritesLoaded = ref(false)

// 帖子搜索（本地模式，搜索结果在底部列表区展示）
const searchMode = ref(false)
const searchKeyword = ref('')
const searchResults = ref<ForumPost[]>([])
const searchTotal = ref(0)
const searching = ref(false)

const displayedPosts = computed(() =>
  showFavorites.value ? favorites.value : sortPosts(posts.value, sortBy.value)
)

// 客户端排序：保留原后端“置顶→加精”优先，再按类型排序
// latest：created_at 新→旧；hot：like_count 多→少，相同则 created_at 新→旧
function sortPosts(list: ForumPost[], type: string): ForumPost[] {
  return [...list].sort((a, b) => {
    if (a.is_pinned !== b.is_pinned) return (b.is_pinned ? 1 : 0) - (a.is_pinned ? 1 : 0)
    if (a.is_essence !== b.is_essence) return (b.is_essence ? 1 : 0) - (a.is_essence ? 1 : 0)
    if (type === 'hot' && b.like_count !== a.like_count) return b.like_count - a.like_count
    return new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
  })
}

// 当前选中版块的加精帖子（用于左侧大卡片，不新增数据请求）
const essencePosts = computed(() => posts.value.filter(p => p.is_essence))

const courseName = computed(() => courseStore.currentCourseName || `课程 ${courseId.value}`)

// 通知公告仅教师可发帖；其余版块所有人可发；收藏视图保持原样
const canPost = computed(() => {
  if (showFavorites.value) return true
  if (currentSection.value?.name === '通知公告') return authStore.isTeacher
  return true
})

// 版块 emoji 映射（按名称关键字匹配，未命中则用默认）
function sectionEmoji(name: string): string {
  if (/问答|提问|解答|疑问/.test(name)) return '💬'
  if (/学习|交流|心得|分享/.test(name)) return '📖'
  if (/实验|实践|操作/.test(name)) return '🧪'
  if (/通知|公告|课程|考试|安排/.test(name)) return '📢'
  return '🗂️'
}

// 版块英文副标题（纯展示映射，不参与功能逻辑）
function sectionEn(name: string): string {
  const map: Record<string, string> = {
    '课程问答': 'Q&A',
    '学习交流': 'Discussion',
    '实验讨论': 'Lab Talk',
    '通知公告': 'Announcements',
  }
  return map[name] || 'Forum'
}

onMounted(loadSections)

async function loadSections() {
  try {
    const res = await forumApi.getSections(courseId.value)
    sections.value = res.data || []
    if (sections.value.length > 0) {
      selectSection(sections.value[0])
    }
  } catch { /* ignore */ }
  finally { loading.value = false }
}

async function selectSection(section: ForumSection) {
  showFavorites.value = false
  currentSection.value = section
  loading.value = true
  try {
    const res = await forumApi.getPosts(section.id, sortBy.value)
    posts.value = res.data?.items || []
  } catch { /* ignore */ }
  finally { loading.value = false }
}

async function showMyFavorites() {
  showFavorites.value = true
  loading.value = true
  try {
    const res = await forumApi.getFavorites()
    favorites.value = res.data?.favorites || []
  } catch {
    ElMessage.error('收藏列表加载失败')
  } finally {
    loading.value = false
  }
}

// 左侧大卡片切换：首次进入收藏视图时懒加载收藏列表
async function switchLeftTab(tab: 'essence' | 'favorites') {
  leftTab.value = tab
  if (tab === 'favorites' && !favoritesLoaded.value) {
    try {
      const res = await forumApi.getFavorites()
      favorites.value = res.data?.favorites || []
      favoritesLoaded.value = true
    } catch {
      ElMessage.error('收藏列表加载失败')
    }
  }
}

async function handleFavorite(postId: number, wantFavorite: boolean) {
  try {
    const res = await forumApi.toggleFavorite(postId, wantFavorite ? 'add' : 'remove')
    const favorited = res.data?.is_favorited ?? wantFavorite
    for (const list of [posts.value, favorites.value]) {
      const item = list.find(post => post.id === postId)
      if (item) item.is_favorited = favorited
    }
    if ((showFavorites.value || leftTab.value === 'favorites') && !favorited) {
      favorites.value = favorites.value.filter(post => post.id !== postId)
    }
    ElMessage.success(favorited ? '已收藏' : '已取消收藏')
  } catch {
    ElMessage.error('收藏操作失败')
  }
}

async function handleDelete(postId: number) {
  try {
    await ElMessageBox.confirm('确定删除这条帖子吗？相关回复也会一并删除。', '删除确认', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch { return }
  try {
    await forumApi.deletePost(postId)
    posts.value = posts.value.filter(post => post.id !== postId)
    favorites.value = favorites.value.filter(post => post.id !== postId)
    ElMessage.success('删除成功')
  } catch {
    ElMessage.error('删除失败')
  }
}

function goPost(postId: number) {
  router.push(`/student/course/${courseId.value}/forum/post/${postId}`)
}

function goCreate() {
  const q = currentSection.value?.id ? `?section=${currentSection.value.id}` : ''
  router.push(`/student/course/${courseId.value}/forum/create${q}`)
}

function goSearch(keyword: string) {
  if (!keyword.trim()) return
  searchKeyword.value = keyword
  doSearch()
}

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
</script>

<template>
  <div class="page-container forum-page">
    <!-- 顶部标题 -->
    <header class="mb-6 flex items-center gap-3">
      <h1 class="page-title">📚 论坛</h1>
      <span class="text-gray-300">·</span>
      <span class="body-text">课程：{{ courseName }}</span>
    </header>

    <!-- 帖子搜索 -->
    <div class="forum-search-bar mb-6">
      <span class="search-icon">🔍</span>
      <input
        v-model="searchKeyword"
        class="search-input"
        type="text"
        placeholder="输入关键词搜索帖子..."
        @keyup.enter="doSearch"
      />
      <el-button class="search-btn" size="small" @click="doSearch">搜索</el-button>
      <el-button v-if="searchMode" size="small" text @click="clearSearch">清除</el-button>
    </div>

    <!-- 中部：左大卡片（精华帖子） + 右 2×2 版块入口 -->
    <div class="flex gap-8 items-stretch">
      <!-- 左：精华帖子 大卡片（便利贴风格） -->
      <section class="flex-1 forum-card essence-card relative flex flex-col overflow-hidden">
        <!-- 右上角便利贴孔洞装饰 -->
        <div class="hole-decor">
          <span class="hole"></span>
          <span class="hole"></span>
          <span class="hole"></span>
        </div>
        <!-- 切换栏：精华帖子 / 我的收藏 -->
        <div class="tab-bar px-5 py-3 flex items-center gap-1">
          <button
            type="button"
            class="left-tab"
            :class="leftTab === 'essence' ? 'left-tab--active' : ''"
            @click="switchLeftTab('essence')"
          >⭐ 精华帖子</button>
          <button
            type="button"
            class="left-tab"
            :class="leftTab === 'favorites' ? 'left-tab--active' : ''"
            @click="switchLeftTab('favorites')"
          >★ 我的收藏</button>
        </div>
        <div class="tab-panel">
          <transition name="fade" mode="out-in">
            <!-- 精华帖子 -->
            <div v-if="leftTab === 'essence'" key="essence" class="py-1">
              <div v-if="essencePosts.length === 0" class="flex-center py-20 text-sm text-gray-400">
                本版块暂无加精帖子
              </div>
              <div
                v-for="post in essencePosts"
                :key="post.id"
                class="post-item"
                @click="goPost(post.id)"
              >
                <div class="flex items-start gap-2">
                  <h3 class="post-title line-clamp-1 flex-1">{{ post.title }}</h3>
                  <span v-if="post.is_pinned" class="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600">置顶</span>
                </div>
                <div class="flex items-center gap-3 mt-1.5 post-meta">
                  <span class="text-gray-600">{{ post.username || '匿名' }}</span>
                  <span>{{ new Date(post.created_at).toLocaleDateString() }}</span>
                  <span class="ml-auto">👍 {{ post.like_count }} · 💬 {{ post.reply_count }}</span>
                </div>
              </div>
            </div>
            <!-- 我的收藏 -->
            <div v-else key="favorites" class="py-1">
              <div v-if="favorites.length === 0" class="flex-center py-20 text-sm text-gray-400">
                暂无收藏帖子，快去收藏吧~
              </div>
              <div
                v-for="post in favorites"
                :key="post.id"
                class="post-item"
                @click="goPost(post.id)"
              >
                <div class="flex items-start gap-2">
                  <h3 class="post-title line-clamp-1 flex-1">{{ post.title }}</h3>
                  <span v-if="post.is_pinned" class="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600">置顶</span>
                </div>
                <div class="flex items-center gap-3 mt-1.5 post-meta">
                  <span class="text-gray-600">{{ post.username || '匿名' }}</span>
                  <span>{{ new Date(post.created_at).toLocaleDateString() }}</span>
                  <span class="ml-auto">👍 {{ post.like_count }} · 💬 {{ post.reply_count }}</span>
                </div>
              </div>
            </div>
          </transition>
        </div>
      </section>

      <!-- 右：2×2 版块卡片 -->
      <section class="w-[42%] grid grid-cols-2 gap-5 content-start">
        <div
          v-for="s in sections"
          :key="s.id"
          class="forum-card section-card flex flex-col"
          :class="!showFavorites && currentSection?.id === s.id ? 'ring-1 ring-gray-300' : ''"
          @click="selectSection(s)"
        >
          <div class="text-2xl mb-2">{{ sectionEmoji(s.name) }}</div>
          <h3 class="section-title section-name">{{ s.name }}</h3>
          <span class="section-en">{{ sectionEn(s.name) }}</span>
          <p class="post-meta mt-1 line-clamp-1">{{ s.description || '暂无简介' }}</p>
        </div>
      </section>
    </div>

    <!-- 底部：操作栏 + 帖子列表 -->
    <section class="mt-8 forum-card p-5">
      <div class="flex items-center justify-between mb-4">
        <h2 class="section-title">
          {{ searchMode ? '搜索结果' : (showFavorites ? '我的收藏' : (currentSection?.name || '论坛')) }}
        </h2>
        <div v-if="!searchMode" class="flex gap-2 green-tools">
          <el-radio-group v-if="!showFavorites" v-model="sortBy" size="small" @change="currentSection && selectSection(currentSection)">
            <el-radio-button value="latest">最新</el-radio-button>
            <el-radio-button value="hot">最热</el-radio-button>
          </el-radio-group>
          <el-button v-if="canPost" class="green-btn" size="small" @click="goCreate">发帖</el-button>
        </div>
      </div>

      <!-- 搜索结果 -->
      <div v-if="searchMode">
        <p v-if="!searching" class="text-sm text-gray-400 mb-3">共找到 {{ searchTotal }} 条相关帖子</p>
        <div v-if="searching" class="flex-center py-10">
          <el-icon class="is-loading" :size="24"><Loading /></el-icon>
        </div>
        <div v-else-if="searchResults.length === 0" class="flex-center py-20 text-gray-400">
          未找到相关帖子
        </div>
        <div v-else class="space-y-3">
          <PostCard
            v-for="post in searchResults"
            :key="post.id"
            :post="post"
            :current-user-id="userId"
            @click="goPost"
            @delete="handleDelete"
            @favorite="handleFavorite"
          />
        </div>
      </div>

      <template v-else>
        <div v-if="loading" class="flex-center py-10">
          <el-icon class="is-loading" :size="24"><Loading /></el-icon>
        </div>
        <div v-else-if="displayedPosts.length === 0" class="flex-center py-20 text-gray-400">
          {{ showFavorites ? '暂无收藏帖子' : '暂无帖子，成为第一个发帖的人吧！' }}
        </div>
        <div v-else class="space-y-3">
          <PostCard
            v-for="post in displayedPosts"
            :key="post.id"
            :post="post"
            :current-user-id="userId"
            @click="goPost"
            @delete="handleDelete"
            @favorite="handleFavorite"
          />
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.forum-page {
  background: #EFF6FF;
  padding: 24px 32px;
  min-height: 100vh;
}
.forum-card {
  background: #ffffff;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.10);
  border: 1px solid #DBEAFE;
  transition: box-shadow 0.2s ease, transform 0.2s ease;
}
.forum-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.16);
}
/* 加精帖子卡片：便利贴风格 */
.essence-card {
  background: #DBEAFE; /* 中浅蓝底，覆盖 .forum-card 的白底；不再倾斜 */
  border: 1px solid #BFDBFE;
  transition: box-shadow 0.2s ease;
}
.hole-decor {
  position: absolute;
  top: 16px;
  right: 16px;
  display: flex;
  gap: 10px;
  pointer-events: none;
  z-index: 2;
}
.hole {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #EFF6FF; /* 与页面背景一致，制造撕痕透出的凹陷感 */
  box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.12);
}
/* 左侧大卡片切换栏：给右上角孔洞让位，避免与 tab 重叠 */
.tab-bar {
  padding-right: 88px;
}
/* 浏览器标签页风格 */
.left-tab {
  font-size: 15px;
  font-weight: 500;
  color: #94A3B8;
  background: transparent;
  border: none;
  border-radius: 8px 8px 0 0;
  padding: 10px 24px;
  cursor: pointer;
  transition: color 0.2s ease, background 0.2s ease;
}
.left-tab:hover {
  color: #2563EB;
}
.left-tab--active {
  background: #ffffff; /* 激活标签：白底与白色面板连成一体 */
  color: #2563EB;
  font-weight: 700;
  box-shadow: inset 0 -3px 0 #2563EB; /* 激活态蓝色下划线，不占布局空间 */
}
/* 内容面板：白色，与激活标签连成一体（浏览器标签风格） */
.tab-panel {
  background: #ffffff;
  border-radius: 0 0 16px 16px;
  flex: 1;
  overflow-y: auto;
  max-height: 64vh;
  padding: 10px 12px;
}
/* 帖子条目：极浅蓝背景浮于白色面板之上，形成层次 */
.post-item {
  background: #F8FAFF;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 8px;
  cursor: pointer;
  transition: background 0.2s ease;
}
.post-item:hover {
  background: #DBEAFE;
}
/* 内容区淡入淡出 */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
.page-title {
  font-size: 30px;
  font-weight: 700;
  color: #1E293B;
}
.section-title {
  font-size: 18px;
  font-weight: 600;
  color: #1E293B;
}
.section-name {
  font-size: 20px; /* 放大 */
  font-weight: 700; /* 加粗 */
  color: #1E293B; /* 深色，高可读 */
}
/* 右侧版块入口卡片：白底 + 浅蓝边框，悬停上浮 */
.section-card {
  background: #FFFFFF; /* 白底，与加精卡片的中浅蓝形成对比 */
  border: 1px solid #DBEAFE;
  border-radius: 16px;
  padding: 20px 24px;
  cursor: pointer;
  transition: box-shadow 0.2s, transform 0.2s;
}
.section-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.15);
  border-color: #93C5FD;
  transform: translateY(-2px);
}
/* 版块英文副标题 */
.section-en {
  font-size: 13px;
  color: #94A3B8;
  font-weight: 400;
  letter-spacing: 0.5px;
  display: block;
  margin-top: 2px;
}
.post-title {
  font-size: 16px;
  font-weight: 500;
  color: #1E293B;
}
.body-text {
  font-size: 14px;
  color: #475569;
}
.post-meta {
  font-size: 13px;
  color: #94A3B8;
}
/* 底部操作栏按钮统一深蓝色系（浅蓝底 + 深蓝字 + 深蓝边框） */
.green-tools :deep(.el-radio-button__inner) {
  background: #DBEAFE;
  color: #2563EB;
  border: 1px solid #2563EB;
  border-radius: 8px;
  padding: 6px 20px;
  font-size: 14px;
  font-weight: 500;
  box-shadow: none;
  transition: background 0.2s ease;
}
.green-tools :deep(.el-radio-button__inner:hover) {
  background: #BFDBFE;
}
.green-tools :deep(.el-radio-button.is-active .el-radio-button__inner) {
  background: #BFDBFE;
  color: #2563EB;
  border-color: #2563EB;
  box-shadow: none;
}
.green-tools :deep(.el-radio-button:first-child .el-radio-button__inner) {
  border-radius: 8px;
}
.green-tools :deep(.el-radio-button:last-child .el-radio-button__inner) {
  border-radius: 8px;
}
.green-btn {
  background: #DBEAFE;
  color: #2563EB;
  border: 1px solid #2563EB;
  border-radius: 8px;
  padding: 6px 20px;
  font-size: 14px;
  font-weight: 500;
  transition: background 0.2s ease, transform 0.2s ease;
}
.green-btn:hover {
  background: #BFDBFE;
  transform: translateY(-1px);
}

/* 帖子搜索栏 */
.forum-search-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  background: #ffffff;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 8px 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  max-width: 640px;
}
.search-icon { font-size: 16px; }
.search-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #1E293B;
}
.search-btn {
  background: #2563EB;
  border: none;
  color: #fff;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
}
.search-btn:hover { background: #1D4ED8; }
</style>


