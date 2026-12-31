<template>
  <div class="h-full min-h-0 flex flex-col overflow-hidden">
    <!-- 顶部：搜索 + 筛选 -->
    <div class="flex items-center gap-4 p-3 bg-white border-b border-gray-200">
      <SearchBar class="w-64" @select="handleSearchSelect" />
      <FilterBar
        v-model="graphStore.filterMode"
        :type-filter="graphStore.typeFilter"
        @update:type-filter="graphStore.setTypeFilter"
      />
      <RelationFilter />

      <el-select
        :model-value="graphStore.layoutMode"
        size="small"
        class="w-44"
        aria-label="图谱布局"
        @update:model-value="canvasRef?.changeLayout($event)"
      >
        <el-option label="自由关系网（星系团簇）" value="galaxy-compact" />
        <el-option label="疏朗章节星群图（分区展开）" value="clustered-v2" />
        <el-option label="清晰扇面图（层级扇区）" value="clustered" />
        <el-option label="层级瀑布图（纵向分层）" value="tree" />
        <el-option label="紧凑思维环（权重径向）" value="radial" />
        <el-option label="同心层级图（等角圆环）" value="radial-classic" />
      </el-select>

      <el-button size="small" @click="graphStore.expandAll()">展开全部</el-button>
      <el-button size="small" @click="collapseAllNodes">收起全部</el-button>
      <el-tooltip content="清除手动拖动位置，恢复稳定的上下分层排列" placement="bottom">
        <el-button size="small" @click="canvasRef?.resetDefaultLayout()">默认布局</el-button>
      </el-tooltip>

      <div class="flex-1" />
      <!-- 刷新图谱：重新拉取最新数据（教师可能已编辑） -->
      <el-tooltip :content="lastRefreshed ? `上次同步：${lastRefreshed}（每60秒自动同步）` : '刷新图谱数据（每60秒自动同步）'" placement="bottom">
        <el-button size="small" circle :loading="refreshing" @click="refreshGraph">
          <el-icon><Refresh /></el-icon>
        </el-button>
      </el-tooltip>
      <el-tooltip content="适应画布" placement="bottom">
        <el-button size="small" circle @click="canvasRef?.zoomToFit()">
          <el-icon><FullScreen /></el-icon>
        </el-button>
      </el-tooltip>
      <!-- 图谱优化：重新分布节点，并为多关系边执行贪心贝塞尔避交叉路由 -->
      <el-tooltip content="图谱优化：重新分布节点并优化弧线，减少关系线交叉" placement="bottom">
        <el-button size="small" circle @click="canvasRef?.relayoutVisible()">
          <el-icon><Aim /></el-icon>
        </el-button>
      </el-tooltip>
      <el-dropdown trigger="click" @command="(cmd: string) => handleExport(cmd)">
        <span>
          <el-tooltip content="导出图谱" placement="bottom">
            <el-button size="small" circle>
              <el-icon><Download /></el-icon>
            </el-button>
          </el-tooltip>
        </span>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="png">导出 PNG 图片</el-dropdown-item>
            <el-dropdown-item command="svg">导出 SVG 矢量图</el-dropdown-item>
            <el-dropdown-item command="json">导出 JSON 数据</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>

    <!-- 图谱画布 -->
    <div class="flex-1 min-h-0 relative overflow-hidden">
      <GraphCanvas
        ref="canvasRef"
        mode="student"
        :course-id="courseId"
        :draggable-nodes="true"
        :pan-canvas="true"
        @node-click="handleNodeClick"
        @canvas-click="closeAll"
      />

      <!-- 教师尚未发布图谱时的空态提示 -->
      <div v-if="!graphStore.isLoading && graphStore.nodes.length === 0" class="absolute inset-0 z-10 flex items-center justify-center bg-blue-50/70 backdrop-blur-[1px]">
        <div class="text-center bg-white rounded-2xl px-12 py-10 shadow-sm border border-blue-100">
          <div class="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-full bg-blue-50 text-blue-500">
            <el-icon :size="28"><FolderOpened /></el-icon>
          </div>
          <p class="text-base font-semibold text-slate-700">教师尚未发布图谱</p>
          <p class="mt-1.5 text-sm text-slate-500">请联系任课教师发布课程图谱后，再来查看。</p>
          <el-button type="primary" class="mt-4" round :loading="refreshing" @click="refreshGraph">刷新看看</el-button>
        </div>
      </div>

      <div v-if="route.query.from_path === '1'" class="path-learning-banner">
        <div><span>路径任务 · 概念学习</span><strong>{{ route.query.node_name || '当前知识点' }}</strong><small>推荐路径已在图谱中高亮，阅读知识详情和关联关系后完成自测。</small></div>
        <div class="flex items-center gap-2">
          <el-button size="small" @click="clearPathHighlight">清除高亮</el-button>
          <el-button type="primary" size="small" @click="startConceptCheck">完成阅读，开始自测</el-button>
        </div>
      </div>

      <div v-else-if="route.query.from_reverse_teaching === '1'" class="path-learning-banner reverse-return-banner">
        <div><span>AI反向学习 · 补充知识</span><strong>{{ route.query.node_name || '关联知识点' }}</strong><small>查看知识详情后，可返回继续刚才的反向教学，对话不会丢失。</small></div>
        <el-button type="warning" size="small" @click="returnToReverseTeaching">返回AI反向学习</el-button>
      </div>

      <!-- V2: 悬浮卡片 -->
      <NodeHoverCard
        :course-id="courseId"
        :node-id="hoverNodeId"
        :visible="showHoverCard"
        :x="hoverX"
        :y="hoverY"
        :expanded="graphStore.expandedSet.has(hoverNodeId)"
        @close="closeAll"
        @toggle-expand="toggleNodeExpansion"
        @go-chat="goChat"
        @go-lab="goLab"
        @go-quiz="goQuiz"
        @go-wrong="goWrongBook"
        @mark="openMarkPanel"
      />

      <!-- 五级自评图例；虚线表示非考试范围。 -->
      <div class="absolute bottom-4 left-4 bg-white/90 rounded-lg shadow-sm border border-gray-200 px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs max-w-[460px]">
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#EF4444" /> 未学习</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#FACC15" /> 了解</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#84CC16" /> 基本掌握</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#34D399" /> 熟练</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#22C55E" /> 完全掌握</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-full" style="background:#D1D5DB;border:1px solid #9CA3AF" /> 未标记</span>
      </div>
    </div>

    <!-- 标记面板 -->
    <MarkPanel
      v-model:visible="showMarkPanel"
      :node="selectedNode"
      :saving="marking"
      @save="handleMark"
    />
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'GraphBrowsePage' })
import { ref, computed, onMounted, onUnmounted, onActivated, onDeactivated, nextTick, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import GraphCanvas from '@/components/graph/GraphCanvas.vue'
import SearchBar from '@/components/graph/SearchBar.vue'
import FilterBar from '@/components/graph/FilterBar.vue'
import RelationFilter from '@/components/graph/RelationFilter.vue'
import MarkPanel from '@/components/graph/MarkPanel.vue'
import NodeHoverCard from '@/components/graph/NodeHoverCard.vue'
import { useGraphStore } from '@/stores/graph'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { useMarking } from '@/composables/useMarking'
import { studentApi } from '@/api/student'
import { remediationApi } from '@/api/quiz'
import { ElMessage } from 'element-plus'
import type { GraphNode, NodeWrongState } from '@/types/graph'

const route = useRoute()
const router = useRouter()
const graphStore = useGraphStore()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const canvasRef = ref<InstanceType<typeof GraphCanvas> | null>(null)
const courseId = computed(() => Number(route.params.id))

const selectedNode = ref<GraphNode | null>(null)
const showMarkPanel = ref(false)
const marking = ref(false)

// V2: 悬浮卡片状态
const showHoverCard = ref(false)
const hoverNodeId = ref('')
const hoverX = ref(0)
const hoverY = ref(0)

// 同步 courseStore 当前课程，确保 useMarking 使用正确的 courseId（参考 ChatPage）。
// ⚠️ 不能只做一次：组件创建时课程列表往往还没加载完，courses.find 找不到课程，
// currentCourseId 会一直停在 null —— 标记请求就会带上 course_id=null，后端 422，
// 前端提示「标记保存失败，已恢复原状态」。所以先按路由参数直接落 id，
// 列表到达后再用完整信息（课程名等）补一次。
courseStore.ensureCourseId(courseId.value)
watch(
  () => courseStore.courses.length,
  () => {
    if (courseStore.currentCourseId === courseId.value) return
    const c = courseStore.courses.find(item => item.id === courseId.value)
    if (c) courseStore.setCurrentCourse(c)
  },
)

const { markNode } = useMarking((nodeId) => {
  canvasRef.value?.updateNodeColor(nodeId)
})

// ======== 图谱加载（提取为独立函数，供刷新复用）========
const refreshing = ref(false)
const lastRefreshed = ref('')
const viewStateReady = ref(false)
const viewStateKey = computed(() => `kg_view_v1_${courseId.value}_student`)

function restoreViewState(): boolean {
  try {
    const saved = JSON.parse(localStorage.getItem(viewStateKey.value) || '{}')
    const validIds = new Set(graphStore.nodes.map(node => node.id))
    if (!Array.isArray(saved.expanded)) return false
    graphStore.expandedSet = new Set(saved.expanded.filter((id: string) => validIds.has(id)))
    if (Array.isArray(saved.relations)) graphStore.enabledRelations = new Set(saved.relations)
    if (['galaxy-compact', 'clustered-v2', 'clustered', 'tree', 'radial', 'radial-classic'].includes(saved.layout)) {
      graphStore.setLayoutMode(saved.layout)
    } else if (saved.layout === 'circular') {
      // 兼容旧版本地状态：已移除的“环形总览”平滑迁移到经典径向。
      graphStore.setLayoutMode('radial-classic')
    }
    return true
  } catch { return false }
}

function saveViewState() {
  if (!viewStateReady.value) return
  try {
    localStorage.setItem(viewStateKey.value, JSON.stringify({
      expanded: [...graphStore.expandedSet],
      relations: [...graphStore.enabledRelations],
      layout: graphStore.layoutMode,
    }))
  } catch { /* 浏览器禁用存储时不影响图谱使用 */ }
}

/**
 * 加载图谱数据。
 * @param preserveState true=自动刷新，保留学生已有的展开/折叠/筛选状态；
 *                      false=首次加载，重置展开状态
 */
/**
 * 读取当前学生的错题角标状态（{node_id: 个人错题状态}）。
 * 角标属于「个人状态叠加」，失败时静默降级为空，不影响正常图谱浏览。
 */
async function fetchWrongStates(): Promise<Record<string, NodeWrongState>> {
  try {
    const res = await remediationApi.getNodeStates(courseId.value, authStore.userId!)
    return res.data?.states || {}
  } catch {
    return {}
  }
}

async function loadGraph(preserveState = false) {
  // 图谱与个人错题角标并行拉取，并在写入 store 前完成合并：
  // GraphCanvas 只在节点数变化时重建 G6，首次渲染必须已带上角标。
  const [res, wrongStates] = await Promise.all([
    studentApi.getGraphWithProgress(authStore.userId!, courseId.value),
    fetchWrongStates(),
  ])
  const graphData = {
    ...res.data,
    nodes: (res.data.nodes || []).map(n => ({
      ...n,
      wrong_state: wrongStates[n.id] || null,
    })),
  }
  if (preserveState) {
    graphStore.updateGraphData(graphData)
  } else {
    graphStore.setGraphData(graphData)
    // 发布快照带回了「教师发布时所处的布局形态」，先记下来：
    // 它既是学生端首次进入的默认布局，也决定快照里 layout_x/layout_y 属于哪一种布局。
    graphStore.setPublishedLayoutMode((res.data as any)?.publication?.layout_mode)
    // 刷新浏览器后恢复用户上次的展开/关系/布局状态；首次进入才展示完整发布快照。
    const restored = restoreViewState()
    if (!restored) {
      // 本地没有保存过布局偏好 → 对齐教师端发布时的形态，保证师生端默认一致
      if (graphStore.publishedLayoutMode) {
        graphStore.setLayoutMode(graphStore.publishedLayoutMode)
      }
      graphStore.expandAll()
    }
    viewStateReady.value = true
  }
  lastRefreshed.value = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

async function refreshGraph() {
  refreshing.value = true
  try {
    await loadGraph(true)
    ElMessage.success('图谱已刷新')
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '刷新失败，请稍后重试')
  } finally {
    refreshing.value = false
  }
}

// ======== 自动同步：教师改图后学生端静默刷新 ========
// 两种触发方式：
// 1. 页面重新可见（从其他标签页切回来）→ 立即刷新
// 2. 定时轮询（60s）→ 页面可见时才执行
// 刷新时保留展开/折叠状态（preserveState=true），不打断学生浏览。
// 标记操作进行中时跳过，避免覆盖乐观更新。
const AUTO_REFRESH_INTERVAL = 60_000
let autoRefreshTimer: ReturnType<typeof setInterval> | null = null
let wasDeactivated = false

function waitForCanvasFrame(): Promise<void> {
  return new Promise(resolve => requestAnimationFrame(() => resolve()))
}

/** 展开目标节点的全部层级祖先，避免对尚不可见的节点执行聚焦导致画布抖动。 */
function revealNodeHierarchy(nodeId: string) {
  const parentByChild = new Map<string, string>()
  for (const edge of graphStore.edges) {
    if (!['CONTAINS', 'SUB_CONCEPT'].includes(edge.relation)) continue
    if (!parentByChild.has(edge.target)) parentByChild.set(edge.target, edge.source)
  }
  const ancestors: string[] = []
  const seen = new Set<string>([nodeId])
  let current = nodeId
  while (parentByChild.has(current)) {
    const parent = parentByChild.get(current)!
    if (seen.has(parent)) break
    seen.add(parent)
    ancestors.push(parent)
    current = parent
  }
  if (ancestors.length) graphStore.expandNodes(ancestors)
}

/**
 * 等待画布真正就绪（useGraph 的 isReady）。
 * 布局计算是异步的：从问答页跳转过来时若在就绪前就 focusNode，
 * 聚焦会落空、视口停在空白处 —— 学生看到的就是「只出现右侧详情、图谱不见了」。
 */
async function waitCanvasReady(timeout = 8000): Promise<boolean> {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    const raw: any = (canvasRef.value as any)?.isReady
    const ready = raw && typeof raw === 'object' && 'value' in raw ? raw.value : raw
    if (ready === undefined || ready === true) return true
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  return false
}

/**
 * 等待目标节点真正进入画布数据。
 * 展开祖先会触发画布数据异步重建，此时 focusElement 会找不到节点并静默失败。
 */
async function waitNodeOnCanvas(nodeId: string, timeout = 6000): Promise<boolean> {
  const t0 = Date.now()
  while (Date.now() - t0 < timeout) {
    const canvas = canvasRef.value as any
    const ready = typeof canvas?.hasRenderedNode === 'function'
      ? canvas.hasRenderedNode(nodeId)
      : canvas?.hasNode?.(nodeId)
    if (ready) return true
    await new Promise(resolve => setTimeout(resolve, 80))
  }
  return false
}

/**
 * 等画布容器尺寸稳定。
 * 图谱页被 keep-alive 缓存后从问答/路径页返回时，左侧导航可能还处于“收起”过渡态：
 * 实测容器宽度会先量到 1589px，稳定后才是 1425px。若此时就 resize/focusNode，
 * 计算出的位移是垃圾值，视口会被推到没有节点的空白区（表现为「图谱不见了」）。
 */
async function waitStableContainerSize(timeout = 2000): Promise<void> {
  const t0 = Date.now()
  let last = ''
  let stable = 0
  while (Date.now() - t0 < timeout) {
    const size = (canvasRef.value as any)?.getContainerSize?.()
    const key = size ? `${size.w}x${size.h}` : ''
    if (size && size.w > 0 && size.h > 0 && key === last) {
      stable += 1
      if (stable >= 3) return
    } else {
      stable = 0
    }
    last = key
    await new Promise<void>(resolve => requestAnimationFrame(() => resolve()))
  }
}

/** 根据跳转参数稳定地恢复画布，并自动打开右侧知识点完整详情。 */
async function restoreRouteNodeDetail(refreshFirst = false) {
  const nodeId = typeof route.query.node_id === 'string' ? route.query.node_id : ''
  if (!nodeId || route.name !== 'StudentGraph') return
  const fromReverseTeaching = route.query.from_reverse_teaching === '1'

  if (refreshFirst) {
    refreshing.value = true
    try {
      // AI反向学习可能引用刚更新的关联节点，先静默同步，替代用户手动刷新。
      await loadGraph(true)
    } catch {
      // 同步失败时继续尝试使用缓存图谱，不中断返回流程。
    } finally {
      refreshing.value = false
    }
  }

  const node = graphStore.nodes.find(item => item.id === nodeId)
  if (!node) return
  // 普通入口仍可展开祖先并定位；从 AI反向学习返回时只打开详情，
  // 不改变 expandedSet 或视口，避免整张图向下移动。
  if (!fromReverseTeaching) revealNodeHierarchy(nodeId)
  await nextTick()
  // 等画布就绪再操作，否则 resize / focus 会打在一个还没排完版的实例上
  await waitCanvasReady()
  // 热返回时容器尺寸会先抖动（左侧导航过渡态），等稳定后再 resize / focus，
  // 否则 focusNode 会基于错误尺寸算出垃圾位移，把视口推到空白区。
  await waitStableContainerSize()
  canvasRef.value?.resize()
  await waitForCanvasFrame()
  if (route.name !== 'StudentGraph' || route.query.node_id !== nodeId) return
  // 等目标节点真正进入画布（展开祖先会异步重建画布数据），否则聚焦会静默失败
  const nodeRendered = await waitNodeOnCanvas(nodeId)
  handleNodeClick(nodeId)
  // 让对应的知识点球进入选中态（蓝色光圈），学生一眼能看出是哪一个
  canvasRef.value?.selectNode(nodeId)
  if (!fromReverseTeaching && nodeRendered) {
    // 等右侧详情卡进入 DOM，再把「整张图谱」摆到未被详情卡遮挡区域的正中心。
    // 早前这里是对目标节点做 focusNode：图一大，为了把某个节点挪到中心，
    // 整张图会被整体推到右侧、左边留一大片空白。学生要的是「整个图谱在中间」，
    // 目标节点仍由 selectNode 的蓝色光圈标识。
    await nextTick()
    await waitForCanvasFrame()
    await canvasRef.value?.fitContentToVisible({
      avoidSelector: '.node-detail-card',
      gap: 16,
    })
  }
}

async function autoRefresh() {
  // 正在查看节点详情时绝不后台替换图数据；关闭详情后下一轮再同步。
  // 这既保护阅读上下文，也避免接口恰好返回时造成画布重绘。
  if (marking.value || refreshing.value || showHoverCard.value) return
  try {
    await loadGraph(true)
  } catch {
    // 静默失败，不打扰学生
  }
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') {
    autoRefresh()
  }
}

onMounted(async () => {
  graphStore.setLoading(true)
  try {
    await loadGraph()

    // 从学习路径页跳转过来时，高亮推荐路径
    const currentPath = typeof route.query.current_path === 'string' ? route.query.current_path : ''
    const pathNodeIds = currentPath ? currentPath.split(',').filter(Boolean) : []

    if (pathNodeIds.length > 0) {
      // 展开路径节点（折叠态下子节点不可见，需先展开）
      graphStore.expandNodes(pathNodeIds)
      // 确保 PREREQUISITE 关系可见（学习路径基于前置关系）
      if (!graphStore.enabledRelations.has('PREREQUISITE')) {
        graphStore.toggleRelation('PREREQUISITE')
      }
      await nextTick()
      // 高亮路径节点
      canvasRef.value?.highlightPath(pathNodeIds)
    }

    await restoreRouteNodeDetail()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '图谱加载失败，请稍后重试')
  } finally {
    graphStore.setLoading(false)
  }

  // 启动自动同步
  document.addEventListener('visibilitychange', onVisibilityChange)
  autoRefreshTimer = setInterval(autoRefresh, AUTO_REFRESH_INTERVAL)
})

onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisibilityChange)
  if (autoRefreshTimer) {
    clearInterval(autoRefreshTimer)
    autoRefreshTimer = null
  }
})

// GraphBrowsePage 被 keep-alive 缓存，详情卡又 Teleport 到 body。
// 离开知识图谱前必须先等一帧完成卸载，否则卡片会残留在智能问答、
// 学习路径、实验指导等页面上。onDeactivated 作为非路由失活的兜底。
onBeforeRouteLeave(async () => {
  closeAll()
  await nextTick()
})
onDeactivated(() => {
  wasDeactivated = true
  closeAll()
})
onActivated(async () => {
  if (!wasDeactivated) return
  wasDeactivated = false
  // 从 AI反向学习返回时自动刷新、恢复画布并打开右侧详情框。
  await restoreRouteNodeDetail(route.query.from_reverse_teaching === '1')
})

watch(
  [() => graphStore.expandedSet, () => graphStore.enabledRelations, () => graphStore.layoutMode],
  saveViewState,
  { deep: true },
)

// ======== 节点交互 ========
function handleNodeClick(nodeId: string) {
  const node = graphStore.nodes.find(n => n.id === nodeId)
  if (node) {
    selectedNode.value = node
    hoverNodeId.value = nodeId
    hoverX.value = window.innerWidth - 320
    hoverY.value = 120
    showHoverCard.value = true
  }
}

function toggleNodeExpansion(nodeId: string) {
  graphStore.toggleExpand(nodeId)
}

function collapseAllNodes() {
  closeAll()
  graphStore.collapseAll()
}

function closeAll() {
  showHoverCard.value = false
  showMarkPanel.value = false
  selectedNode.value = null
  hoverNodeId.value = ''
  // 详情关闭或离开页面时，同时撤销从问答/路径带入的持久选中光圈。
  canvasRef.value?.clearNodeSelection()
}

function openMarkPanel(nodeId: string) {
  showHoverCard.value = false
  showMarkPanel.value = true
}

function goChat(topic: string) {
  closeAll()
  router.push(`/student/course/${courseId.value}/chat?topic=${encodeURIComponent(topic)}`)
}

function goLab(topic: string) {
  closeAll()
  router.push(`/student/course/${courseId.value}/lab/chat?topic=${encodeURIComponent(topic)}`)
}

function goQuiz(topic: string) {
  closeAll()
  router.push(`/student/course/${courseId.value}/quiz?topic=${encodeURIComponent(topic)}`)
}

function goWrongBook(nodeId: string) {
  closeAll()
  router.push(`/student/course/${courseId.value}/wrong-book?node_id=${encodeURIComponent(nodeId)}`)
}

function startConceptCheck() {
  router.push({ name: 'PathTask', params: { id: courseId.value }, query: {
    ...route.query, task_type: 'concept_learning', min_questions: 3, correct_rate: .8,
  } })
}

function returnToReverseTeaching() {
  router.push({
    name: 'ReverseTeaching', params: { id: courseId.value },
    query: {
      node_id: route.query.reverse_node_id || undefined,
      node_name: route.query.reverse_node_name || undefined,
      resumed: '1',
    },
  })
}

function clearPathHighlight() {
  // 清除图谱高亮
  canvasRef.value?.clearNodeSelection()
  // 折叠所有节点回到默认浏览态
  graphStore.collapseAll()
  // 移除 URL 中的路径参数，避免刷新后又高亮
  router.replace({ query: { ...route.query, from_path: undefined, current_path: undefined } })
}

function handleSearchSelect(nodeId: string) {
  canvasRef.value?.focusNode(nodeId)
}

async function handleExport(format: string) {
  try {
    if (format === 'json') {
      canvasRef.value?.exportJSON(graphStore.nodes, graphStore.edges)
      ElMessage.success('JSON 数据已开始下载')
    } else {
      await canvasRef.value?.exportImage(format as 'png' | 'svg')
      ElMessage.success(`${format.toUpperCase()} 图片已开始下载`)
    }
  } catch (error: any) {
    ElMessage.error(error?.message || '导出失败，请稍后重试')
  }
}

async function handleMark(nodeId: string, mastery: string, exam: boolean) {
  marking.value = true
  try {
    await markNode(nodeId, mastery as any, exam)
    showMarkPanel.value = false
  } finally {
    marking.value = false
  }
}
</script>

<style scoped>
.path-learning-banner{position:absolute;top:14px;left:50%;z-index:15;display:flex;min-width:440px;max-width:620px;transform:translateX(-50%);align-items:center;justify-content:space-between;gap:18px;padding:12px 14px;border:1px solid #BFDBFE;border-radius:13px;background:rgba(255,255,255,.96);box-shadow:0 10px 28px rgba(37,99,235,.15);backdrop-filter:blur(8px)}.path-learning-banner span,.path-learning-banner strong,.path-learning-banner small{display:block}.path-learning-banner span{color:#2563EB;font-size:8px;font-weight:800}.path-learning-banner strong{margin-top:2px;color:#34384b;font-size:11px}.path-learning-banner small{margin-top:2px;color:#9096a7;font-size:8px}@media(max-width:650px){.path-learning-banner{top:8px;min-width:0;width:calc(100% - 20px)}.path-learning-banner small{display:none}}
.reverse-return-banner{border-color:#fed7aa}.reverse-return-banner span{color:#c2410c}
</style>
