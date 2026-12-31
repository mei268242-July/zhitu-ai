<template>
  <div class="h-full flex">
    <!-- 会话侧边栏（V14: 按类别分组，点击展开会话全部历史） -->
    <div class="w-72 bg-white border-r border-gray-200 flex flex-col shrink-0">
      <!-- 新建对话 -->
      <div class="p-3 border-b border-gray-100">
        <el-button text type="primary" class="w-full" @click="handleNewChat">
          <el-icon><Plus /></el-icon> 新建对话
        </el-button>
      </div>

      <!-- V17: 统一搜索框 + 分类标签 -->
      <div v-if="conversations.length > 0" class="px-3 py-2 border-b border-gray-50">
        <el-input
          v-model="searchQuery"
          placeholder="搜索会话或点击下方标签筛选..."
          size="small"
          clearable
          :prefix-icon="Search"
          class="search-input"
        />
        <!-- 分类快捷标签 -->
        <div v-if="!searchQuery.trim() && allCategories.length > 0" class="flex flex-wrap gap-1 mt-2">
          <span
            v-for="cat in allCategories"
            :key="cat"
            class="inline-block text-[11px] px-2 py-0.5 rounded-full cursor-pointer border transition-colors hover:bg-blue-50 hover:border-blue-300 text-gray-500 border-gray-200"
            @click="searchQuery = cat"
          ># {{ cat }}</span>
        </div>
      </div>

      <!-- 会话列表区域 -->
      <div class="flex-1 overflow-y-auto">
        <!-- V16: 搜索结果（平铺，不分组） -->
        <template v-if="searchQuery.trim()">
          <div v-if="searchedConversations.length > 0" class="px-2 py-2">
            <div class="px-1 pb-2 text-xs text-gray-400 font-medium">
              找到 {{ searchedConversations.length }} 个匹配会话
            </div>
            <template v-for="conv in searchedConversations" :key="'search-'+conv.id">
              <ConversationItem
                :conv="conv"
                :is-active="activeConvId === conv.id"
                @click="openConversation(conv)"
                @delete="handleDeleteConv(conv)"
                @rename="handleRenameConv(conv)"
              />
            </template>
          </div>
          <div v-else class="flex-1 flex items-center justify-center p-4 text-xs text-gray-400">
            未找到匹配的会话
          </div>
        </template>

        <!-- 正常分组视图（无搜索时） -->
        <template v-else>
        <!-- 进行中的会话 -->
        <div v-if="activeConversations.length > 0" class="px-2 py-2">
          <div class="flex items-center justify-between px-1 pb-2">
            <span class="text-xs text-gray-400 font-medium">进行中</span>
            <span class="text-[10px] px-1.5 py-0.5 rounded bg-green-50 text-green-600">{{ activeConversations.length }}</span>
          </div>
          <template v-for="conv in activeConversations" :key="'active-'+conv.id">
            <ConversationItem
              :conv="conv"
              :is-active="activeConvId === conv.id"
              @click="openConversation(conv)"
              @delete="handleDeleteConv(conv)"
              @rename="handleRenameConv(conv)"
            />
          </template>
        </div>

        <!-- 已关闭的历史会话（按类别分组） -->
        <div v-if="groupedHistory.length > 0" class="px-2 py-2">
          <div class="px-1 pb-2 text-xs text-gray-400 font-medium">历史会话</div>
          <div v-for="group in groupedHistory" :key="'cat-'+group.category">
            <!-- 类别标题（可折叠） -->
            <div
              class="flex items-center gap-1.5 px-2 py-1.5 rounded cursor-pointer hover:bg-gray-50 select-none"
              @click="toggleCategory($event, group.category)"
            >
              <el-icon :size="12" class="text-gray-400 transition-transform" :class="collapsedCategories.includes(group.category) ? '' : 'rotate-90'">
                <ArrowRight />
              </el-icon>
              <span class="text-xs font-medium text-blue-600 truncate">
                <span class="text-gray-400"># </span>{{ group.category || '未归类' }}
              </span>
              <span class="text-[10px] text-gray-300 ml-auto">{{ group.conversations.length }} 个</span>
            </div>

            <!-- 类别下的会话列表 -->
            <div v-show="!collapsedCategories.includes(group.category)" class="ml-3 border-l-2 border-gray-100">
              <template v-for="conv in group.conversations" :key="conv.id">
                <ConversationItem
                  :conv="conv"
                  :is-active="activeConvId === conv.id"
                  :is-history="true"
                  @click="openConversation(conv)"
                  @delete="handleDeleteConv(conv)"
                  @rename="handleRenameConv(conv)"
                />
              </template>
            </div>
          </div>
        </div>
        </template>
      </div>

      <!-- 空状态 -->
      <div v-if="conversations.length === 0" class="flex-1 flex items-center justify-center text-xs text-gray-400 p-4">
        暂无历史对话
      </div>

      <!-- 底部操作 -->
      <div v-if="conversations.length > 0" class="px-3 py-2 border-t border-gray-100 flex gap-1">
        <el-button text type="danger" size="small" class="flex-1" @click="handleDeleteAll">
          <el-icon><Delete /></el-icon> 清空
        </el-button>
        <el-button text type="primary" size="small" @click="handleReclassify" title="重新归类所有会话">
          <el-icon><Refresh /></el-icon>
        </el-button>
      </div>
    </div>

    <!-- 对话面板 -->
    <div class="flex-1 min-h-0 flex flex-col">
      <div class="flex-1 min-h-0">
        <ChatPanel
          :messages="chatStore.messages"
          :is-streaming="isStreaming"
          :topic="currentTopic || routeTopic"
          :chat-mode="chatMode"
          :upload-mode="'all'"
          :file-accept="'.pdf,.doc,.docx,.ppt,.pptx,.txt,.md'"
          :recording="isRecording"
          @send="handleSend"
          @skip-guidance="handleSkipGuidance"
          @clear-topic="currentTopic = ''; router.replace({ query: {} })"
          @toggle-voice="toggleVoice"
          @stop-streaming="stopStreaming"
          @update:chat-mode="chatMode = $event"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ChatPanel from '@/components/chat/ChatPanel.vue'
import ConversationItem from '@/components/chat/ConversationItem.vue'
import { useChatStore } from '@/stores/chat'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { useStreamChat } from '@/composables/useStreamChat'
import { studentApi } from '@/api/student'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Delete, ArrowRight, Refresh, Search } from '@element-plus/icons-vue'
import type { ServerConversation } from '@/types/chat'

const route = useRoute()
const router = useRouter()
const chatStore = useChatStore()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const { isStreaming, sendMessage, stopStreaming } = useStreamChat()

const courseId = Number(route.params.id)
const routeTopic = computed(() => (route.query.topic as string) || '')
const currentTopic = ref(routeTopic.value)
const isRecording = ref(false)

// V9: 对话模式（localStorage 持久化）
const STORAGE_KEY = 'a10_chat_mode'
const chatMode = ref<'guided' | 'direct'>(
  (localStorage.getItem(STORAGE_KEY) as 'guided' | 'direct') || 'guided'
)
watch(chatMode, (v) => localStorage.setItem(STORAGE_KEY, v))

// ============================================================
// V14: 会话按类别分组 + 展开
// ============================================================
const conversations = ref<ServerConversation[]>([])
const activeConvId = ref<number | null>(null)
const isViewingOld = ref(false)
const pendingNew = ref(false)
const collapsedCategories = ref<string[]>([])
const searchQuery = ref('')    // V17: 统一搜索（标题/类别/预览）

// V16: 搜索结果（匹配标题/类别/预览）
const searchedConversations = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return []
  return conversations.value
    .filter(c => {
      return (c.title || '').toLowerCase().includes(q)
        || (c.category || '').toLowerCase().includes(q)
        || (c.preview || '').toLowerCase().includes(q)
    })
    .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
})

// 计算：全部类别列表
const allCategories = computed(() => {
  const set = new Set<string>()
  for (const c of conversations.value) {
    if (c.category) set.add(c.category)
  }
  return [...set].sort()
})

// 计算：进行中的会话
const activeConversations = computed(() =>
  conversations.value.filter(c => c.status === 'active')
)

// 计算：已关闭的会话按 category 分组
interface CategoryGroup {
  category: string
  conversations: ServerConversation[]
}
const groupedHistory = computed((): CategoryGroup[] => {
  const closed = conversations.value.filter(c => c.status !== 'active')
  const map = new Map<string, ServerConversation[]>()
  for (const c of closed) {
    const key = c.category || '未归类'
    if (!map.has(key)) map.set(key, [])
    map.get(key)!.push(c)
  }
  const result: CategoryGroup[] = []
  for (const [cat, convs] of map) {
    result.push({ category: cat, conversations: convs })
  }
  // "未归类" 排最后
  result.sort((a, b) => {
    if (a.category === '未归类') return 1
    if (b.category === '未归类') return -1
    return a.category.localeCompare(b.category)
  })
  return result
})

function toggleCategory(e: MouseEvent, category: string) {
  e.stopPropagation()
  if (collapsedCategories.value.includes(category)) {
    collapsedCategories.value = collapsedCategories.value.filter(c => c !== category)
  } else {
    collapsedCategories.value = [...collapsedCategories.value, category]
  }
}

// ── V16: 重新归类（force=true 修正所有已有类别）──
async function handleReclassify() {
  try {
    ElMessage.info('正在重新归类所有会话...')
    const res = await studentApi.reclassifyConversations(authStore.userId!, courseId, true)
    ElMessage.success(`已重新归类 ${res.data.reclassified} 个会话`)
    await refreshConversations()
  } catch {
    ElMessage.error('重新归类失败')
  }
}

// 同 GraphBrowsePage：进入页面时课程列表可能还没加载完，courses.find 找不到课程，
// currentCourseId 会停在 null，导致问答/标记等请求带上 course_id=null（后端 422）。
// 先按路由参数直接落 id，列表到达后再用完整信息补一次。
courseStore.ensureCourseId(courseId)
watch(
  () => courseStore.courses.length,
  () => {
    if (courseStore.currentCourseId === courseId) return
    const c = courseStore.courses.find(item => item.id === courseId)
    if (c) courseStore.setCurrentCourse(c)
  },
)

onMounted(async () => {
  // 需求：每次进入智能问答都先展示导航页（欢迎卡片 + 快捷问题 + 学习建议），
  // 不自动打开最近会话。pendingNew=true 会让 refreshConversations 跳过自动选中，
  // 同时首次提问将以 force_new 新建会话（而不是续到旧会话里）。
  // chatStore 是全局的：页面被 keep-alive 缓存/二次进入时可能残留上次消息，
  // 必须清掉，否则 messages 非空、导航页根本不会出现。
  pendingNew.value = true
  chatStore.clearMessages()
  await refreshConversations()
})

async function refreshConversations() {
  try {
    const res = await studentApi.getConversations(authStore.userId!, courseId, 50)
    conversations.value = res.data || []
    if (activeConvId.value == null && !pendingNew.value && conversations.value.length > 0) {
      const active = conversations.value.find(c => c.status === 'active')
      if (active) await openConversation(active, false)
    }
  } catch (e: any) {
    console.error('刷新会话列表失败:', e)
    ElMessage.error('刷新会话列表失败: ' + (e?.response?.data?.detail || e?.message || ''))
  }
}

function formatTime(ts: string): string {
  if (!ts) return ''
  const d = new Date(ts)
  const now = new Date()
  if (d.toDateString() === now.toDateString()) {
    return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  }
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

function truncateText(text: string, maxLen: number): string {
  return text.length > maxLen ? text.slice(0, maxLen) + '...' : text
}

function currentConvOptions(): { conversationId?: number; forceNew: boolean } {
  if (pendingNew.value) return { forceNew: true }
  if (isViewingOld.value && activeConvId.value != null) {
    return { conversationId: activeConvId.value, forceNew: false }
  }
  return { forceNew: false }
}

async function updateAfterSend(result: {
  conversationId?: number
  conversationTitle?: string | null
  conversationCategory?: string | null
  isNewConversation?: boolean
}) {
  pendingNew.value = false
  if (result?.conversationId) {
    activeConvId.value = result.conversationId
    isViewingOld.value = false
  }
  await refreshConversations()
}

/** V16: 收到会话信息后立即刷新侧边栏（不等打字机完成） */
function onConvCreated(convInfo: { conversationId?: number; isNewConversation?: boolean }) {
  pendingNew.value = false
  if (convInfo?.conversationId) {
    activeConvId.value = convInfo.conversationId
    isViewingOld.value = false
  }
  refreshConversations()  // 不 await，fire-and-forget
}

async function openConversation(conv: ServerConversation, showEmptyWarn = true) {
  try {
    const res = await studentApi.getConversationMessages(conv.id, authStore.userId!, courseId)
    const detail = res.data
    if (!detail || !detail.messages) {
      ElMessage.error('会话数据异常')
      return
    }
    chatStore.clearMessages()
    // V28: 从服务器还原完整富元数据，保证推荐追问、图谱跳转链接等在会话重载后仍能正常渲染
    let guidedReplies = 0
    for (const m of detail.messages) {
      if (m.role === 'user') {
        chatStore.addMessage({ role: 'user', content: m.content })
      } else {
        const isGuided = m.guidance_type === 'socratic_lead'
        const safeStep = isGuided && typeof m.guidance_step === 'number'
          ? Math.min(Math.max(0, m.guidance_step), guidedReplies)
          : null
        if (isGuided) guidedReplies += 1
        chatStore.addMessage({
          role: 'ai',
          analysisSteps: m.analysis_steps || [],
          content: m.content.replace(/^\s*当前进度：正在学《[^》]+》的第\s*\d+\s*步\s*$/gm, '').trim(),
          references: m.references || [],
          relatedQuestions: m.related_questions || [],
          guidanceType: m.guidance_type,
          guidanceStep: safeStep,
          focusNodeId: m.focus_node_id || '',
          focusNodeName: m.focus_node_name || '',
          retrievalMethod: m.retrieval_method,
        })
      }
    }
    activeConvId.value = conv.id
    isViewingOld.value = conv.status !== 'active'
    pendingNew.value = false
    if (detail.messages.length === 0) {
      if (showEmptyWarn) ElMessage.warning('该会话暂无消息。发送新问题将自动在此会话继续。')
    } else {
      ElMessage.success(`已加载 ${detail.messages.length} 条消息`)
    }
  } catch (e: any) {
    console.error('加载会话失败', e)
    ElMessage.error('加载会话失败: ' + (e?.response?.data?.detail || e?.message || '请检查网络'))
  }
}

function handleNewChat() {
  activeConvId.value = null
  isViewingOld.value = false
  pendingNew.value = true
  currentTopic.value = ''
  if (route.query.topic) {
    const nextQuery = { ...route.query }
    delete nextQuery.topic
    router.replace({ query: nextQuery })
  }
  chatStore.clearMessages()
}

async function handleSend(text: string, file?: File, fileType?: string) {
  const skipGuidance = chatMode.value === 'direct'
  const base = currentConvOptions()

  if (file) {
    if (fileType === 'screenshot') {
      ElMessage.info('正在分析截图...')
      const reader = new FileReader()
      reader.onload = () => {
        const base64 = (reader.result as string).split(',')[1]
        const msg = text || '请分析这张截图中的内容'
        sendMessage(msg, {
          imageBase64: base64, skipGuidance,
          topicTag: base.forceNew ? undefined : (currentTopic.value || routeTopic.value),
          conversationId: base.conversationId, forceNew: base.forceNew,
        }).then(updateAfterSend)
      }
      reader.readAsDataURL(file)
    } else {
      ElMessage.info(`正在读取 ${file.name} ...`)
      let fileText = ''
      if (file.name.endsWith('.txt') || file.name.endsWith('.md')) {
        fileText = (await file.text()).slice(0, 4000)
      }
      const msg = fileText
        ? `${text ? text + '\n\n' : ''}请分析以下文档内容：\n\n【文档：${file.name}】\n${fileText}`
        : (text || `请分析我上传的文档：${file.name}`)
      sendMessage(msg, {
        skipGuidance,
        topicTag: base.forceNew ? undefined : (currentTopic.value || routeTopic.value),
        conversationId: base.conversationId, forceNew: base.forceNew,
      }).then(updateAfterSend)
    }
  } else {
    sendMessage(text, {
      skipGuidance,
      topicTag: base.forceNew ? undefined : (currentTopic.value || routeTopic.value),
      conversationId: base.conversationId, forceNew: base.forceNew,
      onConversationCreated: onConvCreated,
    }).then(updateAfterSend)
  }
}

function handleSkipGuidance() {
  const lastUser = chatStore.messages.at(-2)?.content || ''
  const base = currentConvOptions()
  sendMessage(lastUser, {
    skipGuidance: true,
    topicTag: base.forceNew ? undefined : (currentTopic.value || routeTopic.value),
    conversationId: base.conversationId, forceNew: base.forceNew,
    onConversationCreated: onConvCreated,
  }).then(updateAfterSend)
}

function toggleVoice() {
  isRecording.value = !isRecording.value
  if (isRecording.value) {
    ElMessage.info('开始录音...（需浏览器支持麦克风权限）')
  } else {
    ElMessage.info('录音结束')
  }
}

async function handleRenameConv(conv: ServerConversation) {
  try {
    const { value } = await ElMessageBox.prompt(
      `为会话「${truncateText(conv.title || '新对话', 16)}」设置新标题：`,
      '重命名会话',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        inputValue: conv.title && conv.title !== '新对话' ? conv.title : '',
        inputPlaceholder: '请输入新标题（最多 60 字）',
        inputValidator: (v: string) => (v && v.trim() ? true : '标题不能为空'),
      }
    )
    const title = (value || '').trim()
    if (!title) return
    const res = await studentApi.renameConversation(conv.id, title)
    if (res.data?.success) {
      ElMessage.success('已重命名')
    } else {
      ElMessage.warning('重命名失败: ' + (res.data?.detail || '未知错误'))
    }
    await refreshConversations()
  } catch { /* 取消或失败 */ }
}

async function handleDeleteConv(conv: ServerConversation) {
  try {
    await ElMessageBox.confirm(
      `确定删除会话「${truncateText(conv.title || '新对话', 12)}」及其全部问答吗？`,
      '删除会话',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' }
    )
  } catch { return }

  try {
    const res = await studentApi.deleteConversation(conv.id, authStore.userId!, courseId)
    if (res.data?.success || res.data?.deleted) {
      ElMessage.success('已删除')
    } else {
      ElMessage.warning('删除失败: ' + (res.data?.detail || '未知错误'))
    }
    if (activeConvId.value === conv.id) {
      activeConvId.value = null
      isViewingOld.value = false
      chatStore.clearMessages()
    }
    await refreshConversations()
  } catch (e: any) {
    console.error('删除会话失败', e)
    ElMessage.error('删除失败: ' + (e?.response?.data?.detail || e?.message || '请检查网络'))
  }
}

async function handleDeleteAll() {
  try {
    await ElMessageBox.confirm(
      '确定清空所有会话吗？（不可恢复，包含全部问答记录）',
      '⚠️ 清空所有会话',
      {
        confirmButtonText: '确定清空',
        cancelButtonText: '取消',
        type: 'error',
        confirmButtonClass: 'el-button--danger',
      }
    )
  } catch { return }

  try {
    for (const c of conversations.value) {
      await studentApi.deleteConversation(c.id, authStore.userId!, courseId)
    }
    ElMessage.success('已清空所有会话')
    activeConvId.value = null
    isViewingOld.value = false
    pendingNew.value = false
    chatStore.clearMessages()
    await refreshConversations()
  } catch {
    ElMessage.error('清空失败')
  }
}
</script>

<style scoped>
.search-input :deep(.el-input__wrapper) {
  border-radius: 6px;
}
.search-input :deep(.el-input__prefix) {
  color: #9ca3af;
}
</style>
