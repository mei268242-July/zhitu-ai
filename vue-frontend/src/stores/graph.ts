/**
 * 图谱数据 Store
 * 管理节点、边、选中状态、筛选模式、布局模式
 *
 * 核心职责：
 * 1. 持有当前课程的图谱数据（教师端和学生端共用）
 * 2. 提供乐观更新的标记能力（标记后即时变色，后台异步保存）
 * 3. 回滚机制（API 失败时恢复旧状态）
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { GraphNode, GraphEdge, GraphFilter, GraphLayout } from '@/types/graph'
import { getNodeColor } from '@/utils/colors'

const ALL_RELATION_TYPES = [
  'CONTAINS', 'SUB_CONCEPT', 'PREREQUISITE', 'RELATED', 'APPLICATION',
] as const

/**
 * 检测并打破**层级关系**中的环（使用 DFS 三色标记法）
 *
 * G6 的 antv-dagre 布局在预处理阶段会通过 treeLayout → dfs() 构建树形结构，
 * 但 traverse.ts 中的 dfs() 没有 visited 集合保护，遇到环会无限递归导致栈溢出。
 * 本函数在数据进入 G6 前移除层级关系中形成环的"回边"（back edge），保证 DAG。
 *
 * **仅对层级关系（CONTAINS / SUB_CONCEPT）做无环处理。**
 * 前置关系（PREREQUISITE）等语义关系出现环时保留，由 UI 标红提示教师修复，
 * 而不是静默删除——否则教师看到的关系数与数据库不一致。
 *
 * @param edges - 需要检查的边列表
 * @param isHierarchy - 判断一条边是否为层级关系的函数
 * @returns {{ kept: GraphEdge[], removed: GraphEdge[], cyclicNonHierarchy: GraphEdge[] }}
 */
function breakCycles(edges: GraphEdge[], isHierarchy: (r: string) => boolean): {
  kept: GraphEdge[]
  removed: GraphEdge[]
  cyclicNonHierarchy: GraphEdge[]
} {
  const hierarchyEdges = edges.filter(e => isHierarchy(e.relation))
  const nonHierarchyEdges = edges.filter(e => !isHierarchy(e.relation))

  // --- 对层级关系做环检测 ---
  const nodeIds = new Set<string>()
  const adj = new Map<string, string[]>()
  for (const e of hierarchyEdges) {
    nodeIds.add(e.source)
    nodeIds.add(e.target)
    if (!adj.has(e.source)) adj.set(e.source, [])
    adj.get(e.source)!.push(e.target)
  }

  // WHITE=0（未访问），GRAY=1（在栈中），BLACK=2（已完成）
  const color = new Map<string, number>()
  const backEdgeKeys = new Set<string>() // 记录回边的 "source→target" key

  function dfs(u: string): void {
    color.set(u, 1) // GRAY - 正在访问
    const neighbors = adj.get(u) || []
    for (const v of neighbors) {
      const c = color.get(v) || 0
      if (c === 1) {
        backEdgeKeys.add(`${u}→${v}`)
      } else if (c === 0) {
        dfs(v)
      }
    }
    color.set(u, 2) // BLACK - 完成
  }

  for (const id of nodeIds) {
    if (!color.has(id)) {
      dfs(id)
    }
  }

  if (backEdgeKeys.size > 0) {
    console.warn(`[graph store] 层级关系中检测到 ${backEdgeKeys.size} 条回边（形成环），已自动移除:`, [...backEdgeKeys])
  }

  const keptHierarchy = hierarchyEdges.filter(e => !backEdgeKeys.has(`${e.source}→${e.target}`))
  const removedHierarchy = hierarchyEdges.filter(e => backEdgeKeys.has(`${e.source}→${e.target}`))

  // --- 只对 PREREQUISITE 做语义环检测（仅标记，不删除） ---
  // RELATED/APPLICATION 等关系本来就允许双向或成环，不能混进同一邻接表误报。
  const prerequisiteEdges = nonHierarchyEdges.filter(e => e.relation === 'PREREQUISITE')
  const cyclicNonHierarchy: GraphEdge[] = []
  const nhAdj = new Map<string, string[]>()
  for (const e of prerequisiteEdges) {
    if (!nhAdj.has(e.source)) nhAdj.set(e.source, [])
    nhAdj.get(e.source)!.push(e.target)
  }
  const nhColor = new Map<string, number>()
  const nhBackEdges = new Set<string>()

  function nhDfs(u: string): void {
    nhColor.set(u, 1)
    const neighbors = nhAdj.get(u) || []
    for (const v of neighbors) {
      const c = nhColor.get(v) || 0
      if (c === 1) {
        nhBackEdges.add(`${u}→${v}`)
      } else if (c === 0) {
        nhDfs(v)
      }
    }
    nhColor.set(u, 2)
  }

  const nhNodes = new Set<string>()
  for (const e of prerequisiteEdges) {
    nhNodes.add(e.source)
    nhNodes.add(e.target)
  }
  for (const id of nhNodes) {
    if (!nhColor.has(id)) nhDfs(id)
  }

  if (nhBackEdges.size > 0) {
    console.warn(`[graph store] 非层级关系中检测到 ${nhBackEdges.size} 条回边（前置关系成环），已保留并标记:`, [...nhBackEdges])
    for (const e of prerequisiteEdges) {
      if (nhBackEdges.has(`${e.source}→${e.target}`)) {
        cyclicNonHierarchy.push(e)
      }
    }
  }

  return {
    kept: [...keptHierarchy, ...nonHierarchyEdges],
    removed: removedHierarchy,
    cyclicNonHierarchy,
  }
}

export const useGraphStore = defineStore('graph', () => {
  const isHierarchyRelation = (relation: string) =>
    relation === 'CONTAINS' || relation === 'SUB_CONCEPT'
  // ======== State ========
  const nodes = ref<GraphNode[]>([])
  const edges = ref<GraphEdge[]>([])
  const selectedNodeId = ref<string | null>(null)
  const filterMode = ref<GraphFilter>('all')
  const typeFilter = ref<string>('all')
  // 教师图谱编辑器按左侧“章”切换画布；null 表示不限制章节。
  const activeChapterId = ref<number | null>(null)
  const chapterScopeNodeIds = ref<Set<string> | null>(null)
  // 树形布局是确定性的，师生端在相同发布数据下使用相同的默认排列。
  const layoutMode = ref<GraphLayout>('tree')
  // 教师发布时所采用的布局形态（来自学生端图谱接口的 publication.layout_mode）。
  // 学生端首次进入时据此对齐默认布局，保证「学生端出来的样子 = 教师端发布时的样子」；
  // 它同时也决定发布快照里的 layout_x/layout_y 属于哪一种布局。
  const publishedLayoutMode = ref<GraphLayout | ''>('')
  const isLoading = ref(false)
  const uploadProgress = ref(0)
  // 展开式：已展开（其子节点可见）的节点集合
  const expandedSet = ref<Set<string>>(new Set())
  // 关系过滤：CONTAINS 模式 = 树形展开（节点仍按 CONTAINS 展开，但可见边不限关系类型）；
  // 'all' 模式 = 全量节点/边全部展示
  const relationFilter = ref<'CONTAINS' | 'all'>('CONTAINS')
  // 默认展示完整图谱。用户仍可点“仅骨架”临时隐藏横向语义边；不能让已经
  // 抽取并写库的应用、扩展、对比关系在首次打开时看起来像不存在。
  // （方案 A：与 relationFilter 正交。relationFilter 控制节点可见性策略，
  //  enabledRelations 控制边按关系类型显隐。两者独立。）
  const enabledRelations = ref<Set<string>>(new Set(ALL_RELATION_TYPES))

  // ======== Getters ========
  const selectedNode = computed(() =>
    nodes.value.find(n => n.id === selectedNodeId.value) || null
  )

  /** 层级关系的父子映射：source -> [target] */
  const containsChildren = computed(() => {
    const m = new Map<string, string[]>()
    for (const e of edges.value) {
      if (isHierarchyRelation(e.relation)) {
        if (!m.has(e.source)) m.set(e.source, [])
        m.get(e.source)!.push(e.target)
      }
    }
    return m
  })

  /** 参与 CONTAINS/SUB_CONCEPT 层级关系的节点 */
  const containsInvolved = computed(() => {
    const s = new Set<string>()
    for (const e of edges.value) {
      if (isHierarchyRelation(e.relation)) { s.add(e.source); s.add(e.target) }
    }
    return s
  })

  /** 顶层节点；完全没有层级关系时退化为显示全部节点，避免学生端空白。 */
  const rootNodeIds = computed(() => {
    // 有教材章节元数据时，收起态必须只显示真正的“章”节点。
    // 孤立点或缺失父边的二级知识点不能因为不是 target 就冒充一级节点。
    const chapterRoots = nodes.value
      .filter(n => {
        if (n.evidence_method !== 'document_structure') return false
        if (n.structure_level !== null && n.structure_level !== undefined) {
          return Number(n.structure_level) === 0
        }
        // 兼容升级前未持久化 structure_level 的旧图谱，从原文标题识别章级根。
        return /^第\s*[一二三四五六七八九十百0-9]+\s*[章篇]/.test(n.source_text || '')
      })
      .map(n => n.id)
    if (chapterRoots.length) return chapterRoots

    const targets = new Set(
      edges.value.filter(e => isHierarchyRelation(e.relation)).map(e => e.target)
    )
    if (containsInvolved.value.size === 0) return nodes.value.map(n => n.id)
    // 根节点 = 不是任何 CONTAINS/SUB_CONCEPT target 的节点。
    // 这样孤立节点（无边）和仅有 PREREQUISITE/RELATED 等非层级边的节点
    // 也能作为根在学生端折叠态可见，避免"教师看得到、学生看不到"的结构不同步。
    const roots = nodes.value
      .filter(n => !targets.has(n.id))
      .map(n => n.id)
    // 一级节点应包含所有顶层节点，而不是只保留「有下级层级子节点」的根。
    // 否则课程里暂时没有抽取到子知识点的章节（空章节）会被误判为非根，
    // 「收起全部」后这类一级节点消失，造成一级节点识别错误/结构不同步。
    // 这里仅按「有子节点的根优先」排序，让知识树主入口排在前，其余顶层节点仍保留。
    const branchingRoots = roots.filter(id => (containsChildren.value.get(id)?.length || 0) > 0)
    const leafRoots = roots.filter(id => (containsChildren.value.get(id)?.length || 0) === 0)
    if (roots.length) return [...branchingRoots, ...leafRoots]
    // 异常环状层级没有自然根时至少展示一个入口，回边随后会被 breakCycles 清理。
    return nodes.value.slice(0, 1).map(n => n.id)
  })

  /**
   * 展开式可见节点 id 集合：
   * - relationFilter !== 'CONTAINS' 时返回全部节点（不过滤）
   * - 否则 = 顶层节点 + 已展开节点的“直接子节点” + 已展开节点自身
   * 不参与任何 CONTAINS 的孤立节点天然不在集合中 → 自动隐藏
   */
  const visibleNodeIds = computed<Set<string>>(() => {
    if (chapterScopeNodeIds.value !== null) {
      return new Set(chapterScopeNodeIds.value)
    }
    if (relationFilter.value !== 'CONTAINS') {
      return new Set(nodes.value.map(n => n.id))
    }
    // 全局“展开全部”必须包含孤立点和仅有非层级关系的节点。
    if (expandedSet.value.size >= nodes.value.length) {
      return new Set(nodes.value.map(n => n.id))
    }
    // 从真实根节点向下遍历。只有当前可见节点处于展开态时才继续加入
    // 直接子节点；不能让已展开的孙节点绕过已收起父节点自行显示。
    const vis = new Set<string>()
    const stack = [...rootNodeIds.value]
    while (stack.length) {
      const id = stack.pop()!
      if (vis.has(id)) continue
      vis.add(id)
      if (!expandedSet.value.has(id)) continue
      const children = containsChildren.value.get(id) || []
      children.forEach(child => stack.push(child))
    }
    return vis
  })

  /** 可见节点（再叠加 mastery / type 过滤） */
  const visibleNodes = computed(() => {
    let result = nodes.value.filter(n => visibleNodeIds.value.has(n.id))
    switch (filterMode.value) {
      case 'mastered':
        result = result.filter(n => n.mastery === 'mastered')
        break
      case 'learning':
        result = result.filter(n => ['aware', 'basic', 'proficient', 'learning'].includes(n.mastery || ''))
        break
      case 'unfamiliar':
        result = result.filter(n => n.mastery === 'unfamiliar' && n.exam)
        break
      case 'unmarked':
        result = result.filter(n => !n.mastery)
        break
      case 'not_exam':
        result = result.filter(n => n.exam === false)
        break
      case 'recommended':
        result = result.filter(n => ['aware', 'basic', 'proficient', 'learning'].includes(n.mastery || '') && n.exam)
        break
    }
    if (typeFilter.value && typeFilter.value !== 'all') {
      result = result.filter(n => n.type === typeFilter.value)
    }
    return result
  })

  /** 可见边：两端节点都可见，且关系类型在 enabledRelations 中才显示。
   * 方案 A 核心改造：visibleEdges 统一受 enabledRelations 约束，
   * 默认仅 CONTAINS 骨架，用户按需勾选 PREREQUISITE/RELATED/APPLICATION。
   * 关系类型通过不同颜色 / 虚线区分（见 getEdgeStyle），使图谱能同时表达多种语义。 */
  const cyclicEdgeSet = ref<Set<string>>(new Set())

  const visibleEdges = computed<GraphEdge[]>(() => {
    // 必须使用最终 visibleNodes，而不是仅经过展开/折叠的 visibleNodeIds。
    // 否则按掌握状态或类型筛选后，边仍可能引用已被隐藏的端点，G6 会报
    // "source/target node not found" 并导致画布空白。
    const vis = new Set(visibleNodes.value.map(n => n.id))
    const enabled = enabledRelations.value
    const filtered = edges.value.filter(
      e => vis.has(e.source) && vis.has(e.target) && enabled.has(e.relation)
    )
    // 仅对层级关系做无环处理；非层级关系的环保留并标记，供 UI 提示教师修复。
    const result = breakCycles(filtered, isHierarchyRelation)
    // 更新环边标记集合（供 UI 标红）
    const newCyclic = new Set(result.cyclicNonHierarchy.map(e => `${e.source}→${e.target}→${e.relation}`))
    if (newCyclic.size !== cyclicEdgeSet.value.size ||
        [...newCyclic].some(k => !cyclicEdgeSet.value.has(k))) {
      cyclicEdgeSet.value = newCyclic
    }
    return result.kept
  })

  /** 当前可见边中存在环的非层级关系边（供 UI 标红提示教师修复） */
  const cyclicEdges = computed(() =>
    visibleEdges.value.filter(e =>
      cyclicEdgeSet.value.has(`${e.source}→${e.target}→${e.relation}`)
    )
  )

  const visibleNodeCount = computed(() => visibleNodes.value.length)
  const visibleEdgeCount = computed(() => visibleEdges.value.length)

  const nodeCount = computed(() => nodes.value.length)
  const edgeCount = computed(() => edges.value.length)
  const masteredCount = computed(() => nodes.value.filter(n => n.mastery === 'mastered').length)
  const weakCount = computed(() => nodes.value.filter(n => n.mastery === 'unfamiliar' && n.exam).length)

  /** 每个节点的度数（入度+出度），用于按"重要度"动态调整节点视觉大小 */
  const nodeDegree = computed(() => {
    const m = new Map<string, number>()
    for (const e of edges.value) {
      m.set(e.source, (m.get(e.source) || 0) + 1)
      m.set(e.target, (m.get(e.target) || 0) + 1)
    }
    return m
  })
  /** 最大度数，作为归一化分母（避免单点巨大） */
  const maxNodeDegree = computed(() => {
    let mx = 1
    nodeDegree.value.forEach((v) => { if (v > mx) mx = v })
    return mx
  })

  // ======== Actions ========
  function setGraphData(data: { nodes: GraphNode[]; edges: GraphEdge[] }) {
    nodes.value = data.nodes || []
    edges.value = data.edges || []
    // 新图谱加载后重置展开状态：
    // 学生端默认折叠（仅顶层），教师端加载后会显式 expandAll()
    expandedSet.value = new Set()
  }

  /**
   * 增量更新图谱数据（自动刷新用）：替换 nodes/edges 但保留 expandedSet。
   * 教师改图后学生端自动同步时调用，避免每次刷新都把学生手动展开的分支折回去。
   */
  function updateGraphData(data: { nodes: GraphNode[]; edges: GraphEdge[] }) {
    nodes.value = data.nodes || []
    edges.value = data.edges || []
    // 不重置 expandedSet / filterMode / enabledRelations 等 UI 状态
  }

  /** 切换某节点的展开/折叠（展开式） */
  function toggleExpand(nodeId: string) {
    const s = new Set(expandedSet.value)
    if (s.has(nodeId)) s.delete(nodeId)
    else s.add(nodeId)
    expandedSet.value = s
  }

  /** 展开全部节点（教师端改图后调用） */
  function expandAll() {
    expandedSet.value = new Set(nodes.value.map(n => n.id))
  }

  /** 批量展开指定节点（学习路径高亮用：让折叠态下不可见的路径节点变为可见） */
  function expandNodes(ids: string[]) {
    const s = new Set(expandedSet.value)
    ids.forEach(id => s.add(id))
    expandedSet.value = s
  }

  /** 折叠全部节点（仅顶层） */
  function collapseAll() {
    expandedSet.value = new Set()
  }

  /**
   * 乐观更新节点标记——立即改变节点颜色
   * @param rollbackSnapshot 更新前快照，失败时回滚用
   */
  function updateNodeMarking(
    nodeId: string,
    mastery: string | null,
    exam: boolean | null
  ) {
    const node = nodes.value.find(n => n.id === nodeId)
    if (!node) return

    // 保存旧值（回滚用）
    const oldMastery = node.mastery
    const oldExam = node.exam
    const oldColor = node.color

    // 乐观更新
    node.mastery = mastery as any
    node.exam = exam
    node.color = getNodeColor(mastery as any, exam).fill

    // 返回回滚函数
    return () => {
      node.mastery = oldMastery
      node.exam = oldExam
      node.color = oldColor
    }
  }

  function selectNode(nodeId: string | null) {
    selectedNodeId.value = nodeId
  }

  function setFilterMode(mode: GraphFilter) {
    filterMode.value = mode
  }

  function setTypeFilter(type: string) {
    typeFilter.value = type
  }

  function setChapterScope(chapterId: number | null, nodeIds: string[] = []) {
    activeChapterId.value = chapterId
    chapterScopeNodeIds.value = chapterId === null ? null : new Set(nodeIds)
    selectedNodeId.value = null
  }

  function setLayoutMode(mode: GraphLayout) {
    layoutMode.value = mode
  }

  /** 记录教师发布时所用的布局形态；空字符串表示未知（旧发布数据）。 */
  function setPublishedLayoutMode(mode?: string | null) {
    publishedLayoutMode.value = (mode || '') as GraphLayout | ''
  }

  /** 切换某关系类型的显示开关（方案 A）。CONTAINS 允许被取消——取消后只看其他关系边，
   *  节点位置仍由 CONTAINS 子图预计算保持不变，便于单独追踪依赖/关联链。 */
  function toggleRelation(relation: string) {
    const s = new Set(enabledRelations.value)
    if (s.has(relation)) s.delete(relation)
    else s.add(relation)
    enabledRelations.value = s
  }

  /** 一键显示全部关系 / 仅骨架（CONTAINS） */
  function setAllRelations(enabled: boolean) {
    const next = enabled
      ? new Set<string>(ALL_RELATION_TYPES)
      : new Set(['CONTAINS'])
    // 已处于目标筛选状态时不要替换 Set 引用。否则重复点击“仅骨架/全部”
    // 仍会触发画布重绘，G6 可能因此继续提交残留的布局/视口动画帧。
    const current = enabledRelations.value
    if (current.size === next.size && [...next].every(relation => current.has(relation))) return
    enabledRelations.value = next
  }

  function setLoading(v: boolean) {
    isLoading.value = v
  }

  function setUploadProgress(pct: number) {
    uploadProgress.value = pct
  }

  function clear() {
    nodes.value = []
    edges.value = []
    selectedNodeId.value = null
    filterMode.value = 'all'
    layoutMode.value = 'tree'
    expandedSet.value = new Set()
    relationFilter.value = 'CONTAINS'
    enabledRelations.value = new Set(ALL_RELATION_TYPES)
    activeChapterId.value = null
    chapterScopeNodeIds.value = null
  }

  return {
    nodes, edges, selectedNodeId, filterMode, typeFilter, layoutMode, isLoading, uploadProgress,
    publishedLayoutMode,
    activeChapterId, chapterScopeNodeIds,
    expandedSet, relationFilter, enabledRelations,
    selectedNode, visibleNodes, visibleEdges, visibleNodeCount, visibleEdgeCount,
    cyclicEdges,
    nodeCount, edgeCount, masteredCount, weakCount, nodeDegree, maxNodeDegree,
    setGraphData, updateGraphData, updateNodeMarking, selectNode, setFilterMode, setTypeFilter, setLayoutMode,
    setPublishedLayoutMode,
    setChapterScope,
    setLoading, setUploadProgress, clear,
    toggleExpand, expandAll, expandNodes, collapseAll,
    toggleRelation, setAllRelations,
  }
})
