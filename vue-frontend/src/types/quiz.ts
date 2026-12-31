/** 做题模块类型定义（V2 新增） */

export type QuizType = 'choice' | 'fill_blank' | 'true_false' | 'short_answer'
export type Difficulty = 'easy' | 'medium' | 'hard'
export type QuizSource = 'ai' | 'manual' | 'import'
export type ExamStatus = 'draft' | 'published' | 'closed'

/** 题目 */
export interface Question {
  id: number
  course_id: number
  type: QuizType
  stem: string
  options?: string[]
  answer: string
  analysis?: string
  difficulty: Difficulty
  source: QuizSource
  created_by?: number
  creator_name?: string
  tags?: string[]
  created_at?: string
  updated_at?: string
}

/** 题目列表分页 */
export interface QuestionListResult {
  total: number
  page: number
  page_size: number
  items: Question[]
}

/** 试卷 */
export interface Exam {
  id: number
  course_id: number
  title: string
  total_score: number
  status: ExamStatus
  created_by: number
  created_at: string
  questions?: (Question & { score: number; order_num: number })[]
}

/** 作答记录 */
export interface Submission {
  id: number
  user_id: number
  exam_id?: number
  question_id: number
  student_answer: string
  is_correct?: boolean
  score?: number
  ai_feedback?: string
  ai_corrections?: string
  submitted_at: string
  stem?: string
  type?: QuizType
  correct_answer?: string
  options?: string[]
  analysis?: string
}

/** 错题本条目 */
export interface WrongBookItem {
  id: number
  user_id: number
  course_id: number
  question_id: number
  wrong_count: number
  last_wrong_at: string
  is_redo_correct: boolean
  stem?: string
  type?: QuizType
  options?: string[]
  answer?: string
  analysis?: string
  /** 学生在本题上最近一次有实际内容的作答（后端补全，用于卡片「你的答案」） */
  student_answer?: string
  student_answer_at?: string
  /** 关联知识点（后端按已发布图谱补全名称） */
  kp_node_ids?: string
  kp_nodes?: { id: string; name: string }[]
}

/** AI 生成题目参数 */
export interface QuizGenerateParams {
  courseId: number
  knowledgePoints: string
  questionTypes?: string
  difficulty?: string
  count?: number
  createdBy?: number
}

/** 批改结果 */
export interface GradeResult {
  submission_id?: number
  is_correct: boolean
  score: number
  feedback: string
  suggestion: string
}

/** 学情报告 */
export interface StudentAnalytics {
  total_submissions: number
  correct_count: number
  correct_rate: number
  avg_score: number
  ai_analysis: Record<string, any>
}

export interface ClassAnalytics {
  class_stats: Array<{
    user_id: number
    username: string
    total_submissions: number
    correct_count: number
    avg_score: number
    marked_nodes: number
    mastered_nodes: number
  }>
  ai_analysis: Record<string, any>
}

// ============================================================
// 学生端做题练习板块（V2.2 新增 —— 设计文档10.4节）
// ============================================================

/** 习题集列表项（含学生作答状态） */
export interface ExamListItem {
  exam_id: number
  title: string
  question_count: number
  total_score: number
  status: 'not_started' | 'in_progress' | 'completed'
  correct_rate: number
  time_limit: number | null
  created_at: string
  date_group: string
}

/** 习题集详情中的题目项 */
export interface ExamDetailQuestion {
  question_id: number
  type: QuizType
  stem: string
  options?: string[]
  difficulty: Difficulty
  score: number
  order_num: number
  student_answer?: string | null
  is_correct?: boolean | null
  score_obtained?: number
  ai_feedback?: string
  ai_corrections?: string
  correct_answer?: string
  analysis?: string
  // V2.3 新增：关联知识点（做题轨迹 / 推荐复习 / 图谱跳转）
  node_ids?: string[]
  knowledge_points?: string[]
}

/** 习题集详情 */
export interface ExamDetail {
  exam_id: number
  title: string
  total_score: number
  time_limit: number | null
  status: 'not_started' | 'in_progress' | 'completed'
  correct_rate: number
  total_questions: number
  answered_count: number
  correct_count: number
  questions: ExamDetailQuestion[]
}

/** 章节学情分析项 */
export interface ChapterAnalytics {
  chapter_id: number
  title: string
  total_questions: number
  answered: number
  correct: number
  correct_rate: number
  mastery: '未练习' | '已掌握' | '基本掌握' | '需巩固' | '薄弱'
}

/** 提交批改结果中的题目详情 */
export interface ExamSubmitDetail {
  question_id: number
  is_correct: boolean
  score: number
  feedback: string
  suggestion: string
  correct_answer: string
  analysis: string
}

/** 提交批改结果 */
export interface ExamSubmitResult {
  success: boolean
  exam_id: number
  correct_rate: number
  total: number
  correct_count: number
  details: ExamSubmitDetail[]
}

/** 重做试卷返回的题目项 */
export interface RedoQuestion {
  question_id: number
  type: QuizType
  stem: string
  options?: string[]
  difficulty: Difficulty
  score: number
  order_num: number
  // V2.3 新增：关联知识点（可选，后端未返回时缺省）
  node_ids?: string[]
  knowledge_points?: string[]
}

/** 重做试卷返回 */
export interface RedoExamResult {
  success: boolean
  exam_id: number
  title: string
  total_questions: number
  questions: RedoQuestion[]
}

// ============================================================
// 习题集模式（V9 新增 —— 教师端出题系统改造）
// ============================================================

/** 教师端习题集列表项（含答题统计概览） */
export interface TeacherExamListItem {
  exam_id: number
  title: string
  question_count: number
  total_score: number
  status: 'draft' | 'published' | 'closed'
  exam_type: 'practice' | 'exam'
  time_limit: number | null
  deadline: string | null
  allow_redo: boolean
  created_at: string
  date_group: string
  student_count: number
  avg_correct_rate: number
}

/** 教师端练习列表项（exam_type 限定为 practice） */
export interface TeacherPracticeListItem extends TeacherExamListItem {
  exam_type: 'practice'
}

/** 答题分析 - 每题统计 */
export interface ExamQuestionStat {
  question_id: number
  stem: string
  type: string
  options: string[]
  /** 正确答案（选择题为选项字母或文本，判断题为「对/错」） */
  answer?: string
  /** 解析 */
  analysis?: string
  /** 难度 easy/medium/hard */
  difficulty?: string
  /** 关联知识点（tags 首项） */
  knowledge_point?: string
  correct_rate: number
  total_attempts: number
  correct_count: number
  order_num: number
}

/** 答题分析 - 学生结果 */
export interface ExamStudentResult {
  user_id: number
  username: string
  total_answered: number
  correct_count: number
  wrong_count: number
  correct_rate: number
  details?: Array<{
    question_id: number
    student_answer: string
    is_correct: boolean
  }>
}

/** 答题分析结果 */
export interface ExamAnalytics {
  exam_id: number
  title: string
  total_questions: number
  total_students: number
  total_submissions: number
  correct_rate: number
  fully_correct_count: number
  question_stats: ExamQuestionStat[]
  student_results: ExamStudentResult[]
  wrong_students: ExamStudentResult[]
}

// ============================================================
// 错题诊断与补救（错题驱动学习闭环 —— 设计方案 7/8 节）
// ============================================================

/** 补救状态机（与后端 REMEDIATION_STATES 对齐） */
export type RemediationState =
  | 'pending'
  | 'diagnosed'
  | 'remediating'
  | 'corrected'
  | 'provisional_passed'
  | 'stable'
  | 'failed'

/** 举一反三题型：同构 / 变式 / 迁移 */
export type VariantType = 'isomorphic' | 'variant' | 'transfer'

/** 错因诊断结果 */
export interface WrongDiagnosis {
  wrong_id?: number
  question_id?: number
  error_type: string
  confidence: number
  diagnosis: string
  /** 可能缺失的前置知识点（受已发布图谱白名单约束） */
  missing_node_ids: string[]
  /** 补救包中补全的节点名称，用于跳转图谱 */
  missing_nodes?: Array<{ id: string; name: string }>
  evidence: string[]
  remediation_level: number
  /** rule = 规则层诊断，ai = 大模型诊断 */
  source: 'rule' | 'ai'
  low_confidence: boolean
  node_ids?: string[]
}

/** 分层讲解补救包 */
export interface RemediationPackage {
  id?: number
  wrong_id: number
  remediation_state: RemediationState
  remediation_state_label?: string
  cause_summary: string | null
  brief_explanation: string | null
  full_explanation: string | null
  evidence: string | null
  /** 补充讲解：举例说明 / 易混对比（设计方案 5.3 的两个入口） */
  focus_notes?: { example?: string; compare?: string } | null
  generation_basis?: Record<string, any>
  status: string
}

/** 补救练习题目（学生侧不含答案与解析） */
export interface RemediationQuestionItem {
  question_id: number
  variant_type: VariantType
  variant_label: string
  order_num: number
  type?: QuizType
  stem?: string
  options?: string[]
  difficulty?: Difficulty
}

/** 补救结果判定 */
export interface RemediationEvaluation {
  wrong_id: number
  total: number
  correct: number
  correct_rate: number
  streak: number
  min_questions: number
  threshold: number
  passed: boolean
  weak_types: Array<{ type: string; correct_rate: number }>
  answered_question_ids: number[]
}

/** 间隔复测调度视图（设计方案 6.2/7.1，后端 get_retest_state） */
export interface RemediationRetest {
  active: boolean
  /** waiting = 未到期；ready = 已到期可开始；started = 复测进行中 */
  state?: 'waiting' | 'ready' | 'started'
  due_at?: string | null
  round?: number
  min_questions?: number
  /** 复测通过线（0-1，设计方案 7.2 取 80%） */
  pass_rate?: number
}

/** 提交间隔复测作答的返回 */
export interface RetestSubmitResult {
  success: boolean
  wrong_id: number
  question_id: number
  variant_type: VariantType
  grade: {
    is_correct: boolean
    score: number
    feedback: string
    suggestion?: string
    degraded?: boolean
  }
  retest: {
    total: number
    correct: number
    /** 本轮正确率（0-1）与通过线（0-1，设计方案 7.2 取 80%） */
    correct_rate: number
    pass_rate: number
    min_questions: number
    finished: boolean
    passed: boolean
  }
  remediation_state: RemediationState
  remediation_state_label: string
  evaluation: RemediationEvaluation
}

/** 补救包全量视图 */
export interface RemediationBundle {
  success?: boolean
  /** 是否已生成过补救包 */
  generated: boolean
  /** 间隔复测调度（临时通过后 24h 开放） */
  retest?: RemediationRetest
  wrong: {
    wrong_id: number
    question_id: number
    type?: QuizType
    stem?: string
    options?: string[]
    answer?: string
    analysis?: string
    wrong_count: number
    last_wrong_at?: string
    is_redo_correct: boolean
    node_ids: string[]
    /** 该生在这题上最近一次有实际内容的作答 */
    student_answer?: string
    student_answer_at?: string
  }
  diagnosis: WrongDiagnosis | null
  package: RemediationPackage | null
  questions: RemediationQuestionItem[]
  evaluation: RemediationEvaluation
  remediation_state: RemediationState
  remediation_state_label: string
  /** 按错因类型推导的反向教学目标 */
  reverse_teaching_goal: string
}

/** 提交补救作答的返回 */
export interface RemediationSubmitResult {
  success: boolean
  wrong_id: number
  question_id: number
  variant_type: VariantType
  grade: {
    is_correct: boolean
    score: number
    feedback: string
    suggestion?: string
    degraded?: boolean
  }
  evaluation: RemediationEvaluation
  remediation_state: RemediationState
  remediation_state_label: string
}

/** 学生补救总览 */
export interface RemediationOverview {
  user_id: number
  course_id: number
  total_wrong: number
  week_new_wrong: number
  repeat_node_count: number
  repeat_nodes: Array<{ node_id: string; node_name: string; wrong_count: number }>
  corrected_unconsolidated: number
  consolidated_count: number
  consolidation_rate: number
  /** 已生成过补救包的错题数（设计方案 6.3 新增，只增不改） */
  remediation_total?: number
  /** 其中已达标（临时通过 + 稳定掌握）的数量 */
  remediation_passed?: number
  /** 补救完成率 = remediation_passed / remediation_total */
  remediation_completion_rate?: number
  /** 已出结果的复测轮次数（stable + failed） */
  retest_finished?: number
  retest_passed?: number
  retest_failed?: number
  /** 间隔复测通过率 = retest_passed / retest_finished */
  retest_pass_rate?: number
  error_type_distribution: Array<{ error_type: string; cnt: number }>
  priority_items: Array<{
    wrong_id: number
    question_id: number
    stem: string
    type?: QuizType
    wrong_count: number
    node_id?: string
    node_name?: string
    error_type?: string
    confidence?: number
    diagnosis?: string
    actions: Array<{ key: string; label: string }>
  }>
}

/** 发布习题集参数 */
export interface PublishQuizSetParams {
  course_id: number
  title: string
  teacher_id: number
  questions: Array<{
    type: string
    stem: string
    answer: string
    options?: string[]
    analysis?: string
    score?: number
    difficulty?: string
    node_ids?: string[]
  }>
  time_limit?: number | null
  total_score?: number
  exam_type?: 'practice' | 'exam'
  deadline?: string | null
  allow_redo?: number
  redo_limit?: number | null
}



