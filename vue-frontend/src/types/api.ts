/** 统一 API 响应包装 */
export interface ApiResponse<T = any> {
  success: boolean
  data?: T
  message?: string
}

/** 上传文件响应 */
export interface UploadResponse {
  success: boolean
  courseId: number
  filename: string
  nodeCount: number
  relationCount: number
  node_count?: number
  relation_count?: number
  totalTimeSeconds: number
  timeline: Record<string, string>
  quality_report?: {
    score: number
    relation_type_count: number
    citation_rate: number
    relation_evidence_rate?: number
    curated_relation_rate?: number
    curated_relation_count?: number
    component_count?: number
  }
  needs_review?: boolean
  review_required?: boolean
  review_recommended?: boolean
  review_reasons?: string[]
  graphData?: {
    nodes: Array<{ id: string; label: string; type: string }>
    edges: Array<{ source: string; target: string; relation: string }>
  }
  graph_data?: {
    nodes: Array<{
      id: string
      label: string
      type: string
      [key: string]: any
    }>
    edges: Array<{
      source: string
      target: string
      relation: string
      [key: string]: any
    }>
  }
}

/** 学习路径响应 */
export interface LearningPathStep {
  stepId: string
  nodeId: string
  nodeName: string
  taskType: 'diagnostic' | 'review' | 'deliberate_practice' | 'concept_learning'
    | 'remediation'
    | 'remediation_concept' | 'remediation_practice' | 'remediation_reverse' | 'remediation_retest'
  estimatedMinutes: number
  score: number
  recommendationScore?: number
  reason: string
  /** 命中错题补救条件时才有的触发信息（设计方案 6.2） */
  remediationTrigger?: {
    code: 'repeat_wrong' | 'prereq_gap' | 'variant_low_rate' | 'mastered_regressed' | 'review_due'
    label: string
    wrongCount: number
    streak: number
    reason: string
  } | null
  /** 细分补救任务的专属页面入口（作答仍在 PathTask 完成，这里只是直达入口） */
  auxiliaryAction?: { type: string; label: string; routeName: string } | null
  /** 补救链条：同一知识点展开的多个有序步骤共享 chainId，chainIndex 从 1 开始 */
  chainId?: string | null
  chainIndex?: number | null
  chainTotal?: number | null
  /** 该步骤在补救链条中的名称（概念补救 / 相似题练习 / 反向教学 / 复测巩固） */
  chainLabel?: string | null
  /** 是否为触发条件对应的主攻阶段 */
  chainFocus?: boolean
  scoreBreakdown?: Array<{
    key: string
    label: string
    rawValue: number
    weight: number
    contribution: number
    direction: 'positive' | 'negative'
  }>
  evidence: {
    mastery: number
    systemMastery?: number
    selfMastery?: number
    confidence: number
    correctRate: number | null
    wrongCount: number
    examScope: boolean
  }
  completionRule: {
    minQuestions: number
    correctRate: number
    withoutHint: boolean
  }
  dependencies?: Array<{
    nodeId: string
    nodeName: string
    status: string
    mastery: number
    satisfied: boolean
    inCurrentPath: boolean
  }>
  unlocks?: Array<{
    nodeId: string
    nodeName: string
    isGoal: boolean
    inCurrentPath: boolean
  }>
  branch?: {
    conditionLabel: string
    pass: { label: string; nextNodeId: string | null; nextNodeName: string }
    fail: {
      label: string
      taskType: string
      taskName: string
      estimatedMinutes: number
      thenReturnTo: string
    }
  }
  destination?: {
    type: 'path_task' | 'wrong_book' | 'knowledge_detail' | 'exam_center'
    label: string
    routeName: string
  }
  intervention?: { level: number; label: string; actions: string[] }
  subKnowledge?: Array<{
    nodeId: string
    nodeName: string
    description: string
    mastery: number
  }>
  learningItems?: Array<{
    type: 'concept' | 'example' | 'practice' | 'reverse' | 'retest'
    title: string
    detail: string
    minutes: number
  }>
}

export interface LearningTaskCompleteResponse {
  eventId: string
  passed: boolean
  correctRate: number
  decision: 'continue' | 'remediate'
  message: string
  pathChanges: {
    added: string[]; removed: string[]
    addedNames?: string[]; removedNames?: string[]
    before?: Array<{ nodeId: string; nodeName: string }>
    after?: Array<{ nodeId: string; nodeName: string }>
    reason?: string
  }
  masteryStage?: 'learning' | 'provisional' | 'stable'
  interventionLevel?: number
  replanned: LearningPathResponse
}

export interface LearningPathResponse {
  pathId?: string
  mode: string
  learningGoal?: string
  learningPath: string[]
  steps: LearningPathStep[]
  reasons: Record<string, string>
  estimatedMinutes: Record<string, number>
  highlightNodes: string[]
  summary: string
  confidence: number
  totalEstimatedMinutes: number
  warnings: string[]
  /** 教师尚未发布图谱时为 false，message 为提示文案 */
  published?: boolean
  message?: string
  changes: string[]
  algorithmDetails?: {
    masteryFormula?: string
    targetMastery?: number
    examUrgency?: number
    constraint?: string
    strategy?: string
    adaptiveSignals?: Record<string, number>
  }
  profileSummary: {
    knownNodes?: number
    weakNodes?: number
    unknownNodes?: number
    evidenceCoverage?: number
  }
  decisionMap?: {
    mainEdges: Array<{ source: string; target: string; type: string }>
    dependencyEdges: Array<{
      source: string
      target: string
      type: string
      sourceName: string
      targetName: string
      inCurrentPath: boolean
    }>
    branchCount: number
    goalNodeIds: string[]
  }
  studySchedule?: Array<{
    day: number
    estimatedMinutes: number
    steps: Array<{ nodeId: string; nodeName: string; taskType: string; estimatedMinutes: number }>
  }>
  examContext?: { examDate?: string; targetScore?: number; planDays?: number; dailyMinutes?: number }
  validation?: {
    passed: boolean
    checks: { nodesExist: boolean; noDuplicates: boolean; prerequisitesValid: boolean; withinBudget: boolean }
    issues: string[]
  }
  intentInterpretation?: {
    source: 'algorithm' | 'rules'
    explanation: string
    validated: boolean
  }
  comparison?: {
    changed: boolean
    before: Array<{ nodeId: string; nodeName: string }>
    after: Array<{ nodeId: string; nodeName: string }>
    beforeMinutes: number
    afterMinutes: number
    added: Array<{ nodeId: string; nodeName: string }>
    removed: Array<{ nodeId: string; nodeName: string }>
    moved: Array<{ nodeId: string; nodeName: string }>
    explanation: string
  }
}

export interface ReverseTeachingNode {
  nodeId: string
  nodeName: string
  relation: string
}

export interface ReverseTeachingResponse {
  message: string
  stage: 'explain' | 'follow_up' | 'apply' | 'complete'
  score: number | null
  feedback: string
  mastered: boolean
  weakNode: ReverseTeachingNode | null
  relatedNodes: ReverseTeachingNode[]
}

/** 学习进度统计 */
export interface ProgressStats {
  totalMarked: number
  totalMastered: number
  totalLearning: number
  totalWeak: number
  masteryRate: number
}

/** 学生标记参数 */
export interface MarkParams {
  userId: number
  courseId: number
  nodeId: string
  status: 'mastered' | 'learning' | 'unfamiliar'
  examScope: boolean
}

// ── 学情分析类型（P3）──

/** 学生个人学情报告（对齐后端 analytics_service.get_student_report 返回格式） */
export interface StudentAnalytics {
  mastery_level: number
  weak_points: Array<{ node: string; correct_rate: number }>
  strengths: Array<{ node: string; correct_rate: number }>
  study_advice: string
  summary: string
  raw_stats: {
    total_submissions: number
    correct_count: number
    avg_score: number
  }
  _fallback?: boolean
  ai_error?: string | null
}

/** 教师班级学情分析（对齐后端 analytics_service.get_teacher_analytics 返回格式） */
export interface TeacherAnalytics {
  class_mastery: number
  weak_topics: string[]
  student_ranking: Array<{
    user_id: number
    username: string
    mastery: number
    total_submissions: number
    mastered_nodes: number
    marked_nodes: number
  }>
  teaching_suggestion: string
  raw_class_stats: any[]
  _fallback?: boolean
  ai_error?: string | null
  period?: string
  period_label?: string
}

export interface TeacherTrendData {
  period: string
  trend: Array<{
    period: string
    correct_rate: number
    total: number
  }>
  data_sufficient: boolean
}

/** 知识点掌握列表项（V6 重构：数据来源 study_progress + wrong_book） */
export interface KnowledgePointItem {
  id: string
  label: string
  type: string
  /** 综合掌握率 0-100（V15: 双维度加权融合 = 图谱得分×0.5 + 做题正确率×0.5） */
  mastery: number
  /** 综合掌握率（别名） */
  mastery_score?: number
  /** 图谱标记得分 0/50/100 */
  mark_score?: number
  /** 做题正确率 0-100 */
  correct_rate?: number
  /** 做题总数 */
  sub_total?: number
  /** 正确题数 */
  sub_correct?: number
  /** 是否在考试范围 */
  exam: boolean | null
  description?: string
  /** 错题数量（wrong_book 按知识点聚合） */
  wrong_count?: number
}

/** 知识点学情分析（对齐后端 analytics_service.get_node_analytics 返回格式） */
export interface NodeAnalytics {
  node_id: string
  key_issues: string[]
  suggested_methods: string[]
  suggested_materials: string[]
  _fallback?: boolean
  ai_error?: string | null
}

// ── 学习路径类型（P3）──

/** 知识点关联关系（对齐后端 neo4j_client.get_node_detail 返回的 relations 字段） */
export interface NodeRelation {
  relation: string
  related_id: string
  related_name: string
}

/** 知识点详情（对齐后端 neo4j_client.get_node_detail 返回格式） */
export interface NodeDetail {
  id: string
  name: string
  type: string
  description: string
  chapter_id: string
  relations: NodeRelation[]
}

/** 路径统计概览 */
export interface PathStats {
  totalNodes: number
  masteredCount: number
  completionRate: number
  estimatedRemaining: number
  currentNode: string | null
}

/* ── 以下类型由合并 merged_project 时补回：merged 删除了这些定义，但
   student.ts / DashboardPage.vue / AnalyticsPage.vue 仍在引用，故补回以保证类型自洽 ── */

/** 仪表盘统计概览（V7 增强：含错题分析区域数据） */
export interface DashboardStats {
  total_knowledge_points: number
  mastered_count: number
  learning_count: number
  unfamiliar_count: number
  mastery_rate: number
  /** 错题总数（wrong_book 表，未重做正确的） */
  wrong_total: number
  /** 学习天数（从第一次标记到现在） */
  study_days: number
  // ── 错题分析区域新增 ──
  /** 待复习知识点数（有错题的知识点去重计数） */
  wrong_review_kp_count: number
  /** 高频错题知识点（错误次数最多的） */
  wrong_top_node: WrongTopNodeItem | null
  /** 错题掌握率（已掌握知识点中曾错过的比例） */
  wrong_mastery_rate: number
  weak_points_total: number
  untouched_count: number
}

/** 章节掌握度（V3 新增，雷达图用） */
export interface ChapterMasteryItem {
  id: number
  title: string
  mastery_rate: number
  total_nodes: number
  mastered_nodes: number
  learning_nodes: number
  unfamiliar_nodes: number
}

/** 薄弱知识点（V6 重构：基于 study_progress + wrong_book） */
export interface WeakPointItem {
  id: string
  label: string
  wrong_count: number
  /** 掌握状态：mastered/learning/unfamiliar */
  status: string
  mastery_rate: number
  /** 该知识点做题正确率（用于仪表盘"薄弱 TOP5"展示，替代掌握状态文案） */
  correct_rate?: number | null
}

/** 高频错题知识点项 */
export interface WrongTopNodeItem {
  node_id: string
  label: string
  wrong_count: number
}

/** 错题知识点分布项（柱状图数据） */
export interface WrongDistributionItem {
  node_id: string
  label: string
  wrong_count: number
}

/** 错题趋势项（折线图数据） */
export interface WrongTrendItem {
  date: string
  count: number
}

/** 近次练习趋势项（按练习场次/日聚合的正确率，替代周趋势） */
export interface PracticeSessionItem {
  /** exam_id 或 日期字符串 */
  session: string
  /** 展示用文案，如 "练习场次#3" 或 "2026-08-10" */
  label: string
  correct_rate: number
  total: number
}

/** 班级对标基线（个人 vs 班级） */
export interface ClassBaseline {
  /** 全班整体平均掌握率 */
  mastery_rate: number
  /** 全班做题正确率 */
  correct_rate: number
  /** 各章节班级平均掌握率 */
  chapter_mastery: { title: string; mastery_rate: number; total_nodes: number }[]
  /** 个人在班级中的掌握率排名（1 为最好） */
  class_rank?: number | null
  /** 参与排名的学生数 */
  class_size?: number
  /** 个人整体掌握率（0-100） */
  my_mastery_rate?: number | null
}

/** 学生仪表盘完整数据（V7 增强：含错题分析区域数据） */
export interface StudentDashboardData {
  stats: DashboardStats
  chapters: ChapterMasteryItem[]
  knowledge_points: KnowledgePointItem[]
  weak_points_top5: WeakPointItem[]
  /** 全部薄弱知识点（与 TOP5 同口径，供「展开全部薄弱点」使用） */
  weak_points_all?: WeakPointItem[]
  ai_advice: string
  // ── 错题分析区域新增 ──
  /** 错题知识点分布（柱状图） */
  wrong_distribution: WrongDistributionItem[]
  /** 错题趋势（折线图） */
  wrong_trend: WrongTrendItem[]
  weekly_trend: WeeklyTrendItem[]
  /** 近次练习正确率趋势（按练习场次/日聚合） */
  recent_sessions?: PracticeSessionItem[]
  /** 班级对标基线（个人 vs 班级） */
  class_baseline?: ClassBaseline
  /** 个人整体做题正确率（与班级对标使用） */
  correct_rate?: number
  data_sufficient: boolean
}

/** 班级概览 — 顶部信息栏 */
export interface ClassOverview {
  course_name: string
  total_students: number
  avg_mastery_rate: number
  total_submissions: number
  weak_kp_count: number
  evidence_students?: number
  data_coverage_rate?: number
  generated_at?: string
  metric_note?: string
  data_sufficient?: boolean
}

/** 单个知识点全班掌握率 */
export interface KnowledgeMasteryItem {
  node_id: string
  label: string
  mastery_rate: number
  chapter_id: string
  chapter_title: string
  total_students: number
  mastered_count: number
  question_count: number
  question_correct_rate: number
}

/** 全班知识点掌握率列表 */
export interface KnowledgeMasteryData {
  knowledge_points: KnowledgeMasteryItem[]
  total_students: number
}

/** 薄弱知识点（班级维度，V8 增强：基于错题本+图谱标记） */
export interface WeakPointClassItem {
  node_id: string
  label: string
  /** 班级平均薄弱分（0-10） */
  avg_weak_score: number
  /** 薄弱度标准差 */
  std_dev: number
  /** 有错题的学生人数 */
  wrong_student_count: number
  /** 全班总人数 */
  total_students: number
  /** 该知识点全班错题总数 */
  wrong_count_total: number
  /** 薄弱等级：严重薄弱/中等薄弱/轻微薄弱/正常 */
  level: string
  /** 等级emoji：🔴🟡🟠🟢 */
  emoji: string
  /** 等级颜色hex */
  color_hex: string
  /** 标记列表：如 ["⚠️ 两极分化严重", "📈 共性问题"] */
  tags: string[]
  chapter_title: string
  sample_size?: number
  coverage_rate?: number
  confidence?: '高' | '中' | '低'
  mastery_rate?: number
}

/** 薄弱知识点TOP10完整数据（V8 增强） */
export interface WeakTop10Data {
  weak_points: WeakPointClassItem[]
  class_avg_weak_score: number
  class_weak_level: string
  class_weak_color: string
  class_weak_color_hex: string
  total_students: number
}

/** 学生列表项 */
export interface StudentListItem {
  user_id: number
  username: string
  mastery_rate: number
  total_submissions: number
  correct_rate: number
  is_active: boolean
}

/** 学生列表 */
export interface StudentListData {
  students: StudentListItem[]
}

/** 学生详情 — 章节掌握度 */
export interface ChapterMasteryDetail {
  title: string
  mastery_rate: number
}

/** 学生详情 — 周正确率趋势 */
export interface WeeklyTrendItem {
  week: string
  correct_rate: number
  total: number
}

/** 学生详情 — 薄弱知识点 */
export interface WeakPointDetail {
  node_id: string
  label: string
  mastery_rate: number
}

/** 学生详情完整数据 */
export interface WrongQuestionItem {
  question_id: number
  stem: string
  type?: string | null
  node_id?: string | null
  node_label?: string | null
  wrong_count: number
  is_redo_correct?: boolean | null
  last_wrong_at?: string | null
}

export interface StudentDetailData {
  student_info: {
    user_id: number
    username: string
    mastery_rate: number
    total_submissions: number
    correct_rate: number
    wrong_total: number
    study_days: number
  }
  chapter_mastery: ChapterMasteryDetail[]
  weekly_trend: WeeklyTrendItem[]
  weak_points: WeakPointDetail[]
  wrong_questions: WrongQuestionItem[]
  class_avg?: {
    mastery_rate: number
    correct_rate: number
  }
  class_chapter_mastery?: ChapterMasteryDetail[]
  data_sufficient?: boolean
}

/** 知识点 AI 教学建议 */
export interface NodeTeachingSuggestion {
  node_id: string
  label: string
  class_mastery_rate: number
  question_correct_rate: number
  mastered_count: number
  total_students: number
  key_issues: string[]
  suggested_methods: string[]
  suggested_materials: string[]
  _fallback?: boolean
  ai_pending?: boolean
  ai_error?: string | null
}

/** 教学提示项（V8 新增） */
export interface TeachingTipItem {
  type: string  // 'individual_weak' | 'common_problem' | 'weak_rising'
  content: string
  knowledge_point?: string
  student_name?: string
  severity: string  // 'high' | 'medium' | 'low'
  /** 详情：现象描述 */
  phenomenon?: string
  /** 详情：原因分析 */
  reason?: string
  /** 详情：建议措施 */
  suggestion?: string
  /** 个体薄弱分（个性问题） */
  weak_score?: number
  /** 个体错题数（个性问题） */
  wrong_count?: number
  /** 班级平均薄弱分（个性问题对照） */
  class_avg_weak_score?: number
  /** 共性：错题人数 */
  wrong_stu_count?: number
  /** 共性：错题人数占比(%) */
  wrong_ratio?: number
  /** 共性：累计错题次数 */
  total_wrong?: number
  /** 共性：未掌握标记人数 */
  unfamiliar_count?: number
  /** 推断错因 */
  error_type?: string
  /** 知识点平均薄弱分 */
  avg_weak_score?: number
}

export interface DetailedLessonPlan {
  title: string
  topic: string
  duration: number
  objectives: Array<{ label: string; content: string }>
  key_points: string[]
  difficult_points: string[]
  preparation: string[]
  flow: Array<{
    phase: string
    minutes: number
    teacher_activity: string
    student_activity: string
    assessment: string
  }>
  differentiated_tasks: Array<{ level: string; goal: string; tasks: string[] }>
  assessment: string[]
  board_design: string[]
  follow_up: string[]
}

/** 班级教学洞察（V8 新增：教学提示栏 + AI教学建议） */
export interface ClassTeachingInsights {
  teaching_tips: TeachingTipItem[]
  teaching_advice: string
  lesson_plan?: DetailedLessonPlan
  class_weak_level: string
  class_avg_weak_score: number
  most_unmastered: string
  most_wrong: string
  _fallback?: boolean
  recommended_actions?: Array<{
    priority: number
    knowledge_point: string
    evidence: string
    action: string
    success_metric: string
    confidence: '高' | '中' | '低'
    intensity: string
    teach_duration: number
    case_difficulty: string
    check_question_count: number
    scope_tag: '共性' | '个性'
    error_type: string
    student_list?: string[]
    /** 讲解焦点（如「概念辨析」） */
    focus?: string
    /** 问题背景说明 */
    background?: string
    /** 讲解要点（逐条） */
    key_points?: string[]
    /** 典型错误表现 */
    common_errors?: string[]
    /** 实施步骤（按教学强度差异化） */
    steps?: string[]
    /** 分层任务（基础 / 提升 / 挑战） */
    layered_tasks?: string[]
    /** 检测方案 */
    check_plan?: string
    /** 效果跟踪安排 */
    follow_up?: string
  }>
  weak_distribution?: Array<{
    label: string
    avg_weak_score: number
    sample_size: number
    coverage_rate: number
    wrong_stu_count: number
    wrong_ratio: number
    error_type: string
    scope_tag: string
  }>
  mastery_status_distribution?: { mastered: number; learning: number; unfamiliar: number }
  wrong_concentration?: Array<{ label: string; total_wrong: number; wrong_stu_count: number; error_type: string }>
  data_quality?: {
    evidence_students: number
    total_students: number
    coverage_rate: number
    confidence?: string
    warning: string
  }
  methodology?: {
    name: string
    data_sources: string[]
    formula: string
    wrong_score: string
    status_score: string
    missing_rule: string
    thresholds: string
    confidence_rule: string
    boundary: string
  }
  generated_at?: string
}

export interface TeachingLedgerItem {
  id: number
  teacher_id: number
  course_id: number
  node_id: string
  notes: string
  action_type: string
  retest_score: number | null
  result: string | null
  taught_at: string
  teacher_name?: string
}

export interface TeachingLedger {
  logs: TeachingLedgerItem[]
  secondary_suggestions: Array<{ node_id: string; knowledge_point: string; reason: string; suggestion: string }>
}

export interface TeacherAnalyticsAnswer {
  question: string
  answer: string
  evidence: string[]
  matched_node_id?: string | null
  matched_node_label?: string | null
  data_coverage_rate: number
  _fallback?: boolean
  suggested_questions: string[]
  generated_at: string
}

// V5 做题分析类型已删除（V6 重构：统一数据来源为 study_progress + wrong_book）
// 删除的类型：QuizStats, CorrectTrendItem, KnowledgeRadarItem, QuizWeakPointItem

export type {
  ChatResponse,
  ChatThreadResponse,
  ChatRecord,
  ChatByIdResponse,
  ServerConversation,
  ConversationDetailResponse,
} from './chat'
