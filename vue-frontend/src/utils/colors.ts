/**
 * 图谱染色工具函数
 *
 * 与后端 neo4j_client.py get_graph_with_progress() 中的 COLOR_MAP 保持一致
 *
 * 染色规则：
 * | mastery     | exam  | 颜色     | 含义              |
 * |-------------|-------|---------|--------------------|
 * | mastered    | true  | #22C55E | 绿色实线 已掌握+考 |
 * | mastered    | false | #86EFAC | 绿色虚线 已掌握+不考|
 * | learning    | true  | #EAB308 | 黄色实线 学习中+考 |
 * | unfamiliar  | true  | #EF4444 | 红色实线 未掌握+考 |
 * | unfamiliar  | false | #9CA3AF | 灰色虚线 未掌握+不考|
 * | null        | null  | #D1D5DB | 浅灰     未标记     |
 */

export type MasteryStatus = 'mastered' | 'proficient' | 'basic' | 'aware' | 'learning' | 'unfamiliar' | null

export interface NodeColorConfig {
  fill: string
  stroke: string
  lineDash?: number[]
  lineWidth: number
  label: string
}

const COLOR_MAP: Record<string, NodeColorConfig> = {
  'mastered_true':   { fill: '#22C55E', stroke: '#16A34A', lineWidth: 2, label: '已掌握·考' },
  'mastered_false':  { fill: '#86EFAC', stroke: '#4ADE80', lineDash: [5, 3], lineWidth: 1.5, label: '已掌握·不考' },
  'proficient_true': { fill: '#34D399', stroke: '#059669', lineWidth: 2, label: '熟练·考' },
  'proficient_false':{ fill: '#A7F3D0', stroke: '#34D399', lineDash: [5, 3], lineWidth: 1.5, label: '熟练·不考' },
  'basic_true':      { fill: '#84CC16', stroke: '#65A30D', lineWidth: 2, label: '基本掌握·考' },
  'basic_false':     { fill: '#D9F99D', stroke: '#84CC16', lineDash: [5, 3], lineWidth: 1.5, label: '基本掌握·不考' },
  'aware_true':      { fill: '#FACC15', stroke: '#CA8A04', lineWidth: 2, label: '了解·考' },
  'aware_false':     { fill: '#FEF08A', stroke: '#EAB308', lineDash: [5, 3], lineWidth: 1.5, label: '了解·不考' },
  'learning_true':   { fill: '#EAB308', stroke: '#CA8A04', lineWidth: 2, label: '学习中·考' },
  'learning_false':  { fill: '#FDE68A', stroke: '#EAB308', lineDash: [5, 3], lineWidth: 1.5, label: '学习中·不考' },
  'unfamiliar_true': { fill: '#EF4444', stroke: '#DC2626', lineWidth: 2, label: '未掌握·考' },
  'unfamiliar_false':{ fill: '#9CA3AF', stroke: '#6B7280', lineDash: [5, 3], lineWidth: 1, label: '未掌握·不考' },
  'default':         { fill: '#D1D5DB', stroke: '#9CA3AF', lineWidth: 1, label: '未标记' },
}

/**
 * 根据掌握状态和考试范围获取节点颜色配置
 */
export function getNodeColor(mastery: MasteryStatus, exam: boolean | null): NodeColorConfig {
  if (!mastery) return COLOR_MAP['default']
  const key = `${mastery}_${exam ?? false}`
  return COLOR_MAP[key] || COLOR_MAP['default']
}

/**
 * 关系类型对应的边样式
 *
 * curveOffset 控制 quadratic 弧线的弯曲程度（数值越大弧度越大）：
 * - CONTAINS 树形骨架，弧度最小（15），保持层级清晰
 * - PREREQUISITE 跨层依赖，中等弧度（35），与 CONTAINS 区分
 * - RELATED 无向关联，大弧度（50），远离主干
 * - APPLICATION 应用实例，最大弧度（65），位于最外层
 */
// 关系线配色：黄 / 红 / 绿 / 蓝（按用户要求统一替换）
// - CONTAINS 包含（骨架）：蓝色
// - PREREQUISITE 前置：红色
// - RELATED 相关：黄色
// - APPLICATION 应用：绿色
// 仍以 lineDash 作为辅助区分（实线/虚线），颜色为主区分维度。
export function getEdgeStyle(relation: string): { stroke: string; lineWidth: number; lineDash?: number[]; curveOffset: number } {
  const styles: Record<string, { stroke: string; lineWidth: number; lineDash?: number[]; curveOffset: number }> = {
    // 当前主图数量最多的两类：包含用蓝色长虚线，子概念用紫色粗实线，
    // 同时拉开色相、线型与线宽，密集区域也能快速区分。
    'CONTAINS':     { stroke: '#0284C7', lineWidth: 1.8, lineDash: [8, 4], curveOffset: 15 },
    'PREREQUISITE': { stroke: '#DC2626', lineWidth: 2,   curveOffset: 35 },
    'RELATED':      { stroke: '#F59E0B', lineWidth: 1,   curveOffset: 50 },
    'APPLICATION':  { stroke: '#16A34A', lineWidth: 1.5, lineDash: [2, 4], curveOffset: 65 },
    'SUB_CONCEPT':  { stroke: '#7C3AED', lineWidth: 2.2, curveOffset: 12 },
    'EXTENDS_FROM': { stroke: '#0891B2', lineWidth: 1.5, lineDash: [5, 3], curveOffset: 42 },
    'CONTRASTS_WITH': { stroke: '#9333EA', lineWidth: 1.5, lineDash: [2, 3], curveOffset: 55 },
    'HAS_FEATURE':  { stroke: '#0F766E', lineWidth: 1.4, lineDash: [6, 3], curveOffset: 48 },
  }
  return styles[relation] || { stroke: '#2563EB', lineWidth: 1, curveOffset: 30 }
}

/**
 * 关系类型的中文名
 */
export function getRelationLabel(relation: string): string {
  const map: Record<string, string> = {
    'PREREQUISITE': '前置知识',
    'CONTAINS': '包含',
    'RELATED': '相关',
    'APPLICATION': '应用实例',
    'SUB_CONCEPT': '子概念',
    'EXTENDS_FROM': '扩展',
    'CONTRASTS_WITH': '对比',
    'HAS_FEATURE': '具有特征',
  }
  return map[relation] || relation
}
