<template>
  <div class="h-full flex flex-col">
    <!-- 工具栏 -->
    <GraphToolbar
      :layout="graphStore.layoutMode"
      :show-delete="!!selectedNodeId"
      :batch-mode="batchMode"
      :can-undo="canUndo"
      :can-redo="canRedo"
      :regenerating="regenerating"
      :clearing="clearing"
      :layout-saving="layoutSaving"
      @add-node="showAddNodeDialog = true"
      @add-relation="showAddRelationDialog = true"
      @change-layout="canvasRef?.changeLayout($event)"
      @zoom-in="canvasRef?.zoomIn()"
      @zoom-out="canvasRef?.zoomOut()"
      @zoom-fit="canvasRef?.zoomToFit()"
      @relayout="canvasRef?.relayoutVisible()"
      @expand-all="graphStore.expandAll()"
      @collapse-all="collapseAllNodes"
      @default-layout="canvasRef?.resetDefaultLayout()"
      @save-layout="handleSaveLayout"
      @export-png="handleExportImage('png')"
      @export-svg="handleExportImage('svg')"
      @export-json="handleExportJSON"
      @delete-selected="handleDeleteNode"
      @to-quiz="handleToQuiz"
      @toggle-batch="toggleBatchMode"
      @undo="undo"
      @redo="redo"
      @regenerate="showRegenerateDialog = true"
      @clear-all="handleClearAll"
    />

    <!-- 关系类型筛选（方案 A：默认仅 CONTAINS 骨架，按需勾选其他关系） -->
    <div v-if="graphStore.nodes.length > 0" class="px-3 py-2 bg-gray-50 border-b border-gray-200">
      <RelationFilter />
    </div>

    <!-- 编辑页只处理图谱草稿；学生掌握度统一在“学情概览”查看。 -->
    <div v-if="graphStore.nodes.length > 0" class="px-3 py-1.5 bg-blue-50 border-b border-blue-100 flex items-center gap-3 text-sm">
      <span class="text-gray-500">图谱草稿编辑</span>
      <span class="text-gray-400 text-xs">学生学情与教学建议请前往学情概览</span>
      <div class="flex-1" />
      <div class="flex items-center gap-2">
        <el-tooltip
          v-if="publishStatus?.quality"
          :content="qualityMessage"
          placement="bottom"
        >
          <el-tag :type="publishStatus.quality.ready ? 'success' : 'danger'" size="small">
            结构质量 {{ publishStatus.quality.score }} 分
          </el-tag>
        </el-tooltip>
        <el-tag v-if="publishStatus?.published && !publishStatus?.dirty" type="success" size="small">
          已发布 v{{ publishStatus.version }}
        </el-tag>
        <el-tag v-else-if="publishStatus?.published && publishStatus?.dirty" type="warning" size="small">
          草稿已修改（学生仍看 v{{ publishStatus.version }}）
        </el-tag>
        <el-tag v-else type="info" size="small">
          未发布（学生暂不可见）
        </el-tag>
        <el-button
          size="small"
          type="primary"
          :loading="publishing"
          @click="handlePublish"
        >
          {{ publishStatus?.published ? '重新发布' : '发布图谱' }}
        </el-button>
      </div>
    </div>

    <!-- 前置关系成环警告 -->
    <div v-if="graphStore.cyclicEdges.length > 0" class="px-3 py-2 bg-red-50 border-b border-red-200 flex items-center gap-2 text-sm text-red-700">
      <el-icon><WarningFilled /></el-icon>
      <span>检测到 {{ graphStore.cyclicEdges.length }} 条前置关系形成循环依赖，可能导致学习路径死锁，请检查并修复：</span>
      <span v-for="(e, i) in graphStore.cyclicEdges.slice(0, 3)" :key="i" class="text-xs bg-red-100 px-2 py-0.5 rounded">
        {{ graphStore.nodes.find(n => n.id === e.source)?.label || e.source }} → {{ graphStore.nodes.find(n => n.id === e.target)?.label || e.target }}
      </span>
      <span v-if="graphStore.cyclicEdges.length > 3" class="text-xs">等...</span>
      <el-button
        class="ml-auto shrink-0"
        size="small"
        type="danger"
        plain
        :loading="repairingCycles"
        @click="handleRepairCycles"
      >
        AI 一键修复
      </el-button>
    </div>

    <!-- 批量模式提示条 -->
    <div v-if="batchMode" class="batch-hint-bar">
      <el-icon><InfoFilled /></el-icon>
      <span>批量选择模式：点击画布节点或左侧面板知识点进行多选</span>
      <span class="batch-hint-count">已选 {{ batchSelectedIds.size }} 个</span>
      <el-button size="small" text @click="toggleBatchMode">退出</el-button>
    </div>

    <!-- 上传区域（无图谱时显示） -->
    <div v-if="graphStore.nodes.length === 0 && !graphStore.isLoading" class="p-6 border-b border-gray-200 bg-white">
      <el-upload
        drag
        :auto-upload="false"
        :on-change="handleFileSelect"
        :accept="'.pdf,.docx,.pptx,.xlsx,.txt,.md,.markdown,.html,.htm,.rtf,.epub,.csv,.json,.xml,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff'"
        :limit="1"
      >
        <div class="p-8">
          <el-icon class="text-4xl text-gray-300 mb-3" size="48"><UploadFilled /></el-icon>
          <p class="text-gray-600">拖拽课程文件到此处，或点击上传</p>
          <p class="text-xs text-gray-400 mt-1">支持 PDF / Word / PPTX / XLSX / 文本 / 网页 / EPUB</p>
        </div>
      </el-upload>
      <div v-if="uploading" class="mt-4">
        <el-steps :active="currentStep" align-center>
          <el-step title="文档上传" />
          <el-step title="文本解析" />
          <el-step title="AI 抽取" />
          <el-step title="图谱写入" />
        </el-steps>
        <div class="upload-live-status">
          <el-progress :percentage="uploadProgress" :stroke-width="8" />
          <span>{{ uploadMessage }}</span>
        </div>
      </div>
    </div>

    <!-- 图谱区：中央画布 + 可选右侧批量面板 -->
    <div v-else class="flex flex-1 overflow-hidden">
      <!-- 中央画布（含浮动面板） -->
      <div class="flex-1 relative">
        <GraphCanvas
          ref="canvasRef"
          mode="teacher"
          :course-id="courseId"
          :draggable-nodes="true"
          :pan-canvas="true"
          :disable-edge-click="batchMode"
          :batch-mode="batchMode"
          :loading-managed-externally="true"
          @node-click="handleNodeClick"
          @node-right-click="handleNodeRightClick"
          @edge-click="handleEdgeClick"
          @canvas-click="handleCanvasClick"
        />
        <!-- 右键菜单（非批量模式） -->
        <NodeContextMenu
          v-if="!batchMode"
          :visible="contextMenu.visible"
          :x="contextMenu.x"
          :y="contextMenu.y"
          :node-id="contextMenu.nodeId"
          :expanded="graphStore.expandedSet.has(contextMenu.nodeId)"
          @close="contextMenu.visible = false"
          @edit="handleEditFromMenu"
          @delete="handleDeleteNode"
          @toggle-expand="graphStore.toggleExpand($event)"
          @add-relation="showAddRelationDialog = true"
        />
        <!-- 浮动节点详情面板（非批量模式，选中节点时显示，直接叠加画布之上） -->
        <NodePropertyPanel
          v-if="!batchMode"
          :node="selectedNode"
          :course-id="courseId"
          @close="selectedNodeId = null"
          @save="handleSaveNode"
          @delete="handleDeleteNode"
          @toggle-expand="graphStore.toggleExpand($event)"
        />
      </div>
      <!-- 批量模式右侧面板 -->
      <div v-if="batchMode" class="batch-selection-panel">
        <div class="panel-header">
          <h3 class="panel-title">已选知识点</h3>
          <span class="panel-count">{{ batchSelectedIds.size }} 个</span>
        </div>
        <div v-if="batchSelectedIds.size === 0" class="panel-empty">
          点击画布节点或左侧面板知识点进行选择
        </div>
        <div v-else class="panel-list">
          <div
            v-for="nodeId in batchSelectedIds"
            :key="nodeId"
            class="panel-item"
            @click="toggleBatchNode(nodeId)"
          >
            <span
              class="item-dot"
              :style="{ background: getNodeColorById(nodeId) }"
            />
            <span class="item-name">{{ getNodeLabelById(nodeId) }}</span>
            <span class="item-type">{{ getNodeTypeById(nodeId) }}</span>
            <button class="item-remove" title="取消选择">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部浮动操作栏（批量模式） -->
    <Transition name="bar-rise">
      <div v-if="batchMode && batchSelectedIds.size > 0" class="batch-action-bar">
        <div class="bar-inner">
          <div class="bar-left">
            <button class="bar-clear-btn" @click="clearBatchSelection">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg>
            </button>
            <span class="bar-count">已选 <strong>{{ batchSelectedIds.size }}</strong> 个知识点</span>
          </div>
          <div class="bar-actions">
            <button class="bar-btn primary" @click="batchToQuiz">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9.937 15.5A2 2 0 008 14.063l-6.135-1.582a.5.5 0 010-.962L8 9.936A2 2 0 009.937 8l1.582-6.135a.5.5 0 01.963 0L14.063 8A2 2 0 0016 9.937l6.135 1.582a.5.5 0 010 .962L16 14.063A2 2 0 0014.063 16l-1.582 6.135a.5.5 0 01-.963 0L9.937 15.5zM12 6V4"/></svg>
              去出题
            </button>
            <button class="bar-btn danger" :disabled="batchDeleting" @click="batchDeleteNodes">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2m3 0v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6h14M10 11v6M14 11v6"/></svg>
              {{ batchDeleting ? '删除中...' : '批量删除' }}
            </button>
          </div>
        </div>
      </div>
    </Transition>

    <el-dialog
      v-model="showRegenerateDialog"
      title="AI 更新知识图谱"
      width="560px"
      class="regenerate-dialog"
      :close-on-click-modal="!regenerating"
      :close-on-press-escape="!regenerating"
      :show-close="!regenerating"
    >
      <div class="regenerate-intro">
        <div class="regenerate-icon"><el-icon><Refresh /></el-icon></div>
        <div>
          <strong>重新分析当前课程的全部已上传资料</strong>
          <p>AI 每次计算的结果可能不同。新结果只写入教师草稿，学生仍看到当前已发布版本。</p>
        </div>
      </div>

      <el-radio-group v-model="regenerateMode" class="regenerate-options" :disabled="regenerating">
        <el-radio value="merge" border>
          <span class="option-title">合并更新（推荐）</span>
          <span class="option-desc">保留教师手动修改和现有节点，补充或更新 AI 识别结果</span>
        </el-radio>
        <el-radio value="replace" border>
          <span class="option-title">替换当前草稿</span>
          <span class="option-desc">丢弃当前草稿中的手动调整，以本次重新抽取结果完整重建</span>
        </el-radio>
      </el-radio-group>

      <el-alert
        v-if="regenerateMode === 'replace'"
        title="替换不会影响学生端已发布版本，但教师当前未发布的手动修改将被覆盖。"
        type="warning"
        :closable="false"
        show-icon
      />
      <div v-if="regenerating" class="regenerate-progress">
        <el-progress :percentage="regenerateProgress" :stroke-width="8" />
        <span>{{ regenerateMessage }}</span>
      </div>

      <template #footer>
        <el-button :disabled="regenerating" @click="showRegenerateDialog = false">取消</el-button>
        <el-button type="warning" :loading="regenerating" @click="handleRegenerate">
          {{ regenerating ? '正在重新计算' : '开始更新草稿' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 添加节点对话框 -->
    <el-dialog v-model="showAddNodeDialog" title="添加知识点" width="420px">
      <el-form :model="newNodeForm" label-position="top">
        <el-form-item label="名称">
          <el-input v-model="newNodeForm.name" placeholder="知识点名称" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="newNodeForm.type" class="w-full">
            <el-option v-for="t in nodeTypes" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="newNodeForm.description" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddNodeDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleAddNode">添加</el-button>
      </template>
    </el-dialog>

    <!-- 添加关系对话框 -->
    <el-dialog v-model="showAddRelationDialog" title="添加关系" width="420px">
      <el-form :model="newRelationForm" label-position="top">
        <el-form-item label="源节点">
          <el-select v-model="newRelationForm.sourceId" class="w-full" filterable>
            <el-option v-for="n in graphStore.nodes" :key="n.id" :label="n.label" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标节点">
          <el-select v-model="newRelationForm.targetId" class="w-full" filterable>
            <el-option v-for="n in graphStore.nodes" :key="n.id" :label="n.label" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="关系类型">
          <el-select v-model="newRelationForm.relType" class="w-full">
            <el-option v-for="r in relTypes" :key="r.value" :label="r.label" :value="r.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddRelationDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleAddRelation">添加</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showEditRelationDialog" title="编辑图谱关系" width="440px">
      <el-form :model="editRelationForm" label-position="top">
        <el-form-item label="源节点">
          <el-select v-model="editRelationForm.sourceId" class="w-full" filterable>
            <el-option v-for="n in graphStore.nodes" :key="n.id" :label="n.label" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标节点">
          <el-select v-model="editRelationForm.targetId" class="w-full" filterable>
            <el-option v-for="n in graphStore.nodes" :key="n.id" :label="n.label" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="关系类型">
          <el-select v-model="editRelationForm.relType" class="w-full">
            <el-option v-for="r in relTypes" :key="r.value" :label="r.label" :value="r.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="danger" plain @click="handleDeleteRelation">删除关系</el-button>
        <el-button @click="showEditRelationDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleEditRelation">保存修改</el-button>
      </template>
    </el-dialog>

    <!-- 加载遮罩 -->
    <LoadingOverlay :visible="graphStore.isLoading" :text="graphLoadingMessage" :progress="graphStore.uploadProgress" />
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, inject, watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import GraphCanvas from '@/components/graph/GraphCanvas.vue'
import GraphToolbar from '@/components/graph/GraphToolbar.vue'
import RelationFilter from '@/components/graph/RelationFilter.vue'
import NodePropertyPanel from '@/components/graph/NodePropertyPanel.vue'
import NodeContextMenu from '@/components/graph/NodeContextMenu.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import { useGraphStore } from '@/stores/graph'
import { useAuthStore } from '@/stores/auth'
import { teacherApi } from '@/api/teacher'
import { getRelationLabel } from '@/utils/colors'
import { createJobId } from '@/utils/id'
import type { GraphEdge, GraphNode } from '@/types/graph'

const route = useRoute()
const router = useRouter()
const graphStore = useGraphStore()
const authStore = useAuthStore()

const canvasRef = ref<InstanceType<typeof GraphCanvas> | null>(null)
const courseId = computed(() => Number(route.params.id))
let loadedGraphCourseId: number | null = null
const viewStateReady = ref(false)
// v4 首次启用章节分区 v2；使用新 key，避免旧版 clustered 缓存让用户看不到新布局。
const graphViewStateKey = computed(() => `kg_view_v4_${courseId.value}_teacher`)

function restoreGraphViewState(): boolean {
  try {
    const saved = JSON.parse(localStorage.getItem(graphViewStateKey.value) || '{}')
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

function saveGraphViewState() {
  if (!viewStateReady.value) return
  try {
    localStorage.setItem(graphViewStateKey.value, JSON.stringify({
      expanded: [...graphStore.expandedSet],
      relations: [...graphStore.enabledRelations],
      layout: graphStore.layoutMode,
    }))
  } catch { /* 存储不可用时不阻断编辑 */ }
}

const uploading = ref(false)
const currentStep = ref(0)
const uploadProgress = ref(0)
const uploadMessage = ref('等待上传')
const saving = ref(false)
const showRegenerateDialog = ref(false)
const regenerating = ref(false)
const clearing = ref(false)
const layoutSaving = ref(false)
const regenerateMode = ref<'merge' | 'replace'>('merge')
const regenerateProgress = ref(0)
const regenerateMessage = ref('等待开始')
const repairingCycles = ref(false)
const graphLoadingMessage = ref('正在加载图谱数据')

async function handleExportImage(format: 'png' | 'svg') {
  try {
    await canvasRef.value?.exportImage(format)
    ElMessage.success(`${format.toUpperCase()} 图片已开始下载`)
  } catch (error: any) {
    ElMessage.error(error?.message || '图片导出失败，请稍后重试')
  }
}

function handleExportJSON() {
  try {
    canvasRef.value?.exportJSON(graphStore.nodes, graphStore.edges)
    ElMessage.success('JSON 数据已开始下载')
  } catch (error: any) {
    ElMessage.error(error?.message || '导出失败，请稍后重试')
  }
}

async function handleSaveLayout() {
  if (layoutSaving.value || !canvasRef.value) return
  const positions = canvasRef.value.getPositions()
  if (!Object.keys(positions).length) {
    ElMessage.warning('当前没有可保存的节点位置')
    return
  }

  layoutSaving.value = true
  try {
    // 连同当前布局形态一起保存：学生端默认布局要与教师端保持一致
    const { data } = await teacherApi.saveGraphLayout(courseId.value, positions, graphStore.layoutMode)
    ElMessage.success(`布局已保存（${data.saved_count} 个节点），刷新后仍会保留`)
    await loadPublishStatus()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '布局保存失败，请稍后重试')
  } finally {
    layoutSaving.value = false
  }
}

async function handleClearAll() {
  if (clearing.value) return
  try {
    await ElMessageBox.confirm(
      '将永久清空当前课程的图谱草稿、左侧章节与知识点目录、上传记录和源文件，随后可重新上传。学生正在查看的已发布版本不会被删除。此操作不可撤销，确定继续？',
      '确认一键清除',
      {
        type: 'error',
        confirmButtonText: '清除并重新上传',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch { return }

  clearing.value = true
  graphStore.setLoading(true)
  graphLoadingMessage.value = '正在清空图谱与上传资料'
  try {
    const { data } = await teacherApi.clearGraph(courseId.value)
    graphStore.clear()
    selectedNodeId.value = null
    clearBatchSelection()
    editHistory.value = []
    historyIndex.value = -1
    loadedGraphCourseId = null
    viewStateReady.value = false
    localStorage.removeItem(graphViewStateKey.value)
    ElMessage.success(`已清除 ${data.deleted_nodes} 个知识点、${data.deleted_chapters} 个章节目录和 ${data.deleted_documents} 份资料，现在可以重新上传`)
    await loadPublishStatus()
    triggerChapterRefresh()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '一键清除失败，请稍后重试')
  } finally {
    graphStore.setLoading(false)
    clearing.value = false
  }
}

// ========== 撤销/重做 ==========
interface HistoryEntry {
  description: string
  undo: () => Promise<void>
  redo: () => Promise<void>
}
const editHistory = ref<HistoryEntry[]>([])
const historyIndex = ref(-1)  // 指向最近一次执行的操作
const canUndo = computed(() => historyIndex.value >= 0)
const canRedo = computed(() => historyIndex.value < editHistory.value.length - 1)
const undoing = ref(false)

function pushHistory(entry: HistoryEntry) {
  // 如果之前 undo 过，截断 redo 部分
  if (historyIndex.value < editHistory.value.length - 1) {
    editHistory.value = editHistory.value.slice(0, historyIndex.value + 1)
  }
  editHistory.value.push(entry)
  historyIndex.value = editHistory.value.length - 1
}

async function undo() {
  if (!canUndo.value || undoing.value) return
  undoing.value = true
  try {
    const entry = editHistory.value[historyIndex.value]
    await entry.undo()
    historyIndex.value--
    ElMessage.info(`已撤销：${entry.description}`)
  } catch {
    ElMessage.error('撤销失败，请手动修正')
  } finally {
    undoing.value = false
  }
}

async function redo() {
  if (!canRedo.value || undoing.value) return
  undoing.value = true
  try {
    historyIndex.value++
    const entry = editHistory.value[historyIndex.value]
    await entry.redo()
    ElMessage.info(`已重做：${entry.description}`)
  } catch {
    historyIndex.value--
    ElMessage.error('重做失败')
  } finally {
    undoing.value = false
  }
}

// 选中节点
const selectedNodeId = ref<string | null>(null)
const selectedNode = computed(() =>
  graphStore.nodes.find(n => n.id === selectedNodeId.value) || null
)

// 图谱发布状态
const publishStatus = ref<{
  version: string | null
  published_at: string | null
  dirty: boolean
  published: boolean
  quality: {
    ready: boolean
    score: number
    blockers: string[]
    warnings: string[]
  }
} | null>(null)
const publishing = ref(false)
const qualityMessage = computed(() => {
  const quality = publishStatus.value?.quality
  if (!quality) return '结构质量报告加载中'
  const messages = [...quality.blockers, ...quality.warnings]
  return messages.length ? messages.join('；') : '节点、关系和来源检查通过'
})

async function loadPublishStatus() {
  try {
    const { data } = await teacherApi.getPublishStatus(courseId.value)
    publishStatus.value = data
  } catch { /* 静默失败 */ }
}

async function handleRepairCycles() {
  if (repairingCycles.value || graphStore.cyclicEdges.length === 0) return
  try {
    await ElMessageBox.confirm(
      '系统将分析所有前置关系，并删除构成循环的最小回边集合。该操作会修改教师草稿，是否继续？',
      'AI 一键修复前置环',
      { type: 'warning', confirmButtonText: '开始修复', cancelButtonText: '取消' },
    )
  } catch { return }

  repairingCycles.value = true
  try {
    const { data } = await teacherApi.repairPrerequisiteCycles(courseId.value)
    await loadGraph()
    await loadPublishStatus()
    if (!data.removed_count) {
      ElMessage.success('复检完成，当前已不存在前置循环')
      return
    }
    const repaired = data.removed_edges
      .slice(0, 3)
      .map(edge => `${edge.source_label} → ${edge.target_label}`)
      .join('、')
    ElMessage.success(`已修复 ${data.removed_count} 条循环关系：${repaired}`)
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '自动修复失败，请稍后重试')
  } finally {
    repairingCycles.value = false
  }
}

async function handlePublish() {
  const quality = publishStatus.value?.quality
  if (quality && !quality.ready) {
    ElMessage.error(`暂不能发布：${quality.blockers.join('；')}`)
    return
  }
  try {
    await ElMessageBox.confirm(
      '发布后学生端将立即看到此版本图谱。确定发布？',
      '发布图谱',
      { type: 'warning', confirmButtonText: '发布', cancelButtonText: '取消' }
    )
  } catch { return }

  publishing.value = true
  try {
    // 发布的不只是节点和关系，也包括教师当前看到的固定排列与布局形态。
    const positions = canvasRef.value?.getPositions() || {}
    const { data } = await teacherApi.publishGraph(courseId.value, positions, graphStore.layoutMode)
    ElMessage.success(`图谱已发布（v${data.version}，${data.node_count} 个知识点）`)
    await loadPublishStatus()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '发布失败')
  } finally {
    publishing.value = false
  }
}

async function handleRegenerate() {
  if (regenerating.value) return
  if (regenerateMode.value === 'replace') {
    try {
      await ElMessageBox.confirm(
        '当前教师草稿中的手动调整会被覆盖。学生端已发布版本不会变化，确定继续？',
        '确认替换当前草稿',
        { type: 'warning', confirmButtonText: '确认替换', cancelButtonText: '返回检查' }
      )
    } catch { return }
  }

  regenerating.value = true
  regenerateProgress.value = 1
  regenerateMessage.value = '正在准备课程资料'
  const jobId = createJobId()
  const timer = window.setInterval(async () => {
    try {
      const { data } = await teacherApi.getUploadStatus(jobId)
      regenerateProgress.value = Number(data.progress || regenerateProgress.value)
      regenerateMessage.value = data.message || regenerateMessage.value
    } catch { /* 主请求负责展示错误 */ }
  }, 1000)

  try {
    const { data } = await teacherApi.regenerateGraph(courseId.value, regenerateMode.value, jobId)
    regenerateProgress.value = 100
    regenerateMessage.value = '图谱草稿更新完成'
    selectedNodeId.value = null
    editHistory.value = []
    historyIndex.value = -1
    await loadGraph()
    showRegenerateDialog.value = false
    ElMessage.success(
      `已重新分析 ${data.documents_processed} 份资料，生成 ${data.node_count} 个知识点、${data.relation_count} 条关系；请检查后再发布`
    )
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || 'AI 更新失败，当前草稿未改变')
  } finally {
    window.clearInterval(timer)
    regenerating.value = false
  }
}

// 右键菜单
const contextMenu = reactive({ visible: false, x: 0, y: 0, nodeId: '' })

// 表单
const showAddNodeDialog = ref(false)
const showAddRelationDialog = ref(false)
const newNodeForm = reactive({ name: '', type: '概念', description: '' })
const newRelationForm = reactive({ sourceId: '', targetId: '', relType: 'PREREQUISITE' })
const showEditRelationDialog = ref(false)
const selectedEdgeIndex = ref<number | null>(null)
const selectedEdge = computed<GraphEdge | null>(() =>
  selectedEdgeIndex.value === null ? null : graphStore.edges[selectedEdgeIndex.value] || null
)
const editRelationForm = reactive({ sourceId: '', targetId: '', relType: 'PREREQUISITE' })

const nodeTypes = ['概念', '定义', '定理', '公式', '算法', '实验']
const relTypes = (['PREREQUISITE', 'RELATED', 'APPLICATION', 'CONTAINS', 'SUB_CONCEPT'] as const).map(
  value => ({ value, label: getRelationLabel(value) })
)

// ========== 批量操作（注入 TeacherLayout 共享状态）==========
const batchMode = inject<Ref<boolean>>('batchMode', ref(false))
const batchSelectedIds = inject<Ref<Set<string>>>('batchSelectedIds', ref(new Set()))
const toggleBatchModeFn = inject<() => void>('toggleBatchMode', () => {})
const toggleSharedBatchNode = inject<(nodeId: string) => void>('toggleSharedBatchNode', () => {})
const clearSharedBatchSelection = inject<() => void>('clearSharedBatchSelection', () => {})
const triggerChapterRefresh = inject<() => void>('triggerChapterRefresh', () => {})
const batchDeleting = ref(false)

// 注入：上传/删除文档后由 TeacherLayout 触发的图谱重新加载信号
const graphReloadTrigger = inject<Ref<number>>('graphReloadTrigger', ref(0))

// 退出批量模式时清除画布上残留的黄色高亮选中圈：
// TeacherLayout.toggleBatchMode 退出时已清空 batchSelectedIds，但 G6 画布上的
// highlighted 状态由 selectNodes 写入、不会随数据清空自动撤销，需主动 clearNodeSelection。
watch(batchMode, (active) => {
  if (!active) canvasRef.value?.clearNodeSelection()
})

// 批量选中集合变化（无论来自画布点击还是左侧面板勾选）时，统一同步画布黄色高亮。
// 之前左侧 ChapterPanel.handleEntityClick 只调 toggleSharedBatchNode 更新数据、
// 未通知画布，导致勾选后画布节点无变化。收敛到 watch 后所有来源一致生效。
watch(batchSelectedIds, () => {
  if (batchMode.value) {
    canvasRef.value?.selectNodes(Array.from(batchSelectedIds.value))
  } else {
    canvasRef.value?.clearNodeSelection()
  }
})

// ======== 图谱加载 ========
async function loadGraph() {
  graphStore.setLoading(true)
  graphStore.setUploadProgress(10)
  graphLoadingMessage.value = '正在请求节点与关系数据'
  try {
    const res = await teacherApi.getGraph(courseId.value)
    graphStore.setUploadProgress(55)
    graphLoadingMessage.value = '图谱数据已接收，正在解析关系'
    const hadGraph = loadedGraphCourseId === courseId.value && graphStore.nodes.length > 0
    const expanded = new Set(graphStore.expandedSet)
    if (hadGraph) {
      graphStore.updateGraphData(res.data)
      graphStore.expandedSet = new Set([...expanded].filter(id => graphStore.nodes.some(node => node.id === id)))
    } else {
      graphStore.setGraphData(res.data)
      if (!restoreGraphViewState()) {
        graphStore.setLayoutMode('clustered-v2')
        graphStore.expandAll()
      }
      viewStateReady.value = true
    }
    graphStore.setUploadProgress(85)
    graphLoadingMessage.value = '正在计算布局并绘制图谱'
    loadedGraphCourseId = courseId.value
    // G6 在 GraphCanvas 内部 watch 变化后初始化
    // 同步刷新发布状态（教师编辑后草稿可能已变脏）
    loadPublishStatus()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '图谱加载失败，请检查后端和图数据库')
  } finally {
    graphStore.setLoading(false)
  }
}

loadGraph()
loadPublishStatus()  // 预加载发布状态

watch(
  [() => graphStore.expandedSet, () => graphStore.enabledRelations, () => graphStore.layoutMode],
  saveGraphViewState,
  { deep: true },
)

// 监听 TeacherLayout 触发的图谱重新加载信号（上传/删除文档后）
watch(graphReloadTrigger, (n) => {
  if (n > 0) {
    loadGraph()
    loadPublishStatus()
  }
})

// ======== 左侧面板实体点击 → 高亮图谱节点 ========
const activeNodeId = inject<Ref<string | null> | undefined>('activeNodeId')
if (activeNodeId) {
  watch(activeNodeId, (newId) => {
    if (newId && canvasRef.value) {
      // 普通模式下点击左侧知识点目录：只选中对应节点，不自动移动画布
      canvasRef.value.selectNode(newId)
    }
  })
}

// ======== 文件上传 + 图谱生成 ========
async function handleFileSelect(uploadFile: any) {
  const file = uploadFile.raw
  if (!file) return

  uploading.value = true
  graphStore.setLoading(true)
  currentStep.value = 1
  uploadProgress.value = 1
  uploadMessage.value = '正在上传文档'
  const jobId = createJobId()
  const stageStep: Record<string, number> = {
    waiting: 0, upload: 1, saved: 1, parsed: 2,
    extracting: 3, fusing: 3, writing: 4, completed: 4, failed: 4,
  }
  const timer = window.setInterval(async () => {
    try {
      const { data } = await teacherApi.getUploadStatus(jobId)
      uploadProgress.value = Number(data.progress || 0)
      uploadMessage.value = data.message || '正在处理'
      graphStore.setUploadProgress(uploadProgress.value)
      graphLoadingMessage.value = uploadMessage.value
      currentStep.value = stageStep[data.stage] ?? currentStep.value
    } catch { /* 主上传请求负责展示最终错误 */ }
  }, 1000)

  try {
    const res = await teacherApi.uploadFile(
      file, courseId.value, authStore.userId!, jobId,
      (percent) => {
        uploadProgress.value = Math.max(uploadProgress.value, percent)
        graphStore.setUploadProgress(uploadProgress.value)
        graphLoadingMessage.value = '正在发送文件'
      }
    )

    currentStep.value = 4
    uploadProgress.value = 100
    uploadMessage.value = '图谱生成完成，正在加载画布'

    // 上传成功后从 Neo4j 重新加载完整图谱，保证与后端一致
    await loadGraph()
    triggerChapterRefresh()

    const nodeCount = res.data.node_count ?? res.data.nodeCount ?? 0
    const relationCount = res.data.relation_count ?? res.data.relationCount ?? 0
    ElMessage.success(`图谱生成成功！${nodeCount} 个知识点，${relationCount} 条关系`)
  } catch (error: any) {
    const detail = error?.response?.data?.detail || error?.message || '请检查文件格式、模型服务和网络后重试'
    ElMessage.error(`上传失败：${detail}`)
  } finally {
    window.clearInterval(timer)
    uploading.value = false
    graphStore.setLoading(false)
    currentStep.value = 0
  }
}

// ======== 节点操作 ========
function handleNodeClick(nodeId: string) {
  if (batchMode.value) {
    // 批量模式：切换选中
    toggleBatchNode(nodeId)
    return
  }
  selectedNodeId.value = nodeId
}

function handleNodeRightClick(nodeId: string, x: number, y: number) {
  if (batchMode.value) return  // 批量模式禁用右键菜单
  contextMenu.nodeId = nodeId
  contextMenu.x = x
  contextMenu.y = y
  contextMenu.visible = true
  selectedNodeId.value = nodeId
}

function handleEdgeClick(edgeId: string) {
  if (batchMode.value) return
  selectedNodeId.value = null
  const visibleIndex = Number(edgeId.split('-').pop())
  const edge = graphStore.visibleEdges[visibleIndex]
  if (!edge) return
  const index = graphStore.edges.findIndex(e =>
    e.source === edge.source && e.target === edge.target && e.relation === edge.relation
  )
  if (index < 0) return
  selectedEdgeIndex.value = index
  editRelationForm.sourceId = edge.source
  editRelationForm.targetId = edge.target
  editRelationForm.relType = edge.relation
  showEditRelationDialog.value = true
}

function handleCanvasClick() {
  if (batchMode.value) return  // 批量模式不取消选中
  selectedNodeId.value = null
}

function collapseAllNodes() {
  selectedNodeId.value = null
  contextMenu.visible = false
  graphStore.collapseAll()
}

async function handleDeleteNode() {
  if (!selectedNodeId.value) return
  const nodeId = selectedNodeId.value
  try {
    await ElMessageBox.confirm(
      `确定删除选中知识点？可通过 Ctrl+Z 撤销。`,
      '删除知识点',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch { return }

  // 删前保存节点数据和关联边，供 undo 恢复
  const node = graphStore.nodes.find(n => n.id === nodeId)
  const connectedEdges = graphStore.edges.filter(e => e.source === nodeId || e.target === nodeId)
  const nodeData = node ? {
    name: node.label, type: node.type, description: node.description || '',
    definition: (node as any).definition || '', examples: (node as any).examples || [], resources: (node as any).resources || [],
  } : null

  await teacherApi.deleteNode(courseId.value, nodeId)
  await loadGraph()
  selectedNodeId.value = null
  contextMenu.visible = false

  // 记录历史：undo=重新添加节点+边，redo=再删
  pushHistory({
    description: `删除节点「${node?.label || nodeId}」`,
    undo: async () => {
      if (!nodeData) return
      const res = await teacherApi.addNode(courseId.value, nodeData.name, nodeData.type, nodeData.description)
      const newId = res.data?.node_id
      if (newId) {
        // 恢复关联边（将旧 nodeId 映射到 newId）
        for (const e of connectedEdges) {
          const src = e.source === nodeId ? newId : e.source
          const tgt = e.target === nodeId ? newId : e.target
          try { await teacherApi.addRelation(courseId.value, src, tgt, e.relation) } catch { /* 忽略重复 */ }
        }
      }
      await loadGraph()
    },
    redo: async () => {
      // redo 时 nodeId 可能已变，按名称查找当前对应的节点
      if (!nodeData) return
      const currentNode = graphStore.nodes.find(n => n.label === nodeData.name)
      if (currentNode) {
        await teacherApi.deleteNode(courseId.value, currentNode.id)
        await loadGraph()
      }
    },
  })

  ElMessage.success('节点已删除（可 Ctrl+Z 撤销）')
}

async function handleSaveNode(nodeId: string, data: { name: string; type: string; description: string }) {
  // 保存旧属性供 undo
  const oldNode = graphStore.nodes.find(n => n.id === nodeId)
  const oldData = oldNode ? { name: oldNode.label, type: oldNode.type, description: oldNode.description || '' } : null

  try {
    await teacherApi.editNode(courseId.value, nodeId, data)
    await loadGraph()
    ElMessage.success('节点已更新')

    // 记录历史：undo=恢复旧属性，redo=再设新属性
    pushHistory({
      description: `编辑节点「${data.name}」`,
      undo: async () => {
        if (oldData) await teacherApi.editNode(courseId.value, nodeId, oldData)
        await loadGraph()
      },
      redo: async () => {
        await teacherApi.editNode(courseId.value, nodeId, data)
        await loadGraph()
      },
    })
  } catch { /* handled */ }
}

function handleEditFromMenu() {
  // 右侧面板已打开，无需额外操作
}

function handleToQuiz() {
  const query: Record<string, string> = { tab: 'questions', openCreator: '1' }
  if (selectedNodeId.value) query.nodeIds = selectedNodeId.value
  router.push({ name: 'QuizManager', params: { id: courseId.value }, query })
}

// ======== 手动添加节点/关系 ========
async function handleAddNode() {
  if (!newNodeForm.name) return
  saving.value = true
  try {
    const res = await teacherApi.addNode(
      courseId.value, newNodeForm.name, newNodeForm.type, newNodeForm.description
    )
    const newNodeId = res.data?.node_id
    await loadGraph()
    showAddNodeDialog.value = false

    // 记录历史：undo=删除新节点，redo=重新添加
    const name = newNodeForm.name, type = newNodeForm.type, desc = newNodeForm.description
    pushHistory({
      description: `添加节点「${name}」`,
      undo: async () => {
        if (newNodeId) await teacherApi.deleteNode(courseId.value, newNodeId)
        await loadGraph()
      },
      redo: async () => {
        await teacherApi.addNode(courseId.value, name, type, desc)
        await loadGraph()
      },
    })

    newNodeForm.name = ''
    ElMessage.success('节点已添加')
  } finally {
    saving.value = false
  }
}

async function handleAddRelation() {
  if (!newRelationForm.sourceId || !newRelationForm.targetId) return
  if (newRelationForm.sourceId === newRelationForm.targetId) {
    ElMessage.warning('源节点和目标节点不能相同')
    return
  }
  saving.value = true
  const { sourceId, targetId, relType } = newRelationForm
  try {
    await teacherApi.addRelation(courseId.value, sourceId, targetId, relType)
    await loadGraph()
    showAddRelationDialog.value = false
    ElMessage.success('关系已添加')

    // 记录历史：undo=删除关系，redo=重新添加
    pushHistory({
      description: '添加关系',
      undo: async () => {
        await teacherApi.deleteRelation(courseId.value, sourceId, targetId, relType)
        await loadGraph()
      },
      redo: async () => {
        await teacherApi.addRelation(courseId.value, sourceId, targetId, relType)
        await loadGraph()
      },
    })
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '关系添加失败')
  } finally {
    saving.value = false
  }
}

async function handleEditRelation() {
  if (!selectedEdge.value || selectedEdgeIndex.value === null) return
  saving.value = true
  const oldEdge = {
    source: selectedEdge.value.source,
    target: selectedEdge.value.target,
    relation: selectedEdge.value.relation,
  }
  const next = {
    source: editRelationForm.sourceId,
    target: editRelationForm.targetId,
    relation: editRelationForm.relType,
  }
  try {
    await teacherApi.editRelation(courseId.value, oldEdge, next)
    await loadGraph()
    showEditRelationDialog.value = false
    ElMessage.success('关系已更新')

    // 记录历史：undo=改回旧关系，redo=再改成新关系
    pushHistory({
      description: '编辑关系',
      undo: async () => {
        await teacherApi.editRelation(courseId.value, next, oldEdge)
        await loadGraph()
      },
      redo: async () => {
        await teacherApi.editRelation(courseId.value, oldEdge, next)
        await loadGraph()
      },
    })
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '关系修改失败')
  } finally {
    saving.value = false
  }
}

async function handleDeleteRelation() {
  if (!selectedEdge.value || selectedEdgeIndex.value === null) return
  await ElMessageBox.confirm('确定删除这条图谱关系？可通过 Ctrl+Z 撤销。', '删除关系', { type: 'warning' })
  const { source, target, relation } = selectedEdge.value
  await teacherApi.deleteRelation(courseId.value, source, target, relation)
  await loadGraph()
  showEditRelationDialog.value = false
  ElMessage.success('关系已删除（可 Ctrl+Z 撤销）')

  // 记录历史：undo=重新添加关系，redo=再删
  pushHistory({
    description: '删除关系',
    undo: async () => {
      await teacherApi.addRelation(courseId.value, source, target, relation)
      await loadGraph()
    },
    redo: async () => {
      await teacherApi.deleteRelation(courseId.value, source, target, relation)
      await loadGraph()
    },
  })
}

// ========== 批量操作 ==========

function getNodeById(nodeId: string): GraphNode | undefined {
  return graphStore.nodes.find(n => n.id === nodeId)
}

function getNodeLabelById(nodeId: string): string {
  return getNodeById(nodeId)?.label || nodeId
}

function getNodeTypeById(nodeId: string): string {
  return getNodeById(nodeId)?.type || ''
}

function getNodeColorById(nodeId: string): string {
  const node = getNodeById(nodeId)
  if (!node) return '#d0d5dd'
  // 使用与 G6 节点一致的色谱
  const typeColors: Record<string, string> = {
    '概念': '#6366f1', '定义': '#8b5cf6', '定理': '#ec4899',
    '公式': '#f59e0b', '算法': '#10b981', '实验': '#06b6d4',
  }
  return node.color || typeColors[node.type] || '#6366f1'
}

function toggleBatchMode() {
  toggleBatchModeFn()
}

function toggleBatchNode(nodeId: string) {
  toggleSharedBatchNode(nodeId)
  // 画布高亮交由 watch(batchSelectedIds) 统一同步，避免重复调用
}

function clearBatchSelection() {
  clearSharedBatchSelection()
  canvasRef.value?.clearNodeSelection()
}

function batchToQuiz() {
  const nodeIds = Array.from(batchSelectedIds.value)
  if (nodeIds.length === 0) return
  // 跳转到出题页面，携带选中的知识点ID
  router.push({
    name: 'QuizManager',
    params: { id: courseId.value },
    query: { tab: 'questions', openCreator: '1', nodeIds: nodeIds.join(',') },
  })
}

async function batchDeleteNodes() {
  const count = batchSelectedIds.value.size
  if (count === 0) return
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${count} 个知识点节点？可通过 Ctrl+Z 撤销。`,
      '批量删除',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch { return }

  batchDeleting.value = true
  // 删前保存所有选中节点的数据和关联边
  const ids = Array.from(batchSelectedIds.value)
  const deletedNodes = ids.map(id => {
    const node = graphStore.nodes.find(n => n.id === id)
    return node ? {
      id, name: node.label, type: node.type, description: node.description || '',
    } : null
  }).filter(Boolean) as { id: string; name: string; type: string; description: string }[]
  const deletedEdges = graphStore.edges.filter(e =>
    batchSelectedIds.value.has(e.source) || batchSelectedIds.value.has(e.target)
  ).map(e => ({ source: e.source, target: e.target, relation: e.relation }))

  let success = 0, failed = 0
  for (const nodeId of ids) {
    try {
      await teacherApi.deleteNode(courseId.value, nodeId)
      success++
    } catch {
      failed++
    }
  }
  await loadGraph()
  clearBatchSelection()
  triggerChapterRefresh()

  // 记录历史：undo=重新添加所有节点+边，redo=再批量删除
  pushHistory({
    description: `批量删除 ${success} 个节点`,
    undo: async () => {
      const idMap: Record<string, string> = {}  // oldId → newId
      for (const nd of deletedNodes) {
        try {
          const res = await teacherApi.addNode(courseId.value, nd.name, nd.type, nd.description)
          idMap[nd.id] = res.data?.node_id || ''
        } catch { /* 忽略 */ }
      }
      for (const e of deletedEdges) {
        const src = idMap[e.source] || e.source
        const tgt = idMap[e.target] || e.target
        try { await teacherApi.addRelation(courseId.value, src, tgt, e.relation) } catch { /* 忽略 */ }
      }
      await loadGraph()
    },
    redo: async () => {
      // 按名称找当前对应的节点并删除
      for (const nd of deletedNodes) {
        const currentNode = graphStore.nodes.find(n => n.label === nd.name)
        if (currentNode) {
          try { await teacherApi.deleteNode(courseId.value, currentNode.id) } catch { /* 忽略 */ }
        }
      }
      await loadGraph()
    },
  })

  if (failed === 0) {
    ElMessage.success(`已删除 ${success} 个节点（可 Ctrl+Z 撤销）`)
  } else {
    ElMessage.warning(`成功 ${success} 个，失败 ${failed} 个`)
  }
  batchDeleting.value = false
}
</script>

<style scoped>
.upload-live-status{max-width:620px;margin:18px auto 0}.upload-live-status span{display:block;margin-top:7px;text-align:center;color:#7c8597;font-size:12px}
.regenerate-intro{display:flex;gap:14px;padding:16px;margin-bottom:18px;border:1px solid #fde3b3;border-radius:12px;background:linear-gradient(135deg,#fffaf0,#fff)}
.regenerate-icon{display:flex;align-items:center;justify-content:center;width:42px;height:42px;flex:0 0 42px;border-radius:12px;background:#f59e0b;color:#fff;font-size:22px;box-shadow:0 6px 16px rgba(245,158,11,.22)}
.regenerate-intro strong{color:#1f2937;font-size:15px}.regenerate-intro p{margin:5px 0 0;color:#667085;font-size:13px;line-height:1.65}
.regenerate-options{display:flex;flex-direction:column;align-items:stretch;width:100%;gap:10px;margin-bottom:16px}
.regenerate-options :deep(.el-radio){height:auto;margin:0;padding:14px 16px;border-radius:10px;align-items:flex-start}
.regenerate-options :deep(.el-radio__input){margin-top:3px}.regenerate-options :deep(.el-radio__label){display:flex;flex-direction:column;gap:4px;white-space:normal}
.option-title{font-weight:600;color:#344054}.option-desc{font-size:12px;line-height:1.55;color:#7c8597}
.regenerate-progress{margin-top:18px;padding:14px;border-radius:10px;background:#f8fafc}.regenerate-progress span{display:block;margin-top:7px;text-align:center;color:#667085;font-size:12px}
/* ========== 批量模式提示条 ========== */
.batch-hint-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 16px;
  background: #eff6ff;
  border-bottom: 1px solid #bfdbfe;
  font-size: 13px;
  color: #1e40af;
}

.batch-hint-count {
  font-weight: 600;
  background: #dbeafe;
  padding: 1px 8px;
  border-radius: 8px;
  font-size: 12px;
}

/* ========== 右侧已选节点面板 ========== */
.batch-selection-panel {
  width: 260px;
  min-width: 260px;
  border-left: 1px solid #e5e7eb;
  background: #fff;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 16px;
  border-bottom: 1px solid #f3f4f6;
}

.panel-title {
  font-size: 14px;
  font-weight: 700;
  color: #1f2937;
  margin: 0;
}

.panel-count {
  font-size: 12px;
  color: #6b7280;
  background: #f3f4f6;
  padding: 2px 10px;
  border-radius: 12px;
}

.panel-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #9ca3af;
  font-size: 13px;
  padding: 24px;
  text-align: center;
}

.panel-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.panel-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}
.panel-item:hover {
  background: #fef3c7;
}

.item-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex-shrink: 0;
}

.item-name {
  flex: 1;
  font-size: 13px;
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-type {
  font-size: 11px;
  color: #9ca3af;
  background: #f3f4f6;
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.item-remove {
  width: 22px;
  height: 22px;
  border-radius: 5px;
  border: none;
  background: transparent;
  color: #d1d5db;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: all 0.15s;
}
.item-remove:hover {
  background: #fee2e2;
  color: #ef4444;
}

/* ========== 底部浮动操作栏 ========== */
.batch-action-bar {
  position: fixed;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 1000;
  width: auto;
  min-width: 440px;
  max-width: calc(100vw - 48px);
}

.bar-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 20px;
  background: #1e1b4b;
  border: 1px solid rgba(99, 102, 241, 0.3);
  border-radius: 14px;
  box-shadow:
    0 20px 60px rgba(30, 27, 75, 0.35),
    0 0 0 1px rgba(99, 102, 241, 0.15) inset;
  backdrop-filter: blur(20px);
}

.bar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.bar-clear-btn {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: none;
  background: rgba(255,255,255,0.1);
  color: rgba(255,255,255,0.6);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
  flex-shrink: 0;
}
.bar-clear-btn:hover {
  background: rgba(255,255,255,0.2);
  color: #fff;
}

.bar-count {
  font-size: 14px;
  color: rgba(255,255,255,0.9);
  white-space: nowrap;
}
.bar-count strong {
  color: #a5b4fc;
  font-weight: 700;
}

.bar-actions {
  display: flex;
  gap: 10px;
}

.bar-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 18px;
  border-radius: 10px;
  border: none;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
  white-space: nowrap;
}
.bar-btn.primary {
  background: #6366f1;
  color: #fff;
}
.bar-btn.primary:hover { background: #4f46e5; }
.bar-btn.danger {
  background: rgba(239,68,68,0.15);
  color: #fca5a5;
}
.bar-btn.danger:hover {
  background: rgba(239,68,68,0.3);
  color: #fecaca;
}
.bar-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ========== 底部栏升起动画 ========== */
.bar-rise-enter-active {
  transition: all 0.35s cubic-bezier(0.16, 1, 0.3, 1);
}
.bar-rise-leave-active {
  transition: all 0.2s cubic-bezier(0.4, 0, 1, 1);
}
.bar-rise-enter-from {
  transform: translateX(-50%) translateY(24px);
  opacity: 0;
}
.bar-rise-leave-to {
  transform: translateX(-50%) translateY(24px);
  opacity: 0;
}
.student-select { width: 180px; }
</style>
