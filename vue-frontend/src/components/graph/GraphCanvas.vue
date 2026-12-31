<template>
  <div class="graph-shell relative w-full h-full min-h-500px rounded-lg">
    <!-- G6 画布容器 -->
    <div
      ref="containerRef"
      class="w-full h-full absolute inset-0"
      :class="{ 'opacity-0': graphStore.nodes.length > 0 && !isReady }"
    />

    <!-- 加载遮罩 -->
    <div
      v-if="(!loadingManagedExternally && graphStore.isLoading) || (graphStore.nodes.length > 0 && !isReady)"
      class="absolute inset-0 flex-center bg-white/80 z-10"
    >
      <div class="graph-loading-card">
        <el-icon class="animate-spin" size="34"><Loading /></el-icon>
        <strong>{{ graphStore.isLoading ? '正在读取图谱数据' : '正在计算并绘制图谱' }}</strong>
        <small>{{ graphStore.isLoading ? '获取节点与关系，请稍候' : '正在固定节点坐标，即将完成' }}</small>
        <el-progress
          :percentage="graphStore.uploadProgress > 0 ? graphStore.uploadProgress : 70"
          :indeterminate="graphStore.uploadProgress <= 0"
          :duration="1.4"
          :show-text="graphStore.uploadProgress > 0"
          :stroke-width="7"
        />
      </div>
    </div>

    <!-- 空状态 -->
    <div
      v-if="!graphStore.isLoading && graphStore.nodes.length === 0"
      class="absolute inset-0 flex-center z-10"
    >
      <el-result
        icon="info"
        title="暂无图谱数据"
        :sub-title="emptyText"
      />
    </div>

    <!-- 图谱统计信息 -->
    <div
      v-if="!graphStore.isLoading && isReady && graphStore.nodes.length > 0"
      class="graph-stats absolute top-3 right-3 z-10"
    >
      <span><strong>{{ graphStore.visibleNodeCount }}</strong> / {{ graphStore.nodeCount }} 节点</span>
      <i />
      <span><strong>{{ graphStore.visibleEdgeCount }}</strong> / {{ graphStore.edgeCount }} 关系</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, toRef, computed, watch, onMounted, onUnmounted } from 'vue'
import { useGraph } from '@/composables/useGraph'
import { useGraphStore } from '@/stores/graph'

const props = defineProps<{
  mode?: 'teacher' | 'student' | 'path'
  readOnly?: boolean
  draggableNodes?: boolean
  panCanvas?: boolean
  disableEdgeClick?: boolean
  batchMode?: boolean
  courseId?: number  // V2: 用于持久化布局坐标到 localStorage
  /** 父页面已经提供全屏加载层时，避免重复显示相同的图谱进度卡片。 */
  loadingManagedExternally?: boolean
}>()

const emit = defineEmits<{
  'node-click': [nodeId: string]
  'node-right-click': [nodeId: string, x: number, y: number]
  'edge-click': [edgeId: string]
  'canvas-click': []
}>()

const containerRef = ref<HTMLElement | null>(null)
const graphStore = useGraphStore()
let resizeObserver: ResizeObserver | null = null
let resizeTimer: ReturnType<typeof setTimeout> | null = null
let resizeEnableTimer: ReturnType<typeof setTimeout> | null = null
let resizeEnabled = false
/** 记录上次节点数量，只在图数据变化（节点数变化）时重新 init */
let prevNodeCount = 0
/** 是否已经完成首次初始化 */
let hasInitialized = false

const emptyText = computed(() => {
  if (props.mode === 'teacher') return '请先上传课程文件生成图谱'
  return '该课程暂无图谱数据'
})

const { init, isReady, updateNodeColor, highlightPath, selectNodes, selectNode, clearNodeSelection, hasNode, hasRenderedNode, changeLayout, focusNode, fitContentToVisible, fitView, resize, exportImage, exportJSON, zoomIn, zoomOut, zoomToFit, relayoutVisible, resetDefaultLayout, getPositions } =
  useGraph(containerRef, {
    mode: props.mode || 'teacher',
    readOnly: props.readOnly,
    draggableNodes: props.draggableNodes,
    panCanvas: props.panCanvas,
    disableEdgeClick: toRef(props, 'disableEdgeClick') as any,
    batchMode: toRef(props, 'batchMode') as any,
    courseId: props.courseId,
    onNodeClick: (nodeId) => emit('node-click', nodeId),
    onNodeRightClick: (nodeId, x, y) => emit('node-right-click', nodeId, x, y),
    onEdgeClick: (edgeId) => emit('edge-click', edgeId),
    onCanvasClick: () => emit('canvas-click'),
  })

// 只在图谱数据加载/重新生成时才重建 G6（节点数变化），标记/筛选不触发重建
watch(
  () => graphStore.nodes.length,
  (count) => {
    if (count > 0 && containerRef.value && count !== prevNodeCount) {
      prevNodeCount = count
      init()
      hasInitialized = true
    }
  }
)

watch(isReady, (ready) => {
  resizeEnabled = false
  if (resizeEnableTimer) clearTimeout(resizeEnableTimer)
  if (!ready) return
  resizeEnableTimer = setTimeout(() => {
    if (containerRef.value) {
      // 初始化时 flex 工具栏可能尚未完成高度分配。此前这里只记录最终尺寸，
      // 却没有同步 G6，导致 canvas 保留整个 main 的旧高度（如 915px），
      // 返回缓存页后整张画布便发生纵向位移。
      resize()
      lastW = containerRef.value.clientWidth
      lastH = containerRef.value.clientHeight
    }
    resizeEnabled = true
  }, 300)
})

// ResizeObserver：容器尺寸变化时调整画布大小。
// 注意：只调用 graph.resize()，绝不调用 fitView()/zoom 等会触发视口变换的方法，
// 否则会与拖拽/缩放行为相互触发，造成重复渲染甚至卡死。
let lastW = 0
let lastH = 0
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && containerRef.value) {
    resizeObserver = new ResizeObserver(() => {
      const el = containerRef.value
      if (!el) return
      const w = el.clientWidth
      const h = el.clientHeight
      if (!isReady.value || !resizeEnabled) {
        lastW = w
        lastH = h
        return
      }
      // 尺寸未真正变化则忽略，避免 1px 抖动造成的反复 resize
      if (w === lastW && h === lastH) return
      if (resizeTimer) clearTimeout(resizeTimer)
      resizeTimer = setTimeout(() => {
        if (w === el.clientWidth && h === el.clientHeight) {
          lastW = w
          lastH = h
          resize()
        }
      }, 150)
    })
    lastW = containerRef.value.clientWidth
    lastH = containerRef.value.clientHeight
    resizeObserver.observe(containerRef.value)
  }
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  if (resizeTimer) clearTimeout(resizeTimer)
  if (resizeEnableTimer) clearTimeout(resizeEnableTimer)
})

// 暴露方法给父组件
// isReady 一并暴露：父组件从问答跳转过来时需要等画布真正就绪再 focus/选中，
// 否则布局还在异步计算，聚焦会落空甚至停在空白视口（表现为「图谱不见了」）。
/**
 * 当前画布容器尺寸。
 * 供父组件在 KeepAlive 热返回（图谱页被缓存后从问答/路径页返回）时，
 * 等待布局稳定再 resize/focusNode —— 否则会拿到"左侧导航尚未展开"的瞬时宽度。
 */
function getContainerSize() {
  const el = containerRef.value
  return el ? { w: el.clientWidth, h: el.clientHeight } : { w: 0, h: 0 }
}

defineExpose({ isReady, hasNode, hasRenderedNode, updateNodeColor, highlightPath, selectNodes, selectNode, clearNodeSelection, changeLayout, focusNode, fitContentToVisible, fitView, resize, exportImage, exportJSON, zoomIn, zoomOut, zoomToFit, relayoutVisible, resetDefaultLayout, getPositions, getContainerSize })
</script>

<style scoped>
.min-h-500px {
  min-height: 500px;
}
.graph-shell {
  overflow: hidden;
  border: 1px solid #e1e7f0;
  background-color: #f8faff;
  background-image: radial-gradient(circle, rgba(99, 102, 241, .12) 1px, transparent 1px);
  background-size: 22px 22px;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.9);
}
.graph-stats {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 11px;
  border: 1px solid rgba(218, 225, 238, .9);
  border-radius: 999px;
  color: #7b8496;
  background: rgba(255,255,255,.88);
  box-shadow: 0 8px 24px rgba(36, 48, 78, .08);
  backdrop-filter: blur(10px);
  font-size: 11px;
}
.graph-loading-card{width:min(320px,80%);padding:22px 24px;border:1px solid #e2e7f0;border-radius:14px;color:#2563EB;background:rgba(255,255,255,.96);box-shadow:0 12px 36px rgba(45,55,90,.12);text-align:center}.graph-loading-card strong,.graph-loading-card small{display:block}.graph-loading-card strong{margin-top:8px;color:#374151;font-size:14px}.graph-loading-card small{margin:4px 0 14px;color:#8a93a5;font-size:11px}.graph-loading-card :deep(.el-progress){width:100%}
.graph-stats strong { color: #2563EB; font-size: 12px; }
.graph-stats i { width: 1px; height: 12px; background: #dfe4ee; }
</style>
