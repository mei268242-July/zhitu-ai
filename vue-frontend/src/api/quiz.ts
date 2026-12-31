/**
 * 做题模块 API（V2 新增）
 */
import request from './index'
import type {
  Question, QuestionListResult, Exam, Submission,
  WrongBookItem, GradeResult, StudentAnalytics, ClassAnalytics,
  ExamListItem, ExamDetail, ChapterAnalytics, ExamSubmitResult, RedoExamResult,
  TeacherExamListItem, ExamAnalytics, PublishQuizSetParams,
  RemediationBundle, RemediationSubmitResult, RemediationOverview,
  RemediationRetest, RetestSubmitResult,
} from '@/types/quiz'
import type { NodeWrongState } from '@/types/graph'

export const quizApi = {
  // ── 题库管理 ──
  generateQuestions(params: {
    courseId: number; knowledgePoints: string;
    questionTypes?: string; difficulty?: string;
    count?: number; createdBy?: number; chapterId?: number;
  }) {
    const form = new FormData()
    form.append('course_id', String(params.courseId))
    form.append('knowledge_points', params.knowledgePoints)
    form.append('question_types', params.questionTypes || 'choice')
    form.append('difficulty', params.difficulty || 'mixed')
    form.append('count', String(params.count || 5))
    if (params.createdBy) form.append('created_by', String(params.createdBy))
    if (params.chapterId) form.append('chapter_id', String(params.chapterId))
    return request.post('/api/quiz/generate', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,
    })
  },

  createQuestion(params: {
    courseId: number; type: string; stem: string;
    answer: string; options?: string[]; analysis?: string;
    difficulty?: string; nodeIds?: string[]; createdBy?: number;
  }) {
    const form = new FormData()
    form.append('course_id', String(params.courseId))
    form.append('type', params.type)
    form.append('stem', params.stem)
    form.append('answer', params.answer)
    form.append('options_json', JSON.stringify(params.options || []))
    form.append('analysis', params.analysis || '')
    form.append('difficulty', params.difficulty || 'medium')
    form.append('node_ids_json', JSON.stringify(params.nodeIds || []))
    if (params.createdBy) form.append('created_by', String(params.createdBy))
    return request.post('/api/quiz/create', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  updateQuestion(qid: number, params: Record<string, any>) {
    const form = new FormData()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null) {
        form.append(k, typeof v === 'string' ? v : JSON.stringify(v))
      }
    })
    return request.put(`/api/quiz/${qid}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteQuestion(qid: number) {
    return request.delete(`/api/quiz/${qid}`)
  },

  /** 批量删除题目（并发调单个 DELETE） */
  async batchDeleteQuestions(qids: number[]) {
    const results = await Promise.allSettled(
      qids.map(qid => request.delete(`/api/quiz/${qid}`))
    )
    return {
      success: results.filter(r => r.status === 'fulfilled').length,
      failed: results.filter(r => r.status === 'rejected').length,
    }
  },

  listQuestions(courseId: number, params: Record<string, any> = {}) {
    return request.get<QuestionListResult>(`/api/quiz/list/${courseId}`, { params })
  },

  importQuestions(questions: any[]) {
    const form = new FormData()
    form.append('questions_json', JSON.stringify(questions))
    return request.post('/api/quiz/import', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 试卷管理 ──
  createExam(params: {
    courseId: number; title: string; description?: string; totalScore?: number;
    createdBy?: number; questions?: Array<{ question_id: number; score: number; order_num: number }>;
  }) {
    const cid = Number(params.courseId)
    if (!Number.isFinite(cid) || cid <= 0) {
      return Promise.reject(new Error('课程ID无效'))
    }
    if (!params.title || !params.title.trim()) {
      return Promise.reject(new Error('请填写试卷标题'))
    }
    const validQs = (params.questions || []).filter(
      (q) => q && Number.isFinite(Number(q.question_id)) && Number(q.question_id) > 0,
    )
    if ((params.questions || []).length > 0 && validQs.length === 0) {
      return Promise.reject(new Error('草稿篮中的题目缺少有效ID，无法发布，请重新生成题目'))
    }
    const form = new FormData()
    form.append('course_id', String(cid))
    form.append('title', params.title)
    form.append('description', params.description || '')
    form.append('total_score', String(params.totalScore || 100))
    if (params.createdBy) form.append('created_by', String(params.createdBy))
    form.append('questions_json', JSON.stringify(validQs))
    return request.post('/api/quiz/exam/create', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getExam(examId: number) {
    return request.get<Exam>(`/api/quiz/exam/${examId}`)
  },

  listExams(courseId: number, examType?: 'exam' | 'practice') {
    const url = examType
      ? `/api/quiz/exam/list/${courseId}?exam_type=${examType}`
      : `/api/quiz/exam/list/${courseId}`
    return request.get<{ success: boolean; exams: Exam[]; count: number }>(url)
  },

  publishExam(examId: number) {
    return request.put(`/api/quiz/exam/${examId}/publish`)
  },

  closeExam(examId: number) {
    return request.put(`/api/quiz/exam/${examId}/close`)
  },

  deleteExam(examId: number) {
    return request.delete(`/api/quiz/exam/${examId}`)
  },

  // ── 作答与批改 ──
  submitAnswer(params: {
    userId: number; questionId: number;
    studentAnswer: string; courseId?: number; examId?: number;
  }) {
    const form = new FormData()
    form.append('user_id', String(params.userId))
    form.append('question_id', String(params.questionId))
    form.append('student_answer', params.studentAnswer)
    if (params.courseId) form.append('course_id', String(params.courseId))
    if (params.examId) form.append('exam_id', String(params.examId))
    return request.post<GradeResult>('/api/quiz/submission/submit', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000,
    })
  },

  getSubmission(sid: number) {
    return request.get<Submission>(`/api/quiz/submission/${sid}`)
  },

  listUserSubmissions(userId: number, courseId: number) {
    return request.get<Submission[]>(`/api/quiz/submission/user/${userId}/${courseId}`)
  },

  listExamSubmissions(examId: number) {
    return request.get<Submission[]>(`/api/quiz/submission/exam/${examId}`)
  },

  // ── 错题本 ──
  getWrongBook(userId: number, courseId: number, nodeId?: string) {
    return request.get<WrongBookItem[]>(`/api/quiz/wrong-book/${userId}/${courseId}`, {
      params: nodeId ? { node_id: nodeId } : {},
    })
  },

  redoWrongQuestion(wrongId: number, userId: number, studentAnswer: string) {
    const form = new FormData()
    form.append('user_id', String(userId))
    form.append('student_answer', studentAnswer)
    return request.post<GradeResult>(`/api/quiz/wrong-book/redo/${wrongId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000,
    })
  },

  // ── 学生端做题练习板块（V2.2 新增）──

  getExamListWithStatus(courseId: number, studentId: number) {
    return request.get<{ success: boolean; exams: ExamListItem[]; count: number }>(
      `/api/quiz/exam/list/${courseId}`,
      { params: { student_id: studentId } }
    )
  },

  getExamDetailWithStatus(examId: number, studentId: number) {
    return request.get<ExamDetail>(
      `/api/quiz/exam/detail/${examId}`,
      { params: { student_id: studentId } }
    )
  },

  submitExam(examId: number, studentId: number, answers: Record<string, string>) {
    const form = new FormData()
    form.append('exam_id', String(examId))
    form.append('student_id', String(studentId))
    form.append('answers_json', JSON.stringify(answers))
    return request.post<ExamSubmitResult>('/api/quiz/exam/submit', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    })
  },

  redoExam(examId: number, studentId: number) {
    const form = new FormData()
    form.append('student_id', String(studentId))
    return request.post<RedoExamResult>(`/api/quiz/exam/redo/${examId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getChapterAnalytics(courseId: number, studentId: number) {
    return request.get<{ success: boolean; chapters: ChapterAnalytics[]; count: number }>(
      `/api/quiz/chapter-analytics/${courseId}`,
      { params: { student_id: studentId } }
    )
  },

  // ── 习题集模式（V9 新增）──

  /** 发布习题集（AI出题或手动出题后保存为试卷） */
  publishQuizSet(params: PublishQuizSetParams) {
    const cid = Number(params.course_id)
    if (!Number.isFinite(cid) || cid <= 0) {
      return Promise.reject(new Error('课程ID无效，请重新进入考试页'))
    }
    const tid = Number(params.teacher_id)
    if (!Number.isFinite(tid)) {
      return Promise.reject(new Error('教师ID无效'))
    }
    const tl = params.time_limit == null ? null : Number(params.time_limit)
    if (tl != null && !Number.isFinite(tl)) {
      return Promise.reject(new Error('时间限制必须为整数（分钟）'))
    }
    const ts = Number(params.total_score)
    if (!Number.isFinite(ts) || ts <= 0) {
      return Promise.reject(new Error('总分必须为正整数'))
    }
    const form = new FormData()
    form.append('course_id', String(cid))
    form.append('title', params.title)
    form.append('teacher_id', String(tid))
    form.append('questions_json', JSON.stringify(params.questions))
    if (tl != null) form.append('time_limit', String(tl))
    form.append('total_score', String(ts))
    return request.post('/api/quiz/exam/publish', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,
    })
  },

  /** 获取习题集答题情况分析（教师端） */
  getExamAnalytics(examId: number) {
    return request.get<{ success: boolean } & ExamAnalytics>(
      `/api/quiz/exam/analytics/${examId}`,
      { timeout: 15000 }
    )
  },

  /** 获取教师端习题集列表（含答题统计概览） */
  getTeacherExamList(courseId: number) {
    return request.get<{ success: boolean; exams: TeacherExamListItem[]; count: number }>(
      `/api/quiz/teacher/exams/${courseId}`,
      { timeout: 15000 }
    )
  },
}

/**
 * 错题诊断与补救 API（错题驱动学习闭环）。
 *
 * 全部为独立接口，不复用也不改动既有错题本接口的返回结构。
 */
export const remediationApi = {
  /** 读取补救包（错因诊断 + 分层讲解 + 举一反三 + 作答统计），不触发生成 */
  getBundle(wrongId: number) {
    return request.get<RemediationBundle>(`/api/quiz/wrong-book/${wrongId}/remediation`, {
      timeout: 20000,
    })
  },

  /**
   * 生成补救包：错因诊断 → 分层讲解 → 3 道举一反三题。
   * focus 传 `example` / `compare` 时只补生成「举例说明」/「易混对比」补充讲解
   * （设计方案 5.3 的两个入口），不重算诊断与讲解。
   */
  generate(wrongId: number, force = false, focus = '') {
    const form = new FormData()
    form.append('force', String(force))
    if (focus) form.append('focus', focus)
    return request.post<RemediationBundle>(
      `/api/quiz/wrong-book/${wrongId}/remediation/generate`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000,
      },
    )
  },

  /** 提交一道举一反三练习 */
  submit(wrongId: number, questionId: number, studentAnswer: string) {
    const form = new FormData()
    form.append('question_id', String(questionId))
    form.append('student_answer', studentAnswer)
    return request.post<RemediationSubmitResult>(
      `/api/quiz/wrong-book/${wrongId}/remediation/submit`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 60000,
      },
    )
  },

  /** 错题级 AI 反向教学（返回 reverse_teaching_goal 供入口提示） */
  /** 开始间隔复测（需临时通过且已到期，设计方案 6.2/7.1） */
  startRetest(wrongId: number) {
    const form = new FormData()
    form.append('action', 'start')
    return request.post<{ success: boolean; retest: RemediationRetest }>(
      `/api/quiz/wrong-book/${wrongId}/retest`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 20000,
      },
    )
  },

  /** 提交一道间隔复测作答：全对记为稳定掌握，任何错误回流为待重新补救 */
  submitRetest(wrongId: number, questionId: number, studentAnswer: string) {
    const form = new FormData()
    form.append('action', 'submit')
    form.append('question_id', String(questionId))
    form.append('student_answer', studentAnswer)
    return request.post<RetestSubmitResult>(
      `/api/quiz/wrong-book/${wrongId}/retest`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 60000,
      },
    )
  },

  reverseTeaching(wrongId: number, answer = '', history: unknown[] = []) {
    const form = new FormData()
    form.append('answer', answer)
    form.append('history', JSON.stringify(history))
    return request.post(`/api/quiz/wrong-book/${wrongId}/reverse-teaching`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,
    })
  },

  /** 学生补救总览（错题规模 / 重复错误知识点 / 错因分布 / 今日优先处理） */
  getOverview(courseId: number, userId?: number) {
    return request.get<RemediationOverview>(`/api/student/remediation/overview/${courseId}`, {
      params: userId ? { user_id: userId } : {},
      timeout: 20000,
    })
  },

  /** 图谱节点错题角标状态：{node_id: 个人错题状态}，只读叠加，不改公共节点数据 */
  getNodeStates(courseId: number, userId?: number) {
    return request.get<{ success: boolean; states: Record<string, NodeWrongState>; count: number }>(
      `/api/student/remediation/node-states/${courseId}`,
      {
        params: userId ? { user_id: userId } : {},
        timeout: 20000,
      },
    )
  },
}

export const analyticsApi = {
  getStudentReport(userId: number, courseId: number) {
    return request.get<StudentAnalytics>(`/api/analytics/student/${userId}/${courseId}`)
  },

  getTeacherAnalytics(courseId: number) {
    return request.get<ClassAnalytics>(`/api/analytics/teacher/${courseId}`)
  },

  getNodeAnalytics(courseId: number, nodeId: string) {
    return request.get(`/api/analytics/node/${courseId}/${nodeId}`)
  },
}

