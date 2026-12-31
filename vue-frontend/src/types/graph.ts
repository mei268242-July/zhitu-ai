/** 知识点节点 */
export interface GraphNode {
  id: string
  label: string
  type: string
  /** 教师发布时固化的画布坐标；学生端据此复现发布版排列。 */
  layout_x?: number
  layout_y?: number
  /** 前端染色用，来自后端 graph-with-progress */
  color?: string
  /** 掌握状态：mastered | learning | unfamiliar | null */
  mastery?: string | null
  /** 是否在考试范围（学生端：从节点属性读取，教师设置） */
  exam?: boolean | null
  /** 教师设置的考试范围（节点级属性，get_full_graph 返回） */
  exam_scope?: boolean
  description?: string
  definition?: string
  examples?: string[]
  resources?: string[]
  source_text?: string
  source_document?: string
  source_verified?: boolean
  evidence_method?: string
  /** 从教材标题解析出的结构层级；0 表示真正的章级根节点。 */
  structure_level?: number | null
  /**
   * 当前学生的个人错题状态（错题驱动学习闭环）。
   * 仅在前端叠加展示，公共图谱节点数据不含该字段。
   */
  wrong_state?: NodeWrongState | null
}

/** 图谱角标层级：未订正 / 待复测 / 已巩固 */
export type NodeWrongLevel = 'unresolved' | 'retest' | 'consolidated'

/** 图谱节点叠加的个人错题状态（来自 /api/student/remediation/node-states） */
export interface NodeWrongState {
  node_id: string
  level: NodeWrongLevel
  label: string
  /** 关联错题数 */
  wrong_questions: number
  /** 累计答错次数 */
  wrong_count: number
  /** 仍未订正的错题数 */
  open_count: number
  /** 是否存在重复错（单题答错 ≥2 次） */
  repeated: boolean
  /** 是否叠加橙色光圈（重复错且尚未巩固） */
  halo: boolean
}

/** 知识点关系（边） */
export interface GraphEdge {
  source: string
  target: string
  relation: string
  evidence?: string
  confidence?: number
  evidence_verified?: boolean
  review_status?: 'verified' | 'structured_verified' | 'curated_verified' | 'structural_inference' | 'unverified'
  /** 前端样式用 */
  style?: {
    stroke?: string
    lineDash?: number[]
    lineWidth?: number
  }
}

/** 完整图谱数据 */
export interface GraphData {
  nodes: GraphNode[]
  edges: GraphEdge[]
  publication?: {
    version?: string
    published_at?: string
  }
}

/** 图谱布局类型 */
export type GraphLayout = 'force' | 'tree' | 'radial' | 'radial-classic' | 'clustered' | 'clustered-v2' | 'galaxy-compact'

/** 知识图谱关系类型（与后端 Neo4j 关系一致） */
export type RelationType = 'CONTAINS' | 'PREREQUISITE' | 'RELATED' | 'APPLICATION' | 'SUB_CONCEPT' | 'EXTENDS_FROM' | 'CONTRASTS_WITH' | 'HAS_FEATURE'

/** 图谱筛选模式 */
export type GraphFilter = 'all' | 'mastered' | 'learning' | 'unfamiliar' | 'unmarked' | 'not_exam' | 'recommended'

/** 节点详情（教师编辑用） */
export interface NodeDetail {
  id: string
  name: string
  type: string
  description: string
  definition?: string
  examples?: string[]
  resources?: string[]
}
