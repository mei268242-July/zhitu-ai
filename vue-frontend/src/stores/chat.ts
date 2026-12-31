/**
 * 聊天 Store
 * 管理消息列表、对话历史、流式输出状态
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Message, Conversation, GuidanceType } from '@/types/chat'
import { uuid } from '@/utils/format'

export const useChatStore = defineStore('chat', () => {
  // ======== State ========
  const messages = ref<Message[]>([])
  const conversations = ref<Conversation[]>([])
  const activeConversationId = ref<string | null>(null)
  const isStreaming = ref(false)
  const currentGuidanceType = ref<GuidanceType>('direct_answer')

  // ======== Actions ========
  /** 添加一条消息，返回消息 ID */
  function addMessage(msg: {
    role: 'user' | 'ai'
    content: string
    analysisSteps?: string[]
    analysisComplete?: boolean
    guidanceType?: GuidanceType
    references?: any[]
    retrievalMethod?: string
    relatedQuestions?: string[]
    guidanceStep?: number | null
    focusNodeId?: string
    focusNodeName?: string
    offline?: boolean
  }): string {
    const id = uuid()
    const message: Message = {
      id,
      role: msg.role,
      content: msg.content,
      analysisSteps: msg.analysisSteps || [],
      analysisComplete: msg.analysisComplete ?? true,
      guidanceType: msg.guidanceType,
      references: msg.references || [],
      retrievalMethod: msg.retrievalMethod,
      // V28: 从服务器重载会话时还原富元数据
      relatedQuestions: msg.relatedQuestions,
      guidanceStep: msg.guidanceStep ?? null,
      focusNodeId: msg.focusNodeId || '',
      focusNodeName: msg.focusNodeName || '',
      offline: msg.offline || false,
      timestamp: new Date().toISOString(),
    }
    messages.value.push(message)
    return id
  }

  /** 追加内容到指定消息末尾（流式输出用） */
  function appendToMessage(msgId: string, chunk: string) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.content += chunk
    }
  }

  /** 逐步展示面向学生的分析摘要，不展示模型内部推理。 */
  function setAnalysisSteps(msgId: string, steps: string[]) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) msg.analysisSteps = steps
  }

  function appendToAnalysisStep(msgId: string, index: number, chunk: string) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg?.analysisSteps && index < msg.analysisSteps.length) {
      msg.analysisSteps[index] += chunk
    }
  }

  function setAnalysisComplete(msgId: string, complete: boolean) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) msg.analysisComplete = complete
  }

  /** 设置消息的引导类型 */
  function setGuidanceType(msgId: string, type: GuidanceType) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.guidanceType = type
    }
    currentGuidanceType.value = type
  }

  /** 设置消息的结构化引用（RAG 参考知识点） */
  function setReferences(msgId: string, refs: any[]) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.references = refs
    }
  }

  /** 设置消息的 RAG 检索方法（bm25+vector / bm25 / bigram / offline-bm25） */
  function setRetrievalMethod(msgId: string, method: string) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.retrievalMethod = method
    }
  }

  /** 2026-09-21: 标记消息为离线知识库兜底答案（前端展示「离线模式」标识） */
  function setOffline(msgId: string, offline: boolean) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.offline = offline
    }
  }

  /** V18: 设置消息的相关追问（AI 生成的后续问题推荐） */
  function setRelatedQuestions(msgId: string, questions: string[]) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.relatedQuestions = questions
    }
  }

  /** V22: 设置消息的引导元信息（引导进度 + 主知识点定位） */
  function setGuidanceMeta(msgId: string, meta: {
    guidanceStep?: number | null
    focusNodeId?: string
    focusNodeName?: string
  }) {
    const msg = messages.value.find(m => m.id === msgId)
    if (msg) {
      msg.guidanceStep = meta.guidanceStep ?? null
      msg.focusNodeId = meta.focusNodeId || ''
      msg.focusNodeName = meta.focusNodeName || ''
    }
  }

  /** 加载历史消息 */
  function loadMessages(msgs: Message[]) {
    messages.value = msgs
  }

  /** 清空消息 */
  function clearMessages() {
    messages.value = []
    currentGuidanceType.value = 'direct_answer'
  }

  /** 新建对话 */
  function newConversation(title: string) {
    const id = uuid()
    conversations.value.unshift({
      id,
      title,
      createdAt: new Date().toISOString(),
      messageCount: 0,
    })
    activeConversationId.value = id
    messages.value = []
    currentGuidanceType.value = 'direct_answer'
  }

  return {
    messages, conversations, activeConversationId, isStreaming, currentGuidanceType,
    addMessage, appendToMessage, setAnalysisSteps, appendToAnalysisStep, setAnalysisComplete, setGuidanceType, setReferences, setRetrievalMethod,
    setRelatedQuestions, setGuidanceMeta,
    loadMessages, clearMessages,     newConversation, setOffline,
  }
})
