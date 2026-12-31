<template>
  <div class="h-full flex">
    <aside class="w-72 bg-white border-r border-gray-200 flex flex-col shrink-0">
      <div class="p-3 border-b"><el-button type="primary" plain class="w-full" @click="newConversation"><el-icon><Plus /></el-icon>新建实验对话</el-button></div>
      <div class="px-3 py-2 border-b"><el-input v-model="search" clearable placeholder="搜索实验历史" :prefix-icon="Search" /></div>
      <div class="flex items-center gap-2 px-3 py-2 border-b">
        <el-button size="small" :icon="Refresh" class="flex-1" @click="reloadHistory">重新加载</el-button>
        <el-button size="small" type="danger" plain :icon="Delete" class="flex-1" @click="clearAll">清空记录</el-button>
      </div>
      <div class="flex-1 overflow-y-auto p-2">
        <ConversationItem v-for="conv in filtered" :key="conv.id" :conv="conv" :is-active="activeConvId === conv.id" is-history @click="openConversation(conv)" @delete="removeConversation(conv)" />
        <div v-if="!filtered.length" class="py-12 text-center text-xs text-gray-400">暂无实验历史记录</div>
      </div>
    </aside>

    <section class="flex-1 min-w-0 flex flex-col">
      <div class="flex items-center justify-between px-4 py-2 bg-white border-b shrink-0">
        <div class="flex items-center gap-3"><h2 class="text-base font-bold">实验指导</h2><el-tag v-if="topic" type="info" closable @close="topic = ''; router.replace({ query: {} })">{{ topic }}</el-tag></div>
        <div class="flex items-center gap-4"><el-radio-group v-model="chatMode" size="small" aria-label="实验回答模式" :disabled="loading"><el-radio-button value="guided">引导模式</el-radio-button><el-radio-button value="direct">普通模式</el-radio-button></el-radio-group><el-radio-group v-model="platform" size="small"><el-radio-button value="pt">Cisco PT</el-radio-button><el-radio-button value="ensp">华为 eNSP</el-radio-button></el-radio-group></div>
      </div>
      <div class="flex-1 overflow-hidden"><ChatPanel :messages="msgs" :is-streaming="loading" :topic="topic" :chat-mode="chatMode" :show-mode-switch="false" upload-mode="all" file-accept=".pkt,.pka,.topo" :recording="isRecording" @send="onSend" @toggle-voice="handleVoice" @clear-topic="topic = ''; router.replace({ query: {} })" /></div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Plus, Search, Refresh, Delete } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ChatPanel from '@/components/lab/chat/ChatPanel.vue'
import ConversationItem from '@/components/chat/ConversationItem.vue'
import { useAuthStore } from '@/stores/auth'
import { useSpeech } from '@/composables/useSpeech'
import { labApi } from '@/api/lab'
import { studentApi } from '@/api/student'
import type { Message, ServerConversation } from '@/types/chat'

const route = useRoute(); const router = useRouter(); const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id)); const topic = ref((route.query.topic as string) || '')
const platform = ref('pt'); const loading = ref(false); const msgs = reactive<Message[]>([])
const labModeStorageKey = computed(() => 'a10_lab_chat_mode_' + courseId.value)
const savedLabMode = localStorage.getItem(labModeStorageKey.value)
const chatMode = ref<'guided' | 'direct'>(savedLabMode === 'direct' ? 'direct' : 'guided')
watch(chatMode, mode => localStorage.setItem(labModeStorageKey.value, mode))
watch(courseId, () => { chatMode.value = localStorage.getItem(labModeStorageKey.value) === 'direct' ? 'direct' : 'guided' })
const conversations = ref<ServerConversation[]>([]); const activeConvId = ref<number | null>(null)
const pendingNew = ref(false); const search = ref('')
const filtered = computed(() => { const q = search.value.trim().toLowerCase(); return q ? conversations.value.filter(c => `${c.title} ${c.preview || ''}`.toLowerCase().includes(q)) : conversations.value })
const { isRecording, startRecording, stopRecording } = useSpeech(); let _id = 0
function add(role: string, text: string, timestamp = new Date().toISOString(), extra: Partial<Message> = {}) { msgs.push({ id: `lab-${++_id}`, role: role === 'user' ? 'user' : 'ai', content: text, timestamp, ...extra }) }
function options() { return { conversationId: pendingNew.value ? undefined : activeConvId.value || undefined, forceNew: pendingNew.value } }
async function refresh() { const r = await studentApi.getConversations(authStore.userId!, courseId.value, 50, 'lab'); conversations.value = r.data || [] }
function afterResponse(data: any) {
  if (data?.conversation_id) activeConvId.value = data.conversation_id
  pendingNew.value = false
  refresh().then(() => {
    if (!activeConvId.value) activeConvId.value = conversations.value.find(c => c.status === 'active')?.id || null
  })
}
function newConversation() { msgs.splice(0); activeConvId.value = null; pendingNew.value = true }
async function openConversation(conv: ServerConversation) { const r = await studentApi.getConversationMessages(conv.id, authStore.userId!, courseId.value, 'lab'); msgs.splice(0); for (const m of r.data.messages) add(m.role === 'user' ? 'user' : 'ai', m.content, m.created_at, m.role === 'assistant' ? { guidanceType: m.guidance_type, guidanceStep: m.guidance_step } : {}); activeConvId.value = conv.id; pendingNew.value = false }
async function removeConversation(conv: ServerConversation) { try { await ElMessageBox.confirm(`确定删除“${conv.title}”吗？`, '删除实验历史', { type: 'warning' }); await studentApi.deleteConversation(conv.id, authStore.userId!, courseId.value, 'lab'); if (activeConvId.value === conv.id) newConversation(); await refresh() } catch { /* cancel */ } }

// ── V27: 重新加载历史列表 ──
async function reloadHistory() {
  try { await refresh(); const active = conversations.value.find(c => c.status === 'active'); if (!activeConvId.value && active) await openConversation(active); ElMessage.success('历史记录已刷新') }
  catch { ElMessage.error('历史记录加载失败') }
}

// ── V27: 清空全部实验记录（lab 频道）──
async function clearAll() {
  try {
    await ElMessageBox.confirm('确定清空该课程下全部实验指导记录吗？此操作不可恢复。', '清空实验记录', { type: 'warning', confirmButtonText: '清空', cancelButtonText: '取消' })
    const r = await studentApi.clearConversations(authStore.userId!, courseId.value, 'lab')
    search.value = ''; newConversation(); await refresh()
    ElMessage.success(r.data?.deleted != null ? `已清空 ${r.data.deleted} 条实验记录` : '已清空实验记录')
  } catch { /* cancel */ }
}

async function handleVoice() {
  if (!isRecording.value) { await startRecording(); return ElMessage.info('正在录音，再次点击结束') }
  const blob = await stopRecording(); if (!blob || blob.size < 100) return ElMessage.warning('录音太短，请重试')
  add('user', '语音输入'); loading.value = true
  try { const o = options(); const r = await labApi.sendVoice(blob, authStore.userId!, courseId.value, platform.value, o.conversationId, o.forceNew, chatMode.value); const g = r.data.guidance || {}; add('ai', `${r.data.transcribed_text ? `识别：“${r.data.transcribed_text}”\n\n` : ''}${g.answer || '无回答'}`, undefined, { guidanceType: g.guidance_type || (chatMode.value === 'guided' ? 'socratic_lead' : 'direct_answer') }); afterResponse(r.data) }
  catch (e: any) { add('ai', e?.response?.data?.detail || '语音上传失败') } finally { loading.value = false }
}

async function onSend(text: string, file?: File, fileType?: string) {
  const o = options(); loading.value = true
  try {
    if (file) {
      add('user', `${fileType === 'screenshot' ? '实验截图' : file.name}${text ? `\n${text}` : ''}`)
      const r = fileType === 'screenshot'
        ? await labApi.uploadScreenshot(file, authStore.userId!, courseId.value, platform.value, text, o.conversationId, o.forceNew, chatMode.value)
        : await labApi.uploadFile(file, authStore.userId!, courseId.value, platform.value, text, o.conversationId, o.forceNew, chatMode.value)
      const g = r.data.guidance || {}; add('ai', g.answer || r.data.answer || '分析完成', undefined, { guidanceType: g.guidance_type || (chatMode.value === 'guided' ? 'socratic_lead' : 'direct_answer'), offline: r.data.offline }); afterResponse(r.data)
    } else {
      add('user', text); const r = await labApi.chat(authStore.userId!, courseId.value, text, platform.value, o.conversationId, o.forceNew, chatMode.value)
      add('ai', r.data.answer || '无回答', undefined, { guidanceType: r.data.guidance_type || (chatMode.value === 'guided' ? 'socratic_lead' : 'direct_answer'), offline: r.data.offline }); afterResponse(r.data)
    }
  } catch (e: any) { add('ai', e?.response?.data?.detail || e?.message || '请求失败') } finally { loading.value = false }
}

onMounted(async () => {
  // 需求：每次进入实验指导都先展示导航页，不自动打开最近会话（学生点左侧列表再进具体会话）
  // msgs 可能是上次进入残留的，先清空，否则导航页不会出现
  msgs.splice(0)
  pendingNew.value = true
  try { await refresh() } catch { ElMessage.error('实验历史加载失败') }
})
</script>
