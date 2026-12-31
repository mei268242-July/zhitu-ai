/** 引导类型 */
export type GuidanceType = 'socratic_lead' | 'experiment_hint' | 'direct_answer' | 'local_parse'

/** 消息角色 */
export type MessageRole = 'user' | 'ai'

/** 单条消息 */
export interface Message {
  id: string
  role: MessageRole
  content: string
  /** 可公开展示的依据摘要，不是模型内部推理。 */
  analysisSteps?: string[]
  analysisComplete?: boolean
  guidanceType?: GuidanceType
  references?: Reference[]
  /** RAG 实际检索方法：bm25+vector / bm25 / bigram / none / offline-bm25 */
  retrievalMethod?: string
  /** 离线知识库兜底标识（AI 服务不可用时由本地知识图谱直接生成答案） */
  offline?: boolean
  /** V18: AI 生成的相关追问（点击可直接追问） */
  relatedQuestions?: string[]
  /** V22: 当前引导进度（引导模式下 AI 标注的步数，普通模式为 null） */
  guidanceStep?: number | null
  /** V22: 本轮引导锚定的主知识点 node_id（用于精准跳转图谱） */
  focusNodeId?: string
  /** V22: 本轮引导锚定的主知识点名称 */
  focusNodeName?: string
  timestamp: string
}

/** RAG引用（与后端返回的命中知识点结构一致） */
export interface Reference {
  node_id: string
  name: string
  type: string
  description: string
}

/** 对话会话 */
export interface Conversation {
  id: string
  title: string
  createdAt: string
  messageCount: number
}

/** 发送消息请求 */
export interface ChatRequest {
  userId: number
  courseId: number
  question: string
  skipGuidance?: boolean
  mentionNode?: string
}

/** 发送消息响应 */
export interface ChatResponse {
  question: string
  answer: string
  analysis_steps?: string[]
  references: Reference[]
  guidanceType: GuidanceType
  skipGuidanceUsed: boolean
  topic_tag?: string  // V12: 实际使用的对话标签
  conversation_id?: number
  conversation_title?: string
  conversation_category?: string | null
  is_new_conversation?: boolean
  /** RAG 实际检索方法：bm25+vector / bm25 / bigram / none */
  retrieval_method?: string
  /** V18: AI 生成的相关追问列表 */
  related_questions?: string[]
  /** V22: 引导进度步数 */
  guidance_step?: number | null
  /** V22: 本轮引导锚定的主知识点 node_id */
  focus_node_id?: string
  /** V22: 本轮引导锚定的主知识点名称 */
  focus_node_name?: string
  /** 2026-09-21: 离线知识库兜底标识（AI 不可用时由本地知识图谱生成答案） */
  offline?: boolean
}

/** 服务端持久化的多轮会话。 */
export interface ServerConversation {
  id: number
  user_id?: number
  course_id?: number
  title: string
  category: string | null
  channel?: 'chat' | 'lab'
  status: 'active' | 'closed'
  message_count: number
  preview?: string
  created_at: string
  updated_at: string
}

export interface ConversationDetailResponse {
  conversation: ServerConversation
  messages: Array<{
    role: 'user' | 'assistant'
    content: string
    created_at: string
    analysis_steps?: string[]
    references?: Array<Record<string, unknown>>
    related_questions?: string[]
    guidance_type?: GuidanceType
    guidance_step?: number | null
    focus_node_id?: string
    focus_node_name?: string
    retrieval_method?: string
    offline?: boolean
  }>
  count: number
}

/** V12: 对话线程消息 */
export interface ThreadMessage {
  question: string
  answer: string
  mode: string
  topic_tag: string | null
  created_at: string
}

/** V12: 对话线程响应 */
export interface ChatThreadResponse {
  topic_tag: string
  messages: ThreadMessage[]
  count: number
}

/** V12.1: 历史记录项（带 id，用于精确定位点击） */
export interface ChatRecord {
  id: number
  question: string
  answer: string
  mode: string
  topic_tag: string | null
  created_at: string
}

/** V12.1: 按 chat_id 获取的对话线程详情 */
export interface ChatByIdResponse {
  id: number
  topic_tag: string
  created_at: string
  messages: Array<{
    role: 'user' | 'assistant'
    content: string
    created_at: string
    references?: Array<Record<string, unknown>>
    related_questions?: string[]
    guidance_type?: GuidanceType
    guidance_step?: number | null
    focus_node_id?: string
    focus_node_name?: string
    retrieval_method?: string
    offline?: boolean
  }>
  count: number
}
