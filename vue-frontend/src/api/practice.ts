// 练习板块 API（真实后端接口，无 mock）
import request from './index'
import type {
  TeacherPracticeListItem,
  ExamAnalytics,
  PublishQuizSetParams,
} from '@/types/quiz'

export interface PracticeListParams {
  courseId: number
  examType?: 'practice' | 'all'
}

export interface AiGenerateParams {
  courseId: number
  knowledgePoints: string
  questionTypes?: string
  difficulty?: string
  count?: number
}

export interface RuleRandomParams {
  courseId: number
  nodeIds?: string[]
  count?: number
  difficulty?: string
}

export interface PracticePublishPayload extends PublishQuizSetParams {
  exam_type: 'practice'
  deadline?: string | null
  allow_redo?: number
  redo_limit?: number | null
}

export const practiceApi = {
  // 练习列表（examType='practice' 仅练习；'all' 全部）
  list(params: PracticeListParams) {
    const examType = params.examType === 'all' ? undefined : 'practice'
    return request.get<{ success: boolean; exams: TeacherPracticeListItem[]; count: number }>(
      `/api/quiz/teacher/exams/${params.courseId}`,
      { params: examType ? { exam_type: examType } : {}, timeout: 15000 },
    )
  },

  // 练习分析（班级正确率 / 每题 / 错题学生）
  analytics(examId: number) {
    return request.get<{ success: boolean } & ExamAnalytics>(
      `/api/quiz/exam/analytics/${examId}`,
      { timeout: 15000 },
    )
  },

  // AI 自动出题（真实 Dify 出题工作流）
  aiGenerate(params: AiGenerateParams) {
    const form = new FormData()
    form.append('course_id', String(params.courseId))
    form.append('knowledge_points', params.knowledgePoints)
    form.append('question_types', params.questionTypes || 'choice')
    form.append('difficulty', params.difficulty || 'mixed')
    form.append('count', String(params.count || 5))
    return request.post<{ success: boolean; questions: any[] }>(
      '/api/quiz/generate',
      form,
      { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 },
    )
  },

  // 规则随机组卷（从题库随机抽题）
  ruleRandom(params: RuleRandomParams) {
    const q: Record<string, any> = { course_id: params.courseId, page: 1, page_size: params.count || 20 }
    if (params.nodeIds && params.nodeIds.length) q.node_ids = params.nodeIds
    if (params.difficulty) q.difficulty = params.difficulty
    return request.get<{ success: boolean; items: any[]; total: number }>(
      `/api/quiz/list/${params.courseId}`,
      { params: q, timeout: 15000 },
    )
  },

  // 发布练习（exam_type='practice'）
  publish(payload: PracticePublishPayload) {
    const cid = Number(payload.course_id)
    if (!Number.isFinite(cid) || cid <= 0) {
      return Promise.reject(new Error('课程ID无效，请重新进入练习页'))
    }
    const tid = Number(payload.teacher_id)
    if (!Number.isFinite(tid) || tid <= 0) {
      return Promise.reject(new Error('教师ID无效'))
    }
    const tl = payload.time_limit == null ? null : Number(payload.time_limit)
    if (tl != null && !Number.isFinite(tl)) {
      return Promise.reject(new Error('时间限制必须为整数（分钟）'))
    }
    const ts = Number(payload.total_score)
    if (!Number.isFinite(ts) || ts <= 0) {
      return Promise.reject(new Error('总分必须为正整数'))
    }
    const ar = payload.allow_redo == null ? 1 : Number(payload.allow_redo)
    if (!Number.isFinite(ar)) {
      return Promise.reject(new Error('是否重读必须为 0/1'))
    }
    const rl = payload.redo_limit == null ? null : Number(payload.redo_limit)
    if (rl != null && !Number.isFinite(rl)) {
      return Promise.reject(new Error('重做次数必须为整数'))
    }
    const form = new FormData()
    form.append('course_id', String(cid))
    form.append('title', payload.title == null ? '' : String(payload.title))
    form.append('teacher_id', String(tid))
    form.append('questions_json', JSON.stringify(payload.questions))
    if (tl != null) form.append('time_limit', String(tl))
    form.append('total_score', String(ts))
    form.append('exam_type', 'practice')
    if (payload.deadline) form.append('deadline', payload.deadline)
    form.append('allow_redo', String(ar))
    if (rl != null) form.append('redo_limit', String(rl))
    return request.post('/api/quiz/exam/publish', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,
    })
  },

  // 删除练习
  remove(examId: number) {
    return request.delete(`/api/quiz/exam/${examId}`, { timeout: 15000 })
  },

  // 知识图谱节点（用于练习"可选知识点"）
  knowledgeNodes(courseId: number) {
    return request.get<{ nodes: any[]; edges: any[] }>(
      `/api/teacher/graph/${courseId}`,
      { timeout: 15000 },
    )
  },
}
