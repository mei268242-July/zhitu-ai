/**
 * 学生端 API
 * - 图谱浏览 + 进度染色
 * - 知识点标记
 * - 智能问答
 * - 学习路径
 * - 仪表盘
 */
import request from './index'
import type { GraphData } from '@/types/graph'
import type { Course } from '@/types/course'
import type { ChatResponse, ChatThreadResponse, ChatRecord, ChatByIdResponse, LearningPathResponse, LearningTaskCompleteResponse, ReverseTeachingResponse, ProgressStats, StudentAnalytics, TeacherAnalytics, TeacherTrendData, NodeAnalytics, NodeDetail, StudentDashboardData, ClassOverview, KnowledgeMasteryData, WeakTop10Data, StudentListData, StudentDetailData, NodeTeachingSuggestion, ClassTeachingInsights, TeacherAnalyticsAnswer, ServerConversation, ConversationDetailResponse, TeachingLedger } from '@/types/api'

export const studentApi = {
  // ── 课程 ──
  getCourses(userId: number) {
    return request.get<Course[]>(`/api/student/courses/${userId}`)
  },

  // ── 图谱浏览 + 进度染色（P0）──
  getGraphWithProgress(userId: number, courseId: number) {
    return request.get<GraphData>(`/api/student/graph-with-progress/${userId}/${courseId}`)
  },

  // ── 知识点标记（双写 Neo4j + MySQL）──
  markKnowledge(
    userId: number, courseId: number, nodeId: string,
    status: string, examScope: boolean
  ) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_id', String(courseId))
    form.append('node_id', nodeId)
    form.append('status', status)
    form.append('exam_scope', String(examScope))
    return request.post('/api/student/mark', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  batchMark(userId: number, courseId: number, markings: Array<{
    nodeId: string; status: string; examScope: boolean
  }>) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_id', String(courseId))
    form.append('markings_json', JSON.stringify(markings.map(m => ({
      node_id: m.nodeId,
      status: m.status,
      exam_scope: m.examScope,
    }))))
    return request.post('/api/student/batch-mark', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 引导式智能问答（P0）──
  chat(userId: number, courseId: number, question: string, skipGuidance: boolean = false, topicTag?: string, threadTopicTag?: string, conversationId?: number, forceNew?: boolean) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_id', String(courseId))
    form.append('question', question)
    form.append('skip_guidance', String(skipGuidance))
    if (topicTag) form.append('topic_tag', topicTag)
    if (threadTopicTag) form.append('thread_topic_tag', threadTopicTag)  // V12: 历史对话线程标签
    if (conversationId) form.append('conversation_id', String(conversationId))  // V13: 继续已有会话
    if (forceNew) form.append('force_new', 'true')  // V13: 强制新建会话
    return request.post<ChatResponse>('/api/student/chat', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000,
    })
  },

  // ── V13: 服务端会话（完整会话分组）──
  getConversations(userId: number, courseId: number, limit: number = 50, channel: 'chat' | 'lab' = 'chat') {
    return request.get<ServerConversation[]>(`/api/student/conversations/${userId}/${courseId}`, {
      params: { limit, channel },
    })
  },

  getConversationMessages(convId: number, userId: number, courseId: number, channel: 'chat' | 'lab' = 'chat') {
    return request.get<ConversationDetailResponse>(`/api/student/conversation/${convId}`, {
      params: { user_id: userId, course_id: courseId, channel },
    })
  },

  deleteConversation(convId: number, userId: number, courseId: number, channel: 'chat' | 'lab' = 'chat') {
    return request.delete(`/api/student/conversation/${convId}`, {
      params: { user_id: userId, course_id: courseId, channel },
    })
  },

  // ── V27: 清空某课程下全部会话（实验指导 = lab）──
  clearConversations(userId: number, courseId: number, channel: 'chat' | 'lab' = 'lab') {
    return request.delete(`/api/student/conversations/${userId}/${courseId}`, {
      params: { channel },
    })
  },

  // ── V14: 重新归类所有会话 ──
  reclassifyConversations(userId: number, courseId: number, force: boolean = false) {
    return request.post(`/api/student/conversations/reclassify/${userId}/${courseId}`, null, {
      params: { force },
    })
  },

  // ── V14: 手动关闭会话 ──
  closeConversation(convId: number, userId: number, courseId: number) {
    return request.post(`/api/student/conversation/${convId}/close`, null, {
      params: { user_id: userId, course_id: courseId },
    })
  },

  // ── V20: 会话重命名 ──
  renameConversation(convId: number, title: string) {
    const form = new FormData()
    form.append('title', title)
    return request.post(`/api/student/conversation/${convId}/rename`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── V20: AI 回答反馈（点赞/点踩）──
  chatFeedback(options: {
    userId: number
    courseId: number
    conversationId?: number
    question: string
    answer: string
    feedback: 'up' | 'down'
  }) {
    const form = new FormData()
    form.append('user_id', String(options.userId))
    form.append('course_id', String(options.courseId))
    if (options.conversationId) form.append('conversation_id', String(options.conversationId))
    form.append('question', options.question)
    form.append('answer', options.answer)
    form.append('feedback', options.feedback)
    return request.post('/api/student/chat/feedback', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 个性化学习路径（P0）──
  generateLearningPath(
    userId: number,
    courseId: number,
    mode: string = 'auto',
    options: {
      learningGoal?: string
      dailyMinutes?: number
      maxSteps?: number
      examDate?: string
      targetScore?: number
      planDays?: number
    } = {},
  ) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_id', String(courseId))
    form.append('mode', mode)
    form.append('learning_goal', options.learningGoal || '学习课程内容')
    form.append('daily_minutes', String(options.dailyMinutes || 120))
    form.append('max_steps', String(options.maxSteps || 7))
    if (options.examDate) form.append('exam_date', options.examDate)
    if (options.targetScore) form.append('target_score', String(options.targetScore))
    if (options.planDays) form.append('plan_days', String(options.planDays))
    return request.post<LearningPathResponse>('/api/student/learning-path', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000,
    })
  },

  // ── AI 调整学习路径 ──
  adjustLearningPath(userId: number, courseId: number, instruction: string, mode: string = 'auto', currentPath: string[] = []) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('course_id', String(courseId))
    form.append('mode', mode)
    form.append('adjust_instruction', instruction)
    form.append('current_path', JSON.stringify(currentPath))
    return request.post<LearningPathResponse>('/api/student/learning-path', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 45000,
    })
  },

  ensurePathTaskQuestions(options: {
    courseId: number
    nodeId: string
    nodeName: string
    taskType: string
    count: number
  }) {
    const form = new FormData()
    form.append('course_id', String(options.courseId))
    form.append('node_id', options.nodeId)
    form.append('node_name', options.nodeName)
    form.append('task_type', options.taskType)
    form.append('count', String(options.count))
    return request.post('/api/student/learning-path/task/questions', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 45000,
    })
  },

  completeLearningTask(options: {
    userId: number
    courseId: number
    nodeId: string
    taskType: string
    totalQuestions: number
    correctCount: number
    actualMinutes: number
    pathId?: string
    mode: string
    learningGoal: string
    dailyMinutes: number
    currentPath: string[]
    examDate?: string
    targetScore?: number
    planDays?: number
  }) {
    const form = new FormData()
    form.append('user_id', String(options.userId))
    form.append('course_id', String(options.courseId))
    form.append('node_id', options.nodeId)
    form.append('task_type', options.taskType)
    form.append('total_questions', String(options.totalQuestions))
    form.append('correct_count', String(options.correctCount))
    form.append('actual_minutes', String(options.actualMinutes))
    form.append('path_id', options.pathId || '')
    form.append('mode', options.mode)
    form.append('learning_goal', options.learningGoal)
    form.append('daily_minutes', String(options.dailyMinutes))
    form.append('current_path', JSON.stringify(options.currentPath))
    if (options.examDate) form.append('exam_date', options.examDate)
    if (options.targetScore) form.append('target_score', String(options.targetScore))
    if (options.planDays) form.append('plan_days', String(options.planDays))
    return request.post<LearningTaskCompleteResponse>('/api/student/learning-path/task/complete', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 45000,
    })
  },

  getPathNodeInsight(userId: number, courseId: number, nodeId: string) {
    return request.get(`/api/student/learning-path/node-insight/${userId}/${courseId}/${encodeURIComponent(nodeId)}`)
  },

  reverseTeaching(options: {
    courseId: number
    nodeId: string
    answer?: string
    history?: Array<{ role: 'ai_student' | 'teacher'; content: string }>
  }) {
    const form = new FormData()
    form.append('course_id', String(options.courseId))
    form.append('node_id', options.nodeId)
    form.append('answer', options.answer || '')
    form.append('history', JSON.stringify(options.history || []))
    return request.post<ReverseTeachingResponse>('/api/student/learning-path/reverse-teaching', form, {
      headers: { 'Content-Type': 'multipart/form-data' }, timeout: 50000,
    })
  },

  // ── 仪表盘 ──
  getProgress(userId: number, courseId: number) {
    return request.get<ProgressStats>(`/api/student/progress/${userId}/${courseId}`)
  },

  getMemory(userId: number, courseId: number) {
    return request.get<{ memory: string }>(`/api/student/memory/${userId}/${courseId}`)
  },

  // V12.1: 使用带 id 的历史记录接口，前端点击历史项时精确对应数据库记录
  getChatHistory(userId: number, courseId: number, limit: number = 20) {
    return request.get<ChatRecord[]>(`/api/student/chat-records/${userId}/${courseId}`, {
      params: { limit },
    })
  },

  // V12.1: 按 chat_id 获取完整对话线程（含未归类自动建线程）
  getChatById(chatId: number, userId: number, courseId: number) {
    return request.get<ChatByIdResponse>(`/api/student/chat/${chatId}`, {
      params: { user_id: userId, course_id: courseId },
    })
  },

  // ── V2 新增：知识点详情 + 按话题分类 ──
  getNodeDetail(courseId: number, nodeId: string) {
    return request.get<NodeDetail>(`/api/student/node-detail/${courseId}/${nodeId}`)
  },

  getChatByTopic(userId: number, courseId: number) {
    return request.get(`/api/student/chat-by-topic/${userId}/${courseId}`)
  },

  // ── V12 新增：获取对话线程全部消息 ──
  getChatThread(userId: number, courseId: number, topicTag: string) {
    return request.get<ChatThreadResponse>('/api/student/chat-thread/' + userId + '/' + courseId, {
      params: { topic_tag: topicTag },
    })
  },

  // ── V11 新增：获取单条历史对话详情 ──
  getChatDetail(userId: number, courseId: number, question: string, createdAt: string) {
    return request.get('/api/student/chat-detail/' + userId + '/' + courseId, {
      params: { question, created_at: createdAt },
    })
  },

  // ── V10 新增：对话删除 ──
  deleteChat(userId: number, courseId: number, question: string, createdAt: string) {
    return request.delete('/api/student/chat/' + userId + '/' + courseId, {
      params: { question, created_at: createdAt },
    })
  },

  deleteChatByTopic(userId: number, courseId: number, topicTag: string) {
    return request.delete('/api/student/chat/by-topic/' + userId + '/' + courseId, {
      params: { topic_tag: topicTag },
    })
  },

  deleteAllChats(userId: number, courseId: number) {
    return request.delete('/api/student/chat/all/' + userId + '/' + courseId)
  },

  // ── 学情分析（P3 核心功能）──
  getStudentAnalytics(userId: number, courseId: number) {
    return request.get<StudentAnalytics>(`/api/analytics/student/${userId}/${courseId}`, {
      timeout: 30000,
    })
  },

  getTeacherAnalytics(courseId: number, period: string = 'semester') {
    return request.get<TeacherAnalytics>(`/api/analytics/teacher/${courseId}`, {
      params: { period },
      timeout: 30000,
    })
  },

  getTeacherTrend(courseId: number, period: string = 'week') {
    return request.get<TeacherTrendData>(`/api/analytics/teacher/trend/${courseId}`, {
      params: { period },
      timeout: 20000,
    })
  },

  getNodeAnalytics(courseId: number, nodeId: string) {
    return request.get<NodeAnalytics>(`/api/analytics/node/${courseId}/${nodeId}`, {
      timeout: 30000,
    })
  },

  // ── V3 新增：仪表盘全量数据 ──
  getDashboard(userId: number, courseId: number) {
    return request.get<StudentDashboardData>(`/api/analytics/student-dashboard/${userId}/${courseId}`, {
      timeout: 30000,
    })
  },

  // ── V4 新增：教师端学期概览 ──
  getTeacherOverview(courseId: number) {
    return request.get<ClassOverview>(`/api/analytics/teacher/overview/${courseId}`, {
      timeout: 15000,
    })
  },

  getKnowledgeMastery(courseId: number) {
    return request.get<KnowledgeMasteryData>(`/api/analytics/teacher/knowledge/${courseId}`, {
      timeout: 15000,
    })
  },

  getWeakPointsTop10(courseId: number) {
    return request.get<WeakTop10Data>(`/api/analytics/teacher/weak/${courseId}`, {
      // Neo4j + MySQL 双证据统计；后端已并发化，这里保留合理网络余量。
      timeout: 30000,
    })
  },

  getStudentList(courseId: number) {
    return request.get<StudentListData>(`/api/analytics/teacher/students/${courseId}`, {
      timeout: 30000,
    })
  },

  getStudentDetail(courseId: number, studentId: number) {
    return request.get<StudentDetailData>(`/api/analytics/teacher/student/${courseId}/${studentId}`, {
      timeout: 15000,
    })
  },

  getNodeTeachingSuggestion(courseId: number, nodeId: string) {
    return request.get<NodeTeachingSuggestion>(`/api/analytics/teacher/suggestion/${courseId}/${nodeId}`, {
      timeout: 30000,
    })
  },

  // ── V8 新增：班级教学洞察（教学提示栏 + AI教学建议）──
  getTeachingInsights(courseId: number) {
    return request.get<ClassTeachingInsights>(`/api/analytics/teacher/teaching-insights/${courseId}`, {
      timeout: 30000,
    })
  },

  // ── V17 新增：教学干预台账读写 + 决策报告导出 ──
  getTeachingLedger(courseId: number) {
    return request.get<TeachingLedger>(`/api/analytics/teacher/teaching-log/${courseId}`, { timeout: 20000 })
  },
  addTeachingLedger(courseId: number, payload: {
    node_id: string
    action_type?: string
    retest_score?: number | null
    result?: string | null
    notes?: string
  }) {
    return request.post<{ id: number }>(`/api/analytics/teacher/teaching-log/${courseId}`, payload, { timeout: 20000 })
  },
  exportDecisionReport(courseId: number, format: 'docx' | 'pptx' | 'markdown' = 'docx') {
    return request.post(`/api/analytics/teacher/export-decision-report/${courseId}`, { scope: 'all', format }, {
      responseType: 'blob',
      timeout: 180000,
    })
  },

  askTeacherAnalytics(courseId: number, question: string) {
    return request.post<TeacherAnalyticsAnswer>(`/api/analytics/teacher/ask/${courseId}`, {
      question,
    }, { timeout: 30000 })
  },

  // ── V5 做题分析 API 已删除（V6 重构：统一数据来源为 study_progress + wrong_book）──
}
