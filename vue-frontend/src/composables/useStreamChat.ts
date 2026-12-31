/**
 * useStreamChat —— 流式聊天 Composable
 *
 * 由于当前后端非流式返回（返回完整 JSON），前端用 typewriter 效果模拟逐字输出。
 * 如果后端支持 SSE，可替换为 EventSource 实现真正流式。
 */
import { ref } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { studentApi } from '@/api/student'
import type { GuidanceType } from '@/types/chat'

export function useStreamChat() {
  const chatStore = useChatStore()
  const authStore = useAuthStore()
  const courseStore = useCourseStore()

  const isStreaming = ref(false)
  const abortController = ref<AbortController | null>(null)

  /**
   * typewriter 效果：逐字追加内容
   */
  function typewrite(text: string, onChunk: (char: string) => void, speed: number = 30): Promise<void> {
    return new Promise((resolve) => {
      let i = 0
      const timer = setInterval(() => {
        if (i < text.length) {
          onChunk(text[i])
          i++
        } else {
          clearInterval(timer)
          resolve()
        }
      }, speed)
    })
  }

  /**
   * 发送消息
   */
  async function sendMessage(question: string, options?: {
    skipGuidance?: boolean
    topicTag?: string
    imageBase64?: string
    threadTopicTag?: string
    conversationId?: number
    forceNew?: boolean
    onConversationCreated?: (convInfo: { conversationId?: number; conversationTitle?: string | null; conversationCategory?: string | null; isNewConversation?: boolean }) => void
  }): Promise<{
    conversationId?: number
    conversationTitle?: string | null
    conversationCategory?: string | null
    isNewConversation?: boolean
  }> {
    if (!question.trim() || isStreaming.value) return {}

    const userId = authStore.userId!
    const courseId = courseStore.currentCourseId!
    if (!courseId) {
      chatStore.addMessage({ role: 'ai', content: '请先选择一门课程' })
      return {}
    }

    // 添加用户消息
    chatStore.addMessage({ role: 'user', content: question })
    isStreaming.value = true

    // 创建空的 AI 回复占位
    const aiMsgId = chatStore.addMessage({
      role: 'ai',
      content: '',
      analysisSteps: ['正在处理本轮问题…'],
      analysisComplete: false,
      guidanceType: 'direct_answer',
    })

    const processingLabels = ['正在处理本轮问题…', '正在核对课程依据…', '正在整理专业回答…']
    let processingIndex = 0
    const processingTimer = setInterval(() => {
      if (processingIndex < processingLabels.length - 1) {
        processingIndex += 1
        chatStore.setAnalysisSteps(aiMsgId, [processingLabels[processingIndex]])
      }
    }, 1800)

    try {
      const res = await studentApi.chat(
        userId, courseId, question, options?.skipGuidance ?? false,
        options?.topicTag,
        options?.threadTopicTag,  // V12: 传递线程标签
        options?.conversationId,  // V13: 继续已有会话
        options?.forceNew         // V13: 强制新会话
      )

      clearInterval(processingTimer)
      const { answer, references, guidanceType } = res.data

      // V22: 引导元信息（引导进度 + 主知识点定位），供 MessageBubble 渲染「下一步 → 图谱定位」按钮
      chatStore.setGuidanceMeta(aiMsgId, {
        guidanceStep: res.data.guidance_step ?? null,
        focusNodeId: res.data.focus_node_id || '',
        focusNodeName: res.data.focus_node_name || '',
      })

      // V16: 收到会话归属信息后立即通知外部刷新侧边栏，不等 typewriter 完成
      const convInfo = {
        conversationId: res.data.conversation_id,
        conversationTitle: res.data.conversation_title,
        conversationCategory: res.data.conversation_category,
        isNewConversation: res.data.is_new_conversation,
      }
      options?.onConversationCreated?.(convInfo)

      // 逐步展示可核对的分析摘要；正式回答准备好后默认收起。
      const fullContent = answer || '抱歉，暂时无法回答这个问题。'
      chatStore.setGuidanceType(aiMsgId, guidanceType as GuidanceType)
      chatStore.setRetrievalMethod(aiMsgId, res.data.retrieval_method || 'none')
      const steps = Array.isArray(res.data.analysis_steps) ? res.data.analysis_steps : []
      chatStore.setAnalysisSteps(aiMsgId, [])
      for (const step of steps.slice(0, 5)) {
        const index = chatStore.messages.find(m => m.id === aiMsgId)?.analysisSteps?.length ?? 0
        chatStore.setAnalysisSteps(aiMsgId, [
          ...(chatStore.messages.find(m => m.id === aiMsgId)?.analysisSteps || []), ''
        ])
        await typewrite(step, (char) => chatStore.appendToAnalysisStep(aiMsgId, index, char), 18)
      }
      chatStore.appendToMessage(aiMsgId, fullContent)
      chatStore.setAnalysisComplete(aiMsgId, true)

      // 结构化引用：存到消息的 references 字段，由 MessageBubble 渲染为卡片
      if (references && references.length > 0) {
        chatStore.setReferences(aiMsgId, references)
      }

      // V18: 相关追问（AI 生成的后续问题推荐），存到消息后由 MessageBubble 渲染为可点击卡片
      const relatedQuestions = res.data.related_questions || []
      if (Array.isArray(relatedQuestions) && relatedQuestions.length > 0) {
        chatStore.setRelatedQuestions(aiMsgId, relatedQuestions)
      }

      // V13: 返回会话归属信息，供 ChatPage 更新侧边栏与高亮
      return convInfo
    } catch (err) {
      chatStore.setAnalysisSteps(aiMsgId, ['本次请求未完成，暂时无法生成可靠的分析摘要。'])
      chatStore.setAnalysisComplete(aiMsgId, true)
      chatStore.appendToMessage(aiMsgId, '❌ 请求失败，请检查网络后重试。')
      return {}
    } finally {
      clearInterval(processingTimer)
      isStreaming.value = false
    }
  }

  /** 停止生成 */
  function stopStreaming() {
    abortController.value?.abort()
    isStreaming.value = false
  }

  return { isStreaming, sendMessage, stopStreaming }
}
