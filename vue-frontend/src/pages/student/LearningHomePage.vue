<template>
  <div class="page-container">
    <!-- 欢迎横幅 -->
    <div class="card-base bg-gradient-to-r from-blue-600 to-blue-400 text-white mb-6">
      <h1 class="text-2xl font-bold mb-1">👋 欢迎回来，{{ authStore.username }}！</h1>
      <p class="text-blue-100 text-sm">{{ learningAdvice }}</p>
    </div>

    <el-alert v-if="loadError" :title="loadError" type="error" :closable="false" class="mb-4" />
    <!-- 统计卡片 -->
    <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
      <StatsCard label="掌握知识点" :value="stats?.totalMastered || 0" :icon="CircleCheck" bg-color="#dcfce7" icon-color="#16a34a" />
      <StatsCard label="学习中" :value="stats?.totalLearning || 0" :icon="Loading" bg-color="#fef3c7" icon-color="#d97706" />
      <StatsCard label="薄弱知识点" :value="stats?.totalWeak || 0" :icon="Warning" bg-color="#fee2e2" icon-color="#dc2626" />
      <StatsCard label="掌握率" :value="(stats?.masteryRate || 0) + '%'" :icon="TrendCharts" bg-color="#EFF6FF" icon-color="#2563EB" />
    </div>

    <!-- 快捷入口 + 推荐知识点 -->
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <!-- 快捷入口 -->
      <div class="card-base">
        <h3 class="text-base font-semibold mb-4">🚀 快捷入口</h3>
        <div class="grid grid-cols-2 gap-3">
          <div
            v-for="item in quickActions"
            :key="item.path"
            class="flex flex-col items-center gap-2 p-4 rounded-xl cursor-pointer
                   hover:bg-gray-50 transition-colors border border-gray-100"
            @click="router.push(item.path.replace(':id', String(courseId)))"
          >
            <el-icon size="28" :color="item.color">
              <component :is="item.icon" />
            </el-icon>
            <span class="text-sm text-gray-700">{{ item.label }}</span>
          </div>
        </div>
      </div>

      <!-- 学习进度环形图 -->
      <div class="card-base">
        <h3 class="text-base font-semibold mb-4">📊 学习进度</h3>
        <div ref="ringChartRef" style="height: 240px" />
      </div>

      <!-- 推荐知识点列表 -->
      <div class="card-base">
        <h3 class="text-base font-semibold mb-4">📚 推荐学习</h3>
        <div class="space-y-2">
          <div
            v-for="item in recommendations"
            :key="item.name"
            class="flex items-center gap-3 p-2 rounded-lg hover:bg-gray-50 cursor-pointer"
            @click="router.push(`/student/course/${courseId}/graph?node_id=${encodeURIComponent(item.id)}`)"
          >
            <div class="w-2 h-2 rounded-full" :style="{ background: item.color }" />
            <div class="flex-1 min-w-0">
              <div class="text-sm font-medium text-gray-800 truncate">{{ item.name }}</div>
              <div class="text-xs text-gray-400">{{ item.reason }}</div>
            </div>
            <el-tag size="small" :type="item.priority === 'high' ? 'danger' : 'warning'">
              {{ item.priority === 'high' ? '优先' : '建议' }}
            </el-tag>
          </div>
        </div>
        <p v-if="!recommendations.length" class="text-sm text-gray-400">{{ loading ? '正在读取课程知识点…' : '当前没有待学习知识点，可进入图谱复习。' }}</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import * as echarts from 'echarts'
import StatsCard from '@/components/dashboard/StatsCard.vue'
import { CircleCheck, Loading, Warning, TrendCharts } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { studentApi } from '@/api/student'
import type { GraphNode } from '@/types/graph'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))

const nodes = ref<GraphNode[]>([])
const loading = ref(false)
const loadError = ref('')
const stats = computed(() => {
  const mastered = nodes.value.filter(n => n.mastery === 'mastered').length
  const learning = nodes.value.filter(n => ['aware', 'basic', 'proficient', 'learning'].includes(n.mastery || '')).length
  const weak = nodes.value.filter(n => n.mastery === 'unfamiliar').length
  return { totalMastered: mastered, totalLearning: learning, totalWeak: weak,
    totalUnmarked: nodes.value.length - mastered - learning - weak,
    masteryRate: nodes.value.length ? Math.round(mastered / nodes.value.length * 1000) / 10 : 0 }
})
const ringChartRef = ref<HTMLElement | null>(null)

const quickActions = [
  { path: '/student/course/:id/graph', label: '知识图谱', icon: 'Share', color: '#2563EB' },
  { path: '/student/course/:id/chat',  label: '智能问答', icon: 'ChatDotRound', color: '#2563EB' },
  { path: '/student/course/:id/path',  label: '学习路径', icon: 'Guide', color: '#059669' },
  { path: '/student/course/:id/lab/upload', label: '实验模式', icon: 'Files', color: '#d97706' },
]

const recommendations = computed(() => nodes.value
  .filter(n => n.mastery !== 'mastered' && n.structure_level == null)
  .sort((a, b) => Number(b.mastery === 'unfamiliar') - Number(a.mastery === 'unfamiliar')
    || Number(b.exam_scope ?? b.exam) - Number(a.exam_scope ?? a.exam))
  .slice(0, 4).map(n => ({ id: n.id, name: n.label,
    reason: n.mastery === 'unfamiliar' ? '已标记薄弱，建议先理解再练习'
      : n.mastery ? '继续学习并通过练习巩固' : '尚未标记，建议先浏览知识点与原文',
    color: n.color || '#9CA3AF', priority: n.mastery === 'unfamiliar' ? 'high' : 'normal' })))
const learningAdvice = computed(() => loading.value ? '正在读取当前课程的学习状态…'
  : loadError.value ? '学习数据暂时无法读取，请稍后重试。'
  : recommendations.value[0] ? `今日学习建议：先学习「${recommendations.value[0].name}」，再结合课程原文完成练习。`
  : nodes.value.length ? '已掌握当前课程的知识点，建议进入图谱进行复习。' : '当前课程尚未发布知识图谱，请等待教师发布。')

let ringRetry = 0
let chart: echarts.ECharts | undefined
function renderRingChart() {
  const el = ringChartRef.value
  if (!el) return
  // 容器未布局完成时跳过，用 rAF 重试，避免 ECharts "Can't get DOM width or height"
  if (el.clientWidth === 0 || el.clientHeight === 0) {
    if (ringRetry < 120) { ringRetry++; requestAnimationFrame(renderRingChart) }
    return
  }
  chart ||= echarts.init(el)
  chart.setOption({
    series: [{
      type: 'pie',
      radius: ['55%', '80%'],
      label: { show: false },
      data: [
        { value: stats.value?.totalMastered || 0, name: '已掌握', itemStyle: { color: '#22C55E' } },
        { value: stats.value?.totalLearning || 0, name: '学习中', itemStyle: { color: '#EAB308' } },
        { value: stats.value?.totalWeak || 0, name: '薄弱', itemStyle: { color: '#EF4444' } },
        { value: stats.value?.totalUnmarked || 0, name: '未标记', itemStyle: { color: '#D1D5DB' } },
      ],
    }],
  })
}

let loadVersion = 0
watch(courseId, async (id) => {
  const version = ++loadVersion
  nodes.value = []
  loadError.value = ''
  loading.value = true
  try {
    const res = await studentApi.getGraphWithProgress(authStore.userId!, id)
    if (version !== loadVersion) return
    nodes.value = res.data.nodes.filter(n => n.id !== 'course_root' && !['课程', '导航'].includes(n.type))
  } catch {
    if (version !== loadVersion) return
    loadError.value = '当前课程学习数据读取失败，请刷新页面重试。'
  }
  if (version !== loadVersion) return
  loading.value = false
  await nextTick()
  renderRingChart()
}, { immediate: true })
onBeforeUnmount(() => {
  loadVersion++
  ringRetry = 120
  chart?.dispose()
})
</script>
