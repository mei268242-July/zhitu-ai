<template>
  <div class="personal-path-page relative">
    <LearningPathHeader
      v-model:learning-goal="learningGoal"
      v-model:daily-minutes="dailyMinutes"
      :course-id="courseId"
      :loading="loading"
      :confidence="confidence"
      :total-nodes="stats.totalNodes"
      :remaining-minutes="stats.estimatedRemaining"
      :current-node="stats.currentNode"
      :weak-count="pathWeakCount"
      :wrong-count="pathWrongCount"
      :exam-count="pathExamCount"
      :summary="summary"
      :mode-impact="modeImpact"
      :profile-summary="profileSummary"
      :algorithm-details="algorithmDetails"
      :validation-passed="validationPassed"
      @generate="generatePath"
    />

    <!-- ===== 顶部：路径统计概览 ===== -->
    <div v-if="false" class="card-base mb-4">
      <div class="flex items-center justify-between mb-3">
        <div class="flex items-center gap-3">
          <h1 class="text-xl font-bold text-gray-800">个性化学习路径</h1>
          <ModeSwitcher v-model="mode" @update:model-value="generatePath" />
        </div>
        <div class="flex items-center gap-2">
          <el-button size="small" :loading="loading" @click="generatePath">
            <el-icon class="mr-1"><Refresh /></el-icon>
            刷新路径
          </el-button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-3 mb-3 p-3 bg-gray-50 rounded-lg">
        <el-input
          v-model="learningGoal"
          size="small"
          class="min-w-52 flex-1"
          placeholder="输入学习目标，如：掌握 TCP 拥塞控制"
          clearable
          @keyup.enter="generatePath"
        />
        <div class="flex items-center gap-2 text-xs text-gray-500">
          今日时间
          <el-input-number v-model="dailyMinutes" :min="10" :max="480" :step="10" size="small" />
          分钟
        </div>
        <el-tag :type="confidence >= 0.6 ? 'success' : 'warning'" effect="plain">
          证据置信度 {{ Math.round(confidence * 100) }}%
        </el-tag>
      </div>

      <!-- 统计数据 -->
      <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
        <!-- 学习进度 -->
        <div class="flex items-center gap-2 p-2.5 bg-blue-50 rounded-lg">
          <el-icon color="#2563EB" size="20"><DataAnalysis /></el-icon>
          <div>
            <div class="text-xs text-gray-500">学习进度</div>
            <div class="text-sm font-bold text-blue-700">
              {{ stats.masteredCount }} / {{ stats.totalNodes }}
            </div>
          </div>
        </div>

        <!-- 完成率 -->
        <div class="p-2.5 bg-green-50 rounded-lg">
          <div class="text-xs text-gray-500 mb-1">完成率</div>
          <div class="flex items-center gap-2">
            <el-progress
              :percentage="stats.completionRate"
              :stroke-width="8"
              :show-text="false"
              color="#22c55e"
              style="flex: 1"
            />
            <span class="text-sm font-bold text-green-600">{{ stats.completionRate }}%</span>
          </div>
        </div>

        <!-- 预计剩余时间 -->
        <div class="flex items-center gap-2 p-2.5 bg-amber-50 rounded-lg">
          <el-icon color="#d97706" size="20"><Clock /></el-icon>
          <div>
            <div class="text-xs text-gray-500">预计剩余</div>
            <div class="text-sm font-bold text-amber-700">
              {{ stats.estimatedRemaining > 0 ? stats.estimatedRemaining + ' 分钟' : '—' }}
            </div>
          </div>
        </div>

        <!-- 当前推荐节点 -->
        <div class="flex items-center gap-2 p-2.5 bg-blue-50 rounded-lg min-w-0">
          <el-icon color="#2563EB" size="20"><Aim /></el-icon>
          <div class="min-w-0">
            <div class="text-xs text-gray-500">推荐下一步</div>
            <div class="text-sm font-bold text-blue-700 truncate">
              {{ stats.currentNode || '暂无' }}
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- AI 学习建议（summary） -->
    <div v-if="false && summary" class="card-base mb-4 bg-gradient-to-r from-blue-50 to-blue-50 border border-blue-100">
      <div class="flex items-start gap-2">
        <el-icon color="#2563EB" size="18" class="mt-0.5"><MagicStick /></el-icon>
        <p class="text-sm text-gray-700 leading-relaxed">{{ summary }}</p>
      </div>
    </div>

    <details v-if="warnings.length" class="planning-notice">
      <summary>路径生成时发现 {{ warnings.length }} 条提示</summary>
      <p v-for="warning in warnings" :key="warning">{{ warning }}</p>
    </details>

    <!-- ===== 内容区 ===== -->
    <div class="path-workspace">
      <!-- 当前路径横跨左右两栏：先建立全局位置感，再查看左侧步骤和右侧详情。 -->
      <header v-if="pathNodes.length && !loading" class="workspace-overview">
        <div class="workspace-summary">
          <div>
            <span class="workspace-eyebrow">当前路径</span>
            <h2>{{ stats.currentNode ? `下一步：${stats.currentNode}` : '本轮路径已完成' }}</h2>
          </div>
          <div class="workspace-progress">
            <span>{{ stats.masteredCount }}/{{ stats.totalNodes }} 已完成</span>
            <i><b :style="{ width: `${stats.completionRate}%` }" /></i>
            <strong>{{ stats.completionRate }}%</strong>
          </div>
        </div>

        <nav class="current-path-strip" aria-label="当前学习路径">
          <template v-for="(nodeId, index) in pathNodes" :key="nodeId">
            <button
              type="button"
              class="path-chip"
              :class="{
                active: selectedNodeId === nodeId,
                done: graphStore.nodes.find(node => node.id === nodeId)?.mastery === 'mastered',
              }"
              @click="selectNode(nodeId)"
            >
              <span>{{ index + 1 }}</span>
              <b>{{ getNodeLabel(nodeId) }}</b>
            </button>
            <span v-if="index < pathNodes.length - 1" class="path-arrow">→</span>
          </template>
        </nav>
      </header>

      <section class="workspace-column route-column">
        <header class="column-heading">
          <div><span>一级</span><h3>学习步骤</h3></div>
          <small>选择步骤查看右侧详情</small>
        </header>
        <LearningRouteMap
          :path-nodes="pathNodes"
          :steps="steps"
          :selected-node-id="selectedNodeId"
          :loading="loading"
          :total-minutes="pathTotalMinutes"
          :schedule="studySchedule"
          @select="selectNode"
          @start="goToTask"
          @reorder="applyManualOrder"
          @reset-order="resetManualOrder"
        />
      </section>

      <!-- 左侧：路径可视化（2/3） -->
      <div v-if="false" class="lg:col-span-2 card-base flex flex-col" style="min-height: 500px">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-base font-semibold flex items-center gap-2">
            <el-icon><Share /></el-icon>
            路径可视化
          </h3>
          <!-- 缩放控制 -->
          <div class="flex items-center gap-1.5">
            <el-button size="small" circle @click="zoomOut">
              <el-icon><Minus /></el-icon>
            </el-button>
            <span class="text-xs text-gray-500 w-10 text-center">{{ Math.round(zoom * 100) }}%</span>
            <el-button size="small" circle @click="zoomIn">
              <el-icon><Plus /></el-icon>
            </el-button>
            <el-button size="small" circle @click="resetView" title="重置视图">
              <el-icon><FullScreen /></el-icon>
            </el-button>
          </div>
        </div>

        <!-- 画布容器 -->
        <div
          ref="canvasRef"
          class="flex-1 relative overflow-hidden bg-gray-50 rounded-lg border border-gray-100"
          @mousedown="onCanvasDragStart"
          @wheel.prevent="onWheel"
        >
          <!-- 空状态 -->
          <div
            v-if="pathNodes.length === 0 && !loading"
            class="absolute inset-0 flex-center text-sm text-gray-400"
          >
            <div class="text-center">
              <el-icon :size="40" color="#d1d5db"><DocumentRemove /></el-icon>
              <p class="mt-2">暂无学习路径</p>
              <p class="text-xs mt-1">请输入学习目标；证据不足时系统会先安排诊断任务</p>
            </div>
          </div>

          <!-- 路径节点 -->
          <div
            v-else
            class="absolute inset-0 transition-opacity duration-300"
            :class="{ 'opacity-0': pathTransitioning, 'opacity-100': !pathTransitioning }"
          >
            <div
              class="absolute origin-top-left"
              :style="{
                transform: `translate(${panX}px, ${panY}px) scale(${zoom})`,
                transformOrigin: '0 0',
              }"
            >
              <!-- 节点列表（垂直排列，箭头串联） -->
              <div class="flex flex-col items-center gap-0 p-8">
                <template v-for="(nodeId, i) in pathNodes" :key="`${nodeId}-${i}`">
                  <!-- 箭头 -->
                  <div
                    v-if="i > 0"
                    class="flex flex-col items-center"
                    style="height: 28px"
                  >
                    <div class="w-0.5 h-5 bg-gray-300" />
                    <el-icon class="text-gray-300" :size="12"><ArrowDown /></el-icon>
                  </div>

                  <!-- 节点卡片 -->
                  <div
                    class="relative rounded-xl px-4 py-3 cursor-pointer transition-all duration-200 hover:scale-105 hover:shadow-md"
                    :class="getNodeCardClass(nodeId)"
                    :style="getNodeCardStyle(nodeId)"
                    @click="selectNode(nodeId)"
                    @dblclick="goToChat(nodeId)"
                    @mouseenter="hoveredNode = nodeId"
                    @mouseleave="hoveredNode = null"
                  >
                    <!-- 序号 -->
                    <div
                      class="absolute -left-2 -top-2 w-5 h-5 rounded-full text-xs flex-center font-bold text-white"
                      :style="{ background: getNodeAccentColor(nodeId) }"
                    >
                      {{ i + 1 }}
                    </div>

                    <!-- 节点名 -->
                    <div class="text-sm font-semibold whitespace-nowrap" :style="{ color: getNodeTextColor(nodeId) }">
                      {{ getNodeLabel(nodeId) }}
                    </div>

                    <!-- 耗时 -->
                    <div v-if="getNodeTime(nodeId)" class="text-xs mt-0.5" style="color: currentColor; opacity: 0.7">
                      {{ getNodeTime(nodeId) }} 分钟
                    </div>
                    <div v-if="getStep(nodeId)" class="text-[11px] mt-1 text-blue-500">
                      {{ getTaskTypeLabel(getStep(nodeId)!.taskType) }} · 掌握度
                      {{ Math.round(getStep(nodeId)!.evidence.mastery * 100) }}%
                    </div>

                    <!-- 悬浮提示 -->
                    <div
                      v-if="hoveredNode === nodeId"
                      class="absolute left-full ml-3 top-0 z-20 w-52 bg-white rounded-lg shadow-xl border border-gray-200 p-3 text-xs"
                    >
                      <div class="font-bold text-gray-800 mb-1">{{ getNodeLabel(nodeId) }}</div>
                      <div class="text-gray-500 mb-1">类型：{{ getNodeProp(nodeId, 'type') || '概念' }}</div>
                      <div class="text-gray-500 mb-1">状态：{{ getNodeStatusLabel(nodeId) }}</div>
                      <div v-if="getNodeProp(nodeId, 'description')" class="text-gray-600 mt-1 leading-relaxed">
                        {{ getNodeProp(nodeId, 'description') }}
                      </div>
                    </div>
                  </div>
                </template>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 右侧明确作为左侧所选步骤的二级详情。 -->
      <section class="workspace-column detail-column">
        <header class="column-heading detail-heading">
          <div><span>二级</span><h3>所选步骤详情</h3></div>
          <small>{{ selectedNodeId ? getNodeLabel(selectedNodeId) : '请先选择左侧步骤' }}</small>
        </header>
        <PathSteps
          :course-id="courseId"
          :node-id="selectedNodeId"
          :reasons="reasons"
          :estimated-minutes="estimatedMinutes"
          :steps="steps"
          @mark-updated="onMarkUpdated"
          @start-task="goToTask"
        />
      </section>
    </div>

    <!-- ===== AI 调整悬浮窗 ===== -->
    <AIAdjustPanel
      :course-id="courseId"
      :mode="mode"
      :current-path="currentPathIds"
      @adjust-success="onAdjustSuccess"
      @adjust-error="onAdjustError"
    />
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'LearningPathPage' })
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  Refresh, DataAnalysis, Clock, Aim, Share, Plus, Minus, FullScreen,
  ArrowDown, DocumentRemove, MagicStick,
} from '@element-plus/icons-vue'
import ModeSwitcher from '@/components/path/ModeSwitcher.vue'
import PathSteps from '@/components/path/PathSteps.vue'
import AIAdjustPanel from '@/components/path/AIAdjustPanel.vue'
import LearningRouteMap from '@/components/path/LearningRouteMap.vue'
import LearningPathHeader from '@/components/path/LearningPathHeader.vue'
import { useAuthStore } from '@/stores/auth'
import { useGraphStore } from '@/stores/graph'
import { studentApi } from '@/api/student'
import type { GraphNode } from '@/types/graph'
import type { LearningPathResponse, LearningPathStep } from '@/types/api'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const graphStore = useGraphStore()

const mode = ref('auto')
const loading = ref(false)
const pathTransitioning = ref(false)
const pathNodes = ref<string[]>([])
const reasons = ref<Record<string, string>>({})
const estimatedMinutes = ref<Record<string, number>>({})
const highlightNodes = ref<string[]>([])
const summary = ref('')
const steps = ref<LearningPathStep[]>([])
const confidence = ref(0)
const warnings = ref<string[]>([])
const pathId = ref('')
const modeImpact = ref('')
const learningGoal = ref('学习课程内容')
const dailyMinutes = ref(120)
const examDate = ref('')
const targetScore = ref(85)
const planDays = ref(1)
const studySchedule = ref<NonNullable<LearningPathResponse['studySchedule']>>([])
const profileSummary = ref<LearningPathResponse['profileSummary']>({})
const algorithmDetails = ref<NonNullable<LearningPathResponse['algorithmDetails']>>({})
const validationPassed = ref(false)
const generatedPathSnapshot = ref<string[]>([])

const selectedNodeId = ref<string | null>(null)
const hoveredNode = ref<string | null>(null)

// 画布缩放/拖拽
const canvasRef = ref<HTMLElement | null>(null)
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
let canvasDragging = false
let canvasDragStartX = 0
let canvasDragStartY = 0
let panStartX = 0
let panStartY = 0

const courseId = computed(() => Number(route.params.id))

// 当前路径节点标签列表（传给 AI 调整面板）
const currentPathIds = computed(() => [...pathNodes.value])
const pathTotalMinutes = computed(() =>
  steps.value.reduce((total, step) => total + Number(step.estimatedMinutes || 0), 0),
)
const pathWeakCount = computed(() => steps.value.filter(step => step.evidence.mastery < .6 || step.evidence.wrongCount > 0).length)
const pathWrongCount = computed(() => steps.value.reduce((total, step) => total + Number(step.evidence.wrongCount || 0), 0))
const pathExamCount = computed(() => steps.value.filter(step => step.evidence.examScope).length)

// ── 统计数据 ──
const stats = computed(() => {
  const total = pathNodes.value.length
  const mastered = pathNodes.value.filter(id => {
    const node = graphStore.nodes.find(n => n.id === id)
    return node?.mastery === 'mastered'
  }).length
  const completionRate = total > 0 ? Math.round((mastered / total) * 100) : 0

  // 预计剩余时间：未掌握节点的总时间
  let remaining = 0
  pathNodes.value.forEach(id => {
    const node = graphStore.nodes.find(n => n.id === id)
    if (node?.mastery !== 'mastered') {
      const label = node?.label || id
      remaining += estimatedMinutes.value[label] || 0
    }
  })

  // 当前推荐节点：第一个未掌握的节点
  const currentNode = pathNodes.value.find(id => {
    const node = graphStore.nodes.find(n => n.id === id)
    return node?.mastery !== 'mastered'
  })
  const currentNodeLabel = currentNode ? getNodeLabel(currentNode) : null

  return {
    totalNodes: total,
    masteredCount: mastered,
    completionRate,
    estimatedRemaining: remaining,
    currentNode: currentNodeLabel,
  }
})

// ── 节点信息获取 ──
function getNodeLabel(nodeId: string): string {
  return graphStore.nodes.find(n => n.id === nodeId)?.label || nodeId
}

function getNodeProp(nodeId: string, prop: keyof GraphNode): any {
  const node = graphStore.nodes.find(n => n.id === nodeId)
  return node ? (node as any)[prop] : null
}

function getNodeTime(nodeId: string): number {
  const label = getNodeLabel(nodeId)
  return estimatedMinutes.value[nodeId] || estimatedMinutes.value[label] || 0
}

function getStep(nodeId: string): LearningPathStep | undefined {
  return steps.value.find(step => step.nodeId === nodeId)
}

function getTaskTypeLabel(taskType: LearningPathStep['taskType']): string {
  return {
    diagnostic: '诊断',
    review: '复习',
    deliberate_practice: '针对练习',
    concept_learning: '概念学习',
    // 错题驱动学习闭环：补救任务与链条四个阶段（设计方案 3.8）
    remediation: '错题补救',
    remediation_concept: '概念补救',
    remediation_practice: '相似题练习',
    remediation_reverse: '反向教学',
    remediation_retest: '复测巩固',
  }[taskType] || '学习任务'
}

function getNodeStatusLabel(nodeId: string): string {
  const m = graphStore.nodes.find(n => n.id === nodeId)?.mastery
  if (m === 'mastered') return '已掌握'
  if (m === 'proficient') return '熟练'
  if (m === 'basic') return '基本掌握'
  if (m === 'aware' || m === 'learning') return '了解'
  if (m === 'unfamiliar') return '未学习'
  return '未标记'
}

function getNodeAccentColor(nodeId: string): string {
  const node = graphStore.nodes.find(n => n.id === nodeId)
  if (!node) return '#9ca3af'
  if (node.mastery === 'mastered') return '#22c55e'
  if (node.mastery === 'proficient') return '#34d399'
  if (node.mastery === 'basic') return '#84cc16'
  if (node.mastery === 'aware' || node.mastery === 'learning') return '#facc15'
  if (node.mastery === 'unfamiliar' && node.exam) return '#ef4444'
  return '#9ca3af'
}

function getNodeCardClass(nodeId: string): string {
  const classes: string[] = []
  // 选中态
  if (selectedNodeId.value === nodeId) classes.push('ring-2', 'ring-blue-400', 'shadow-md')
  // AI推荐高亮
  const label = getNodeLabel(nodeId)
  if (highlightNodes.value.includes(label) || highlightNodes.value.includes(nodeId)) {
    classes.push('ring-2', 'ring-sky-400')
  }
  return classes.join(' ')
}

function getNodeCardStyle(nodeId: string): Record<string, string> {
  const node = graphStore.nodes.find(n => n.id === nodeId)
  const accent = getNodeAccentColor(nodeId)

  // 背景：已掌握浅绿/学习中浅黄/未学习浅灰/AI推荐浅紫
  let bg = '#f9fafb'
  let border = '#e5e7eb'
  if (node?.mastery === 'mastered') { bg = '#f0fdf4'; border = '#86efac' }
  else if (node?.mastery === 'learning') { bg = '#fefce8'; border = '#fde047' }
  else if (node?.mastery === 'unfamiliar' && node?.exam) { bg = '#fef2f2'; border = '#fca5a5' }

  // AI推荐高亮覆盖
  const label = getNodeLabel(nodeId)
  if (highlightNodes.value.includes(label) || highlightNodes.value.includes(nodeId)) {
    bg = '#DBEAFE'
    border = '#60A5FA'
  }

  return {
    backgroundColor: bg,
    border: `2px solid ${border}`,
    borderLeft: `4px solid ${accent}`,
  }
}

function getNodeTextColor(nodeId: string): string {
  const node = graphStore.nodes.find(n => n.id === nodeId)
  if (!node) return '#6b7280'
  if (node.mastery === 'mastered') return '#15803d'
  if (node.mastery === 'learning') return '#a16207'
  if (node.mastery === 'unfamiliar' && node.exam) return '#b91c1c'
  return '#6b7280'
}

// ── 交互 ──
function selectNode(nodeId: string) {
  selectedNodeId.value = nodeId
}

function goToChat(nodeId: string) {
  const label = getNodeLabel(nodeId)
  router.push({
    name: 'StudentChat',
    params: { id: courseId.value },
    query: { topic_tag: label },
  })
}

function goToTask(nodeId: string) {
  const step = getStep(nodeId)
  if (!step) return goToChat(nodeId)
  if (step.destination?.type === 'knowledge_detail') {
    router.push({ name: 'StudentGraph', params: { id: courseId.value }, query: {
      node_id: nodeId, node_name: step.nodeName, from_path: '1',
      path_id: pathId.value || undefined, mode: mode.value, goal: learningGoal.value,
      minutes: dailyMinutes.value, current_path: pathNodes.value.join(','),
      exam_date: examDate.value || undefined, target_score: targetScore.value, plan_days: planDays.value,
    } })
    return
  }
  if (step.destination?.type === 'wrong_book') {
    router.push({ name: 'WrongBook', params: { id: courseId.value }, query: { node_id: nodeId, from_path: '1' } })
    return
  }
  router.push({
    name: 'PathTask', params: { id: courseId.value },
    query: {
      node_id: nodeId, node_name: step.nodeName, task_type: step.taskType,
      min_questions: step.completionRule.minQuestions,
      correct_rate: step.completionRule.correctRate,
      path_id: pathId.value || undefined, mode: mode.value,
      goal: learningGoal.value, minutes: dailyMinutes.value,
      current_path: pathNodes.value.join(','),
      exam_date: examDate.value || undefined, target_score: targetScore.value, plan_days: planDays.value,
    },
  })
}

// ── 画布操作 ──
function zoomIn() {
  zoom.value = Math.min(zoom.value + 0.1, 2)
}
function zoomOut() {
  zoom.value = Math.max(zoom.value - 0.1, 0.3)
}
function resetView() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
}
function onWheel(e: WheelEvent) {
  if (e.deltaY < 0) zoomIn()
  else zoomOut()
}
function onCanvasDragStart(e: MouseEvent) {
  // 只在画布空白区域拖动
  const target = e.target as HTMLElement
  if (target === canvasRef.value || target.classList.contains('absolute')) {
    canvasDragging = true
    canvasDragStartX = e.clientX
    canvasDragStartY = e.clientY
    panStartX = panX.value
    panStartY = panY.value
    document.addEventListener('mousemove', onCanvasDragMove)
    document.addEventListener('mouseup', onCanvasDragEnd)
  }
}
function onCanvasDragMove(e: MouseEvent) {
  if (!canvasDragging) return
  panX.value = panStartX + (e.clientX - canvasDragStartX)
  panY.value = panStartY + (e.clientY - canvasDragStartY)
}
function onCanvasDragEnd() {
  canvasDragging = false
  document.removeEventListener('mousemove', onCanvasDragMove)
  document.removeEventListener('mouseup', onCanvasDragEnd)
}

// ── 数据加载 ──
async function loadGraphData() {
  try {
    const res = await studentApi.getGraphWithProgress(authStore.userId!, courseId.value)
    graphStore.setGraphData({
      nodes: res.data.nodes || [],
      edges: res.data.edges || [],
    })
  } catch {
    // 静默失败，路径仍可生成
  }
}

async function generatePath() {
  if (!authStore.userId) return
  loading.value = true
  try {
    const res = await studentApi.generateLearningPath(authStore.userId, courseId.value, mode.value, {
      learningGoal: learningGoal.value || '学习课程内容',
      dailyMinutes: dailyMinutes.value,
      maxSteps: 7,
      examDate: examDate.value || undefined,
      targetScore: targetScore.value,
      planDays: planDays.value,
    })
    applyPathResponse(res.data)
    if (res.data.published === false) {
      ElMessage.warning(res.data.message || '教师尚未发布图谱，暂无法生成学习路径')
      return
    }

    // 自动选中第一个未掌握节点
    const firstUnmastered = pathNodes.value.find(id => {
      const node = graphStore.nodes.find(n => n.id === id)
      return node?.mastery !== 'mastered'
    })
    selectedNodeId.value = firstUnmastered || pathNodes.value[0] || null
  } catch {
    ElMessage.error('路径生成失败，请稍后重试')
  } finally {
    loading.value = false
  }
}

function isValidManualOrder(order: string[]): boolean {
  const position = new Map(order.map((id, index) => [id, index]))
  return steps.value.every(step => (step.dependencies || []).every(dependency =>
    !dependency.inCurrentPath || !position.has(dependency.nodeId)
    || (position.get(dependency.nodeId) as number) < (position.get(step.nodeId) as number),
  ))
}

function applyManualOrder(order: string[]) {
  if (!isValidManualOrder(order)) {
    ElMessage.warning('不能把知识点移动到它的前置知识之前')
    return
  }
  pathNodes.value = [...order]
  steps.value = order.map(id => steps.value.find(step => step.nodeId === id)!).filter(Boolean)
  sessionStorage.setItem(`learning-path-manual:${courseId.value}`, JSON.stringify(order))
  modeImpact.value = '已按你的顺序调整；前置知识约束检查通过'
  ElMessage.success('学习顺序已调整')
}

function resetManualOrder() {
  if (!generatedPathSnapshot.value.length) return
  applyManualOrder(generatedPathSnapshot.value)
  sessionStorage.removeItem(`learning-path-manual:${courseId.value}`)
  modeImpact.value = '已恢复系统推荐顺序'
}

// ── 标记掌握回调 ──
async function onMarkUpdated(_nodeId: string) {
  // 重新加载图谱数据（获取最新掌握状态），然后刷新路径
  await loadGraphData()
  await generatePath()
}

// ── AI 调整回调 ──
function applyPathResponse(data: LearningPathResponse) {
  const oldPath = [...pathNodes.value]
  const oldMinutes = pathTotalMinutes.value
  pathId.value = data.pathId || ''
  pathNodes.value = data.learningPath || []
  generatedPathSnapshot.value = [...pathNodes.value]
  reasons.value = data.reasons || {}
  estimatedMinutes.value = data.estimatedMinutes || {}
  highlightNodes.value = data.highlightNodes || []
  summary.value = data.summary || ''
  steps.value = data.steps || []
  confidence.value = data.confidence || 0
  warnings.value = data.warnings || []
  studySchedule.value = data.studySchedule || []
  profileSummary.value = data.profileSummary || {}
  algorithmDetails.value = data.algorithmDetails || {}
  validationPassed.value = data.validation?.passed === true
  try {
    const manual = JSON.parse(sessionStorage.getItem(`learning-path-manual:${courseId.value}`) || '[]')
    if (Array.isArray(manual) && manual.length === pathNodes.value.length
      && manual.every((id: string) => pathNodes.value.includes(id)) && isValidManualOrder(manual)) {
      pathNodes.value = manual
      steps.value = manual.map((id: string) => steps.value.find(step => step.nodeId === id)!).filter(Boolean)
    }
  } catch { /* 手动顺序损坏时使用系统推荐顺序 */ }
  if (oldPath.length) {
    const added = pathNodes.value.filter(id => !oldPath.includes(id)).map(getNodeLabel)
    const removed = oldPath.filter(id => !pathNodes.value.includes(id)).map(getNodeLabel)
    const minuteDelta = (data.totalEstimatedMinutes || 0) - oldMinutes
    const parts: string[] = []
    if (added.length) parts.push(`新增 ${added.slice(0, 2).join('、')}`)
    if (removed.length) parts.push(`推迟或移除 ${removed.slice(0, 2).join('、')}`)
    if (minuteDelta) parts.push(`预计时间${minuteDelta > 0 ? '增加' : '减少'} ${Math.abs(minuteDelta)} 分钟`)
    modeImpact.value = parts.join('；') || '路径顺序保持稳定，仅更新了任务优先级和学习证据'
  }
}

function onAdjustSuccess(data: LearningPathResponse) {
  // 路径动画过渡：淡出 → 更新数据 → 淡入
  pathTransitioning.value = true
  setTimeout(() => {
    applyPathResponse(data)

    // 重新选中第一个未掌握节点
    const firstUnmastered = pathNodes.value.find(id => {
      const node = graphStore.nodes.find(n => n.id === id)
      return node?.mastery !== 'mastered'
    })
    selectedNodeId.value = firstUnmastered || pathNodes.value[0] || null

    pathTransitioning.value = false
    ElMessage.success('学习路径已更新')
  }, 300)
}

function onAdjustError() {
  ElMessage.warning('AI 调整失败，保留原路径')
}

// ── 初始化 ──
onMounted(async () => {
  await loadGraphData()
  const pendingKey = `learning-path-replanned:${courseId.value}`
  const pending = sessionStorage.getItem(pendingKey)
  if (pending) {
    try {
      const replanned = JSON.parse(pending) as LearningPathResponse
      applyPathResponse(replanned)
      mode.value = 'auto'
      learningGoal.value = replanned.learningGoal || learningGoal.value
      selectedNodeId.value = pathNodes.value.find(id => graphStore.nodes.find(node => node.id === id)?.mastery !== 'mastered') || pathNodes.value[0] || null
      ElMessage.success('已根据刚才的学习结果更新后续路径')
    } catch {
      await generatePath()
    } finally {
      sessionStorage.removeItem(pendingKey)
    }
  } else {
    await generatePath()
  }
})
</script>

<style scoped>
.personal-path-page{box-sizing:border-box;min-height:100%;padding:16px clamp(16px,2.2vw,30px) 64px;background:linear-gradient(180deg,#f7f8fc 0,#f4f6fa 320px,#f7f8fb 100%)}
.personal-path-page>:deep(.path-hero),.path-workspace,.planning-notice{width:min(1480px,100%);margin-left:auto;margin-right:auto}
.planning-notice{box-sizing:border-box;margin-bottom:14px;padding:11px 14px;border:1px solid #fde6b8;border-radius:12px;color:#8a5a12;background:#fffbeb;font-size:12px}.planning-notice summary{cursor:pointer;font-weight:750}.planning-notice p{margin:7px 0 0;line-height:1.55}
.path-workspace{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(340px,.8fr);align-items:start;gap:14px;min-height:0}
.workspace-overview{grid-column:1/-1;padding:14px 16px;border:1px solid #dfe3ee;border-radius:14px;background:#fff;box-shadow:0 5px 18px rgba(37,42,76,.05)}
.workspace-summary{display:flex;align-items:center;justify-content:space-between;gap:18px}.workspace-eyebrow{display:block;color:#2563EB;font-size:10px;font-weight:800;letter-spacing:.12em}.workspace-summary h2{margin:3px 0 0;color:#292d40;font-size:16px}.workspace-progress{display:flex;align-items:center;gap:9px;color:#7b8295;font-size:11px;white-space:nowrap}.workspace-progress i{display:block;width:120px;height:5px;overflow:hidden;border-radius:99px;background:#eceef4}.workspace-progress i b{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#2563EB,#60A5FA)}.workspace-progress strong{color:#2563EB;font-size:12px}
.current-path-strip{display:flex;align-items:center;gap:7px;overflow-x:auto;margin-top:11px;padding:2px 1px 5px;scrollbar-width:thin;scrollbar-color:#cfd3df transparent}.path-chip{display:flex;align-items:center;gap:7px;min-width:0;max-width:190px;padding:7px 10px;border:1px solid #e2e5ed;border-radius:9px;color:#62697c;background:#f9fafc;cursor:pointer;white-space:nowrap}.path-chip span{display:grid;flex:0 0 auto;place-items:center;width:19px;height:19px;border-radius:6px;color:#fff;background:#9ca3b5;font-size:9px;font-weight:800}.path-chip b{overflow:hidden;font-size:11px;text-overflow:ellipsis}.path-chip:hover,.path-chip.active{border-color:#93C5FD;color:#1D4ED8;background:#F0F7FF}.path-chip.active span{background:#2563EB}.path-chip.done span{background:#22c55e}.path-arrow{flex:0 0 auto;color:#b1b6c3;font-size:12px}
.workspace-column{min-width:0}.column-heading{display:flex;align-items:center;justify-content:space-between;min-height:42px;padding:0 4px}.column-heading>div{display:flex;align-items:center;gap:8px}.column-heading span{padding:3px 6px;border-radius:5px;color:#2563EB;background:#DBEAFE;font-size:9px;font-weight:800}.column-heading h3{margin:0;color:#34384a;font-size:14px}.column-heading small{overflow:hidden;max-width:55%;color:#8a91a3;font-size:10px;white-space:nowrap;text-overflow:ellipsis}.detail-heading span{color:#2563EB;background:#DBEAFE}
@media(max-width:1100px){.path-workspace{grid-template-columns:minmax(0,1.45fr) minmax(310px,.9fr)}}
@media(max-width:900px){.personal-path-page{padding:12px 12px 56px}.path-workspace{grid-template-columns:1fr}.workspace-summary{align-items:flex-start;flex-direction:column}.workspace-progress{width:100%}.workspace-progress i{flex:1}.detail-column{margin-top:4px}}
</style>
