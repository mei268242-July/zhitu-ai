/**
 * useGraph —— AntV G6 图谱画布 Composable
 *
 * 负责：
 * 1. G6 Graph 实例的创建、销毁
 * 2. 布局（固定：包含关系展开树）
 * 3. 节点/边的增量更新
 * 4. 事件绑定（点击、右键、拖拽等）
 * 5. 缩放、适应画布、导出图片
 */
import { ref, shallowRef, onMounted, onUnmounted, watch, type Ref } from 'vue'
import { Graph } from '@antv/g6'
import { useGraphStore } from '@/stores/graph'
import type { GraphNode, GraphEdge, GraphLayout } from '@/types/graph'
import { getNodeColor, getEdgeStyle, getRelationLabel } from '@/utils/colors'
import { buildWrongBadges, needsWrongHalo, WRONG_HALO_COLOR } from '@/utils/wrongBadge'

export function useGraph(
  containerRef: Ref<HTMLElement | null>,
  options: {
    mode: 'teacher' | 'student' | 'path'
    courseId?: number
    onNodeClick?: (nodeId: string) => void
    onNodeRightClick?: (nodeId: string, x: number, y: number) => void
    onEdgeClick?: (edgeId: string) => void
    onCanvasClick?: () => void
    readOnly?: boolean
    /** 是否允许手动拖动节点；默认锁定，避免误触导致图谱位置漂移。 */
    draggableNodes?: boolean
    /** 是否允许拖动画布；教师编辑器可关闭以彻底固定视图。 */
    panCanvas?: boolean
    disableEdgeClick?: Ref<boolean>
    // 批量操作模式：开启时不响应空白点击的“取消选中”，避免清掉批量黄色高亮
    batchMode?: Ref<boolean>
  } = { mode: 'teacher' }
) {
  const graphStore = useGraphStore()
  // 必须用 shallowRef：G6 Graph 实例内部状态在拖拽/缩放时会高频变更，
  // 若用 ref() 会被 Vue 深层响应式代理，每次变更都触发海量追踪，导致浏览器卡死（RESULT_CODE_HUNG）。
  const graphInstance = shallowRef<InstanceType<typeof Graph> | null>(null)
  const isReady = ref(false)
  // 每次初始化/卸载都推进代次，阻止旧布局 Promise 在实例销毁后继续操作 G6。
  let lifecycleEpoch = 0
  let disposed = false
  // 用户是否手动平移/缩放过视口。一旦变化，正在进行的自动适配（fitViewAfterLayout）
  // 会立即放弃，避免把用户刚调好的视口抢回去。
  let layoutFitToken = 0
  // 预加载坐标缓存：init 时用“全量 CONTAINS 子图”跑一次 dagre，
  // 把所有节点坐标写入此处；之后展开/折叠只是按 expandedSet 切换可见集，
  // 所有节点坐标取自该缓存（无重叠、不重排、不抖动）。用户拖拽也会回写此处。
  const positionMap = new Map<string, { x: number; y: number }>()
  // 新版分簇布局计算出的视觉层级。仅 clustered 模式读取，不改变节点业务数据。
  const visualLevelMap = new Map<string, number>()
  // 点击“节点优化”后启用；后续筛选/展开重绘继续复用优化后的弧线路由。
  let curveRoutingOptimized = false
  // 新增节点触发的预计算只允许一个任务运行，避免多次 watch 并发启动布局造成漂移。
  let layoutPrecomputeRunning = false
  // 错题角标签名：仅在学生个人错题状态变化时重绘角标（节点数可能不变）。
  let prevBadgeSignature = ''
  // G6 的节点由 key/label 等多个子图形组成，单独依赖 node:pointerleave
  // 在跨子图形或快速移出画布时可能漏报。保存容器兜底监听的清理函数，
  // 避免重新初始化图实例后叠加监听。
  let removeHoverContainerListener: (() => void) | null = null
  // 路由定位、目录点击或边点击产生的持久选中态，与短暂的鼠标悬浮态分离。
  // 悬浮结束后应恢复该选中态，而不是把它和 dimmed 一起清掉。
  let persistentSelectedElemId: string | null = null
  let persistentSelectedState: 'selected' | 'highlighted' = 'selected'

  // ======== 布局持久化（localStorage，解决刷新后排列不一致）========
  // v18：修复「同心层级图」——角度改为继承父级扇区（旧版每层独立按标签均分角度，
  //      父子角度脱钩导致连线横跨圆盘、糊成散点），同步废弃 v17 的旧坐标缓存。
  // v17：自由关系网改为“星系团簇”算法（极坐标原点下放到各星系自身），
  //      与扇面图彻底解耦，同步废弃 v16 的旧坐标缓存。
  // v19：同心图使用居中主主题、固定圆环和圆内标签，废弃旧布局缓存。
  const STORAGE_PREFIX = 'kg_layout_v19_'
  const isClusteredLayout = (mode: GraphLayout = graphStore.layoutMode) =>
    mode === 'clustered' || mode === 'clustered-v2' || mode === 'galaxy-compact'
  const isClusteredV2 = () => graphStore.layoutMode === 'clustered-v2' || graphStore.layoutMode === 'galaxy-compact'
  const isCompactGalaxy = () => graphStore.layoutMode === 'galaxy-compact'

  function _storageKey(): string {
    return `${STORAGE_PREFIX}${options.courseId ?? 0}_${options.mode}_${graphStore.layoutMode}`
  }

  function _savePositions() {
    if (!options.courseId) return
    try {
      const obj: Record<string, { x: number; y: number }> = {}
      positionMap.forEach((v, k) => { obj[k] = v })
      // 同时保存图谱指纹：节点 ID 集合的排序 hash，用于检测图谱结构变化
      const fp = _graphFingerprint()
      localStorage.setItem(_storageKey(), JSON.stringify({ fp, positions: obj }))
    } catch { /* localStorage 满或不可用，静默失败 */ }
  }

  function _restorePositions(): boolean {
    if (!options.courseId) return false
    try {
      const raw = localStorage.getItem(_storageKey())
      if (!raw) return false
      const data = JSON.parse(raw)
      const obj = data?.positions || data  // 兼容旧格式（无指纹）
      const fp = data?.fp || ''
      let count = 0
      for (const [id, pos] of Object.entries(obj)) {
        if (typeof (pos as any).x === 'number' && typeof (pos as any).y === 'number') {
          positionMap.set(id, pos as { x: number; y: number })
          count++
        }
      }
      if (count > 0 && fp === _graphFingerprint()) {
        console.log(`[useGraph] 图谱指纹一致，从 localStorage 恢复 ${count} 个节点坐标 (course=${options.courseId})`)
        return true
      }
      if (count > 0 && fp !== _graphFingerprint()) {
        // 指纹变了（节点有增删），清除旧缓存，触发重新布局
        console.log(`[useGraph] 图谱结构已变化，清除旧布局缓存 (course=${options.courseId})`)
        positionMap.clear()
        _clearPositions()
        return false
      }
      return false
    } catch { return false }
  }

  /**
   * 学生端优先使用教师发布快照中携带的坐标。
   * 这是发布版的权威排列，不能被学生浏览器中同一节点集合的旧缓存覆盖。
   *
   * 2026-09-16 修正：快照里的 layout_x/layout_y 只对「教师发布时所处的那一种布局」有效。
   * 学生端切到其它布局时必须重新计算，否则等于把 A 布局的坐标套用到 B 布局上 ——
   * 表现为「布局下拉切了没反应 / 关系线错乱呈弧线 / 形态和教师端对不上」。
   */
  function _restorePublishedPositions(): boolean {
    if (options.mode !== 'student' || graphStore.nodes.length === 0) return false
    const publishedMode = graphStore.publishedLayoutMode
    if (publishedMode && publishedMode !== graphStore.layoutMode) return false
    const published = graphStore.nodes.filter(
      n => Number.isFinite(n.layout_x) && Number.isFinite(n.layout_y),
    )
    if (published.length !== graphStore.nodes.length) return false
    positionMap.clear()
    published.forEach(n => positionMap.set(n.id, { x: Number(n.layout_x), y: Number(n.layout_y) }))
    return true
  }

  /** 图谱指纹：节点和层级边共同决定坐标；关系骨架变化时必须废弃旧布局。 */
  function _graphFingerprint(): string {
    const nodes = [...graphStore.nodes.map(n => n.id)].sort().join(',')
    const hierarchy = graphStore.edges
      .filter(edge => edge.relation === 'CONTAINS' || edge.relation === 'SUB_CONCEPT')
      .map(edge => [edge.source, edge.target, edge.relation].join(':'))
      .sort()
      .join(',')
    return nodes + '|' + hierarchy
  }

  /** 清除某课程的布局缓存（教师手动触发"节点优化"时刷新） */
  function _clearPositions() {
    if (!options.courseId) return
    try {
      localStorage.removeItem(_storageKey())
      positionMap.clear()
    } catch { /* ignore */ }
  }

  // ======== 节点/边转换为 G6 数据格式 ========
  function wrapCircleLabel(label: string, level: number, size: number, fontSize: number): string {
    const chars = Array.from(label || '')
    // 依据圆的实际直径和字号计算容量，给左右各留约 6px 内边距。
    // 中文字符宽度接近字号，使用 1.05 系数避免抗锯齿后贴到圆边。
    const perLine = Math.max(2, Math.floor((size - 12) / (fontSize * 1.05)))
    const lineHeight = fontSize * 1.18
    const maxLines = Math.max(2, Math.min(3, Math.floor((size - 8) / lineHeight)))
    const visible = chars.slice(0, perLine * maxLines)
    const lines = []
    for (let i = 0; i < visible.length; i += perLine) {
      lines.push(visible.slice(i, i + perLine).join(''))
    }
    if (chars.length > visible.length && lines.length) {
      lines[lines.length - 1] = `${lines[lines.length - 1].slice(0, -1)}…`
    }
    return lines.join('\n')
  }

  function clusteredNodeStyle(node: GraphNode, count: number, degree: number, maxDegree: number) {
    const level = visualLevelMap.get(node.id) ?? Math.max(0, Number(node.structure_level || 0))
    const v2 = isClusteredV2()
    const compactGalaxy = isCompactGalaxy()
    const baseSizes = compactGalaxy ? [80, 66, 54, 46] : v2 ? [88, 72, 60, 52] : [80, 64, 52, 46]
    const size = baseSizes[Math.min(level, baseSizes.length - 1)]
      + Math.round(8 * Math.sqrt(maxDegree > 0 ? degree / maxDegree : 0))
    const palette = [
      { fill: '#2563EB', stroke: '#1D4ED8', label: '#FFFFFF' },
      { fill: '#93C5FD', stroke: '#2563EB', label: '#0F172A' },
      { fill: '#C4B5FD', stroke: '#7C3AED', label: '#0F172A' },
      { fill: '#CBD5E1', stroke: '#475569', label: '#0F172A' },
    ][Math.min(level, 3)]
    const fontSize = v2
      ? (count > 100 ? (level <= 0 ? 17 : level === 1 ? 15 : 14) : (level <= 0 ? 18 : level === 1 ? 16 : 14))
      : (count > 100
          ? (level <= 0 ? 16 : level === 1 ? 14 : 13)
          : (level <= 0 ? 17 : level === 1 ? 15 : level === 2 ? 14 : 13))
    return { level, size, fontSize, ...palette }
  }

  /**
   * 从层级关系推导统一视觉级别。业务数据没有 structure_level 时也能保证
   * 一级主题最大、后续层级逐级缩小；孤立点沿用自身层级，缺失时归入末级。
   */
  function deriveVisualLevels(nodes: GraphNode[], edges: GraphEdge[]) {
    visualLevelMap.clear()
    const ids = new Set(nodes.map(node => node.id))
    const outgoing = new Map<string, string[]>()
    const incoming = new Map<string, number>(nodes.map(node => [node.id, 0]))
    edges.forEach(edge => {
      if (!ids.has(edge.source) || !ids.has(edge.target)
        || (edge.relation !== 'CONTAINS' && edge.relation !== 'SUB_CONCEPT')) return
      const children = outgoing.get(edge.source) || []
      children.push(edge.target)
      outgoing.set(edge.source, children)
      incoming.set(edge.target, (incoming.get(edge.target) || 0) + 1)
    })
    const roots = nodes.filter(node => (incoming.get(node.id) || 0) === 0)
    const queue = roots.map(node => ({ id: node.id, level: 0 }))
    while (queue.length) {
      const current = queue.shift()!
      const previous = visualLevelMap.get(current.id)
      if (previous != null && previous <= current.level) continue
      visualLevelMap.set(current.id, current.level)
      ;(outgoing.get(current.id) || []).forEach(id => queue.push({ id, level: current.level + 1 }))
    }
    nodes.forEach(node => {
      if (!visualLevelMap.has(node.id)) {
        const stored = Number(node.structure_level)
        visualLevelMap.set(node.id, Number.isFinite(stored) ? Math.max(0, stored) : 3)
      }
    })
  }

  /** 非分区图谱同样使用清楚的层级尺寸和分级配色。 */
  function hierarchyNodeStyle(node: GraphNode, count: number, degree: number, maxDegree: number) {
    const level = visualLevelMap.get(node.id) ?? Math.max(0, Number(node.structure_level || 0))
    const base = getNodeBaseSize(count)
    const scale = [1.85, 1.5, 1.24, 1][Math.min(level, 3)]
    const importanceBonus = maxDegree > 0 ? Math.min(base * .12, base * .12 * Math.sqrt(degree / maxDegree)) : 0
    const concentric = graphStore.layoutMode === 'radial-classic'
    const size = concentric ? [140, 112, 96, 82, 72, 64][Math.min(level, 5)] + Math.round(importanceBonus) : Math.round(base * scale + importanceBonus)
    const palette = [
      { fill: '#1D4ED8', stroke: '#1E40AF', label: '#0F172A' },
      { fill: '#0EA5E9', stroke: '#0284C7', label: '#0F172A' },
      { fill: '#8B5CF6', stroke: '#7C3AED', label: '#0F172A' },
      { fill: '#14B8A6', stroke: '#0F766E', label: '#0F172A' },
    ][Math.min(level, 3)]
    const fontSize = Math.max(13, 2 + Math.round(getNodeBaseFontSize(count)
      * [1.45, 1.3, 1.18, 1.08][Math.min(level, 3)]))
    return { level, size, fontSize: concentric ? [20, 17, 15, 14, 13, 12][Math.min(level, 5)] : fontSize, ...palette, label: concentric ? '#FFFFFF' : palette.label }
  }

  // ======== 错题角标（错题驱动学习闭环，个人状态叠加）========
  // 公共图谱节点数据不变，角标只在渲染层按当前学生的错题补救状态叠加。
  function badgeSignature(): string {
    return graphStore.nodes
      .map(n => `${n.id}:${n.wrong_state?.level || ''}:${n.wrong_state?.halo ? 1 : 0}`)
      .join('|')
  }

  function toG6Nodes(nodes: GraphNode[], useLayout: boolean = false, ignorePosition: boolean = false) {
    const cols = Math.ceil(Math.sqrt(nodes.length))
    const maxDeg = graphStore.maxNodeDegree
    return nodes.map((n, i) => {
      const degree = graphStore.nodeDegree.get(n.id) || 0
      const clustered = isClusteredLayout()
        ? clusteredNodeStyle(n, nodes.length, degree, maxDeg)
        : null
      const hierarchy = clustered ? null : hierarchyNodeStyle(n, nodes.length, degree, maxDeg)
      const visual = clustered ?? hierarchy!
      const insideLabel = !!clustered || graphStore.layoutMode === 'radial-classic'
      const size = visual.size
      const fontSize = visual.fontSize
      const base: any = {
        id: n.id,
        // __vizSize / __vizFontSize 供全局 node.style 的函数式回调读取：
        // G6 v5 静态 node.style 会覆盖数据级 style，因此节点尺寸/字号必须经由
        // data 字段 + 函数式 style 才能按度数生效（与已有的 __vizFontSize 一致）。
        data: {
          ...n,
          __vizSize: size,
          __vizFontSize: fontSize,
          __vizLevel: visual.level,
          // 错题角标 / 重复错光圈：与 __vizSize 同一口径（数据字段 + 函数式 style），
          // 因为 G6 v5 的静态 node.style 会覆盖数据级 style。
          __vizBadges: buildWrongBadges(n.wrong_state),
          __vizHalo: needsWrongHalo(n.wrong_state),
        },
        style: {
          size,
          // dimmed 状态会修改节点整体透明度；基础层必须显式声明 1，
          // 否则 G6 清除状态后无值可回退，节点会永久停留在灰暗状态。
          opacity: 1,
          fill: visual.fill,
          stroke: visual.stroke,
          lineWidth: visual.level === 0 ? 3 : 2,
          lineDash: undefined,
          // 显式声明无阴影：selected/highlighted 激活时覆盖 shadowBlur/shadowColor 产生光圈；
          // 清除状态后 G6 回退到此处基础样式（shadowBlur:0），否则基础样式缺该属性会导致
          // 黄色/蓝色光晕残留（清除不干净）。这是 G6 v5 状态样式必须基础层有对应 key 才能回退。
          shadowBlur: 0,
          shadowColor: 'transparent',
          labelText: insideLabel ? wrapCircleLabel(n.label, visual.level, size, fontSize) : n.label,
          labelFill: visual.label,
          labelFontSize: fontSize,
          labelFontWeight: clustered && clustered.level === 0 ? 700 : 600,
          labelFontFamily: 'Microsoft YaHei UI, PingFang SC, Arial, sans-serif',
          labelLineHeight: Math.round(fontSize * 1.18),
          // G6 节点标签默认 placement=bottom；只有显式设为 center 才会真正进入圆内。
          labelPlacement: insideLabel ? 'center' : 'bottom',
          // 圆内文字只负责显示，不参与命中测试；避免文字覆盖区域截断节点悬停。
          labelPointerEvents: insideLabel ? 'none' : 'auto',
          labelTextAlign: 'center',
          labelTextBaseline: 'middle',
          labelOffsetY: insideLabel ? 0 : Math.max(6, fontSize + 2),
        },
      }
      // 优先使用预加载坐标（展开/折叠/拖拽后稳定）；ignorePosition 时（预加载阶段）
      // 不读缓存、也不给网格兜底，直接交给 dagre 一次性算好全量坐标。
      const rec = ignorePosition ? undefined : positionMap.get(n.id)
      if (rec) {
        base.style.x = rec.x
        base.style.y = rec.y
      } else if (!useLayout && !ignorePosition) {
        const row = Math.floor(i / cols)
        const col = i % cols
        base.style.x = col * 150 + 80
        base.style.y = row * 120 + 80
      }
      return base
    })
  }

  function toG6Edges(edges: GraphEdge[], isLarge: boolean = false, validNodeIds?: Set<string>) {
    // 若提供了 validNodeIds，则先过滤掉指向不存在节点的"孤儿边"。
    // 虽然 visibleEdges computed 已做端点校验，但极端时序（展开/折叠/筛选并发）
    // 下仍可能出现边引用了 G6 内部不存在的节点，导致 "Unknown element type" 异常。
    // 此处作为最后一道防线，与 store 层的过滤互为冗余保护。
    const safe = validNodeIds
      ? edges.filter(e => validNodeIds.has(e.source) && validNodeIds.has(e.target))
      : edges
    const routedOffsets = curveRoutingOptimized ? computeOptimizedCurveOffsets(safe, isLarge) : new Map<number, number>()
    return safe.map((e, i) => {
      const style = getEdgeStyle(e.relation)
      const label = getRelationLabel(e.relation)
      const hierarchy = e.relation === 'CONTAINS' || e.relation === 'SUB_CONCEPT'
      // v2 将层级骨架拉直，只让横向语义关系走彩色弧线，显著减少“面条线”。
      const concentric = graphStore.layoutMode === 'radial-classic'
      const curveOffset = (isClusteredV2() || concentric) && hierarchy
        ? 0
        : (routedOffsets.get(i) ?? (isLarge ? style.curveOffset / 2 : style.curveOffset))
      // 星系团簇图把连线压得更淡：视觉主体是星簇本身，
      // 跨星系的语义关系只留一点点存在感，避免“面条线”糊掉簇边界。
      const galaxy = isCompactGalaxy()
      const opacity = concentric ? (hierarchy ? .7 : .3) : galaxy
        ? (hierarchy ? .55 : .3)
        : isClusteredV2()
        ? (hierarchy ? .82 : .62)
        : .92
      // 两种“清晰/分区”图谱使用统一细线；悬停时仅增加轻微光晕，不再增粗。
      const lineWidth = concentric ? (hierarchy ? 2 : 1.5) : galaxy
        ? Math.min(style.lineWidth, 1)
        : isClusteredLayout() ? Math.min(style.lineWidth, 1.25) : style.lineWidth
      return {
        // 唯一边 id：后端可能返回同 source-target 的多条边（如不同关系），
        // 若不加 index 区分，G6 会直接用 "source-target" 作为默认 id，
        // 重复 id 触发 "Edge already exists" 异常，导致整个 render() 抛错、
        // 画布从未创建（页面全空白）。追加序号保证 id 全局唯一。
        id: `${e.source}-${e.target}-${i}`,
        // 数据级显式声明，避免增量更新时仅依赖全局 edge.type 而仍沿用旧直线实例。
        type: 'quadratic',
        source: e.source,
        target: e.target,
        // G6 v5 的全局 edge.style 会覆盖数据级 style；把动态曲率放到 data，
        // 再由全局函数式 style 读取，才能确保现有边增量更新后真正弯曲。
        data: { ...e, label, __curveOffset: curveOffset, __lineWidth: lineWidth, __opacity: opacity, __stroke: style.stroke },
        style: {
          stroke: style.stroke,
          lineWidth,
          lineDash: style.lineDash,
          opacity,
          // 基础态隐藏关系名称；悬停命中的边才通过 relatedHover 显示。
          // 显式声明空值可确保 G6 在移出后可靠清除状态标签。
          labelText: '',
          endArrow: !concentric,
          // quadratic 边的控制点偏移：不同关系类型用不同弧度区分
          // （CONTAINS 微弧、PREREQUISITE 中弧、RELATED/APPLICATION 大弧）
          // 大图时弧度减半，减少渲染开销和视觉干扰。
          // 注：已去除边上的关系文字标签，仅靠颜色/虚线（见 getEdgeStyle）区分关系类型，
          // 大幅降低大图 clutter；如后续需在 hover 时显示关系名，可在边 state 中补 labelText。
          curveOffset,
        },
      }
    })
  }

  type RouteSample = { edge: GraphEdge; points: Array<{ x: number; y: number }> }

  function sampleQuadratic(
    source: { x: number; y: number }, target: { x: number; y: number }, offset: number,
  ) {
    const dx = target.x - source.x
    const dy = target.y - source.y
    const length = Math.max(1, Math.hypot(dx, dy))
    const control = {
      x: (source.x + target.x) / 2 - dy / length * offset,
      y: (source.y + target.y) / 2 + dx / length * offset,
    }
    const points: Array<{ x: number; y: number }> = []
    for (let step = 0; step <= 10; step++) {
      const t = step / 10
      const u = 1 - t
      points.push({
        x: u * u * source.x + 2 * u * t * control.x + t * t * target.x,
        y: u * u * source.y + 2 * u * t * control.y + t * t * target.y,
      })
    }
    return points
  }

  function properSegmentIntersection(
    a: { x: number; y: number }, b: { x: number; y: number },
    c: { x: number; y: number }, d: { x: number; y: number },
  ) {
    const cross = (p: typeof a, q: typeof a, r: typeof a) =>
      (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x)
    const abC = cross(a, b, c), abD = cross(a, b, d)
    const cdA = cross(c, d, a), cdB = cross(c, d, b)
    // 只统计真正穿越，不把端点相接或近似共线误认为交叉。
    return abC * abD < -0.01 && cdA * cdB < -0.01
  }

  /**
   * 贪心二次贝塞尔避交叉：每条边尝试内/外两侧和两档弧度，按
   * “与已路由边交叉数、穿越其他节点数、弯曲成本”选最低分候选。
   */
  function computeOptimizedCurveOffsets(edges: GraphEdge[], isLarge: boolean) {
    const offsets = new Map<number, number>()
    const routed: RouteSample[] = []
    const nodePositions = [...positionMap.entries()].map(([id, pos]) => ({ id, ...pos }))
    edges.forEach((edge, index) => {
      const source = positionMap.get(edge.source)
      const target = positionMap.get(edge.target)
      if (!source || !target) return
      const dx = target.x - source.x, dy = target.y - source.y
      const length = Math.max(1, Math.hypot(dx, dy))
      const hierarchy = edge.relation === 'CONTAINS' || edge.relation === 'SUB_CONCEPT'
      const relationBase = Number(getEdgeStyle(edge.relation).curveOffset || 20)
      const base = hierarchy
        ? Math.max(isLarge ? 32 : 45, Math.min(80, length * .11))
        : Math.max(isLarge ? 58 : 78, relationBase, Math.min(isLarge ? 125 : 170, 42 + length * .20))
      const parallelOrdinal = edges.slice(0, index).filter(previous =>
        (previous.source === edge.source && previous.target === edge.target)
        || (previous.source === edge.target && previous.target === edge.source),
      ).length
      const laneBase = base * (1 + parallelOrdinal * .38)
      const candidates = hierarchy
        ? [laneBase, -laneBase]
        : [laneBase, -laneBase, laneBase * 1.55, -laneBase * 1.55]
      const midpoint = { x: (source.x + target.x) / 2, y: (source.y + target.y) / 2 }
      const normal = { x: -dy / length, y: dx / length }
      const outwardSign = midpoint.x * normal.x + midpoint.y * normal.y >= 0 ? 1 : -1
      let best = { offset: candidates[0], score: Number.POSITIVE_INFINITY, points: [] as Array<{ x: number; y: number }> }
      for (const offset of candidates) {
        const points = sampleQuadratic(source, target, offset)
        let crossings = 0
        for (const previous of routed) {
          if (previous.edge.source === edge.source || previous.edge.source === edge.target
            || previous.edge.target === edge.source || previous.edge.target === edge.target) continue
          for (let i = 0; i < points.length - 1; i++) {
            for (let j = 0; j < previous.points.length - 1; j++) {
              if (properSegmentIntersection(points[i], points[i + 1], previous.points[j], previous.points[j + 1])) crossings++
            }
          }
        }
        let nodeIntrusions = 0
        for (const node of nodePositions) {
          if (node.id === edge.source || node.id === edge.target) continue
          if (points.slice(1, -1).some(point => Math.hypot(point.x - node.x, point.y - node.y) < 46)) {
            nodeIntrusions++
          }
        }
        const inwardPenalty = Math.sign(offset) === outwardSign ? 0 : .25
        const score = crossings * 100 + nodeIntrusions * 18 + Math.abs(offset) * .004 + inwardPenalty
        if (score < best.score) best = { offset, score, points }
      }
      offsets.set(index, best.offset)
      routed.push({ edge, points: best.points })
    })
    return offsets
  }

  // ======== 布局配置 ========
  // 只允许一次性布局：dagre 与 circular 都会直接计算最终坐标。
  // 旧版 radial/force 需要持续迭代，会造成整张图在数秒内缓慢漂移；
  // 为兼容旧缓存值，这两种模式统一降级为稳定的上下分层布局。
  function getLayoutConfig(mode: GraphLayout, nodeCount: number = 30) {
    const isLarge = nodeCount > 50
    // 节点视觉尺寸按度数放大（最多约 2.2 倍），布局防重叠用"最大可能尺寸"兜底，
    // 避免高 degree 大节点与邻居重叠。
    const nodeSize = Math.round(getNodeBaseSize(nodeCount) * 2.4) + 10
    // 关系线长度 / 环间距随 nodeSize 动态加长（旧值为写死常量，节点按度数放大后偏挤）：
    // - linkDistance 至少容纳"相邻最大节点 + 余量"，避免高 degree 大节点挤邻居；
    // - unitRadius（径向环间距）额外再加一层周向余量，保证同心环之间不重叠。
    // 径向模式由前端静态坐标算法直接计算；其余模式统一使用无迭代 dagre。
    return {
      type: 'antv-dagre', rankdir: 'TB',
      nodesep: isLarge ? 28 : 56, ranksep: isLarge ? 70 : 105,
      nodeSize,
    } as any
  }

  /**
   * 静态径向层级算法。
   * 先从 CONTAINS/SUB_CONCEPT 中抽取一棵确定性森林，再按子树叶子权重分配扇区，
   * 相同深度落在同一圆环。坐标由前端一次算完，不启动 G6 radial/force 迭代器。
   */
  function computeStaticRadialPositions(
    nodes: GraphNode[], edges: GraphEdge[], variant: 'compact' | 'classic' = 'compact',
  ) {
    const result = new Map<string, { x: number; y: number }>()
    visualLevelMap.clear()
    if (nodes.length === 0) return result
    const nodeIds = new Set(nodes.map(n => n.id))
    const labelOf = new Map(nodes.map(n => [n.id, n.label || n.id]))
    const parent = new Map<string, string>()
    const children = new Map<string, string[]>()
    const hierarchy = edges
      .filter(e => nodeIds.has(e.source) && nodeIds.has(e.target)
        && (e.relation === 'CONTAINS' || e.relation === 'SUB_CONCEPT'))
      .sort((a, b) => `${labelOf.get(a.source)}\u0000${labelOf.get(a.target)}`
        .localeCompare(`${labelOf.get(b.source)}\u0000${labelOf.get(b.target)}`, 'zh-CN'))

    // 每个节点选择一个稳定主父级；遇到多父级或成环边时保留为普通关系，不参与径向骨架。
    for (const edge of hierarchy) {
      if (edge.source === edge.target || parent.has(edge.target)) continue
      let cursor: string | undefined = edge.source
      let cyclic = false
      while (cursor) {
        if (cursor === edge.target) { cyclic = true; break }
        cursor = parent.get(cursor)
      }
      if (cyclic) continue
      parent.set(edge.target, edge.source)
      const list = children.get(edge.source) || []
      list.push(edge.target)
      children.set(edge.source, list)
    }
    children.forEach(list => list.sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))
    const roots = nodes.map(n => n.id).filter(id => !parent.has(id)).sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))

    const weightMemo = new Map<string, number>()
    const subtreeWeight = (id: string): number => {
      const cached = weightMemo.get(id)
      if (cached) return cached
      const list = children.get(id) || []
      const weight = list.length ? list.reduce((sum, child) => sum + subtreeWeight(child), 0) : 1
      weightMemo.set(id, weight)
      return weight
    }
    const angles = new Map<string, number>()
    const depths = new Map<string, number>()
    const allocate = (items: string[], start: number, end: number, depth: number) => {
      const angularWeight = (id: string) => subtreeWeight(id)
      const total = items.reduce((sum, id) => sum + angularWeight(id), 0) || 1
      let cursor = start
      for (const id of items) {
        const span = (end - start) * angularWeight(id) / total
        angles.set(id, cursor + span / 2)
        depths.set(id, depth)
        const list = children.get(id) || []
        if (list.length) allocate(list, cursor, cursor + span, depth + 1)
        cursor += span
      }
    }
    allocate(roots, -Math.PI / 2, Math.PI * 1.5, 0)
    if (variant === 'classic' && roots.length > 1) {
      // 材料中的独立补充概念没有层级入边；放进第一圈，而不是把整张图
      // 撑成巨大根节点圆环。只调整视觉层级，不新增节点或关系。
      const centralRoot = roots.slice().sort((a, b) => subtreeWeight(b) - subtreeWeight(a))[0]
      angles.clear()
      depths.clear()
      angles.set(centralRoot, 0)
      depths.set(centralRoot, 0)
      allocate(children.get(centralRoot) || [], -Math.PI / 2, Math.PI * 1.5, 1)
      // 补充概念只占第一圈的空隙，不占用后续层级的扇区，避免外圈被撑远。
      for (const id of roots.filter(id => id !== centralRoot)) {
        const firstRing = [...depths.entries()].filter(([, depth]) => depth === 1)
          .map(([nodeId]) => angles.get(nodeId) ?? 0).sort((a, b) => a - b)
        let widestGap = -1, midpoint = -Math.PI / 2
        firstRing.forEach((angle, index) => {
          const next = index + 1 < firstRing.length ? firstRing[index + 1] : firstRing[0] + 2 * Math.PI
          if (next - angle > widestGap) { widestGap = next - angle; midpoint = angle + widestGap / 2 }
        })
        angles.set(id, midpoint > Math.PI * 1.5 ? midpoint - 2 * Math.PI : midpoint)
        depths.set(id, 1)
        allocate(children.get(id) || [], midpoint - .15, midpoint + .15, 2)
      }
    }
    if (variant === 'classic') {
      // 外圈在保持分支顺序的前提下利用整圈空位，避免少量拥挤角度
      // 决定整个圆环半径。内圈父节点再对齐子节点所在弧段的中心。
      const deepest = Math.max(...depths.values(), 0)
      for (let depth = 2; depth <= deepest; depth++) {
        const ids = nodes.filter(node => depths.get(node.id) === depth).map(node => node.id)
          .sort((a, b) => (angles.get(a) ?? 0) - (angles.get(b) ?? 0))
        ids.forEach((id, index) => angles.set(id, -Math.PI / 2 + index * 2 * Math.PI / ids.length))
      }
      nodes.filter(node => depths.get(node.id) === 1).forEach(node => {
        const childAngles = (children.get(node.id) || []).filter(id => depths.get(id) === 2)
          .map(id => angles.get(id) ?? 0)
        if (childAngles.length) angles.set(node.id, childAngles.reduce((sum, angle) => sum + angle, 0) / childAngles.length)
      })
      const supplementary = roots.filter(id => depths.get(id) === 1 && !(children.get(id) || []).length)
      supplementary.forEach(id => angles.delete(id))
      supplementary.forEach(id => {
        const occupied = [...depths.entries()].filter(([nodeId, depth]) => depth === 1 && angles.has(nodeId))
          .map(([nodeId]) => angles.get(nodeId)!).sort((a, b) => a - b)
        let gap = -1, midpoint = -Math.PI / 2
        occupied.forEach((angle, index) => {
          const next = index + 1 < occupied.length ? occupied[index + 1] : occupied[0] + 2 * Math.PI
          if (next - angle > gap) { gap = next - angle; midpoint = angle + gap / 2 }
        })
        angles.set(id, midpoint > Math.PI * 1.5 ? midpoint - 2 * Math.PI : midpoint)
      })
    }
    depths.forEach((level, id) => visualLevelMap.set(id, level))

    const singleRoot = roots.length === 1
    // 径向防拥挤不能只按圆节点直径估算：中文标签通常比节点本身更宽。
    // 这里按“最大节点直径 + 标签宽度”共同计算每一环所需周长。
    const maxNodeDiameter = getNodeBaseSize(nodes.length) * 2.4 + 10
    const maxFontSize = getNodeBaseFontSize(nodes.length) * 1.8
    // 紧凑思维导图：旧版每层至少 220px，并把每个中文标签的完整宽度都
    // 累加到整圈周长，80 个节点会被拉成超大圆盘。径向图的标签位于节点
    // 下方，周向占用可以按“节点主体 + 标签折算宽度”估计；再由后面的
    // 确定性碰撞修正兜底，无需用巨大半径换取不重叠。
    const isClassic = variant === 'classic'
    const radialGap = isClassic
      ? Math.max(220, maxNodeDiameter + 125)
      : Math.max(150, maxNodeDiameter + 78)
    const radii = new Map<number, number>()
    let previousRadius = 0
    const maxDepth = Math.max(...depths.values(), 0)
    for (let depth = 0; depth <= maxDepth; depth++) {
      if (singleRoot && depth === 0) { radii.set(depth, 0); continue }
      const levelNodes = nodes.filter(node => (depths.get(node.id) ?? 0) === depth)
      const requiredCircumference = levelNodes.reduce((sum, node) => {
        const visibleChars = Math.min(Array.from(node.label || node.id).length, 18)
        const estimatedLabelWidth = visibleChars * maxFontSize * (isClassic ? 1.05 : .72)
        return isClassic
          ? sum + Math.max(maxNodeDiameter + 76, estimatedLabelWidth + 76)
          : sum + Math.max(maxNodeDiameter + 34, estimatedLabelWidth + 28)
      }, 0)
      const collisionRadius = isClassic ? 0 : requiredCircumference / (2 * Math.PI)
      const nominalRadius = (depth + (singleRoot ? 0 : 1)) * radialGap
      const radius = Math.max(nominalRadius, collisionRadius, previousRadius + radialGap)
      radii.set(depth, radius)
      previousRadius = radius
    }
    // 同心图每层固定半径，父子继承分支扇区；圆内标签让节点成为视觉主体。
    // 同层最小角距约束保证圆节点不碰撞，不使用会破坏圆环的切向位移。
    if (isClassic) {
      let previousRing = 0
      for (let depth = 0; depth <= maxDepth; depth++) {
        const levelNodes = nodes.filter(node => (depths.get(node.id) ?? 0) === depth)
          .sort((a, b) => (angles.get(a.id) ?? 0) - (angles.get(b.id) ?? 0))
        if (!levelNodes.length) continue
        let minimumAngle = 2 * Math.PI
        if (levelNodes.length > 1) {
          levelNodes.forEach((node, index) => {
            const next = levelNodes[(index + 1) % levelNodes.length]
            const gap = ((angles.get(next.id) ?? 0) - (angles.get(node.id) ?? 0) + 2 * Math.PI) % (2 * Math.PI)
            minimumAngle = Math.min(minimumAngle, gap)
          })
        }
        const diameter = [140, 112, 96, 82, 72, 64][Math.min(depth, 5)] + 5
        const minimumRadius = levelNodes.length > 1
          ? (diameter + 8) / (2 * Math.sin(minimumAngle / 2)) : 0
        const radius = depth === 0 ? 0 : Math.max(previousRing + 130, minimumRadius)
        previousRing = radius
        levelNodes.forEach(node => {
          const angle = angles.get(node.id) ?? 0
          result.set(node.id, { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius })
        })
      }
      return result
    }

    nodes.forEach(node => {
      const angle = angles.get(node.id) ?? 0
      const radius = radii.get(depths.get(node.id) ?? 0) ?? 0
      result.set(node.id, { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius })
    })

    // 紧凑思维导图的静态碰撞避让：只对最终坐标做有限次确定性位移，不启动 force/radial
    // 迭代器，所以切换布局后立即停止，节点不会缓慢漂移。碰撞框同时考虑
    // 圆节点和下方标签，解决“小知识点文字叠在一起”。
    const ordered = nodes.slice().sort((a, b) => {
      const depthDiff = (depths.get(a.id) ?? 0) - (depths.get(b.id) ?? 0)
      return depthDiff || (labelOf.get(a.id) || a.id).localeCompare(labelOf.get(b.id) || b.id, 'zh-CN')
    })
    const boxOf = (node: GraphNode) => {
      const p = result.get(node.id) || { x: 0, y: 0 }
      const chars = Math.min(Array.from(node.label || node.id).length, 18)
      return {
        id: node.id, x: p.x, y: p.y,
        width: Math.max(maxNodeDiameter, chars * maxFontSize * .72) + 18,
        height: maxNodeDiameter + maxFontSize + 18,
      }
    }
    for (let pass = 0; pass < 8; pass++) {
      let moved = false
      const boxes = ordered.map(boxOf)
      for (let i = 0; i < boxes.length; i++) {
        for (let j = i + 1; j < boxes.length; j++) {
          const a = boxes[i], b = boxes[j]
          const overlapX = (a.width + b.width) / 2 - Math.abs(a.x - b.x)
          const overlapY = (a.height + b.height) / 2 - Math.abs(a.y - b.y)
          if (overlapX <= 0 || overlapY <= 0) continue
          const nodeId = b.id
          const pos = result.get(nodeId)!
          const angle = Math.atan2(pos.y, pos.x)
          const tangent = { x: -Math.sin(angle), y: Math.cos(angle) }
          const sign = ((angles.get(nodeId) ?? 0) >= (angles.get(a.id) ?? 0)) ? 1 : -1
          const shift = Math.min(42, Math.max(8, Math.min(overlapX, overlapY) + 5)) * sign
          pos.x += tangent.x * shift
          pos.y += tangent.y * shift
          b.x = pos.x; b.y = pos.y
          moved = true
        }
      }
      if (!moved) break
    }
    return result
  }

  async function renderStaticRadial(
    nodes: GraphNode[], edges: GraphEdge[], optimizeCurves = false,
    variant: 'compact' | 'classic' = 'compact',
  ) {
    const g = graphInstance.value
    if (!g || nodes.length === 0) return
    computeStaticRadialPositions(nodes, edges, variant).forEach((pos, id) => positionMap.set(id, pos))
    curveRoutingOptimized = optimizeCurves
    freezeGraphMotion(g)
    g.setData({
      nodes: toG6Nodes(nodes),
      edges: toG6Edges(edges, nodes.length > 50, new Set(nodes.map(n => n.id))),
    })
    await g.render()
    freezeGraphMotion(g)
    capturePositions()
    fitView(false)
  }

  /**
   * 清晰知识图谱：以层级边构造稳定森林，将一级主题分配到独立扇区，
   * 后续层级沿扇区向外展开。语义边不参与坐标计算，因此不会把相距很远的
   * 知识簇拉到一起；所有计算均为确定性的静态坐标，刷新后不会漂移。
   */
  function computeClusteredSemanticPositionsV1(nodes: GraphNode[], edges: GraphEdge[]) {
    const result = new Map<string, { x: number; y: number }>()
    visualLevelMap.clear()
    if (!nodes.length) return result

    const ids = new Set(nodes.map(node => node.id))
    const labelOf = new Map(nodes.map(node => [node.id, node.label || node.id]))
    const parent = new Map<string, string>()
    const children = new Map<string, string[]>()
    const hierarchy = edges
      .filter(edge => ids.has(edge.source) && ids.has(edge.target)
        && (edge.relation === 'CONTAINS' || edge.relation === 'SUB_CONCEPT'))
      .sort((a, b) => `${labelOf.get(a.source)}\u0000${labelOf.get(a.target)}`
        .localeCompare(`${labelOf.get(b.source)}\u0000${labelOf.get(b.target)}`, 'zh-CN'))

    // 多父级时选择第一个稳定主父级，其余边仍会正常显示，但不参与位置约束。
    for (const edge of hierarchy) {
      if (edge.source === edge.target || parent.has(edge.target)) continue
      let cursor: string | undefined = edge.source
      let cyclic = false
      while (cursor) {
        if (cursor === edge.target) { cyclic = true; break }
        cursor = parent.get(cursor)
      }
      if (cyclic) continue
      parent.set(edge.target, edge.source)
      const list = children.get(edge.source) || []
      list.push(edge.target)
      children.set(edge.source, list)
    }
    children.forEach(list => list.sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))

    const roots = nodes.map(node => node.id).filter(id => !parent.has(id)).sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    const leafWeightMemo = new Map<string, number>()
    const leafWeight = (id: string): number => {
      const cached = leafWeightMemo.get(id)
      if (cached != null) return cached
      const list = children.get(id) || []
      const value = list.length ? list.reduce((sum, child) => sum + leafWeight(child), 0) : 1
      leafWeightMemo.set(id, value)
      return value
    }

    const singleRoot = roots.length === 1
    const centerRoot = singleRoot ? roots[0] : null
    const branches = centerRoot ? (children.get(centerRoot) || []) : roots
    if (centerRoot) {
      result.set(centerRoot, { x: 0, y: 0 })
      visualLevelMap.set(centerRoot, 0)
    }
    if (!branches.length) {
      if (!centerRoot) {
        roots.forEach((id, index) => {
          result.set(id, { x: index * 130, y: 0 })
          visualLevelMap.set(id, 0)
        })
      }
      return result
    }

    const ringGap = Math.min(190, Math.max(145, 128 + Math.sqrt(nodes.length) * 5))
    const firstRadius = singleRoot ? ringGap : Math.max(120, ringGap * .8)
    const fullStart = -Math.PI / 2
    const fullEnd = fullStart + Math.PI * 2
    const totalWeight = branches.reduce((sum, id) => sum + leafWeight(id), 0) || 1
    const sectorGap = Math.min(.08, Math.PI / Math.max(24, branches.length * 10))

    const placeBranch = (id: string, start: number, end: number, depth: number) => {
      const angle = (start + end) / 2
      const level = singleRoot ? depth + 1 : depth
      const radius = firstRadius + depth * ringGap
      result.set(id, { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius })
      visualLevelMap.set(id, level)
      const list = children.get(id) || []
      if (!list.length) return
      const innerStart = start + sectorGap
      const innerEnd = end - sectorGap
      const usableEnd = innerEnd > innerStart ? innerEnd : end
      const usableStart = innerEnd > innerStart ? innerStart : start
      const subtotal = list.reduce((sum, child) => sum + leafWeight(child), 0) || 1
      let cursor = usableStart
      list.forEach(child => {
        const span = (usableEnd - usableStart) * leafWeight(child) / subtotal
        placeBranch(child, cursor, cursor + span, depth + 1)
        cursor += span
      })
    }

    let cursor = fullStart
    branches.forEach(id => {
      const span = (fullEnd - fullStart) * leafWeight(id) / totalWeight
      placeBranch(id, cursor + sectorGap / 2, cursor + span - sectorGap / 2, 0)
      cursor += span
    })

    // 有限次圆形碰撞修正。只移动外层节点，中心根保持固定；坐标变化是确定性的。
    const radiusFor = (id: string) => [40, 34, 28, 24][Math.min(visualLevelMap.get(id) ?? 3, 3)]
    const ordered = nodes.map(node => node.id).filter(id => result.has(id)).sort((a, b) =>
      (visualLevelMap.get(a) ?? 0) - (visualLevelMap.get(b) ?? 0)
      || (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    for (let pass = 0; pass < 10; pass++) {
      let moved = false
      for (let i = 0; i < ordered.length; i++) {
        for (let j = i + 1; j < ordered.length; j++) {
          const aId = ordered[i], bId = ordered[j]
          const a = result.get(aId)!, b = result.get(bId)!
          const dx = b.x - a.x, dy = b.y - a.y
          const distance = Math.max(.001, Math.hypot(dx, dy))
          const minimum = radiusFor(aId) + radiusFor(bId) + 20
          if (distance >= minimum) continue
          const shift = Math.min(24, (minimum - distance) / 2 + 1)
          const ux = dx / distance, uy = dy / distance
          if (aId !== centerRoot) { a.x -= ux * shift; a.y -= uy * shift }
          if (bId !== centerRoot) { b.x += ux * shift; b.y += uy * shift }
          moved = true
        }
      }
      if (!moved) break
    }
    return result
  }

  /**
   * 章节分区 v2：每个层级根节点形成独立知识簇，簇内按深度放到同心环，
   * 再将各簇按网格打包。与 v1 的全局同心圆相比，章节之间不再争抢同一圆环，
   * 跨章节语义边也更容易被识别为“跨簇连接”。
   */
  function computeClusteredSemanticPositionsV2(nodes: GraphNode[], edges: GraphEdge[], compact = false) {
    const result = new Map<string, { x: number; y: number }>()
    visualLevelMap.clear()
    if (!nodes.length) return result

    const ids = new Set(nodes.map(node => node.id))
    const labelOf = new Map(nodes.map(node => [node.id, node.label || node.id]))
    const parent = new Map<string, string>()
    const children = new Map<string, string[]>()
    const relationPriority = (relation: string) => relation === 'CONTAINS' ? 0 : 1
    const hierarchy = edges
      .filter(edge => ids.has(edge.source) && ids.has(edge.target)
        && (edge.relation === 'CONTAINS' || edge.relation === 'SUB_CONCEPT'))
      .sort((a, b) => relationPriority(a.relation) - relationPriority(b.relation)
        || `${labelOf.get(a.source)}\u0000${labelOf.get(a.target)}`
          .localeCompare(`${labelOf.get(b.source)}\u0000${labelOf.get(b.target)}`, 'zh-CN'))

    // 主父级优先采用 CONTAINS，再采用 SUB_CONCEPT；其余多父边保留显示但不参与坐标约束。
    for (const edge of hierarchy) {
      if (edge.source === edge.target || parent.has(edge.target)) continue
      let cursor: string | undefined = edge.source
      let cyclic = false
      while (cursor) {
        if (cursor === edge.target) { cyclic = true; break }
        cursor = parent.get(cursor)
      }
      if (cyclic) continue
      parent.set(edge.target, edge.source)
      const list = children.get(edge.source) || []
      list.push(edge.target)
      children.set(edge.source, list)
    }
    children.forEach(list => list.sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))

    const forestRoots = nodes.map(node => node.id).filter(id => !parent.has(id)).sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    const weightMemo = new Map<string, number>()
    const footprint = (id: string): number => {
      const cached = weightMemo.get(id)
      if (cached != null) return cached
      const own = 1 + Math.min(1.5, Math.max(0, Array.from(labelOf.get(id) || '').length - 4) / 8)
      const list = children.get(id) || []
      const value = list.length
        ? Math.max(own, list.reduce((sum, child) => sum + footprint(child), 0) + Math.max(0, list.length - 1) * .22)
        : own
      weightMemo.set(id, value)
      return value
    }

    // 超大章节按直接一级栏目拆簇；章节根节点保留为中心枢纽。
    const splitParentOf = new Map<string, string>()
    const splitHubs: string[] = []
    const roots: string[] = []
    forestRoots.forEach(root => {
      const directChildren = children.get(root) || []
      if (footprint(root) >= 24 && directChildren.length >= 3) {
        splitHubs.push(root)
        directChildren.forEach(child => {
          roots.push(child)
          splitParentOf.set(child, root)
        })
      } else {
        roots.push(root)
      }
    })

    type Cluster = {
      root: string
      positions: Map<string, { x: number; y: number }>
      levels: Map<string, number>
      minX: number
      minY: number
      width: number
      height: number
    }
    const clusters: Cluster[] = []

    for (const root of roots) {
      const baseLevel = splitParentOf.has(root) ? 1 : 0
      const positions = new Map<string, { x: number; y: number }>()
      const levels = new Map<string, number>()
      let leafCursor = 0
      const leafGap = compact ? 68 : 72
      const levelGap = compact ? 100 : 108

      // 每个栏目岛使用紧凑的局部树：叶节点顺序排开，父节点居于子树中点。
      // 父子边只在自己的栏目岛内向下延伸，不再穿过整张图的圆心。
      const placeTidyTree = (id: string, depth: number): number => {
        const list = children.get(id) || []
        levels.set(id, baseLevel + depth)
        let x: number
        if (!list.length) {
          x = leafCursor * leafGap
          leafCursor += 1
        } else if (list.length > 7 && list.every(child => !(children.get(child) || []).length)) {
          // 宽叶子分支自动折成多排，避免十几个节点横向排成长链并越过中心。
          const columns = Math.min(6, Math.ceil(Math.sqrt(list.length * 1.7)))
          const startX = leafCursor * leafGap
          list.forEach((child, index) => {
            const row = Math.floor(index / columns)
            const column = index % columns
            const rowCount = Math.min(columns, list.length - row * columns)
            const centeredColumn = column + (columns - rowCount) / 2
            levels.set(child, baseLevel + depth + 1)
            positions.set(child, {
              x: startX + centeredColumn * leafGap,
              y: (depth + 1) * levelGap + row * leafGap * .82,
            })
          })
          x = startX + (columns - 1) * leafGap / 2
          leafCursor += columns + 1
        } else {
          const childXs = list.map(child => placeTidyTree(child, depth + 1))
          x = (Math.min(...childXs) + Math.max(...childXs)) / 2
        }
        positions.set(id, { x, y: depth * levelGap })
        return x
      }
      const rootX = placeTidyTree(root, 0)
      positions.forEach(pos => { pos.x -= rootX })
      const points = [...positions.entries()]
      const padding = compact ? 48 : 52
      const xs = points.map(([, pos]) => pos.x)
      const ys = points.map(([, pos]) => pos.y)
      const minX = Math.min(...xs) - padding
      const maxX = Math.max(...xs) + padding
      const minY = Math.min(...ys) - padding
      const maxY = Math.max(...ys) + padding
      clusters.push({ root, positions, levels, minX, minY, width: maxX - minX, height: maxY - minY })
    }

    // 独立知识簇按近似方形网格打包。每列、每行使用自己的实际最大尺寸，
    // 避免单节点小簇也占用“全图最大簇”的巨型单元格，从而产生大片无效空白。
    const columns = Math.max(1, Math.round(Math.sqrt(clusters.length / 1.45)))
    const rows = Math.ceil(clusters.length / columns)
    const columnWidths = Array.from({ length: columns }, () => 0)
    const rowHeights = Array.from({ length: rows }, () => 0)
    clusters.forEach((cluster, index) => {
      const column = index % columns
      const row = Math.floor(index / columns)
      columnWidths[column] = Math.max(columnWidths[column], cluster.width)
      rowHeights[row] = Math.max(rowHeights[row], cluster.height)
    })
    const compactCenters = (sizes: number[], gap: number) => {
      const total = sizes.reduce((sum, size) => sum + size, 0) + Math.max(0, sizes.length - 1) * gap
      let cursor = -total / 2
      return sizes.map(size => {
        const center = cursor + size / 2
        cursor += size + gap
        return center
      })
    }
    // 簇自身已有安全内边距，这里只补少量簇间距离。
    const clusterGap = compact ? 42 : 48
    const columnCenters = compactCenters(columnWidths, clusterGap)
    const rowCenters = compactCenters(rowHeights, clusterGap)
    clusters.forEach((cluster, index) => {
      const column = index % columns
      const row = Math.floor(index / columns)
      const cellCenterX = columnCenters[column]
      const cellCenterY = rowCenters[row]
      const localCenterX = cluster.minX + cluster.width / 2
      const localCenterY = cluster.minY + cluster.height / 2
      cluster.positions.forEach((pos, id) => {
        result.set(id, {
          x: pos.x - localCenterX + cellCenterX,
          y: pos.y - localCenterY + cellCenterY,
        })
        visualLevelMap.set(id, cluster.levels.get(id) ?? 0)
      })
    })

    // 大章根节点放在一级栏目簇的几何中心。各栏目岛先整体向外平移，
    // 拉开“中心恒星”和“星系”的距离，同时保持每个岛内部的紧凑树形结构。
    splitHubs.forEach(hub => {
      const branchRoots = (children.get(hub) || []).filter(id => result.has(id))
      if (!branchRoots.length) return
      const initialCenter = branchRoots.reduce((sum, id) => {
        const pos = result.get(id)!
        return { x: sum.x + pos.x, y: sum.y + pos.y }
      }, { x: 0, y: 0 })
      initialCenter.x /= branchRoots.length
      initialCenter.y /= branchRoots.length

      const branchSet = new Set(branchRoots)
      clusters.filter(cluster => branchSet.has(cluster.root)).forEach((cluster, index) => {
        const anchor = result.get(cluster.root)!
        let dx = anchor.x - initialCenter.x
        let dy = anchor.y - initialCenter.y
        let length = Math.hypot(dx, dy)
        if (length < 1) {
          const angle = index * Math.PI * 2 / Math.max(1, branchRoots.length)
          dx = Math.cos(angle)
          dy = Math.sin(angle)
          length = 1
        }
        const centerDistance = compact ? 0 : 135
        const shiftX = dx / length * centerDistance
        const shiftY = dy / length * centerDistance
        cluster.positions.forEach((_pos, id) => {
          const placed = result.get(id)
          if (placed) result.set(id, { x: placed.x + shiftX, y: placed.y + shiftY })
        })
      })

      const center = branchRoots.reduce((sum, id) => {
        const pos = result.get(id)!
        return { x: sum.x + pos.x, y: sum.y + pos.y }
      }, { x: 0, y: 0 })
      center.x /= branchRoots.length
      center.y /= branchRoots.length

      const occupied = [...result.values()]
      const candidates = [{ ...center }]
      for (const radius of [110, 160, 220]) {
        for (let index = 0; index < 12; index += 1) {
          const angle = -Math.PI / 2 + index * Math.PI / 6
          candidates.push({
            x: center.x + Math.cos(angle) * radius,
            y: center.y + Math.sin(angle) * radius,
          })
        }
      }
      const clearance = (candidate: { x: number; y: number }) =>
        Math.min(...occupied.map(pos => Math.hypot(candidate.x - pos.x, candidate.y - pos.y)))
      const position = candidates.find(candidate => clearance(candidate) >= 105)
        || candidates.reduce((best, candidate) => clearance(candidate) > clearance(best) ? candidate : best)
      result.set(hub, position)
      visualLevelMap.set(hub, 0)
    })
    // 只压缩“簇中心”之间的距离，保留簇内节点间距与字号。
    // 这样四角知识簇向画布中心靠拢，适配视口时也不会被等比缩小抵消。
    if (!compact && result.size > 1) {
      const graphCenter = [...result.values()].reduce(
        (sum, pos) => ({ x: sum.x + pos.x, y: sum.y + pos.y }),
        { x: 0, y: 0 },
      )
      graphCenter.x /= result.size
      graphCenter.y /= result.size
      const centerCompression = .78
      const clusteredIds = new Set<string>()
      clusters.forEach(cluster => {
        const members = [...cluster.positions.keys()].filter(id => result.has(id))
        if (!members.length) return
        const clusterCenter = members.reduce((sum, id) => {
          const pos = result.get(id)!
          return { x: sum.x + pos.x, y: sum.y + pos.y }
        }, { x: 0, y: 0 })
        clusterCenter.x /= members.length
        clusterCenter.y /= members.length
        const shiftX = (graphCenter.x - clusterCenter.x) * (1 - centerCompression)
        const shiftY = (graphCenter.y - clusterCenter.y) * (1 - centerCompression)
        members.forEach(id => {
          clusteredIds.add(id)
          const pos = result.get(id)!
          result.set(id, { x: pos.x + shiftX, y: pos.y + shiftY })
        })
      })
      // 拆分大章后单独放置的中心节点跟随所属星群一起向内收。
      result.forEach((pos, id) => {
        if (clusteredIds.has(id)) return
        result.set(id, {
          x: graphCenter.x + (pos.x - graphCenter.x) * centerCompression,
          y: graphCenter.y + (pos.y - graphCenter.y) * centerCompression,
        })
      })
    }
    return result
  }

  /**
   * 星系种子坐标：度数最高的顶层主题作为星核，其余顶层主题沿主轨道分布；
   * 每个主题的子知识点再围绕自己的父节点形成逐级缩小的局部轨道。
   */
  function computeGalaxySeedPositions(nodes: GraphNode[], hierarchyEdges: GraphEdge[]) {
    const seeded = new Map<string, { x: number; y: number }>()
    const ids = new Set(nodes.map(node => node.id))
    const labelOf = new Map(nodes.map(node => [node.id, node.label || node.id]))
    const parent = new Map<string, string>()
    const children = new Map<string, string[]>()
    hierarchyEdges.forEach(edge => {
      if (!ids.has(edge.source) || !ids.has(edge.target)
        || edge.source === edge.target || parent.has(edge.target)) return
      let cursor: string | undefined = edge.source
      while (cursor) {
        if (cursor === edge.target) return
        cursor = parent.get(cursor)
      }
      parent.set(edge.target, edge.source)
      const list = children.get(edge.source) || []
      list.push(edge.target)
      children.set(edge.source, list)
    })
    children.forEach(list => list.sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))
    deriveVisualLevels(nodes, hierarchyEdges)

    const weightMemo = new Map<string, number>()
    const weightOf = (id: string): number => {
      const cached = weightMemo.get(id)
      if (cached != null) return cached
      const value = 1 + (children.get(id) || []).reduce((sum, child) => sum + weightOf(child), 0)
      weightMemo.set(id, value)
      return value
    }
    const roots = nodes.map(node => node.id).filter(id => !parent.has(id))
      .sort((a, b) => weightOf(b) - weightOf(a)
        || (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    const core = roots[0]

    const placeSystem = (
      id: string,
      centerX: number,
      centerY: number,
      heading: number,
      depth: number,
      visited: Set<string>,
    ) => {
      if (visited.has(id)) return
      visited.add(id)
      seeded.set(id, { x: centerX, y: centerY })
      const satellites = (children.get(id) || []).filter(child => !visited.has(child))
      if (!satellites.length) return
      const orbit = depth === 0
        ? Math.max(210, 118 + satellites.length * 22)
        : depth === 1
        ? Math.max(135, 92 + satellites.length * 14)
        : Math.max(96, 76 + satellites.length * 9)
      satellites.forEach((child, index) => {
        const angle = heading - Math.PI * .82
          + Math.PI * 1.64 * (index + .5) / satellites.length
        placeSystem(
          child,
          centerX + Math.cos(angle) * orbit,
          centerY + Math.sin(angle) * orbit,
          angle,
          depth + 1,
          visited,
        )
      })
    }

    const visited = new Set<string>()
    if (core) placeSystem(core, 0, 0, -Math.PI / 2, 0, visited)
    const outerRoots = roots.slice(core ? 1 : 0)
    const firstRingCount = Math.min(8, outerRoots.length)
    outerRoots.forEach((root, index) => {
      const secondRing = index >= firstRingCount
      const ringIndex = secondRing ? index - firstRingCount : index
      const ringCount = secondRing ? outerRoots.length - firstRingCount : firstRingCount
      const angle = -Math.PI / 2 + Math.PI * 2 * ringIndex / Math.max(1, ringCount)
        + (secondRing ? Math.PI / Math.max(2, ringCount) : 0)
      const orbit = secondRing ? 1050 : 650
      placeSystem(root, Math.cos(angle) * orbit, Math.sin(angle) * orbit, angle, 0, visited)
    })

    // 极少数循环或异常层级节点放到最外层，不让它们堆在星核。
    nodes.filter(node => !seeded.has(node.id)).forEach((node, index, rest) => {
      const angle = Math.PI * 2 * index / Math.max(1, rest.length)
      seeded.set(node.id, { x: Math.cos(angle) * 1250, y: Math.sin(angle) * 1250 })
    })
    return seeded
  }

  /**
   * 星系团簇布局（自由关系网）：把每个章节 / 主题编成一个独立“星系”——
   * 星系核心居中，直接子知识点沿内轨道环绕核心，孙节点沿外轨道展开，
   * 各星系再按螺旋避让彼此散开；跨星系的语义关系只负责连线，不参与坐标计算。
   *
   * 与扇面图（computeClusteredSemanticPositionsV1）的关键区别：
   * v1 的极坐标原点落在整张画布的中心，全部章节共享同一组同心圆，于是从中心
   * 向外长成放射状扇面，两种模式构图正面撞车；这里极坐标原点落在“星系自身”，
   * 每个章节是一个自洽的圆形团块，才有参考图那种一簇一簇的星群观感。
   */
  function computeGalaxyClusterPositions(nodes: GraphNode[], edges: GraphEdge[]) {
    const result = new Map<string, { x: number; y: number }>()
    visualLevelMap.clear()
    if (!nodes.length) return result

    // 布局用的节点半径，与 clusteredNodeStyle 里 compactGalaxy 的基准直径对齐（略放大作安全边距）。
    const GALAXY_RADII = [46, 37, 31, 27]
    const radiusOf = (id: string) => GALAXY_RADII[Math.min(visualLevelMap.get(id) ?? 3, 3)]
    /** 稳定哈希 → [0,1)：只用于确定性的轻微相位抖动，保证每次布局结果完全一致。 */
    const hashUnit = (value: string) => {
      let hash = 2166136261
      for (let index = 0; index < value.length; index += 1) {
        hash ^= value.charCodeAt(index)
        hash = Math.imul(hash, 16777619)
      }
      return ((hash >>> 0) % 100000) / 100000
    }
    const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5))

    const ids = new Set(nodes.map(node => node.id))
    const labelOf = new Map(nodes.map(node => [node.id, node.label || node.id]))
    const parent = new Map<string, string>()
    const children = new Map<string, string[]>()
    const priorityOf = (relation: string) => relation === 'CONTAINS' ? 0 : 1
    const hierarchy = edges
      .filter(edge => ids.has(edge.source) && ids.has(edge.target)
        && (edge.relation === 'CONTAINS' || edge.relation === 'SUB_CONCEPT'))
      .sort((a, b) => priorityOf(a.relation) - priorityOf(b.relation)
        || `${labelOf.get(a.source)}\u0000${labelOf.get(a.target)}`
          .localeCompare(`${labelOf.get(b.source)}\u0000${labelOf.get(b.target)}`, 'zh-CN'))

    // 多父级只取一个稳定主父级（CONTAINS 优先），其余边照常显示但不参与坐标约束。
    for (const edge of hierarchy) {
      if (edge.source === edge.target || parent.has(edge.target)) continue
      let cursor: string | undefined = edge.source
      let cyclic = false
      while (cursor) {
        if (cursor === edge.target) { cyclic = true; break }
        cursor = parent.get(cursor)
      }
      if (cyclic) continue
      parent.set(edge.target, edge.source)
      const list = children.get(edge.source) || []
      list.push(edge.target)
      children.set(edge.source, list)
    }
    children.forEach(list => list.sort((a, b) =>
      (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))

    const sizeMemo = new Map<string, number>()
    const subtreeSize = (id: string): number => {
      const cached = sizeMemo.get(id)
      if (cached != null) return cached
      const value = 1 + (children.get(id) || []).reduce((sum, child) => sum + subtreeSize(child), 0)
      sizeMemo.set(id, value)
      return value
    }

    deriveVisualLevels(nodes, hierarchy)

    const roots = nodes.map(node => node.id).filter(id => !parent.has(id))
      .sort((a, b) => subtreeSize(b) - subtreeSize(a)
        || (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    // 体量最大的根作为中央枢纽（参考图中央那颗亮星），它的每个“有下辖章节的子节点”
    // 各自成为一个星系；其余游离的根按叶子处理，挂到语义邻居外侧，避免散成一圈孤点。
    const hub = roots.length && subtreeSize(roots[0]) >= 3 ? roots[0] : null
    const hubChildren = hub ? (children.get(hub) || []) : []
    const hubSatellites = hubChildren.filter(id => !(children.get(id) || []).length)
    const coreList = hub
      ? [
          ...hubChildren.filter(id => (children.get(id) || []).length),
          ...roots.filter(id => id !== hub && (children.get(id) || []).length),
        ]
      : roots.filter(id => (children.get(id) || []).length)

    const claimed = new Set<string>()
    if (hub) {
      claimed.add(hub)
      hubSatellites.forEach(id => claimed.add(id))
    }

    type Galaxy = {
      core: string
      positions: Map<string, { x: number; y: number }>
      radius: number
    }
    const galaxies: Galaxy[] = []

    for (const core of coreList) {
      const members: string[] = []
      const depthOf = new Map<string, number>()
      const collect = (id: string, depth: number) => {
        if (claimed.has(id)) return
        claimed.add(id)
        members.push(id)
        depthOf.set(id, depth)
        ;(children.get(id) || []).forEach(child => collect(child, depth + 1))
      }
      collect(core, 0)
      if (!members.length) continue

      const maxDepth = Math.max(...depthOf.values())
      const layers: string[][] = []
      for (let depth = 0; depth <= maxDepth; depth += 1) {
        layers.push(members.filter(id => depthOf.get(id) === depth))
      }

      // 轨道半径：既保证父子层之间有足够径向间距，又保证该层节点沿轨道排开一圈的周长够用。
      const orbit: number[] = [0]
      for (let depth = 1; depth <= maxDepth; depth += 1) {
        const ringRadius = GALAXY_RADII[Math.min(depth, 3)]
        const previousRadius = GALAXY_RADII[Math.min(depth - 1, 3)]
        // ×1.2 的余量留给不同父节点之间的组间空隙，避免同层弧段互相挤占。
        const circumference = layers[depth].reduce((sum, id) => sum + radiusOf(id) * 2 + 30, 0) * 1.2
        orbit.push(Math.max(
          orbit[depth - 1] + previousRadius + ringRadius + 34,
          circumference / (Math.PI * 2),
        ))
      }

      const angleOf = new Map<string, number>()
      const positions = new Map<string, { x: number; y: number }>()
      const phase = hashUnit(core) * Math.PI * 2
      angleOf.set(core, phase)
      positions.set(core, { x: 0, y: 0 })

      for (let depth = 1; depth <= maxDepth; depth += 1) {
        const list = layers[depth]
        if (!list.length) continue
        const ring = orbit[depth]
        const gapOf = (a: string, b: string) => (radiusOf(a) + radiusOf(b) + 24) / ring
        // 同层节点按父节点分组：每个父节点占一段弧，弧的顺序由父节点的角度决定，
        // 组内节点沿弧排开 —— 于是“子节点环绕父节点”，形成一层层的星环而不是单侧长尾。
        const groups = new Map<string, string[]>()
        list.forEach(id => {
          const key = parent.get(id) || ''
          const bucket = groups.get(key) || []
          bucket.push(id)
          groups.set(key, bucket)
        })
        groups.forEach(bucket => bucket.sort((a, b) =>
          (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN')))
        const orderedGroups = [...groups.entries()].sort((a, b) =>
          (angleOf.get(a[0]) ?? 0) - (angleOf.get(b[0]) ?? 0))
        const innerNeed = orderedGroups.map(([, bucket]) => bucket.reduce((sum, id, index) =>
          index ? sum + gapOf(bucket[index - 1], id) : sum, 0))
        const outerNeed = orderedGroups.map(([, bucket], index) => {
          if (!index) return 0
          const previous = orderedGroups[index - 1][1]
          return gapOf(previous[previous.length - 1], bucket[0]) * 1.55
        })
        const used = innerNeed.reduce((sum, value) => sum + value, 0)
          + outerNeed.reduce((sum, value) => sum + value, 0)
        // 富余角度按组内节点数摊回，让该层铺满整圈；不足时不加，靠局部推挤兜底。
        const slack = Math.max(0, Math.PI * 2 - used)
        let cursor = phase + depth * .42
        orderedGroups.forEach(([, bucket], index) => {
          const span = innerNeed[index] + outerNeed[index] + slack * bucket.length / list.length
          const lead = Math.max(0, (span - innerNeed[index]) / 2)
          let angle = cursor + outerNeed[index] + lead
          bucket.forEach((id, position) => {
            if (position) angle += gapOf(bucket[position - 1], id)
            angleOf.set(id, angle)
            positions.set(id, { x: Math.cos(angle) * ring, y: Math.sin(angle) * ring })
          })
          cursor += span
        })
      }

      let radius = 0
      positions.forEach((pos, id) => {
        radius = Math.max(radius, Math.hypot(pos.x, pos.y) + radiusOf(id))
      })
      galaxies.push({ core, positions, radius: radius + 34 })
    }

    // 星系落位：候选点沿黄金角螺旋向外试探，取第一个与已放置星系不重叠的位置。
    const placed: { x: number; y: number; radius: number }[] = []
    if (hub) {
      result.set(hub, { x: 0, y: 0 })
      if (hubSatellites.length) {
        // 枢纽直属叶子绕枢纽排一圈近轨道，作为“星系核”的行星环。
        const orbit = Math.max(
          radiusOf(hub) + 62,
          hubSatellites.reduce((sum, id) => sum + radiusOf(id) * 2 + 30, 0) / (Math.PI * 2),
        )
        const phase = hashUnit(hub) * Math.PI * 2
        hubSatellites.forEach((id, index) => {
          const angle = phase + Math.PI * 2 * index / hubSatellites.length
          result.set(id, { x: Math.cos(angle) * orbit, y: Math.sin(angle) * orbit })
        })
        placed.push({ x: 0, y: 0, radius: orbit + 46 })
      } else {
        placed.push({ x: 0, y: 0, radius: radiusOf(hub) + 68 })
      }
    }
    const ordered = [...galaxies].sort((a, b) => b.radius - a.radius
      || (labelOf.get(a.core) || a.core).localeCompare(labelOf.get(b.core) || b.core, 'zh-CN'))
    // 星系落位：所有星系摆到同一层环绕中心的轨道上，轨道半径取“刚好容下全部星系且彼此
    // 不重叠”的最小值，并按自身尺寸分摊角度。相比黄金角螺旋，不会出现忽远忽近的大片空白；
    // 再叠加确定性的半径抖动，保留星群疏密不一的自然感。
    const center = hub
      ? { x: 0, y: 0, radius: placed[0]?.radius ?? radiusOf(hub) + 68 }
      : null
    let ringGalaxies = ordered
    if (!center && ordered.length > 1) {
      // 没有中央枢纽时，体量最大的星系居中，其余环绕它分布。
      const first = ordered[0]
      first.positions.forEach((pos, id) => result.set(id, { x: pos.x, y: pos.y }))
      placed.push({ x: 0, y: 0, radius: first.radius })
      ringGalaxies = ordered.slice(1)
    }
    if (ringGalaxies.length) {
      const clusterGap = 36
      const totalArc = ringGalaxies.reduce((sum, galaxy) => sum + galaxy.radius * 2 + clusterGap, 0)
      const maxRadius = Math.max(...ringGalaxies.map(galaxy => galaxy.radius))
      const orbit = Math.max(
        (placed[0]?.radius ?? 0) + maxRadius + 52,
        totalArc / (Math.PI * 2),
      )
      let cursor = hashUnit(ringGalaxies[0].core) * Math.PI * 2
      ringGalaxies.forEach(galaxy => {
        const span = (galaxy.radius * 2 + clusterGap) / orbit
        const angle = cursor + span / 2
        const distance = orbit * (1 + (hashUnit(`${galaxy.core}\u0000d`) - .5) * .06)
        const centerX = Math.cos(angle) * distance
        const centerY = Math.sin(angle) * distance
        placed.push({ x: centerX, y: centerY, radius: galaxy.radius })
        galaxy.positions.forEach((pos, id) => {
          result.set(id, { x: centerX + pos.x, y: centerY + pos.y })
        })
        cursor += span
      })
    }

    // 没有层级归属、只挂语义关系的“散星”贴到关联邻居的外侧，
    // 既不破坏星系结构，也不会孤零零地飘在星系团之外。
    const adjacency = new Map<string, string[]>()
    edges.forEach(edge => {
      if (!ids.has(edge.source) || !ids.has(edge.target) || edge.source === edge.target) return
      const source = adjacency.get(edge.source) || []
      source.push(edge.target)
      adjacency.set(edge.source, source)
      const target = adjacency.get(edge.target) || []
      target.push(edge.source)
      adjacency.set(edge.target, target)
    })
    const floating = nodes.map(node => node.id).filter(id => !result.has(id))
      .sort((a, b) => (adjacency.get(b)?.length || 0) - (adjacency.get(a)?.length || 0)
        || (labelOf.get(a) || a).localeCompare(labelOf.get(b) || b, 'zh-CN'))
    const outermost = Math.max(...placed.map(item => Math.hypot(item.x, item.y) + item.radius), 640)
    floating.forEach((id, index) => {
      const anchors = (adjacency.get(id) || []).filter(other => result.has(other))
        .sort((a, b) => (adjacency.get(b)?.length || 0) - (adjacency.get(a)?.length || 0))
      if (!anchors.length) {
        const angle = -Math.PI / 2 + index * GOLDEN_ANGLE
        result.set(id, {
          x: Math.cos(angle) * (outermost + 140),
          y: Math.sin(angle) * (outermost + 140),
        })
        return
      }
      const anchorPos = result.get(anchors[0])!
      const outward = Math.hypot(anchorPos.x, anchorPos.y) > 1
        ? Math.atan2(anchorPos.y, anchorPos.x)
        : hashUnit(anchors[0] + id) * Math.PI * 2
      const angle = outward + (hashUnit(id) - .5) * .9
      const offset = radiusOf(anchors[0]) + radiusOf(id) + 38
      result.set(id, {
        x: anchorPos.x + Math.cos(angle) * offset,
        y: anchorPos.y + Math.sin(angle) * offset,
      })
    })

    // 有限次小幅推挤兜底：只解开挂靠节点造成的局部粘连，不改变星系整体形态。
    const orderedIds = nodes.map(node => node.id).filter(id => result.has(id))
    for (let pass = 0; pass < 6; pass += 1) {
      let moved = false
      for (let i = 0; i < orderedIds.length; i += 1) {
        for (let j = i + 1; j < orderedIds.length; j += 1) {
          const aId = orderedIds[i]
          const bId = orderedIds[j]
          const a = result.get(aId)!
          const b = result.get(bId)!
          const dx = b.x - a.x
          const dy = b.y - a.y
          if (Math.abs(dx) > 200 || Math.abs(dy) > 200) continue
          const distance = Math.max(.001, Math.hypot(dx, dy))
          const minimum = radiusOf(aId) + radiusOf(bId) + 22
          if (distance >= minimum) continue
          const shift = Math.min(9, (minimum - distance) / 2 + .5)
          const ux = dx / distance
          const uy = dy / distance
          if (aId !== hub) { a.x -= ux * shift; a.y -= uy * shift }
          if (bId !== hub) { b.x += ux * shift; b.y += uy * shift }
          moved = true
        }
      }
      if (!moved) break
    }
    return result
  }

  function computeClusteredSemanticPositions(nodes: GraphNode[], edges: GraphEdge[]) {
    return isCompactGalaxy()
      ? computeGalaxyClusterPositions(nodes, graphStore.edges)
      : isClusteredV2()
      ? computeClusteredSemanticPositionsV2(nodes, edges)
      : computeClusteredSemanticPositionsV1(nodes, edges)
  }

  async function renderStaticClustered(optimizeCurves = isClusteredV2()) {
    const g = graphInstance.value
    if (!g || graphStore.nodes.length === 0) return
    const layoutData = buildContainsLayoutData()
    computeClusteredSemanticPositions(layoutData.nodes, layoutData.edges)
      .forEach((pos, id) => positionMap.set(id, pos))
    curveRoutingOptimized = optimizeCurves
    const { visibleNodes, visibleEdges } = graphStore
    freezeGraphMotion(g)
    g.setData({
      nodes: toG6Nodes(visibleNodes),
      edges: toG6Edges(visibleEdges, visibleNodes.length > 50, new Set(visibleNodes.map(n => n.id))),
    })
    await g.render()
    freezeGraphMotion(g)
    capturePositions()
    fitView(false)
  }

  /** 用已固定节点坐标重绘当前可见集，只更新优化后的弧线，不再运行布局。 */
  async function redrawOptimizedCurves(nodes: GraphNode[], edges: GraphEdge[]) {
    const g = graphInstance.value as any
    if (!g) return
    curveRoutingOptimized = true
    freezeGraphMotion(g)
    const edgeData = toG6Edges(edges, nodes.length > 50, new Set(nodes.map(n => n.id)))
    // setData + element.draw 对已存在元素可能只做创建、不重新读取曲率。
    // updateEdgeData 会把 type/curveOffset 直接提交到现有边模型，再由 draw 增量重绘。
    g.updateEdgeData(edgeData.map((edge: any) => ({
      id: edge.id,
      type: 'quadratic',
      data: edge.data,
      style: {
        curvePosition: .5,
        curveOffset: edge.style.curveOffset,
        stroke: edge.style.stroke,
        lineWidth: edge.style.lineWidth,
        lineDash: edge.style.lineDash,
        endArrow: edge.style.endArrow,
      },
    })))
    await Promise.resolve(g.draw())
    freezeGraphMotion(g)
  }

  /** 立即终止布局与视口动画；保留当前坐标和当前视口。 */
  function freezeGraphMotion(g: any = graphInstance.value) {
    if (!g) return
    try { g.stopLayout?.() } catch { /* 当前没有运行中的布局 */ }
    try { g.context?.viewport?.cancelAnimation?.() } catch { /* 无视口动画 */ }
    // G6 v5.1.1 已移除 preset 布局；坐标已在节点数据中，无需 setLayout
  }

  // ======== 节点数量推断性能等级 ========
  // 基线：仅按总节点数定，避免大图整体过大（不再直接当最终尺寸）
  function getNodeBaseSize(count: number) {
    if (count <= 20) return 36
    if (count <= 50) return 30
    if (count <= 100) return 24
    return 20
  }
  function getNodeBaseFontSize(count: number) {
    if (count <= 20) return 12
    if (count <= 50) return 11
    if (count <= 100) return 10
    return 9
  }
  // ======== 位置记忆：把当前画布节点坐标存入 positionMap ========
  function capturePositions() {
    const g = graphInstance.value
    if (!g) return
    const validIds = new Set(graphStore.nodes.map((n) => n.id))
    for (const nd of g.getNodeData() as any[]) {
      if (!validIds.has(nd.id)) continue
      const s = nd?.style
      if (s && typeof s.x === 'number' && typeof s.y === 'number') {
        positionMap.set(nd.id, { x: s.x, y: s.y })
      }
    }
    _savePositions()  // 持久化到 localStorage，刷新后保持布局一致
  }

  // 构建布局数据：所有节点都必须参与坐标预计算，层级边负责约束主要排列。
  // 旧实现只纳入 CONTAINS/SUB_CONCEPT 的端点；当课程还包含孤立节点或只有
  // PREREQUISITE 的节点时，它们会永久“缺坐标”，每次更新都重跑布局并移动视口。
  function buildContainsLayoutData() {
    const containEdges = graphStore.edges.filter(
      e => e.relation === 'CONTAINS' || e.relation === 'SUB_CONCEPT'
    )
    return { nodes: graphStore.nodes, edges: containEdges }
  }

  /**
   * 节点优化布局：对「当前可见集」重新跑一次冷启动 radial，使节点重新分布。
   *
   * 实现要点（为什么这次可靠且可见）：
   * - 直接对可见集 setData(ignorePosition=true) 做冷启动，再 await g.render()。
   *   render 在 G6 v5 中必然执行布局并把坐标写回数据模型——这是 init 首次渲染
   *   实际跑通的机制，比 g.layout()+once('afterlayout')（setData 后易失触发）可靠。
   * - 不再有“子图布局 → 切回可见集靠 draw 更新位置”这一环：draw 对已渲染实例
   *   不会重读 style.x/y，正是上一版“无报错却无变化”的根因。这里 render 本身就
   *   画出重排后的可见集，节点必然移动，按钮可见生效。
   * - capturePositions() 把新坐标写回 positionMap，保持后续展开/折叠/拖拽一致。
   * - 完全展开时可见集 == CONTAINS 子图，结果与默认布局一致；折叠后则对当前可见
   *   节点重新铺开（即“优化”本意），不在默认布局与优化结果间强行等同。
   */
  async function relayoutVisible() {
    const g = graphInstance.value
    if (!g || !isReady.value) return
    const epoch = lifecycleEpoch
    const { visibleNodes: vn, visibleEdges: ve } = graphStore
    if (vn.length === 0) return

    // 新版分簇布局与径向布局都使用无迭代的静态坐标算法。
    if (isClusteredLayout()) {
      try { await renderStaticClustered(true) } catch (error) {
        console.warn('[useGraph] 清晰知识图谱优化失败:', error)
      }
      return
    }
    if (graphStore.layoutMode === 'radial' || graphStore.layoutMode === 'radial-classic') {
      const variant = graphStore.layoutMode === 'radial-classic' ? 'classic' : 'compact'
      try { await renderStaticRadial(vn, ve, true, variant) } catch (error) {
        console.warn('[useGraph] 径向节点优化失败:', error)
      }
      return
    }
    g.setLayout(getLayoutConfig('tree', vn.length))
    g.setData({
      nodes: toG6Nodes(vn, false, true),
      edges: toG6Edges(ve, vn.length > 50, new Set(vn.map(n => n.id))),
    })
    // await render()：布局必然完成，render 同时画出重排后的可见集（节点可见移动）
    try {
      await g.render()
    } catch (error) {
      if (!disposed && epoch === lifecycleEpoch) {
        console.warn('[useGraph] 可见节点重排失败:', error)
      }
      return
    }
    if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== g) return
    capturePositions()
    // 布局只执行一次；后续任何 render/setData 都使用固定坐标，避免再次漂移。
    freezeGraphMotion(g)
    await redrawOptimizedCurves(vn, ve)
    // 首次打开时立即适配视口，避免画布先出现在布局初始位置，随后再向右滑动。
    fitView(false)
  }

  /**
   * 恢复课程默认布局：忽略所有手动拖拽/发布坐标，对完整层级子图重新执行一次
   * 确定性的上下分层布局，完成后立刻切回 preset，因此不会持续漂移。
   * 当前展开/收起状态保持不变，只恢复节点的默认位置与视口。
   */
  async function resetDefaultLayout() {
    const g = graphInstance.value
    if (!g || !isReady.value) return
    const epoch = lifecycleEpoch
    const layoutData = buildContainsLayoutData()
    if (layoutData.nodes.length === 0) return

    _clearPositions()
    curveRoutingOptimized = false
    graphStore.setLayoutMode('tree')
    g.setLayout(getLayoutConfig('tree', layoutData.nodes.length))
    g.setData({
      nodes: toG6Nodes(layoutData.nodes, false, true),
      edges: toG6Edges(
        layoutData.edges,
        layoutData.nodes.length > 50,
        new Set(layoutData.nodes.map(n => n.id)),
      ),
    })
    try {
      await g.render()
    } catch (error) {
      if (!disposed && epoch === lifecycleEpoch) {
        console.warn('[useGraph] 恢复默认布局失败:', error)
      }
      return
    }
    if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== g) return

    capturePositions()
    freezeGraphMotion(g)
    const { visibleNodes: vn, visibleEdges: ve } = graphStore
    g.setData({
      nodes: toG6Nodes(vn),
      edges: toG6Edges(ve, vn.length > 50, new Set(vn.map(n => n.id))),
    })
    const element = (g as any)?.context?.element
    if (element && typeof element.draw === 'function') {
      element.draw({ type: 'render' })
    } else {
      await g.render()
    }
    fitView(false)
  }

  /**
   * 用全量 CONTAINS 子图重新跑一次 dagre，把所有节点坐标写入 positionMap，
   * 然后切回当前可见集（不重排）。用于：① init 首次布局；② 教师端增删节点后新增节点缺坐标。
   */
  async function precomputeLayout() {
    const g = graphInstance.value
    if (!g || layoutPrecomputeRunning) return
    layoutPrecomputeRunning = true
    const epoch = lifecycleEpoch
    const layoutData = buildContainsLayoutData()
    try {
      freezeGraphMotion(g)
      if (isClusteredLayout()) {
        computeClusteredSemanticPositions(layoutData.nodes, layoutData.edges)
          .forEach((pos, id) => positionMap.set(id, pos))
        const { visibleNodes: vn, visibleEdges: ve } = graphStore
        g.setData({
          nodes: toG6Nodes(vn),
          edges: toG6Edges(ve, vn.length > 50, new Set(vn.map(n => n.id))),
        })
        await g.render()
        if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== g) return
        freezeGraphMotion(g)
        capturePositions()
        fitView(false)
        return
      }
      g.setLayout(getLayoutConfig('tree', layoutData.nodes.length))
      g.setData({
        nodes: toG6Nodes(layoutData.nodes, false, true),
        edges: toG6Edges(layoutData.edges, false, new Set(layoutData.nodes.map((n: any) => n.id))),
      })
      await g.render()
      if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== g) return
      capturePositions()
      freezeGraphMotion(g)
      const { visibleNodes: vn, visibleEdges: ve } = graphStore
      g.setData({
        nodes: toG6Nodes(vn),
        edges: toG6Edges(ve, vn.length > 50, new Set(vn.map(n => n.id))),
      })
      const element = (g as any)?.context?.element
      if (element && typeof element.draw === 'function') {
        await Promise.resolve(element.draw({ type: 'render' }))
      } else {
        await g.render()
      }
      freezeGraphMotion(g)
      fitView(false)
    } catch (error: unknown) {
      // HMR/路由切换会销毁旧实例；其尚未完成的布局拒绝属于预期取消。
      if (!disposed && epoch === lifecycleEpoch) {
        console.warn('[useGraph] 预计算布局失败:', error)
      }
    } finally {
      layoutPrecomputeRunning = false
    }
  }

  // ======== 初始化 G6 实例 ========
  async function init(forceRelayout = false) {
    if (!containerRef.value) return

    // 记录用户对视口的主动操作（幂等挂载，避免多次 init 累积监听）。
    // 拖拽画布 / 滚轮缩放后，正在进行的自动适配会主动让路。
    const containerEl: any = containerRef.value
    if (containerEl && !containerEl.__viewportTouchBound) {
      containerEl.__viewportTouchBound = true
      const markTouched = () => { layoutFitToken += 1 }
      containerEl.addEventListener('pointerdown', markTouched, { passive: true })
      containerEl.addEventListener('wheel', markTouched, { passive: true })
    }

    disposed = false
    const epoch = ++lifecycleEpoch
    // 清理运行时/热更新遗留的动态布局值，保证首次渲染也不会启动迭代模拟。
    if (!['galaxy-compact', 'clustered-v2', 'clustered', 'tree', 'radial', 'radial-classic'].includes(graphStore.layoutMode)) {
      graphStore.setLayoutMode('tree')
    }
    try {
    isReady.value = false
    // 销毁旧实例，避免内存泄漏和重复渲染
    if (graphInstance.value) {
      removeHoverContainerListener?.()
      removeHoverContainerListener = null
      try {
        graphInstance.value.destroy()
      } catch { /* 忽略销毁错误 */ }
      graphInstance.value = null
    }

    const { visibleNodes, visibleEdges } = graphStore
    const nodeCount = visibleNodes.length
    const isLargeGraph = nodeCount > 50
    // init 是角标的权威渲染点：记录当前签名，避免随后的 watch 重复重绘。
    prevBadgeSignature = badgeSignature()

    // 预加载：先用”全量层级子图”跑一次布局，缓存所有节点坐标。
    // 若 localStorage 中已有完整缓存 → 跳过布局计算，直接用 preset 渲染。
    const layoutData = buildContainsLayoutData()
    deriveVisualLevels(layoutData.nodes, layoutData.edges)
    // 发布快照坐标优先级高于学生端本地缓存；教师端仍恢复自己手动编辑的坐标。
    // 从工具栏切换布局时必须重新计算坐标。继续复用当前 G6 实例或旧坐标，
    // 会让上一种布局的 renderer / layout 异步任务残留，表现为画布空白、
    // 布局没有变化，直到整页刷新并重建实例后才显示。
    const hasCached = forceRelayout
      ? false
      : (_restorePublishedPositions() || _restorePositions())
    let allCached = hasCached && layoutData.nodes.every((n: any) => positionMap.has(n.id))
    if (isClusteredLayout()) {
      // v2 首次渲染即启用避交叉弧线路由；v1 保持原行为，便于准确回退对比。
      curveRoutingOptimized = isClusteredV2()
      // 即使坐标来自缓存也必须重新推导视觉层级，否则刷新后无 structure_level
      // 的节点会全部退化成一级蓝色大圆。
      const computed = computeClusteredSemanticPositions(layoutData.nodes, layoutData.edges)
      if (!allCached) computed.forEach((pos, id) => positionMap.set(id, pos))
      allCached = layoutData.nodes.every((n: any) => positionMap.has(n.id))
    }
    // 首次进入页面时也要兑现已保存的径向模式；若没有坐标缓存，直接同步
    // 计算静态坐标并跳过 G6 布局，避免先闪成上下分层再重新排布。
    if (!allCached && (graphStore.layoutMode === 'radial' || graphStore.layoutMode === 'radial-classic')) {
      const variant = graphStore.layoutMode === 'radial-classic' ? 'classic' : 'compact'
      computeStaticRadialPositions(layoutData.nodes, layoutData.edges, variant)
        .forEach((pos, id) => positionMap.set(id, pos))
      allCached = layoutData.nodes.every((n: any) => positionMap.has(n.id))
    }

    const data = {
      nodes: toG6Nodes(layoutData.nodes, false, !allCached),  // 有缓存就用缓存坐标
      edges: toG6Edges(layoutData.edges, false, new Set(layoutData.nodes.map((n: any) => n.id))),
    }

    const behaviors: any[] = []
    if (options.panCanvas !== false) {
      behaviors.push({
        type: 'drag-canvas',
        // 只允许从真正的画布空白处开始拖动，避免节点/标签事件同时带动画布。
        enable: (event: any) => event?.targetType === 'canvas',
        animation: false,
        // 松手后立即取消任何残留视口动画，确保画布只在人手拖动时移动。
        onFinish: () => freezeGraphMotion(),
      })
    }
    behaviors.push(
      // G6 v5 默认 trigger: [] 不绑定任何滚轮事件，必须显式声明才能滚轮缩放。
      // ⚠️ 关键坑（v5.1.1）：zoom-canvas 的 bindEvents 里，只要 trigger 数组包含 'pinch'，
      //    就会进入“仅绑定 pinch”分支而完全忽略 'wheel'，导致桌面滚轮缩放失效。
      //    因此桌面端只能用纯 ['wheel']；触控板双指捏合在浏览器中本就映射为 ctrl+wheel，
      //    同样走 wheel 分支，所以 ['wheel'] 已兼顾滚轮与捏合。
      // animation:false 避免快速滚轮时缩放动画堆积造成卡顿。
      { type: 'zoom-canvas', sensitivity: 1, animation: false, trigger: ['wheel'] },
    )

    // 节点默认锁定；只有显式开启时才允许拖动。
    if (!options.readOnly && options.draggableNodes === true) {
      behaviors.push({
        type: 'drag-element',
        // 不使用内置 shadow 预览：G6 v5 的 drag-element shadow 硬编码为「矩形」幽灵框
        // （drag-element.js 的 createShadow 用 new Rect(...)），无法配置成圆，且矩形是按
        // 节点 bbox 生成的、比圆形节点更大，拖拽时会出现一个不协调的矩形“选中框”。
        // 改为 shadow:false 后，拖拽时由「真实节点」直接跟随光标移动——
        // 节点本身是圆、尺寸精确等于该节点（含按度数缩放的 __vizSize），
        // 即“与节点大小相同的圆”随光标移动，彻底去掉矩形框。
        shadow: false,
        animation: false,       // 关闭拖拽动画减少计算
      })
    }

    // 注意：不要启用 optimize-viewport-transform。
    // 该行为会在每次 viewport transform（拖拽画布/缩放/拖拽节点）时
    // 对全部节点反复 setVisibility 切换显隐，与 drag-element/drag-canvas
    // 叠加会触发重渲染死锁，导致“一拖拽就卡死”。

    const graph = new Graph({
      container: containerRef.value,
      width: containerRef.value.clientWidth,
      height: containerRef.value.clientHeight,
      data,
      // 若 localStorage 有完整坐标缓存 → 跳过布局计算，用预制坐标直接渲染
      // G6 v5.1.1 移除 preset 布局：坐标已在 toG6Nodes 中设置，layout undefined 即跳过重算
      layout: allCached
        ? (undefined as any)
        : getLayoutConfig(graphStore.layoutMode, nodeCount),
      behaviors,
      autoFit: false,
      animation: false,
      autoResize: false,           // 自行通过 ResizeObserver 控制尺寸
      // 高 DPI 屏下降低渲染像素比，大图限制到 1（4~9 倍性能提升）
      devicePixelRatio: isLargeGraph ? 1 : (nodeCount > 20 ? 1.5 : Math.min(window.devicePixelRatio || 1, 2)),
      // 平行边自动处理：同 source-target 的多条边（如 CONTAINS + PREREQUISITE 共存时）
      // bundle 模式自动将平行边设为 quadratic 并按 ±distance 分开，避免完全重叠。
      // 注意：transform 会覆盖平行边的 curveOffset（改用 distance 分配），但关系类型
      // 仍通过 stroke 颜色和 lineDash 区分，不影响辨识。
      // 自定义弧线路由已经处理平行边分道；关闭该 transform，避免它在渲染前
      // 再次覆盖每条边计算出的 curveOffset。
      transforms: [],
      node: {
        type: 'circle',
        style: {
          size: (d: any) => (d?.data?.__vizSize) || getNodeBaseSize(nodeCount),
          // 错题角标：数据挂在节点 data 上，样式必须经由函数式回调读取
          // （与 __vizSize 同一口径，静态 node.style 会覆盖数据级 style）。
          badges: (d: any) => d?.data?.__vizBadges || [],
          // 与数据级基础样式双重声明，确保所有 renderer 清除 dimmed 后恢复原色。
          opacity: 1,
        },
        state: {
          selected: {
            opacity: 1,
            stroke: '#1D4ED8',
            lineWidth: 5,
            shadowColor: '#60A5FA',
            shadowBlur: 24,
          },
          highlighted: {
            opacity: 1,
            stroke: '#F59E0B',
            lineWidth: 5,
            shadowColor: '#FBBF24',
            shadowBlur: 24,
          },
          hovered: {
            opacity: 1,
            stroke: '#2563EB',
            lineWidth: 6,
            shadowColor: '#3B82F6',
            shadowBlur: 28,
          },
          relatedHover: {
            opacity: 1,
            lineWidth: 4,
            shadowColor: '#93C5FD',
            shadowBlur: 16,
          },
          dimmed: {
            // 仅在悬停/聚焦期间压暗无关节点；状态清除后自动回退到基础清晰色。
            opacity: .22,
          },
        },
      },
      edge: {
        // line（直线）改为 quadratic（二次贝塞尔曲线）：
        // 分层布局中弧线不会交叉，且不同关系类型用不同 curveOffset 区分。
        // curvePosition 0.5 = 控制点在两端连线中点（G6 默认值，显式声明便于维护）
        type: 'quadratic',
        style: {
          lineWidth: (d: any) => Number(d?.data?.__lineWidth ?? Math.max(1, 1.5 - nodeCount * 0.003)),
          opacity: (d: any) => Number(d?.data?.__opacity ?? .88),
          curvePosition: 0.5,
          curveOffset: (d: any) => Number(d?.data?.__curveOffset ?? 35),
          labelText: '',
          shadowBlur: 0,
          shadowColor: 'transparent',
        },
        state: {
          highlighted: {
            stroke: '#F59E0B',
            lineWidth: 4,
            opacity: 1,
            shadowColor: '#FBBF24',
            shadowBlur: 12,
          },
          relatedHover: isClusteredLayout() ? {
            opacity: 1,
            lineWidth: (d: any) => Number(d?.data?.__lineWidth ?? 1.25),
            shadowColor: (d: any) => d?.data?.__stroke || '#60A5FA',
            shadowBlur: 10,
            labelText: (d: any) => d?.data?.label || '',
            labelFill: '#475569',
            labelFontSize: 13,
            labelFontWeight: 400,
            // 标签保持普通文字，不跟随关系线发光。
            labelShadowBlur: 0,
            labelShadowColor: 'transparent',
            labelAutoRotate: false,
            labelOffsetY: -13,
            labelTextAlign: 'center',
            labelTextBaseline: 'middle',
            labelZIndex: 10,
            labelPointerEvents: 'none',
            labelBackground: false,
          } : {
            opacity: 1,
            lineWidth: 4,
            labelText: (d: any) => d?.data?.label || '',
            labelFill: '#475569',
            labelFontSize: 13,
            labelFontWeight: 400,
            // 标签保持水平并移到关系线一侧，避免线穿过文字。
            labelAutoRotate: false,
            labelOffsetY: -13,
            labelTextAlign: 'center',
            labelTextBaseline: 'middle',
            labelZIndex: 10,
            labelPointerEvents: 'none',
            labelBackground: false,
          },
          dimmed: {
            // 聚焦时降低无关关系线存在感；移出节点后清除状态并恢复基础透明度。
            opacity: .16,
          },
        },
      },
    })
    graphInstance.value = graph

    // ======== 事件绑定 ========
    // 从事件目标（可能是子图形）向上查找“真实存在”的元素 id。
    // 注意：必须限制向上遍历层数，否则 parent 链在顶端自环时会造成死循环（卡死）。
    // 关键：G6 5.1 起节点内部子图形（key/label 等）也会带 truthy 的自身 id，
    // 若第一个命中就返回会误把子图形 id 当元素 id，导致点击无法定位到节点。
    // 因此只接受确实存在于 nodes/edges 中的元素 id，其余向上继续遍历到容器 group。
    const getElementId = (evt: any): string | undefined => {
      // 仅接受真实存在的节点/边 id，避免把 G6 5.1 节点/边内部子图形（key/label 等）
      // 自身的 truthy id 误当作元素 id，导致点击无法定位到节点/边。
      // 边 id 由 G6 按 "source-target-index" 生成，需直接取自当前渲染数据，不能用 GraphEdge.id。
      const validIds = new Set<string>()
      graphStore.nodes.forEach((n) => validIds.add(n.id))
      graphInstance.value?.getEdgeData?.().forEach((e: any) => {
        if (e?.id != null) validIds.add(String(e.id))
      })
      let el: any = evt?.target
      let depth = 0
      let lastId: string | undefined
      while (el && depth++ < 8) {
        const id = el.id != null ? String(el.id) : ''
        // 记录遍历链上最后一个带 id 的对象（即最顶层 element Group，其 id = 数据 id），
        // 作为兜底——万一对 id 字符串的校验命中不到（如 G6 内部 id 命名差异），
        // 也能回退到 element 自身的数据 id，保证点击可定位。
        if (id) lastId = id
        if (id && validIds.has(id)) return id
        el = el.parentNode || el.parentElement || el.parent || null
      }
      return lastId
    }

    // 选中态维护（避免每次选中触发整图重绘）
    function applySelect(id: string, state: 'selected' | 'highlighted') {
      const g = graphInstance.value
      if (!g) return
      // 选中只应改变样式。先再次声明 preset，阻止尚未结束的旧布局控制器
      // 把状态重绘误当成一次布局更新；节点拖拽行为本身不依赖 layout。
      freezeGraphMotion(g)
      if (persistentSelectedElemId && persistentSelectedElemId !== id) {
        try { safeSetElementState({ [persistentSelectedElemId]: [] }) } catch { /* 忽略 */ }
      }
      persistentSelectedElemId = id
      persistentSelectedState = state
      try { safeSetElementState({ [id]: [state] }) } catch { /* 忽略 */ }
    }
    function clearSelect() {
      const g = graphInstance.value
      if (g && persistentSelectedElemId) {
        try { safeSetElementState({ [persistentSelectedElemId]: [] }) } catch { /* 忽略 */ }
      }
      persistentSelectedElemId = null
      persistentSelectedState = 'selected'
    }

    let hoveredNodeId: string | null = null
    let hoverRevision = 0

    function buildNeighborhoodHoverStates(nodeId: string | null) {
      const states: Record<string, string[]> = {}
      if (!nodeId) {
        graph.getNodeData().forEach((node: any) => {
          const id = String(node.id)
          states[id] = id === persistentSelectedElemId ? [persistentSelectedState] : []
        })
        graph.getEdgeData().forEach((edge: any) => {
          const id = String(edge.id)
          states[id] = id === persistentSelectedElemId ? [persistentSelectedState] : []
        })
        return states
      }

      const relatedNodes = new Set<string>([nodeId])
      const incidentEdges = new Set<string>()
      graph.getEdgeData().forEach((edge: any) => {
        const source = String(edge.source || '')
        const target = String(edge.target || '')
        if (source === nodeId || target === nodeId) {
          relatedNodes.add(source)
          relatedNodes.add(target)
          incidentEdges.add(String(edge.id))
        }
      })
      graph.getNodeData().forEach((node: any) => {
        const id = String(node.id)
        const nodeStates = id === nodeId ? ['hovered'] : relatedNodes.has(id) ? ['relatedHover'] : ['dimmed']
        states[id] = nodeStates
      })
      graph.getEdgeData().forEach((edge: any) => {
        const id = String(edge.id)
        const edgeStates = incidentEdges.has(id) ? ['relatedHover'] : ['dimmed']
        states[id] = edgeStates
      })
      return states
    }

    function commitNeighborhoodHover() {
      const revision = ++hoverRevision
      const result = safeSetElementState(buildNeighborhoodHoverStates(hoveredNodeId))
      // G6 5 的状态绘制可能异步完成。若鼠标已移出，旧的“高亮”提交
      // 完成后必须再次同步最新状态，防止画面永久停留在高亮态。
      void Promise.resolve(result).then(() => {
        if (revision !== hoverRevision) {
          safeSetElementState(buildNeighborhoodHoverStates(hoveredNodeId))
        }
      }).catch(() => undefined)
    }

    function applyNeighborhoodHover(nodeId: string) {
      hoveredNodeId = nodeId
      commitNeighborhoodHover()
    }

    function clearNeighborhoodHover() {
      const hadHover = Boolean(hoveredNodeId)
      hoveredNodeId = null
      // 即使逻辑状态已经是空，也要强制提交一次基础态。G6 的上一帧状态绘制
      // 可能晚于 pointerleave 完成；若在这里提前返回，画面会永久停在 dimmed 状态。
      commitNeighborhoodHover()
      if (hadHover) {
        // 再在下一帧复核一次，覆盖 Canvas/WebGL 后端延迟提交的旧高亮帧。
        requestAnimationFrame(() => {
          if (!hoveredNodeId) commitNeighborhoodHover()
        })
      }
    }

    /**
     * 节点点击不变量：冻结点击瞬间的节点坐标和视口。
     * 即使 G6 插件、浏览器渲染后端或异步布局在事件结束后偷偷提交了一帧，
     * 也只恢复真正发生变化的部分，不对正常画面做额外 draw。
     *
     * 之前该保护只覆盖学生端，教师端点击节点时 setElementState 的异步重绘
     * 仍可能提交旧布局的一帧，表现为整张图缓慢偏移。师生端现在共用同一保护；
     * 它只约束“点击”产生的非预期位移，不影响 drag-element 的手动节点拖拽。
     */
    function createNodeClickInvariant() {
      if (options.mode === 'path') return () => undefined
      const clickedGraph = graph
      const epoch = lifecycleEpoch
      const viewportPosition = [...clickedGraph.getPosition()] as [number, number]
      const viewportZoom = clickedGraph.getZoom()
      const positions = new Map<string, { x: number; y: number }>()
      clickedGraph.getNodeData().forEach((node: any) => {
        const x = node?.style?.x
        const y = node?.style?.y
        if (typeof x === 'number' && typeof y === 'number') positions.set(String(node.id), { x, y })
      })

      return () => {
        if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== clickedGraph) return
        const changedNodes: any[] = []
        clickedGraph.getNodeData().forEach((node: any) => {
          const original = positions.get(String(node.id))
          if (!original) return
          if (Math.abs((node?.style?.x ?? original.x) - original.x) > 0.01
            || Math.abs((node?.style?.y ?? original.y) - original.y) > 0.01) {
            changedNodes.push({ id: node.id, style: { x: original.x, y: original.y } })
            positionMap.set(String(node.id), original)
          }
        })
        if (changedNodes.length) {
          clickedGraph.updateNodeData(changedNodes)
          clickedGraph.draw()
        }

        const currentPosition = clickedGraph.getPosition()
        if (Math.abs(currentPosition[0] - viewportPosition[0]) > 0.01
          || Math.abs(currentPosition[1] - viewportPosition[1]) > 0.01) {
          void clickedGraph.translateTo(viewportPosition, { duration: 0 }).catch(() => undefined)
        }
        if (Math.abs(clickedGraph.getZoom() - viewportZoom) > 0.0001) {
          void clickedGraph.zoomTo(viewportZoom, { duration: 0 }).catch(() => undefined)
        }
      }
    }

    graphInstance.value.on('node:click', (evt: any) => {
      const nodeId = getElementId(evt)
      if (!nodeId) return
      const restoreClickFrame = createNodeClickInvariant()
      // 学生端点击只打开外部详情卡，不修改 G6 元素状态。
      // G6 的 setElementState 会重算带 shadowBlur 的节点包围盒，并重绘关联边，
      // 在部分 Canvas/WebGL 环境中会表现为节点轻微位移。详情卡已经提供明确焦点，
      // 因此学生端完全绕过状态重绘，确保点击前后坐标与视口均零变化。
      if (options.mode !== 'student' && !isClusteredLayout()) {
        applySelect(nodeId, 'selected')
      } else if (isClusteredLayout()) {
        // 清晰知识图谱只允许悬停高亮。点击仍打开详情，但不留下永久选中态。
        clearSelect()
      }
      // 单击只负责选中和打开详情。展开/折叠必须由明确按钮触发，
      // 避免一次普通点击改变可见节点集合，造成整张图“刷新位置”的错觉。
      options.onNodeClick?.(nodeId)
      // Vue 更新详情卡发生在微任务；G6/Canvas 最终绘制发生在随后动画帧。
      queueMicrotask(restoreClickFrame)
      requestAnimationFrame(() => {
        restoreClickFrame()
        requestAnimationFrame(restoreClickFrame)
      })
    })

    graphInstance.value.on('node:pointerenter', (evt: any) => {
      const nodeId = getElementId(evt)
      if (nodeId) applyNeighborhoodHover(nodeId)
    })
    // 某些 Canvas 后端跨过圆内文字子图形时不会再次派发 pointerenter；
    // pointermove 只在目标变化时补一次高亮，保证圆的整个面积都可响应。
    graphInstance.value.on('node:pointermove', (evt: any) => {
      const nodeId = getElementId(evt)
      if (nodeId && nodeId !== hoveredNodeId) applyNeighborhoodHover(nodeId)
    })
    graphInstance.value.on('node:pointerleave', () => clearNeighborhoodHover())
    // 离开节点后可能直接落到边或空白画布；这些位置都不应保持节点高亮。
    graphInstance.value.on('edge:pointerenter', () => clearNeighborhoodHover())
    graphInstance.value.on('canvas:pointerenter', () => clearNeighborhoodHover())
    graphInstance.value.on('edge:pointermove', () => clearNeighborhoodHover())
    graphInstance.value.on('canvas:pointermove', () => clearNeighborhoodHover())

    const hoverContainer = containerRef.value
    let pointerWasOutsideGraph = false
    const handleContainerPointerLeave = () => clearNeighborhoodHover()
    const handleDocumentPointerMove = (event: PointerEvent) => {
      const target = event.target
      const outside = !hoverContainer
        || !(target instanceof Node)
        || !hoverContainer.contains(target)
      // 浏览器偶尔不会把 canvas 内部图形切换转换成可靠的 pointerleave。
      // 监听页面级指针位置，只在“刚离开图谱容器”时兜底清空一次，避免高频重绘。
      if (outside && !pointerWasOutsideGraph) {
        pointerWasOutsideGraph = true
        clearNeighborhoodHover()
      } else if (!outside) {
        pointerWasOutsideGraph = false
      }
    }
    const handleWindowBlur = () => clearNeighborhoodHover()
    hoverContainer?.addEventListener('pointerleave', handleContainerPointerLeave)
    document.addEventListener('pointermove', handleDocumentPointerMove, { passive: true })
    window.addEventListener('blur', handleWindowBlur)
    removeHoverContainerListener = () => {
      hoverContainer?.removeEventListener('pointerleave', handleContainerPointerLeave)
      document.removeEventListener('pointermove', handleDocumentPointerMove)
      window.removeEventListener('blur', handleWindowBlur)
    }

    // 手动拖拽节点后，把新坐标写回 positionMap，避免下次更新时位置被重置
    graphInstance.value.on('node:dragend', (evt: any) => {
      const id = getElementId(evt)
      if (!id) return
      const nd = (graphInstance.value?.getNodeData(id) as any[])?.[0]
      if (nd?.style && typeof nd.style.x === 'number') {
        positionMap.set(id, { x: nd.style.x, y: nd.style.y })
        _savePositions()
      }
    })

    // 关系（边）选中：点击边高亮并回调
    graphInstance.value.on('edge:click', (evt: any) => {
      // 批量模式下禁用边交互
      if (options.disableEdgeClick?.value) return
      const edgeId = getElementId(evt)
      if (!edgeId) return
      if (!isClusteredLayout()) applySelect(edgeId, 'highlighted')
      else clearNeighborhoodHover()
      options.onEdgeClick?.(edgeId)
    })

    if (options.onNodeRightClick) {
      graphInstance.value.on('node:contextmenu', (evt: any) => {
        const nodeId = getElementId(evt)
        if (nodeId) {
          const x = evt?.client?.x ?? evt?.x ?? 0
          const y = evt?.client?.y ?? evt?.y ?? 0
          options.onNodeRightClick?.(nodeId, x, y)
        }
      })
    }

    graphInstance.value.on('canvas:click', () => {
      // 批量模式下不取消选中：黄圈由 batchSelectedIds 驱动，空白点击不应清掉批量选择
      if (!options.batchMode?.value) clearSelect()
      options.onCanvasClick?.()
    })

    await graph.render()
    if (disposed || epoch !== lifecycleEpoch || graphInstance.value !== graph) {
      try { graph.destroy() } catch { /* 已销毁 */ }
      return
    }
    // 首次：全量 CONTAINS 子图 dagre 布局完成，记录所有节点坐标（预加载到 positionMap）
    capturePositions()
    // 初次布局结束后锁定为 preset。后续展开、筛选、染色或兜底 render
    // 只能复用 positionMap 坐标，不能再次触发 dagre/radial 重排。
    freezeGraphMotion(graph)
    // 切到当前可见集（按 expandedSet 过滤），坐标取自 positionMap，draw 不再重排
    graph.setData({
      nodes: toG6Nodes(visibleNodes),
      edges: toG6Edges(visibleEdges, isLargeGraph, new Set(visibleNodes.map(n => n.id))),
    })
    // draw() 是异步提交的（G6 v5 内部按帧推进渲染）。必须 await，
    // 否则调用方（如 changeLayout）在元素尚未落到画布时就 fitView，
    // 会量到空包围盒并把视口算飞 → 表现为「切换布局后画布空白」。
    await Promise.resolve(graph.draw())
    // ⚠️ 关键：上面的 setData 会重新触发 graph 上挂载的 layout（切换布局时
    // layout 非 undefined），它是异步的。必须与 precomputeLayout 保持同一顺序，
    // 在绘制完成后立刻 stopLayout，否则布局会继续移动节点，
    // 让调用方的 fitView 量到仍在变化的包围盒 —— 表现为「切换布局后画布空白 /
    // 图偏到一角，点一次『适应画布』才恢复」。
    freezeGraphMotion(graph)
    isReady.value = true
    // 首次渲染 / 布局重建后统一适配视口。
    // init 只被两处调用（页面挂载、切换布局），所以放在这里可以一次覆盖两条路径，
    // 解决「点进来 / 切换布局后图谱不在画布中间，必须手动点『适应画布』」的问题。
    void fitViewAfterLayout()
    } catch (err) {
      // 若这是已被新一轮 init/HMR 取代的旧任务，静默结束，不能清空新实例。
      if (disposed || epoch !== lifecycleEpoch) return
      // 渲染失败时暴露真实错误，避免被静默吞掉导致页面全空白
      // （例：重复边 id 触发 Edge already exists 会让整个 render 抛错、画布从未创建）
      console.error('[useGraph] 图谱渲染失败:', err)
      if (!disposed) graphInstance.value = null
    }
  }

  // ======== 布局切换 ========
  async function changeLayout(mode: GraphLayout) {
    const stableMode: GraphLayout = mode === 'galaxy-compact'
      ? 'galaxy-compact'
      : mode === 'clustered-v2'
      ? 'clustered-v2'
      : mode === 'clustered'
      ? 'clustered'
      : mode === 'radial-classic'
      ? 'radial-classic'
      : mode === 'radial' ? 'radial' : 'tree'
    graphStore.setLayoutMode(stableMode)

    // 不在同一个 G6 实例上跨 renderer/layout 类型热切换。G6 v5 会保留上一轮
    // 节点/边样式与未结束的布局任务，尤其从 preset（分区/径向）切到 dagre，
    // 或再切回来时容易只剩空画布。受 lifecycleEpoch 保护的 init 会销毁旧实例，
    // 并且 forceRelayout=true 会忽略该模式的历史坐标，效果等同刷新页面但立即完成。
    curveRoutingOptimized = stableMode === 'clustered-v2' || stableMode === 'galaxy-compact'
    positionMap.clear()
    try {
      // 布局切换后所有节点坐标整体重排，必须重新适应视口。
      // 注意：适配已统一收敛到 init() 结尾的 fitViewAfterLayout()，
      // 这里不再重复调用，避免两轮阶梯适配互相叠加。
      await init(true)
    } catch (e) {
      console.warn('[useGraph] 布局切换失败:', e)
    }
  }

  // ======== 数据更新（仅更新样式，不重建实例）========
  function updateData(preserveViewport = false, fitAfterRender = false) {
    if (!graphInstance.value || !isReady.value) return
    const graph = graphInstance.value as any
    // 关系筛选只应改变边的显隐，不能推动节点或视口。先终止可能尚未结束的
    // 布局/视口动画，并记录当前视口，待本次增量绘制完成后原样恢复。
    const viewportPosition = preserveViewport ? [...graph.getPosition()] as [number, number] : null
    const viewportZoom = preserveViewport ? graph.getZoom() : null
    if (preserveViewport) freezeGraphMotion(graph)
    const { visibleNodes, visibleEdges } = graphStore
    const isLarge = visibleNodes.length > 50

    // 若可见节点中有“缺坐标”的（如教师端新增节点），重新预加载全量布局再切可见集
    const missing = visibleNodes.some(n => !positionMap.has(n.id))
    if (missing) {
      precomputeLayout()
      return
    }

    // 先把现有节点“当前画布坐标”（含用户手动拖拽结果）同步回 positionMap，
    // 保证手动调整的位置在后续更新中不被重置。
    for (const id of [...positionMap.keys()]) {
      try {
        const nd = (graphInstance.value.getNodeData(id) as any[])?.[0]
        if (nd?.style && typeof nd.style.x === 'number') {
          positionMap.set(id, { x: nd.style.x, y: nd.style.y })
        }
      } catch {
        // 当前 graph model 中已不存在该节点（如被移除的 dagre 虚拟节点），忽略
      }
    }

    // 关键：不再重跑全局 dagre、也不再“父节点右下方固定偏移”（曾导致与无关节点重叠）。
    // 所有节点坐标来自预加载的 positionMap（全量 CONTAINS 子图一次 dagre 算好，无重叠、
    // 不抖动）；展开/折叠只是按 expandedSet 切换可见集，其余节点原地不动。
    const data = {
      nodes: toG6Nodes(visibleNodes),
      edges: toG6Edges(visibleEdges, isLarge, new Set(visibleNodes.map(n => n.id))),
    }
    graph.setData(data)
    // G6 v5：公开的 draw() 仅做“增量重绘”，不会创建 setData 新增的元素
    // （G6 5.1 起被移除的 exit 元素会被真正销毁）。而展开/折叠恰恰会首次出现
    // 新增元素，若继续用 draw() 这些“后续节点”永远不会被渲染到画布上。
    // 解决：用 render 语义({type:'render'})重建元素。但 render() 会触发
    // layout.postLayout 全图重排，使已固定的坐标（positionMap）抖动；
    // 因此直接调用底层 element.draw({type:'render'})——它同样创建新增元素，
    // 却不会触发 postLayout，从而保留预加载的稳定坐标。
    const g = graph
    let drawResult: any
    try {
      const el = g?.context?.element
      if (el && typeof el.draw === 'function') {
        drawResult = el.draw({ type: 'render' })
      } else {
        drawResult = g.render()
      }
    } catch {
      drawResult = g.render()
    }
    if (preserveViewport && viewportPosition && viewportZoom != null) {
      void Promise.resolve(drawResult).finally(() => {
        if (disposed || graphInstance.value !== g) return
        freezeGraphMotion(g)
        const currentPosition = g.getPosition()
        if (Math.abs(currentPosition[0] - viewportPosition[0]) > 0.01
          || Math.abs(currentPosition[1] - viewportPosition[1]) > 0.01) {
          void g.translateTo(viewportPosition, { duration: 0 }).catch(() => undefined)
        }
        if (Math.abs(g.getZoom() - viewportZoom) > 0.0001) {
          void g.zoomTo(viewportZoom, { duration: 0 }).catch(() => undefined)
        }
      })
    } else if (fitAfterRender) {
      // 切换章节时节点沿用全课程预计算坐标，可能位于上一章节视口之外。
      // 等 G6 完成元素重建后，将当前章的节点重新适配到画布中央。
      void Promise.resolve(drawResult).then(() => {
        if (disposed || graphInstance.value !== g) return
        freezeGraphMotion(g)
        fitView(false)
      })
    }
  }

  /** 增量更新单个节点颜色（标记保存后即时变色） */
  function updateNodeColor(nodeId: string) {
    if (!graphInstance.value) return
    const node = graphStore.nodes.find(n => n.id === nodeId)
    if (!node) return
    const colorCfg = getNodeColor(node.mastery as any, node.exam as boolean | null)
    graphInstance.value.updateNodeData([
      {
        id: nodeId,
        style: {
          fill: node.color || colorCfg.fill,
          stroke: colorCfg.stroke,
          lineWidth: colorCfg.lineWidth,
          lineDash: colorCfg.lineDash,
        },
      },
    ])
    graphInstance.value.draw()
  }

  /**
   * 安全调用 G6 setElementState：先校验元素是否存在于当前图数据中。
   * 避免展开/折叠/筛选导致 setData 替换数据后，G6 异步渲染时引用已不存在的元素 ID，
   * 抛出 "Unknown element type of id: xxx" 异常。
   */
  function safeSetElementState(stateMap: Record<string, string[]>): unknown {
    const g = graphInstance.value
    if (!g) return
    const nodeIds = new Set<string>()
    const edgeIds = new Set<string>()
    try {
      g.getNodeData().forEach((n: any) => n?.id != null && nodeIds.add(String(n.id)))
      g.getEdgeData().forEach((e: any) => e?.id != null && edgeIds.add(String(e.id)))
    } catch {
      return // 图实例未就绪，安全跳过
    }
    // 只保留存在于当前图数据中的元素
    const safe: Record<string, string[]> = {}
    for (const [id, states] of Object.entries(stateMap)) {
      if (nodeIds.has(id) || edgeIds.has(id)) {
        safe[id] = states
      }
    }
    if (Object.keys(safe).length > 0) {
      // G6 5 的 setElementState 默认会做状态动画。鼠标已经移出时，上一轮
      // 高亮动画仍可能在清理之后结束，从而把旧样式重新绘制回来。
      // 悬停反馈必须跟随指针即时切换，因此明确关闭状态动画。
      return g.setElementState(safe, false)
    }
  }

  /** 高亮路径（学习路径模式） */
  function highlightPath(nodeIds: string[]) {
    if (!graphInstance.value) return
    // 先清除所有高亮
    graphInstance.value.getNodeData().forEach((n: any) => {
      safeSetElementState({ [n.id]: [] })
    })
    // 高亮路径节点
    nodeIds.forEach(id => {
      safeSetElementState({ [id]: ['highlighted'] })
    })
  }

  /** 批量选中节点（图谱编辑器批量操作模式，黄色高亮） */
  function selectNodes(nodeIds: string[]) {
    if (!graphInstance.value) return
    persistentSelectedElemId = null
    persistentSelectedState = 'selected'
    // 清除所有节点和边的状态
    graphInstance.value.getNodeData().forEach((n: any) => {
      try { safeSetElementState({ [n.id]: [] }) } catch { /* 忽略 */ }
    })
    graphInstance.value.getEdgeData().forEach((e: any) => {
      try { safeSetElementState({ [e.id]: [] }) } catch { /* 忽略 */ }
    })
    // 批量设置 'highlighted' 状态（黄色光圈）
    nodeIds.forEach(id => {
      try { safeSetElementState({ [id]: ['highlighted'] }) } catch { /* 忽略 */ }
    })
  }

  /** 选中单个节点（普通模式：从左侧目录点击知识点时显示蓝色选中圈） */
  function selectNode(nodeId: string) {
    if (!graphInstance.value) return
    persistentSelectedElemId = nodeId
    persistentSelectedState = 'selected'
    // 清除其它节点的选中态，仅保留当前节点 'selected'（蓝色光圈）
    graphInstance.value.getNodeData().forEach((n: any) => {
      try { safeSetElementState({ [n.id]: [] }) } catch { /* 忽略 */ }
    })
    try {
      safeSetElementState({ [nodeId]: ['selected'] })
      graphInstance.value.draw()
    } catch { /* 忽略 */ }
  }

  /**
   * 目标节点是否已进入当前画布数据。
   * 跳转定位场景需要它：展开祖先会触发画布数据异步重建，
   * 若在目标节点进入画布前就 focusElement，会找不到节点并静默失败
   * （表现为视口不移动、看不到目标知识点）。
   */
  function hasNode(nodeId: string): boolean {
    const data = graphInstance.value?.getNodeData() as any[] | undefined
    return Array.isArray(data) ? data.some((n: any) => n.id === nodeId) : false
  }

  /** 目标节点是否已经创建出可用于聚焦的渲染元素。 */
  function hasRenderedNode(nodeId: string): boolean {
    const graph = graphInstance.value
    if (!graph) return false
    try {
      const bounds = graph.getElementRenderBounds(nodeId)
      const center = bounds?.center
      return Array.isArray(center) && Number.isFinite(center[0]) && Number.isFinite(center[1])
    } catch {
      return false
    }
  }

  /** 清除所有节点和边的状态 */
  function clearNodeSelection() {
    persistentSelectedElemId = null
    persistentSelectedState = 'selected'
    if (!graphInstance.value) return
    graphInstance.value.getNodeData().forEach((n: any) => {
      try { safeSetElementState({ [n.id]: [] }) } catch { /* 忽略 */ }
    })
    graphInstance.value.getEdgeData().forEach((e: any) => {
      try { safeSetElementState({ [e.id]: [] }) } catch { /* 忽略 */ }
    })
    // 强制重绘一次，确保状态清除（含恢复基础 shadowBlur:0）真正生效
    try { graphInstance.value.draw() } catch { /* 忽略 */ }
  }

  /**
   * 计算「未被浮层遮挡的可见区」，坐标相对容器左上角（单位 px）。
   *
   * 桌面端详情卡靠右 → 可见区右边界收到卡片左侧；移动端详情卡靠下 → 下边界收到卡片上方。
   * focusNode（聚焦单点）与 fitContentToVisible（整图居中）共用同一套判定，避免两处口径漂移。
   */
  function computeVisibleArea(
    containerRect: DOMRect,
    avoidSelector?: string,
    gap = 16,
  ): { left: number; top: number; right: number; bottom: number } {
    const area = { left: 0, top: 0, right: containerRect.width, bottom: containerRect.height }
    if (!avoidSelector) return area
    const overlay = document.querySelector<HTMLElement>(avoidSelector)
    const overlayRect = overlay?.getBoundingClientRect()
    if (!overlayRect) return area

    const overlapWidth = Math.max(
      0,
      Math.min(containerRect.right, overlayRect.right) - Math.max(containerRect.left, overlayRect.left),
    )
    const overlapHeight = Math.max(
      0,
      Math.min(containerRect.bottom, overlayRect.bottom) - Math.max(containerRect.top, overlayRect.top),
    )
    if (overlapWidth <= 0 || overlapHeight <= 0) return area

    const canvasCenterX = containerRect.left + containerRect.width / 2
    const canvasCenterY = containerRect.top + containerRect.height / 2
    const overlayCenterX = overlayRect.left + overlayRect.width / 2
    const overlayCenterY = overlayRect.top + overlayRect.height / 2
    const safeGap = Math.max(0, gap)

    if (overlayCenterX > canvasCenterX && overlayRect.width < containerRect.width * 0.8) {
      area.right = Math.max(120, overlayRect.left - containerRect.left - safeGap)
    } else if (overlayCenterY > canvasCenterY) {
      area.bottom = Math.max(120, overlayRect.top - containerRect.top - safeGap)
    }
    return area
  }

  /**
   * 聚合所有节点的世界坐标包围盒，用于「整图居中」的精确对齐。
   *
   * 只用 getElementPosition（focusNode 里经 getViewportByCanvas 转换后平移，已验证是世界坐标）；
   * getElementRenderBounds 的坐标口径不确定，早前用它聚合时把包围盒算飞、画布直接空白。
   */
  function computeContentBounds(
    graph: any,
  ): { minX: number; minY: number; maxX: number; maxY: number } | null {
    const nodeData = graph.getNodeData?.() as any[] | undefined
    if (!Array.isArray(nodeData) || !nodeData.length) return null

    let minX = Infinity; let minY = Infinity; let maxX = -Infinity; let maxY = -Infinity
    for (const node of nodeData) {
      try {
        const pos = graph.getElementPosition?.(node.id)
        if (!Array.isArray(pos) || !Number.isFinite(pos[0]) || !Number.isFinite(pos[1])) continue
        minX = Math.min(minX, Number(pos[0])); maxX = Math.max(maxX, Number(pos[0]))
        minY = Math.min(minY, Number(pos[1])); maxY = Math.max(maxY, Number(pos[1]))
      } catch { /* 忽略 */ }
    }
    if (!Number.isFinite(minX) || !Number.isFinite(maxX) || !Number.isFinite(minY) || !Number.isFinite(maxY)) {
      return null
    }
    const pad = 40   // 外扩一点，容纳节点半径
    return { minX: minX - pad, minY: minY - pad, maxX: maxX + pad, maxY: maxY + pad }
  }

  /**
   * 聚焦节点。
   * avoidSelector 用于避开覆盖在画布上的详情卡：目标节点会落到剩余可视区域的中心，
   * 而不是被遮挡区域计算在内的整张画布中心。
   */
  async function focusNode(
    nodeId: string,
    focusOptions: { avoidSelector?: string; gap?: number; duration?: number } = {},
  ): Promise<boolean> {
    const graph = graphInstance.value
    const container = containerRef.value
    if (!graph || !container) {
      console.warn('[useGraph] focusNode 跳过：画布实例未就绪', nodeId)
      return false
    }

    // 取消首次渲染后仍在排队的阶梯 fitView；否则它会在 focus 完成后把视口抢回去，
    // 表现为节点短暂居中后又偏到一侧。
    layoutFitToken += 1

    try {
      // 2026-09-21 修复「从问答返回图谱后画布空白 / 图谱不在中间」：
      // KeepAlive 热返回时，容器尺寸可能仍是瞬时值（左侧导航尚未展开，实测 1589px），
      // 而 G6 画布仍是旧尺寸（1425px）。两者不一致时 getViewportByCanvas 得到的
      // 视口坐标与容器坐标系错位，delta 会变成垃圾值（实测 dy≈-1187），
      // translateBy 会把视口推到没有节点的世界坐标 → 整张图消失、只剩网格。
      // 因此先把手上的画布尺寸同步到当前容器，再计算位移。
      const rect0 = container.getBoundingClientRect()
      if (rect0.width <= 0 || rect0.height <= 0) {
        console.warn('[useGraph] focusNode 跳过：容器尺寸为 0', nodeId)
        return false
      }
      const g6Size = typeof (graph as any).getSize === 'function' ? (graph as any).getSize() : null
      if (Array.isArray(g6Size)
        && (Math.abs(Number(g6Size[0]) - rect0.width) > 1
          || Math.abs(Number(g6Size[1]) - rect0.height) > 1)) {
        console.warn('[useGraph] focusNode 前同步画布尺寸', g6Size, '->', [rect0.width, rect0.height])
        resize()
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
      }

      const elementPosition = graph.getElementPosition(nodeId)
      const viewportPosition = graph.getViewportByCanvas(elementPosition)
      const containerRect = container.getBoundingClientRect()
      const area = computeVisibleArea(containerRect, focusOptions.avoidSelector, focusOptions.gap ?? 16)

      const targetX = (area.left + area.right) / 2
      const targetY = (area.top + area.bottom) / 2
      const delta: [number, number] = [
        targetX - viewportPosition[0],
        targetY - viewportPosition[1],
      ]
      // 最后一道保险：位移必须是有限值，否则 translateBy 会把相机写成 NaN，
      // 画布将永久空白（连 fitView 都救不回来）。
      if (!Number.isFinite(delta[0]) || !Number.isFinite(delta[1])) {
        console.warn('[useGraph] focusNode 跳过：位移非有限值', nodeId, delta)
        return false
      }
      await graph.translateBy(delta, {
        duration: focusOptions.duration ?? 500,
        easing: 'ease-in-out',
      })
      console.debug('[useGraph] focusNode 完成', nodeId, { targetX, targetY })
      return true
    } catch (err) {
      console.warn('[useGraph] focusNode 失败:', nodeId, err)
      return false
    }
  }

  /**
   * 把「整张图谱」摆到未被浮层遮挡的可见区正中间，并且**每次都稳**。
   *
   * 全部走 G6 内置能力 + 已验证的 translateBy，不自己聚合节点世界坐标
   * （自己聚合时一旦碰到抖动/异常坐标，算出的包围盒就会把相机推飞、画布全空）：
   *   ① fitView()  让 G6 自己把整图适配整个画布 —— 项目里最可靠的适配路径，
   *      执行后内容必然居中于画布中心；
   *   ② 以画布中心为原点等比缩放到可见区尺寸 —— 缩放不移动中心，内容仍然居中；
   *   ③ translateBy() 把内容中心从「画布中心」平移到「可见区中心」（屏幕像素量纲）。
   *
   * 布局是异步收敛的：首次执行可能量到中间态，因此延迟复查两次纠正；
   * 期间用户一旦手动平移/缩放（layoutFitToken 变化）立即放弃，不抢用户视口。
   */
  async function fitContentToVisible(options: {
    avoidSelector?: string
    gap?: number
    padding?: number
    minZoom?: number
    maxZoom?: number
  } = {}): Promise<boolean> {
    const graph = graphInstance.value as any
    const container = containerRef.value
    if (!graph || !container) {
      console.warn('[useGraph] fitContentToVisible 跳过：画布实例未就绪')
      return false
    }

    // 取消首次渲染后仍在排队的阶梯 fitView；否则它会在本函数之后把视口抢回去。
    const token = ++layoutFitToken

    const apply = async (): Promise<boolean> => {
      try {
        const rect = container.getBoundingClientRect()
        if (rect.width <= 0 || rect.height <= 0) {
          console.warn('[useGraph] fitContentToVisible 跳过：容器尺寸为 0')
          return false
        }

        // 与 focusNode 同因：KeepAlive 热返回时容器与 G6 画布尺寸可能不一致。
        const g6Size = typeof graph.getSize === 'function' ? graph.getSize() : null
        if (Array.isArray(g6Size)
          && (Math.abs(Number(g6Size[0]) - rect.width) > 1
            || Math.abs(Number(g6Size[1]) - rect.height) > 1)) {
          resize()
          await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
        }

        const width = container.clientWidth || rect.width
        const height = container.clientHeight || rect.height
        if (width <= 0 || height <= 0) return false

        const area = computeVisibleArea(rect, options.avoidSelector, options.gap ?? 16)

        const areaCenter: [number, number] = [
          (area.left + area.right) / 2,
          (area.top + area.bottom) / 2,
        ]
        const areaWidth = Math.max(1, area.right - area.left)
        const areaHeight = Math.max(1, area.bottom - area.top)

        // 内容包围盒（世界坐标）。取不到（无节点 / 坐标全脏）时退回 G6 fitView，
        // 至少保证画布不是空的。
        const bounds = computeContentBounds(graph)
        if (!bounds) {
          graph.fitView({ duration: 0 })
          console.warn('[useGraph] fitContentToVisible 退回 fitView：未取到内容包围盒')
          return false
        }

        const contentWidth = Math.max(1, bounds.maxX - bounds.minX)
        const contentHeight = Math.max(1, bounds.maxY - bounds.minY)
        const padding = Math.min(0.4, Math.max(0, options.padding ?? 0.04))
        const minZoom = options.minZoom ?? 0.08
        const maxZoom = options.maxZoom ?? 1
        let zoom = Math.min(areaWidth / contentWidth, areaHeight / contentHeight) / (1 + padding * 2)
        if (!Number.isFinite(zoom) || zoom <= 0) {
          graph.fitView({ duration: 0 })
          console.warn('[useGraph] fitContentToVisible 退回 fitView：目标缩放非法', zoom)
          return false
        }
        zoom = Math.min(Math.max(zoom, minZoom), maxZoom)

        // ① 落缩放。**不用 G6 fitView**：它按帧异步生效，实测会晚于 translateBy 落地，
        //    把视口重置回「居中于整个画布」——我们按可见区做的补偿会全部失效
        //    （表现为图谱稳稳停在画布中心、而不是可见区中心）。
        await graph.zoomTo(zoom, { duration: 0 })
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))

        // ② 把内容中心对齐到可见区中心（屏幕像素差；translateBy 量纲已在 focusNode 验证）
        const onScreen = graph.getViewportByCanvas([
          (bounds.minX + bounds.maxX) / 2,
          (bounds.minY + bounds.maxY) / 2,
        ])
        const delta: [number, number] = [
          areaCenter[0] - Number(onScreen[0]),
          areaCenter[1] - Number(onScreen[1]),
        ]
        // 安全阀：位移超过两个画布尺寸说明包围盒或视口读数异常，
        // 宁可不动，也不要把相机推到没有节点的世界坐标去（那就是画布全空）。
        if (!Number.isFinite(delta[0]) || !Number.isFinite(delta[1])
          || Math.abs(delta[0]) > width * 2 || Math.abs(delta[1]) > height * 2) {
          console.warn('[useGraph] fitContentToVisible 跳过：位移异常', delta)
          return false
        }
        await graph.translateBy(delta, { duration: 0 })
        console.debug('[useGraph] fitContentToVisible 完成 ' + JSON.stringify({
          zoom, delta, area, width, height, contentWidth, contentHeight,
        }))
        return true
      } catch (err) {
        console.warn('[useGraph] fitContentToVisible 失败:', err)
        return false
      }
    }

    let ok = await apply()
    for (const delay of [140, 380]) {
      await new Promise<void>(resolve => setTimeout(resolve, delay))
      if (token !== layoutFitToken) return ok
      if (await apply()) ok = true
    }
    return ok
  }

  /** 适应画布 */
  function fitView(animated = false) {
    graphInstance.value?.fitView({ duration: animated ? 300 : 0 })
  }

  /**
   * 布局切换 / 首次渲染之后，等画布真正渲染出来再适配视口。
   *
   * 背景：G6 v5 的 render()/draw() 按帧异步提交，而 fitView() 依据的是
   * 「元素的实际渲染包围盒」。若在元素落到画布之前调用 fitView，会量到空包围盒，
   * 把视口算飞 —— 表现为「切换布局后画布一片空白 / 图偏到一角被截断，
   * 必须手动点一次『适应画布』(Ctrl+0) 才显示」。
   *
   * 这里在一段时间内分几次适配，最后一次落在渲染稳定之后（duration=0 为瞬变，
   * 用户只会看到最终的正确视口）。
   *
   * 注意：用户一旦手动平移/缩放（layoutFitToken 变化），立即放弃后续自动适配，
   * 避免把用户刚调好的视口抢回去。
   */
  async function fitViewAfterLayout(animated = false) {
    const token = layoutFitToken
    const delays = [0, 16, 32, 64, 120, 240, 400, 600]
    for (const ms of delays) {
      if (ms) {
        await new Promise<void>(resolve => setTimeout(resolve, ms))
      } else {
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
      }
      if (!graphInstance.value || token !== layoutFitToken) return
      fitView(animated)
    }
  }

  /** 容器尺寸变化时调整画布大小，并严格保留当前视口。 */
  function resize() {
    const c = containerRef.value
    if (!c || !graphInstance.value) return
    const w = c.clientWidth
    const h = c.clientHeight
    if (w <= 0 || h <= 0) return
    const graph = graphInstance.value as any
    const currentSize = typeof graph.getSize === 'function' ? graph.getSize() : null
    if (Array.isArray(currentSize)
      && Math.abs(Number(currentSize[0]) - w) < 1
      && Math.abs(Number(currentSize[1]) - h) < 1) return

    const viewportPosition = typeof graph.getPosition === 'function'
      ? [...graph.getPosition()] as [number, number]
      : null
    const viewportZoom = typeof graph.getZoom === 'function' ? graph.getZoom() : null
    graph.resize(w, h)

    const restoreViewport = () => {
      if (disposed || graphInstance.value !== graph) return
      if (viewportPosition && typeof graph.translateTo === 'function') {
        const position = graph.getPosition()
        if (Math.abs(position[0] - viewportPosition[0]) > 0.01
          || Math.abs(position[1] - viewportPosition[1]) > 0.01) {
          void graph.translateTo(viewportPosition, { duration: 0 }).catch(() => undefined)
        }
      }
      if (viewportZoom != null && typeof graph.zoomTo === 'function'
        && Math.abs(graph.getZoom() - viewportZoom) > 0.0001) {
        void graph.zoomTo(viewportZoom, { duration: 0 }).catch(() => undefined)
      }
    }
    queueMicrotask(restoreViewport)
    requestAnimationFrame(restoreViewport)
  }

  /** 导出图片（PNG 或 SVG） */
  async function exportImage(format: 'png' | 'svg' = 'png') {
    if (!graphInstance.value || !isReady.value) throw new Error('图谱尚未绘制完成')
    // 使用固定坐标生成完整矢量图，再按需栅格化。避免 G6 overall 导出在大画布上
    // 创建超限离屏 Canvas，以及 fetch(data:) 在部分浏览器中无响应。
    const svg = buildSVG()
    const blob = format === 'png'
      ? await rasterizeSVG(svg)
      : new Blob([svg], { type: 'image/svg+xml;charset=utf-8' })
    if (!blob.size) throw new Error('生成的图片为空')
    triggerBlobDownload(blob, `knowledge-graph-${formatDateForFilename()}.${format}`)
  }

  function formatDateForFilename(): string {
    const now = new Date()
    const pad = (value: number) => String(value).padStart(2, '0')
    return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
  }

  function triggerBlobDownload(blob: Blob, filename: string) {
    const legacyNavigator = navigator as Navigator & { msSaveOrOpenBlob?: (data: Blob, name: string) => boolean }
    if (legacyNavigator.msSaveOrOpenBlob) {
      legacyNavigator.msSaveOrOpenBlob(blob, filename)
      return
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.style.display = 'none'
    document.body.appendChild(link)
    link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }))
    link.remove()
    // Firefox/Safari 需要在导航任务完成后再释放，立即 revoke 会得到空文件。
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000)
  }

  async function rasterizeSVG(svg: string): Promise<Blob> {
    const size = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/)
    const sourceWidth = Math.max(1, Number(size?.[1] || 1200))
    const sourceHeight = Math.max(1, Number(size?.[2] || 800))
    // 控制最大边和总像素，防止浏览器因 Canvas 尺寸超限返回空图片。
    const scale = Math.min(2, 12_000 / sourceWidth, 12_000 / sourceHeight, Math.sqrt(32_000_000 / (sourceWidth * sourceHeight)))
    const width = Math.max(1, Math.round(sourceWidth * scale))
    const height = Math.max(1, Math.round(sourceHeight * scale))
    const svgBlob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' })
    const svgUrl = URL.createObjectURL(svgBlob)
    try {
      const image = await new Promise<HTMLImageElement>((resolve, reject) => {
        const element = new Image()
        element.onload = () => resolve(element)
        element.onerror = () => reject(new Error('SVG 图谱渲染失败'))
        element.src = svgUrl
      })
      const canvas = document.createElement('canvas')
      canvas.width = width
      canvas.height = height
      const context = canvas.getContext('2d')
      if (!context) throw new Error('当前浏览器不支持图片导出')
      context.fillStyle = '#f8faff'
      context.fillRect(0, 0, width, height)
      context.drawImage(image, 0, 0, width, height)
      return await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob(
          blob => blob ? resolve(blob) : reject(new Error('PNG 图片生成失败，画布尺寸可能过大')),
          'image/png',
          1,
        )
      })
    } finally {
      URL.revokeObjectURL(svgUrl)
    }
  }

  /** G6 Canvas 不支持 SVG MIME，按当前固定坐标生成可编辑的矢量图。 */
  function buildSVG(): string {
    const nodes = graphStore.visibleNodes.filter(node => positionMap.has(node.id))
    if (!nodes.length) throw new Error('当前没有可导出的图谱节点')
    const nodeIds = new Set(nodes.map(node => node.id))
    const edges = graphStore.visibleEdges.filter(edge => nodeIds.has(edge.source) && nodeIds.has(edge.target))
    const xs = nodes.map(node => positionMap.get(node.id)!.x)
    const ys = nodes.map(node => positionMap.get(node.id)!.y)
    const padding = 80
    const minX = Math.min(...xs) - padding, minY = Math.min(...ys) - padding
    const width = Math.max(240, Math.max(...xs) - Math.min(...xs) + padding * 2)
    const height = Math.max(180, Math.max(...ys) - Math.min(...ys) + padding * 2)
    const esc = (value: unknown) => String(value ?? '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&apos;')
    const renderedEdges = toG6Edges(edges, nodes.length > 50, nodeIds)
    const lines = renderedEdges.map(edge => {
      const source = positionMap.get(edge.source)!, target = positionMap.get(edge.target)!
      const style = edge.style
      const dx = target.x - source.x, dy = target.y - source.y
      const length = Math.max(1, Math.hypot(dx, dy))
      const offset = edge.data.__curveOffset
      const cx = (source.x + target.x) / 2 - dy / length * offset - minX
      const cy = (source.y + target.y) / 2 + dx / length * offset - minY
      const dash = style.lineDash?.length ? ` stroke-dasharray="${style.lineDash.join(' ')}"` : ''
      const arrow = style.endArrow ? ' marker-end="url(#arrow)"' : ''
      return `<path d="M ${source.x - minX} ${source.y - minY} Q ${cx} ${cy} ${target.x - minX} ${target.y - minY}" fill="none" stroke="${style.stroke}" stroke-width="${style.lineWidth}" opacity="${style.opacity}"${dash}${arrow}/>`
    }).join('')
    const circles = nodes.map(node => {
      const pos = positionMap.get(node.id)!
      if (isClusteredLayout() || graphStore.layoutMode === 'radial-classic') {
        const degree = graphStore.nodeDegree.get(node.id) || 0
        const visual = isClusteredLayout() ? clusteredNodeStyle(node, nodes.length, degree, graphStore.maxNodeDegree) : hierarchyNodeStyle(node, nodes.length, degree, graphStore.maxNodeDegree)
        const labelLines = wrapCircleLabel(node.label, visual.level, visual.size, visual.fontSize).split('\n')
        const startY = -((labelLines.length - 1) * visual.fontSize * 1.18) / 2
        const text = labelLines.map((line, index) =>
          `<tspan x="0" y="${startY + index * visual.fontSize * 1.18}">${esc(line)}</tspan>`
        ).join('')
        return `<g transform="translate(${pos.x - minX} ${pos.y - minY})"><circle r="${visual.size / 2}" fill="${visual.fill}" stroke="${visual.stroke}" stroke-width="${visual.level === 0 ? 3 : 2}"/><text text-anchor="middle" dominant-baseline="middle" fill="${visual.label}" font-size="${visual.fontSize}" font-weight="${visual.level <= 1 ? 600 : 500}" font-family="Arial, sans-serif">${text}</text></g>`
      }
      const degree = graphStore.nodeDegree.get(node.id) || 0
      const visual = hierarchyNodeStyle(node, nodes.length, degree, graphStore.maxNodeDegree)
      return `<g transform="translate(${pos.x - minX} ${pos.y - minY})"><circle r="${visual.size / 2}" fill="${visual.fill}" stroke="${visual.stroke}" stroke-width="${visual.level === 0 ? 3 : 2}"/><text y="${visual.size / 2 + visual.fontSize + 2}" text-anchor="middle" fill="${visual.label}" font-size="${visual.fontSize}" font-weight="600" font-family="Microsoft YaHei UI, PingFang SC, Arial, sans-serif">${esc(node.label)}</text></g>`
    }).join('')
    return `<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><rect width="100%" height="100%" fill="#f8faff"/><defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8"/></marker></defs>${lines}${circles}</svg>`
  }

  /** 导出 JSON 数据（节点 + 边的完整结构化数据） */
  function exportJSON(nodes: any[], edges: any[]) {
    if (!nodes || !nodes.length) throw new Error('当前没有可导出的图谱节点')
    const data = {
      nodes: nodes.map(n => ({
        id: n.id,
        label: n.label,
        type: n.type,
        description: n.description,
        definition: n.definition,
        examples: n.examples,
        resources: n.resources,
        source_text: n.source_text,
        source_document: n.source_document,
        source_verified: n.source_verified,
        evidence_method: n.evidence_method,
        mastery: n.mastery,
        exam: n.exam,
      })),
      edges: edges.map(e => ({
        source: e.source,
        target: e.target,
        relation: e.relation,
        evidence: e.evidence,
        confidence: e.confidence,
        evidence_verified: e.evidence_verified,
        review_status: e.review_status,
      })),
      exportedAt: new Date().toISOString(),
    }
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    triggerBlobDownload(blob, `knowledge-graph-${formatDateForFilename()}.json`)
  }

  /** 放大/缩小 */
  function zoomIn() {
    graphInstance.value?.zoomTo(graphInstance.value.getZoom() * 1.2)
  }
  function zoomOut() {
    graphInstance.value?.zoomTo(graphInstance.value.getZoom() / 1.2)
  }
  function zoomToFit() {
    fitView()
  }

  /** 返回教师当前完整排列，供“发布图谱”把坐标一并固化到学生快照。 */
  function getPositions(): Record<string, { x: number; y: number }> {
    capturePositions()
    const result: Record<string, { x: number; y: number }> = {}
    positionMap.forEach((pos, id) => { result[id] = { x: pos.x, y: pos.y } })
    return result
  }

  // ======== 监听 store 数据变化（只监听长度，不做 deep 比较）========
  // 使用 nodeCount 作为轻量信号，避免 deep watch 在拖拽时造成性能问题
  let prevNodeCount = 0
  watch(
    () => graphStore.nodeCount,
    (count) => {
      if (count !== prevNodeCount && graphInstance.value && isReady.value) {
        prevNodeCount = count
        updateData()
      }
    }
  )

  // 监听边数量变化：教师只增/删关系（不加节点）时，nodeCount 不变，
  // 但学生端自动刷新后需要重绘可见边。不加这个 watch 会导致"加了关系但画布没变"。
  let prevEdgeCount = 0
  watch(
    () => graphStore.edgeCount,
    (count) => {
      if (count !== prevEdgeCount && graphInstance.value && isReady.value) {
        prevEdgeCount = count
        updateData()
      }
    }
  )

  // 监听筛选/标记变化（轻量，只比较引用）
  watch(
    () => ({ filter: graphStore.filterMode, type: graphStore.typeFilter }),
    () => {
      if (graphInstance.value && isReady.value) {
        updateData()
      }
    }
  )

  // 监听个人错题状态变化（角标/光圈）：静态刷新后节点数不变，
  // nodeCount watcher 不触发，必须单独比较角标签名重绘可见节点。
  watch(
    () => badgeSignature(),
    (signature) => {
      if (!graphInstance.value || !isReady.value) return
      if (signature === prevBadgeSignature) return
      prevBadgeSignature = signature
      updateData(true)
    }
  )

  // 展开/折叠状态变化 → 重绘可见节点
  watch(
    () => graphStore.expandedSet,
    () => {
      if (graphInstance.value && isReady.value) {
        updateData()
      }
    }
  )

  // 方案 A：关系类型筛选变化 → 重绘可见边（节点位置不变，仅边集合变化）
  // 监听引用变化（toggleRelation/setAllRelations 都会生成新 Set），触发 updateData
  watch(
    () => graphStore.enabledRelations,
    () => {
      if (graphInstance.value && isReady.value) {
        updateData(true)
      }
    }
  )

  // 左侧章节切换不改变课程总节点数，不能依赖 nodeCount watcher。
  // 章节范围 Set 每次切换都会换引用，显式重绘当前章并把节点居中。
  watch(
    () => graphStore.chapterScopeNodeIds,
    () => {
      if (graphInstance.value && isReady.value) {
        updateData(false, true)
      }
    },
  )

  // ======== 生命周期 ========
  onMounted(() => {
    if (graphStore.nodes.length > 0) {
      init()
    }
  })

  onUnmounted(() => {
    disposed = true
    lifecycleEpoch += 1
    isReady.value = false
    const graph = graphInstance.value
    graphInstance.value = null
    removeHoverContainerListener?.()
    removeHoverContainerListener = null
    try { graph?.destroy() } catch { /* HMR 中可能已销毁 */ }
  })

  return {
    graphInstance, isReady,
    init, updateData, updateNodeColor, highlightPath,
    selectNodes, selectNode, clearNodeSelection, hasNode, hasRenderedNode,
    changeLayout, focusNode, fitContentToVisible, fitView, resize, exportImage, exportJSON,
    zoomIn, zoomOut, zoomToFit, relayoutVisible, resetDefaultLayout, getPositions,
  }
}
