<template>
  <div class="flex mb-5" :class="message.role === 'user' ? 'justify-end' : 'justify-start'">
    <!-- AI 头像 -->
    <div v-if="message.role === 'ai'" class="w-9 h-9 rounded-full avatar-ai flex-center shrink-0 mr-2.5 shadow-sm">
      <el-icon color="#fff" size="17"><ChatDotRound /></el-icon>
    </div>

    <!-- 气泡 -->
    <div class="message-shell min-w-0 px-4.5 py-3.5 rounded-2xl text-sm leading-relaxed bubble-shadow" :class="bubbleClass">
      <!-- 元信息标签：引导类型 + 引导进度 + 检索方式 -->
      <div v-if="message.role === 'ai' && (showGuidance || retrievalLabel)" class="mb-2 flex items-center gap-1.5 flex-wrap">
        <el-tag
          v-if="showGuidance"
          size="small"
          :type="guidanceTagType"
          :title="message.guidanceType === 'socratic_lead' ? '只计算当前对话中已完成的引导步骤；新对话重新开始，不代表必须继续旧话题。' : ''"
          :class="{ 'tag-socratic': message.guidanceType === 'socratic_lead' }"
          effect="plain"
          round
        >
          {{ guidanceLabel }}
        </el-tag>
        <el-tag
          v-if="retrievalLabel"
          size="small"
          :type="retrievalTagType"
          effect="plain"
          round
        >
          {{ retrievalLabel }}
        </el-tag>
      </div>

      <!-- 思考过程：生成过程中展开，让学生看到正在做什么；正式答案出来后默认收起。 -->
      <section v-if="message.role === 'ai' && ((message.analysisSteps?.length || 0) > 0 || message.analysisComplete === false)" class="analysis-box">
        <button
          type="button"
          class="analysis-heading"
          :aria-expanded="analysisExpanded"
          title="依据本轮问题与课程检索结果整理的思考过程；点击可收起/展开"
          @click="analysisExpanded = !analysisExpanded"
        >
          <span class="analysis-title">💭 思考过程</span>
          <span class="analysis-meta">
            <span v-if="message.analysisComplete === false" class="analysis-working">思考中</span>
            <span class="analysis-caret" aria-hidden="true">{{ analysisExpanded ? '⌃' : '⌄' }}</span>
          </span>
        </button>
        <ol v-show="analysisExpanded" class="analysis-steps">
          <li v-for="(step, index) in message.analysisSteps || []" :key="index">{{ step }}</li>
        </ol>
      </section>

      <!-- V22: 引导模式主知识点卡片（下一步 → 图谱精准定位） -->
      <div
        v-if="message.role === 'ai' && message.guidanceType === 'socratic_lead' && message.focusNodeId"
        class="mb-2.5 focus-node-card"
        @click="goToGraphNode(message.focusNodeId!)"
      >
        <div class="flex items-center gap-2 flex-wrap">
          <span class="focus-node-step">📌 当前主知识点</span>
          <span class="text-sm font-semibold text-violet-700">{{ message.focusNodeName || message.focusNodeId }}</span>
          <span class="ml-auto focus-node-go">
            下一步 → 图谱定位
            <el-icon size="12" class="ml-0.5"><Right /></el-icon>
          </span>
        </div>
      </div>

      <!-- 正式回答直接展示，不再需要「展开/收起专业回答」按钮。 -->
      <div v-if="message.role === 'user' || (message.role === 'ai' && message.content)"
           class="md-body" :class="{ 'answer-content': message.role === 'ai' }" v-html="renderedContent"></div>

      <!-- 操作栏：复制 / 朗读 / 点赞 / 点踩 -->
      <div v-if="message.role === 'ai' && message.content" class="mt-3 flex items-center gap-1 opacity-70 hover:opacity-100 transition-opacity">
        <button
          class="msg-action"
          :class="{ 'is-done': copied }"
          @click="copyContent"
          :title="copied ? '已复制' : '复制回答'"
        >
          <el-icon :size="13"><component :is="copied ? 'Check' : 'DocumentCopy'" /></el-icon>
          <span>{{ copied ? '已复制' : '复制' }}</span>
        </button>
        <button class="msg-action" @click="speakContent" :title="speaking ? '停止朗读' : '朗读回答'">
          <el-icon :size="13"><component :is="speaking ? 'Microphone' : 'Headset'" /></el-icon>
          <span>{{ speaking ? '停止' : '朗读' }}</span>
        </button>
        <!-- V20: 回答反馈（点赞/点踩） -->
        <span class="mx-0.5 w-px h-4 bg-gray-200"></span>
        <button
          class="msg-action"
          :class="{ 'is-done': feedback === 'up' }"
          :title="feedback === 'up' ? '已点赞' : '有帮助'"
          @click="sendFeedback('up')"
        >
          <span class="fb-emoji">👍</span>
          <span>{{ feedback === 'up' ? '已赞' : '有用' }}</span>
        </button>
        <button
          class="msg-action"
          :class="{ 'is-down': feedback === 'down' }"
          :title="feedback === 'down' ? '已点踩' : '回答不准确'"
          @click="sendFeedback('down')"
        >
          <span class="fb-emoji">👎</span>
          <span>{{ feedback === 'down' ? '已踩' : '不佳' }}</span>
        </button>
      </div>

      <!-- 相关追问（V18 新增：点击直接追问） -->
      <div
        v-if="message.role === 'ai' && message.relatedQuestions && message.relatedQuestions.length"
        class="mt-3.5 pt-3 border-t border-blue-100/70"
      >
        <div class="text-xs font-medium text-blue-400 mb-2 flex items-center gap-1">
          <el-icon :size="13"><MagicStick /></el-icon> 还想继续学？
        </div>
        <div class="flex flex-col gap-1.5">
          <button
            v-for="q in message.relatedQuestions"
            :key="q"
            class="related-q"
            @click="$emit('ask', q)"
          >
            <el-icon :size="12" class="shrink-0"><ChatLineRound /></el-icon>
            <span class="truncate">{{ q }}</span>
            <el-icon :size="12" class="ml-auto shrink-0 text-blue-200"><Right /></el-icon>
          </button>
        </div>
      </div>

      <!-- 参考知识点卡片（RAG 引用） -->
      <div
        v-if="message.references && message.references.length"
        class="mt-3.5 pt-3 border-t border-gray-100"
      >
        <div class="text-xs font-medium text-gray-400 mb-2 flex items-center gap-1">
          <el-icon :size="13"><Connection /></el-icon> 参考知识点（点击可在图谱中定位）
        </div>
        <div ref="referenceList" class="reference-list" :class="{ 'is-collapsed': !referencesExpanded && message.references.length > 1 }" :style="{ '--reference-preview-height': `${referencePreviewHeight}px` }">
          <div
            v-for="ref in message.references"
            :key="ref.node_id"
            class="reference-card mb-2 last:mb-0 rounded-lg bg-gradient-to-r from-blue-50/80 to-indigo-50/60 px-3 py-2 cursor-pointer transition-all hover:from-blue-100/80 hover:to-indigo-100/60 hover:shadow-sm"
            @click="goToGraphNode(ref.node_id)"
          >
            <div class="flex items-center gap-2 flex-wrap">
              <span class="text-sm font-semibold text-blue-600">{{ ref.name }}</span>
              <el-tag size="small" type="info" effect="plain">{{ ref.type }}</el-tag>
              <el-icon class="ml-auto text-blue-300" size="12"><Right /></el-icon>
            </div>
            <div class="text-xs text-gray-500 mt-1 leading-relaxed">{{ ref.description }}</div>
          </div>
        </div>
        <button v-if="message.references.length > 1" type="button" class="reference-toggle" :aria-expanded="referencesExpanded" @click="referencesExpanded = !referencesExpanded">
          {{ referencesExpanded ? '收起知识点' : `展开全部 ${message.references.length} 个知识点` }}
          <span aria-hidden="true">{{ referencesExpanded ? '▴' : '▾' }}</span>
        </button>
      </div>
    </div>

    <!-- 用户头像 -->
    <div v-if="message.role === 'user'" class="w-9 h-9 rounded-full avatar-user flex-center shrink-0 ml-2.5 shadow-sm">
      <el-icon color="#fff" size="17"><UserFilled /></el-icon>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Right, Connection, MagicStick, ChatLineRound } from '@element-plus/icons-vue'
import { studentApi } from '@/api/student'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import type { Message } from '@/types/chat'

const props = defineProps<{ message: Message }>()
const emit = defineEmits<{ ask: [question: string] }>()

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

const referencesExpanded = ref(false)
const referenceList = ref<HTMLElement | null>(null)
const referencePreviewHeight = ref(112)
let referenceResizeObserver: ResizeObserver | undefined

function measureReferencePreview() {
  const cards = referenceList.value?.querySelectorAll<HTMLElement>('.reference-card')
  if (!cards || cards.length < 2) return
  const secondHeight = cards[1].getBoundingClientRect().height
  if (secondHeight > 0 && referenceList.value) {
    const secondTop = cards[1].getBoundingClientRect().top - referenceList.value.getBoundingClientRect().top
    referencePreviewHeight.value = Math.ceil(secondTop + secondHeight / 2)
  }
}

function observeReferenceCards() {
  referenceResizeObserver?.disconnect()
  if (typeof ResizeObserver !== 'undefined') {
    referenceResizeObserver = new ResizeObserver(measureReferencePreview)
    referenceList.value?.querySelectorAll('.reference-card').forEach((card, index) => {
      if (index < 2) referenceResizeObserver?.observe(card)
    })
  }
  measureReferencePreview()
}

onMounted(observeReferenceCards)
watch(() => props.message.references, () => nextTick(observeReferenceCards), { deep: true, flush: 'post' })
onBeforeUnmount(() => referenceResizeObserver?.disconnect())

/** 点击引用卡片 → 跳转到图谱页定位对应节点 */
function goToGraphNode(nodeId: string) {
  const courseId = route.params.id
  if (courseId) {
    router.push({ name: 'StudentGraph', params: { id: courseId }, query: { node_id: nodeId } })
  }
}

// ─────────────────────────────────────────────
// V20: 回答反馈（点赞 / 点踩）
// ─────────────────────────────────────────────
// 思考过程：生成过程中展开（让等待可见），正式答案出来后自动收起。
// analysisComplete === false 表示这一轮还在生成 → 初始展开；否则（历史消息）默认收起。
const analysisExpanded = ref(props.message.analysisComplete === false)

watch(
  () => props.message.analysisComplete,
  (now, before) => {
    // 只在「生成中 → 已完成」这一次转变时收起，不覆盖用户手动展开/收起的选择
    if (before === false && now !== false) analysisExpanded.value = false
  },
)

const feedback = ref<'up' | 'down' | null>(null)
const feedbackSending = ref(false)

async function sendFeedback(type: 'up' | 'down') {
  if (feedbackSending.value) return
  // 相同按钮再次点击 → 取消
  if (feedback.value === type) {
    feedback.value = null
    return
  }
  feedbackSending.value = true
  try {
    const courseId = Number(route.params.id)
    const userId = authStore.userId
    const answer = props.message.content || ''
    // 找到最近一条用户问题作为该回答的问题（消息列表中往前找）
    const msgs = chatStore.messages
    const idx = msgs.findIndex(m => m.id === props.message.id)
    let question = ''
    for (let i = idx - 1; i >= 0; i--) {
      if (msgs[i].role === 'user') { question = msgs[i].content; break }
    }
    if (!question) question = props.message.content.slice(0, 200)
    await studentApi.chatFeedback({
      userId: userId!,
      courseId,
      conversationId: undefined,
      question,
      answer,
      feedback: type,
    })
    feedback.value = type
  } catch {
    // 静默失败，不影响体验
  } finally {
    feedbackSending.value = false
  }
}

// ─────────────────────────────────────────────
// V18: 轻量安全的 Markdown 渲染（不引入额外依赖）
// 支持：**粗体** / # 标题 / - 列表 / 1. 有序列表 / > 引用 / `行内代码` / [链接](url)
// ─────────────────────────────────────────────
const renderedContent = computed(() => {
  const raw = (props.message.content || '...').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  return renderMarkdown(raw)
})

function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function renderMarkdown(text: string): string {
  const lines = text.split(/\r?\n/)
  const out: string[] = []
  let listType: 'ul' | 'ol' | null = null
  let listItems: string[] = []

  const flushList = () => {
    if (!listType) return
    const tag = listType === 'ul' ? 'ul' : 'ol'
    out.push(`<${tag} class="md-list">${listItems.map(i => `<li>${i}</li>`).join('')}</${tag}>`)
    listType = null
    listItems = []
  }

  const tableCells = (row: string) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim())

  for (let index = 0; index < lines.length; index++) {
    const line = lines[index]
    const trimmed = line.trim()
    // 空行 → 结束列表
    if (!trimmed) { flushList(); continue }

    // 仅将「表头 + 分隔行」识别为 Markdown 表格，避免普通竖线文本误判。
    const header = trimmed.includes('|') ? tableCells(trimmed) : []
    const delimiter = lines[index + 1]?.trim() || ''
    const separators = delimiter.includes('|') ? tableCells(delimiter) : []
    if (header.length >= 2 && separators.length === header.length && separators.every(cell => /^:?-{3,}:?$/.test(cell))) {
      flushList()
      const cells = (row: string, tag: 'th' | 'td') => tableCells(row)
        .slice(0, header.length)
        .map(cell => `<${tag}>${inline(escapeHtml(cell))}</${tag}>`).join('')
      const rows: string[] = []
      index++ // 跳过分隔行
      while (index + 1 < lines.length && lines[index + 1].trim().includes('|')) {
        index++
        rows.push(`<tr>${cells(lines[index], 'td')}</tr>`)
      }
      out.push(`<div class="md-table-wrap"><table class="md-table"><thead><tr>${cells(trimmed, 'th')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`)
      continue
    }

    // 标题 # / ## / ###
    const h = trimmed.match(/^(#{1,4})\s+(.*)$/)
    if (h) {
      flushList()
      const level = h[1].length
      const cls = level <= 2 ? 'md-h2' : (level === 3 ? 'md-h3' : 'md-h4')
      out.push(`<div class="${cls}">${inline(escapeHtml(h[2]))}</div>`)
      continue
    }

    // 引用 >
    if (/^&gt;\s?/.test(trimmed)) {
      flushList()
      out.push(`<blockquote class="md-quote">${inline(escapeHtml(trimmed.replace(/^&gt;\s?/, '')))}</blockquote>`)
      continue
    }

    // 分隔线 ---
    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      flushList()
      out.push('<hr class="md-hr" />')
      continue
    }

    // 无序列表 - / * / •
    const ul = trimmed.match(/^[-*•]\s+(.*)$/)
    if (ul) {
      if (listType !== 'ul') { flushList(); listType = 'ul' }
      listItems.push(inline(escapeHtml(ul[1])))
      continue
    }

    // 有序列表 1. 2.
    const ol = trimmed.match(/^\d+[.、]\s+(.*)$/)
    if (ol) {
      if (listType !== 'ol') { flushList(); listType = 'ol' }
      listItems.push(inline(escapeHtml(ol[1])))
      continue
    }

    // 普通段落
    flushList()
    const isSectionTitle = /^\*\*[^*]+\*\*$/.test(trimmed)
    out.push(`<p class="md-p${isSectionTitle ? ' md-section-title' : ''}">${inline(escapeHtml(trimmed))}</p>`)
  }
  flushList()
  return out.join('')
}

/** 行内样式：**粗体**、`行内代码`、[文本](链接) */
function inline(s: string): string {
  return s
    .replace(/\*\*(.+?)\*\*/g, '<strong class="md-strong">$1</strong>')
    .replace(/`([^`]+)`/g, '<code class="md-code">$1</code>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a class="md-link" href="$2" target="_blank" rel="noopener">$1</a>')
}

// ─────────────────────────────────────────────
// 复制 / 朗读
// ─────────────────────────────────────────────
const copied = ref(false)
async function copyContent() {
  try {
    await navigator.clipboard.writeText(props.message.content || '')
    copied.value = true
    setTimeout(() => (copied.value = false), 1600)
  } catch {
    // 降级：textarea 方案
    const ta = document.createElement('textarea')
    ta.value = props.message.content || ''
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
    copied.value = true
    setTimeout(() => (copied.value = false), 1600)
  }
}

const speaking = ref(false)
let speakTimer: ReturnType<typeof setTimeout> | null = null
let utterance: SpeechSynthesisUtterance | null = null

function stopSpeak() {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  speaking.value = false
  if (speakTimer) { clearTimeout(speakTimer); speakTimer = null }
}

function speakContent() {
  if (!('speechSynthesis' in window)) {
    return
  }
  if (speaking.value) { stopSpeak(); return }
  const text = (props.message.content || '').replace(/[#*`>\[\]()\-]/g, ' ').slice(0, 1800)
  utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = 'zh-CN'
  utterance.rate = 1
  utterance.onend = () => { speaking.value = false }
  utterance.onerror = () => { speaking.value = false }
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utterance)
  speaking.value = true
  // 超时保护：最多朗读 60s
  speakTimer = setTimeout(stopSpeak, 60000)
}

onBeforeUnmount(() => { stopSpeak() })

// ─────────────────────────────────────────────
// 样式计算
// ─────────────────────────────────────────────
const bubbleClass = computed(() => {
  if (props.message.role === 'user') {
    return 'bg-gradient-to-br from-blue-500 to-blue-600 text-white user-bubble'
  }
  if (props.message.guidanceType === 'socratic_lead') {
    return 'bg-gradient-to-br from-purple-50 to-violet-50 border border-purple-200 text-gray-700'
  }
  if (props.message.guidanceType === 'experiment_hint') {
    return 'bg-gradient-to-br from-amber-50 to-orange-50 border border-amber-200 text-gray-700'
  }
  return 'bg-white border border-blue-100/80 text-gray-700'
})

const guidanceLabel = computed(() => {
  switch (props.message.guidanceType) {
    case 'socratic_lead': {
      // V22: 显示引导进度步数，让学生知道当前走到第几步
      const step = props.message.guidanceStep
      return typeof step === 'number' && step > 0 ? `启发引导中 💡 已完成 ${step} 步` : '启发引导中 💡 从这里开始'
    }
    case 'experiment_hint': return '实验提示 🔬'
    default: return '讲解中 📖'
  }
})

const guidanceTagType = computed(() => {
  switch (props.message.guidanceType) {
    case 'socratic_lead':   return 'primary'   // V22: 引导模式统一紫色（配合 .tag-socratic 覆写）
    case 'experiment_hint': return 'warning'
    default:                return 'primary'   // V22: 普通模式蓝色「讲解中」
  }
})

const showGuidance = computed(() =>
  !!props.message.guidanceType && props.message.content !== ''
)

/** 检索方式标签：向量检索 / 关键词检索（降级）/ 基础检索（降级） */
const retrievalLabel = computed(() => {
  switch (props.message.retrievalMethod) {
    case 'bm25+vector': return '向量语义检索'
    case 'bm25':        return '关键词检索'
    case 'bigram':      return '基础检索'
    default:            return ''
  }
})

const retrievalTagType = computed(() => {
  switch (props.message.retrievalMethod) {
    case 'bm25+vector': return 'success'
    case 'bm25':        return 'warning'
    case 'bigram':      return 'danger'
    default:            return 'info'
  }
})
</script>

<style scoped>
.analysis-box {
  margin: 10px 0 12px;
  padding: 12px 14px;
  border: 1px solid #dbeafe;
  border-radius: 12px;
  background: #f8fbff;
  color: #334155;
}
.analysis-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  margin: -5px -7px;
  padding: 5px 7px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  font-weight: 700;
  color: #1d4ed8;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
.analysis-heading:hover { background: #e8f1ff; }
.analysis-heading:focus-visible { outline: 2px solid #93c5fd; outline-offset: 1px; }
.analysis-title { display: inline-flex; align-items: center; flex: none; white-space: nowrap; }
.analysis-meta { display: inline-flex; align-items: center; flex: none; gap: 8px; white-space: nowrap; }
.analysis-caret { font-size: 12px; color: #3b82f6; }
.analysis-working { font-size: 11px; font-weight: 500; color: #64748b; }
.analysis-steps { margin: 9px 0 0; padding-left: 20px; font-size: 13px; line-height: 1.7; }
.analysis-steps li + li { margin-top: 4px; }
/* 「展开/收起专业回答」按钮已移除：正式回答直接展示，此处只保留内容区间距 */
.answer-content {
  max-width: 900px;
  margin-top: 12px;
  font-size: 15px;
}
.message-shell { max-width: min(76vw, 1080px); }
.avatar-ai {
  background: linear-gradient(135deg, #2563eb, #7c3aed);
}
.avatar-user {
  background: linear-gradient(135deg, #0ea5e9, #2563eb);
}
.bubble-shadow {
  box-shadow: 0 2px 10px rgba(37, 99, 235, 0.06);
}
.user-bubble {
  border-bottom-right-radius: 6px;
  max-width: min(68vw, 40rem);
  padding-top: 9px;
  padding-bottom: 9px;
}
.user-bubble .md-body { line-height: 1.5; }
.ai-user-bubble {
  border-bottom-left-radius: 6px;
}

/* 消息操作按钮 */
.msg-action {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 6px;
  font-size: 12px;
  color: #6b7280;
  background: #f3f4f6;
  border: 1px solid #e5e7eb;
  cursor: pointer;
  transition: all 0.15s;
}
.msg-action:hover { color: #2563eb; background: #eff6ff; border-color: #bfdbfe; }
.msg-action.is-done { color: #16a34a; background: #f0fdf4; border-color: #bbf7d0; }
.msg-action.is-down { color: #dc2626; background: #fef2f2; border-color: #fecaca; }
.fb-emoji { font-size: 12px; line-height: 1; }

/* V22: 引导模式紫色标签（覆写 Element Plus 默认配色） */
.tag-socratic {
  --el-tag-bg-color: #f5f3ff;
  --el-tag-border-color: #ddd6fe;
  --el-tag-hover-color: #7c3aed;
  color: #7c3aed;
}

/* V22: 引导模式主知识点卡片（下一步 → 图谱定位） */
.focus-node-card {
  padding: 8px 12px;
  border-radius: 10px;
  background: linear-gradient(90deg, #faf5ff, #ede9fe);
  border: 1px dashed #c4b5fd;
  cursor: pointer;
  transition: all 0.15s;
}
.focus-node-card:hover {
  background: linear-gradient(90deg, #f3e8ff, #ddd6fe);
  border-color: #8b5cf6;
  box-shadow: 0 2px 8px rgba(124, 58, 237, 0.12);
  transform: translateY(-1px);
}
.focus-node-step {
  font-size: 11px;
  font-weight: 600;
  color: #7c3aed;
  letter-spacing: 0.5px;
}
.focus-node-go {
  display: inline-flex;
  align-items: center;
  font-size: 12px;
  font-weight: 600;
  color: #7c3aed;
}

/* 相关追问 */
.related-q {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  text-align: left;
  padding: 7px 12px;
  border-radius: 10px;
  font-size: 12.5px;
  color: #1e40af;
  background: linear-gradient(90deg, #eff6ff, #f5f3ff);
  border: 1px solid #dbeafe;
  cursor: pointer;
  transition: all 0.15s;
}
.related-q:hover { background: linear-gradient(90deg, #dbeafe, #ede9fe); border-color: #93c5fd; transform: translateX(2px); }

.reference-list.is-collapsed { position: relative; max-height: var(--reference-preview-height); overflow: hidden; }
.reference-list.is-collapsed::after { content: ''; position: absolute; inset: auto 0 0; height: 24px; background: linear-gradient(transparent, #fff); pointer-events: none; }
.reference-toggle { display: flex; align-items: center; justify-content: center; gap: 6px; width: 100%; margin-top: 5px; padding: 6px; border: 0; border-radius: 8px; background: #f3f7ff; color: #2563eb; font-size: 12px; cursor: pointer; }
.reference-toggle:hover { background: #e8f1ff; }
.reference-toggle:focus-visible { outline: 2px solid #93c5fd; outline-offset: 2px; }

/* Markdown 样式 */
.md-body { line-height: 1.82; overflow-wrap: anywhere; }
.md-body :deep(p) { margin: 0 0 12px; }
.md-body :deep(p:last-child) { margin-bottom: 0; }
.md-body :deep(.md-h2) { font-size: 16px; font-weight: 700; line-height: 1.55; color: #1e3a8a; margin: 18px 0 20px; }
.md-body :deep(.md-h3) { font-size: 15px; font-weight: 700; line-height: 1.55; color: #1e40af; margin: 16px 0 20px; }
.md-body :deep(.md-h4) { font-size: 14px; font-weight: 650; line-height: 1.55; color: #3730a3; margin: 14px 0 20px; }
.md-body :deep(.md-section-title) { line-height: 1.55; margin: 16px 0 20px; }
.md-body :deep(.md-strong) { color: #1e3a8a; font-weight: 700; }
.md-body :deep(.md-code) { background: #eef2ff; color: #4338ca; padding: 1px 5px; border-radius: 4px; font-size: 12px; font-family: ui-monospace, monospace; }
.md-body :deep(.md-link) { color: #2563eb; text-decoration: underline; }
.md-body :deep(.md-list) { margin: 7px 0 12px; padding-left: 22px; }
.md-body :deep(.md-list li) { margin: 4px 0; padding-left: 2px; }
.md-body :deep(.md-quote) { border-left: 3px solid #93c5fd; background: #f8fafc; color: #475569; padding: 6px 10px; border-radius: 0 6px 6px 0; margin: 6px 0; }
.md-body :deep(.md-hr) { border: none; border-top: 1px dashed #e2e8f0; margin: 8px 0; }
.md-body :deep(.md-table-wrap) { max-width: 100%; overflow-x: auto; margin: 14px 0 18px; border: 1px solid #dbeafe; border-radius: 10px; }
.md-body :deep(.md-table) { width: 100%; min-width: 480px; border-collapse: separate; border-spacing: 0; font-size: 13px; line-height: 1.6; }
.md-body :deep(.md-table th), .md-body :deep(.md-table td) { padding: 10px 12px; text-align: left; vertical-align: top; border-bottom: 1px solid #e5edf8; overflow-wrap: normal; }
.md-body :deep(.md-table th) { background: #eff6ff; color: #1e3a8a; font-weight: 700; white-space: nowrap; }
.md-body :deep(.md-table tr:nth-child(even) td) { background: #f8fbff; }
.md-body :deep(.md-table tbody tr:last-child td) { border-bottom: 0; }
</style>
