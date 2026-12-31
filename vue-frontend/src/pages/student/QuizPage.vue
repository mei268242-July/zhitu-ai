<script setup lang="ts">
import { ref, computed, onMounted, watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { quizApi } from '@/api/quiz'
import type { ExamListItem, ChapterAnalytics } from '@/types/quiz'
import { ElMessage } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const courseId = computed(() => Number(route.params.id))
const userId = authStore.userId!

const loading = ref(true)
const chapters = ref<ChapterAnalytics[]>([])
const exams = ref<ExamListItem[]>([])

// 移动端左栏折叠
const showProgress = ref(true)

onMounted(async () => {
  loading.value = true
  try {
    const [chapRes, examRes] = await Promise.all([
      quizApi.getChapterAnalytics(courseId.value, userId),
      quizApi.getExamListWithStatus(courseId.value, userId),
    ])
    chapters.value = chapRes.data?.chapters || []
    exams.value = examRes.data?.exams || []
  } catch {
    ElMessage.warning('加载数据失败，请稍后重试')
  } finally {
    loading.value = false
  }
})

// ── 进度概览汇总（纯前端聚合，不改后端）──
const totalQuestions = computed(() =>
  chapters.value.reduce((s, c) => s + (c.total_questions || 0), 0)
)
const answeredTotal = computed(() =>
  chapters.value.reduce((s, c) => s + (c.answered || 0), 0)
)
const correctTotal = computed(() =>
  chapters.value.reduce((s, c) => s + (c.correct || 0), 0)
)
const overallRate = computed(() =>
  answeredTotal.value > 0
    ? Math.round((correctTotal.value / answeredTotal.value) * 100)
    : 0
)

// 数字滚动动画（展示层）
const shownAnswered = ref(0)
const shownRate = ref(0)
function animateTo(targetRef: Ref<number>, target: number, duration = 700) {
  const start = targetRef.value
  if (start === target) return
  const t0 = performance.now()
  const tick = (now: number) => {
    const p = Math.min((now - t0) / duration, 1)
    const eased = 1 - Math.pow(1 - p, 3)
    targetRef.value = Math.round(start + (target - start) * eased)
    if (p < 1) requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}
watch(
  [answeredTotal, overallRate],
  ([a, r]) => {
    animateTo(shownAnswered, a)
    animateTo(shownRate, r)
  },
  { immediate: true }
)

// 做题进度点阵（●●●●●●●●○○ 最多10个点）
const progressDots = computed(() => {
  const total = totalQuestions.value
  const filled = total > 0 ? Math.round((answeredTotal.value / total) * 10) : 0
  return { filled, total: 10 }
})

// 薄弱知识点（取"薄弱 / 需巩固"，最多2个）
const weakChapters = computed(() =>
  chapters.value
    .filter(c => c.mastery === '薄弱' || c.mastery === '需巩固')
    .slice(0, 2)
)
const weakColor = (mastery: string) => (mastery === '薄弱' ? '#EF4444' : '#F59E0B')

/**
 * 章节展示名美化：chapter_sections.title 常是原始文档名
 * （如 `[谢希仁][计算机网络][5th Ed.]_48-74`），直接展示既长又被截断。
 * 规则：剥掉开头的 `[...]` 标记段；剩余若是 `48-74` 这类页码段 → 显示「教材 48-74 页」。
 */
function prettyChapterTitle(raw: string): string {
  if (!raw) return raw
  const m = raw.trim().match(/^(?:\[[^\]]*\]\s*)+[_-]?\s*(.+)$/)
  const rest = (m ? m[1] : raw.trim()).trim()
  if (!rest) return raw.trim()
  const pages = rest.match(/^(\d+\s*[-~—]\s*\d+)$/)
  if (pages) return `教材 ${pages[1]} 页`
  return rest
}

// 按日期分组习题集
const groupedExams = computed(() => {
  const groups: Record<string, ExamListItem[]> = {}
  for (const exam of exams.value) {
    const date = exam.date_group || '未知日期'
    if (!groups[date]) groups[date] = []
    groups[date].push(exam)
  }
  // 按日期降序排列
  return Object.entries(groups).sort((a, b) => b[0].localeCompare(a[0]))
})

function goToExam(examId: number) {
  router.push(`/student/course/${courseId.value}/exam/${examId}`)
}

function goToWrongBook() {
  router.push(`/student/course/${courseId.value}/wrong-book`)
}

function goToGraph() {
  router.push(`/student/course/${courseId.value}/graph`)
}

function masteryColor(mastery: string): string {
  const map: Record<string, string> = {
    '已掌握': '#2563EB',
    '基本掌握': '#2563EB',
    '需巩固': '#F5A623',
    '薄弱': '#E8636F',
    '未练习': '#94A3B8',
  }
  return map[mastery] || '#94A3B8'
}

// 圆环进度条颜色：按正确率动态变化（纯展示函数，不参与数据计算）
function ringColor(answered: number, rate: number): string {
  if (answered === 0) return '#CBD5E1' // 未练习：灰
  if (rate >= 80) return '#2563EB'     // ≥80%：深蓝
  if (rate >= 60) return '#60A5FA'     // 60-79%：中蓝
  return '#EF4444'                     // <60%：红
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    completed: '已完成',
    in_progress: '进行中',
    not_started: '未开始',
  }
  return map[status] || status
}

function statusColor(status: string): string {
  const map: Record<string, string> = {
    completed: '#2563EB',
    in_progress: '#F5A623',
    not_started: '#94A3B8',
  }
  return map[status] || '#94A3B8'
}
</script>

<template>
  <div class="quiz-page">
    <!-- 顶部标题栏 -->
    <div class="qp-header">
      <div>
        <h2 class="qp-title">📝 做题练习</h2>
        <span class="qp-subtitle">{{ courseStore.currentCourseName }}</span>
      </div>
      <el-button class="qp-wrong-btn" @click="goToWrongBook">📕 错题本</el-button>
    </div>

    <div v-if="loading" class="qp-loading">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
    </div>

    <template v-else>
      <!-- 左右两栏布局：左 30%（进度概览 + 图谱入口）+ 右 70%（学情 + 习题集） -->
      <div class="quiz-layout">
        <!-- ===== 左栏：进度概览 ===== -->
        <aside class="quiz-left">
          <!-- 移动端折叠开关 -->
          <div class="qp-progress-toggle" @click="showProgress = !showProgress">
            <span>📊 学习进度</span>
            <span class="qp-toggle-arrow" :class="{ 'is-open': showProgress }">▾</span>
          </div>

          <div v-show="showProgress" class="qp-progress-card">
            <!-- 正确率圆环 -->
            <div class="qp-ring-wrap">
              <svg width="104" height="104" viewBox="0 0 100 100">
                <circle
                  cx="50" cy="50" r="40" fill="none"
                  stroke="#E5E7EB" stroke-width="8"
                />
                <circle
                  cx="50" cy="50" r="40" fill="none"
                  :stroke="ringColor(answeredTotal, shownRate)"
                  stroke-width="8" stroke-linecap="round"
                  :style="{ strokeDasharray: `${(answeredTotal > 0 ? shownRate : 0) * 251.2 / 100} 251.2`, transition: 'stroke-dasharray 0.7s ease, stroke 0.3s' }"
                  transform="rotate(-90 50 50)"
                />
              </svg>
              <span class="qp-ring-text" :style="{ color: ringColor(answeredTotal, shownRate) }">
                {{ answeredTotal > 0 ? shownRate + '%' : '--' }}
              </span>
            </div>

            <!-- 大数字统计 -->
            <div class="qp-stat-grid">
              <div class="qp-stat-item">
                <div class="qp-stat-num">{{ totalQuestions }}</div>
                <div class="qp-stat-label">总题数</div>
              </div>
              <div class="qp-stat-item">
                <div class="qp-stat-num">{{ shownAnswered }}</div>
                <div class="qp-stat-label">已完成</div>
              </div>
              <div class="qp-stat-item">
                <div class="qp-stat-num" :style="{ color: overallRate >= 60 ? '#10B981' : '#EF4444' }">
                  {{ shownRate }}%
                </div>
                <div class="qp-stat-label">正确率</div>
              </div>
            </div>

            <!-- 做题进度点阵 -->
            <div class="qp-dots-block">
              <div class="qp-dots-label">做题进度</div>
              <div class="qp-dots">
                <span
                  v-for="i in progressDots.total"
                  :key="i"
                  class="qp-dot"
                  :class="i <= progressDots.filled ? 'qp-dot-filled' : 'qp-dot-empty'"
                ></span>
              </div>
              <div class="qp-dots-text">{{ answeredTotal }} / {{ totalQuestions }} 题</div>
            </div>

            <!-- 薄弱知识点 -->
            <div class="qp-weak-block" :class="{ 'qp-weak-ok': weakChapters.length === 0 }">
              <div class="qp-weak-title">{{ weakChapters.length ? '⚠️ 当前薄弱知识点' : '✅ 薄弱知识点' }}</div>
              <div v-if="weakChapters.length === 0" class="qp-weak-empty">
                暂无薄弱章节，继续保持 🎉
              </div>
              <div v-else class="qp-weak-list">
                <div v-for="ch in weakChapters" :key="ch.chapter_id" class="qp-weak-item">
                  <span class="qp-weak-dot" :style="{ backgroundColor: weakColor(ch.mastery) }"></span>
                  <span class="qp-weak-name">{{ ch.title }}</span>
                  <span class="qp-weak-mastery" :style="{ color: weakColor(ch.mastery) }">{{ ch.mastery }}</span>
                </div>
              </div>
            </div>

            <!-- 图谱迷你视图入口 -->
            <div class="qp-graph-mini">
              <div class="qp-graph-mini-title">🧭 知识图谱</div>
              <div v-if="weakChapters.length" class="qp-graph-mini-tags">
                <span
                  v-for="ch in weakChapters"
                  :key="'g' + ch.chapter_id"
                  class="qp-graph-tag"
                  @click="goToGraph"
                >
                  {{ ch.title }}
                </span>
              </div>
              <div v-else class="qp-graph-mini-empty">图谱已就绪，去做题吧</div>
              <el-button class="qp-graph-btn" size="small" @click="goToGraph">
                查看完整图谱 →
              </el-button>
            </div>
          </div>
        </aside>

        <!-- ===== 右栏：学情 + 习题集 ===== -->
        <main class="quiz-right">
          <!-- 章节学情分析 -->
          <div class="qp-section">
            <h3 class="qp-section-title">📊 章节学情分析</h3>
            <div v-if="chapters.length === 0" class="qp-empty-hint">
              暂无学情数据，完成习题后将自动更新
            </div>
            <div v-else class="qp-analytics-grid">
              <div
                v-for="ch in chapters"
                :key="ch.chapter_id + '-' + ch.title"
                class="qp-analytics-card"
              >
                <!-- 圆环进度条 -->
                <div class="qp-ring-wrap">
                  <svg width="88" height="88" viewBox="0 0 100 100">
                    <!-- 背景圆环 -->
                    <circle
                      cx="50"
                      cy="50"
                      r="40"
                      fill="none"
                      stroke="#E5E7EB"
                      stroke-width="8"
                    />
                    <!-- 进度圆环 -->
                    <circle
                      cx="50"
                      cy="50"
                      r="40"
                      fill="none"
                      :stroke="ringColor(ch.answered, ch.correct_rate)"
                      stroke-width="8"
                      stroke-linecap="round"
                      :stroke-dasharray="`${(ch.answered > 0 ? ch.correct_rate : 0) * 251.2 / 100} 251.2`"
                      transform="rotate(-90 50 50)"
                    />
                  </svg>
                  <span class="qp-ring-text" :style="{ color: ringColor(ch.answered, ch.correct_rate) }">
                    {{ ch.answered > 0 ? ch.correct_rate + '%' : '--' }}
                  </span>
                </div>
                <!-- 章节名（美化后的展示名，完整 title 保留在 hover 提示里） -->
                <div class="qp-chapter-name" :title="ch.title">{{ prettyChapterTitle(ch.title) }}</div>
                <!-- 做题进度 + 掌握度 -->
                <div class="qp-card-footer">
                  <span class="qp-answered">已练 {{ ch.answered }}/{{ ch.total_questions }}</span>
                  <span
                    class="qp-mastery-tag"
                    :style="{ backgroundColor: masteryColor(ch.mastery) }"
                  >
                    {{ ch.mastery }}
                  </span>
                </div>
              </div>
            </div>
          </div>

          <!-- 习题集列表 -->
          <div class="qp-section">
            <h3 class="qp-section-title">📝 习题集列表</h3>
            <div v-if="groupedExams.length === 0" class="qp-empty-hint">
              暂无习题集
            </div>
            <div v-else class="qp-exam-groups">
              <div v-for="[date, examList] in groupedExams" :key="date">
                <!-- 日期分组标题 -->
                <div class="qp-date-row">
                  <span class="qp-date-label">{{ date }}</span>
                  <div class="qp-date-line"></div>
                </div>
                <!-- 习题集卡片 -->
                <div class="qp-exam-list">
                  <div
                    v-for="exam in examList"
                    :key="exam.exam_id"
                    class="qp-exam-card"
                    @click="goToExam(exam.exam_id)"
                  >
                    <div class="qp-exam-info">
                      <div class="qp-exam-title">{{ exam.title }}</div>
                      <div class="qp-exam-meta">
                        <span>{{ exam.question_count }} 题</span>
                        <span>⏱ {{ exam.time_limit ? exam.time_limit + 'min' : '无限' }}</span>
                        <span
                          class="qp-status-tag"
                          :style="{ backgroundColor: statusColor(exam.status) }"
                        >
                          {{ statusLabel(exam.status) }}
                        </span>
                      </div>
                    </div>
                    <div v-if="exam.status === 'completed'" class="qp-exam-result">
                      <div class="qp-exam-rate" :style="{ color: exam.correct_rate >= 60 ? '#2563EB' : '#E8636F' }">
                        {{ exam.correct_rate }}%
                      </div>
                      <div class="qp-exam-rate-label">正确率</div>
                    </div>
                    <div v-else class="qp-exam-arrow">
                      <el-icon><ArrowRight /></el-icon>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </main>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* === 做题练习页面 — 蓝白主色调（#2563EB 系） === */
.quiz-page {
  background: #EFF6FF;
  min-height: 100%;
  padding: 20px 24px;
  overflow: auto;
}

/* 顶部标题栏 */
.qp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
}
.qp-title {
  font-size: 26px;
  font-weight: 700;
  color: #1E293B;
  margin: 0;
}
.qp-subtitle {
  font-size: 14px;
  color: #94A3B8;
  margin-top: 4px;
  display: block;
}
.qp-wrong-btn {
  border-color: #2563EB !important;
  color: #2563EB !important;
  border-radius: 10px !important;
  font-weight: 600;
}
.qp-wrong-btn:hover {
  background: #DBEAFE !important;
}

/* 加载状态 */
.qp-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 80px 0;
  color: #2563EB;
}

/* ===== 左右两栏布局 ===== */
.quiz-layout {
  display: flex;
  align-items: flex-start;
  gap: 24px;
}
.quiz-left {
  width: 30%;
  min-width: 250px;
  flex-shrink: 0;
  /* 与右栏「章节学情分析」标题错开一段，避免整张卡顶在页面最上面 */
  padding-top: 32px;
}
.quiz-right {
  flex: 1;
  min-width: 0;
}

/* 移动端折叠开关（桌面隐藏） */
.qp-progress-toggle {
  display: none;
}

/* ===== 左栏：进度概览卡 ===== */
.qp-progress-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 24px 20px;
  position: sticky;
  top: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
}

/* 正确率圆环 */
.qp-ring-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 12px;
}
.qp-ring-text {
  position: absolute;
  font-size: 26px;
  font-weight: 800;
  color: #1E293B;
  line-height: 1;
}

/* 大数字统计 */
.qp-stat-grid {
  display: flex;
  justify-content: space-around;
  width: 100%;
  padding: 12px 0;
  border-top: 1px dashed #DBEAFE;
  border-bottom: 1px dashed #DBEAFE;
  margin-bottom: 14px;
}
.qp-stat-item {
  text-align: center;
  flex: 1;
}
.qp-stat-num {
  font-size: 24px;
  font-weight: 800;
  color: #2563EB;
  line-height: 1.2;
}
.qp-stat-label {
  font-size: 11px;
  color: #94A3B8;
  margin-top: 2px;
}

/* 做题进度点阵 */
.qp-dots-block {
  width: 100%;
  margin-bottom: 14px;
}
.qp-dots-label {
  font-size: 12px;
  font-weight: 700;
  color: #475569;
  margin-bottom: 6px;
}
.qp-dots {
  display: flex;
  gap: 6px;
}
.qp-dot {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  transition: background-color 0.3s, transform 0.3s;
}
.qp-dot-filled {
  background: #2563EB;
  box-shadow: 0 0 6px rgba(37, 99, 235, 0.5);
}
.qp-dot-empty {
  background: #E2E8F0;
}
.qp-dots-text {
  font-size: 11px;
  color: #94A3B8;
  margin-top: 6px;
}

/* 薄弱知识点 */
.qp-weak-block {
  width: 100%;
  background: #FEF2F2;
  border: 1px solid #FECACA;
  border-radius: 12px;
  padding: 12px 14px;
  margin-bottom: 14px;
}
/* 无薄弱章节时是「好消息」而非警告：改用中性绿，避免红色空态误导 */
.qp-weak-block.qp-weak-ok {
  background: #F0FDF4;
  border-color: #BBF7D0;
}
.qp-weak-block.qp-weak-ok .qp-weak-title {
  color: #15803D;
}
.qp-weak-title {
  font-size: 12px;
  font-weight: 700;
  color: #B91C1C;
  margin-bottom: 8px;
}
.qp-weak-empty {
  font-size: 12px;
  color: #94A3B8;
  background: #FFFFFF;
  border-radius: 8px;
  padding: 8px 10px;
}
.qp-weak-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.qp-weak-item {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #FFFFFF;
  border-radius: 8px;
  padding: 7px 10px;
}
.qp-weak-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.qp-weak-name {
  flex: 1;
  font-size: 12px;
  color: #1E293B;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.qp-weak-mastery {
  font-size: 11px;
  font-weight: 700;
  flex-shrink: 0;
}

/* 图谱迷你视图入口 */
.qp-graph-mini {
  width: 100%;
  background: #EFF6FF;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 12px 14px;
}
.qp-graph-mini-title {
  font-size: 12px;
  font-weight: 700;
  color: #2563EB;
  margin-bottom: 8px;
}
.qp-graph-mini-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.qp-graph-tag {
  padding: 3px 10px;
  border-radius: 20px;
  background: #DBEAFE;
  color: #2563EB;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.qp-graph-tag:hover {
  background: #BFDBFE;
}
.qp-graph-mini-empty {
  font-size: 12px;
  color: #94A3B8;
  margin-bottom: 10px;
}
.qp-graph-btn {
  width: 100%;
  border-color: #2563EB !important;
  color: #2563EB !important;
  border-radius: 8px !important;
  font-weight: 600;
}
.qp-graph-btn:hover {
  background: #DBEAFE !important;
}

/* 空状态提示 */
.qp-empty-hint {
  text-align: center;
  padding: 32px 0;
  color: #94A3B8;
  font-size: 14px;
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
}

/* 区块 */
.qp-section {
  margin-bottom: 32px;
}
.qp-section-title {
  font-size: 18px;
  font-weight: 700;
  color: #1E293B;
  margin-bottom: 18px;
}

/* 章节学情分析卡片 */
.qp-analytics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 16px;
}
.qp-analytics-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 24px 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  transition: box-shadow 0.2s, transform 0.2s;
}
.qp-analytics-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.14);
  transform: translateY(-2px);
}

/* 章节卡的圆环只有 88px（左栏是 104px），沿用 26px 的共用字号会顶到圈上、
   看起来像被圆环遮住。这里单独收一号，保证「94.8%」完整落在圈内。 */
.qp-analytics-card .qp-ring-text {
  font-size: 17px;
}

.qp-chapter-name {
  font-size: 15px;
  font-weight: 600;
  color: #1E293B;
  margin-bottom: 10px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
  text-align: center;
}

.qp-card-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
}
.qp-answered {
  font-size: 12px;
  color: #94A3B8;
}
.qp-mastery-tag {
  padding: 2px 10px;
  border-radius: 20px;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

/* 习题集列表 */
.qp-exam-groups {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.qp-date-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.qp-date-label {
  font-size: 12px;
  color: #94A3B8;
  font-weight: 600;
}
.qp-date-line {
  flex: 1;
  height: 1px;
  background: #DBEAFE;
}

.qp-exam-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.qp-exam-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 18px 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  cursor: pointer;
  transition: box-shadow 0.2s, transform 0.2s;
}
.qp-exam-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.14);
  transform: translateY(-1px);
}
.qp-exam-info {
  flex: 1;
  min-width: 0;
}
.qp-exam-title {
  font-size: 15px;
  font-weight: 600;
  color: #1E293B;
  margin-bottom: 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.qp-exam-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: #94A3B8;
}
.qp-status-tag {
  padding: 2px 10px;
  border-radius: 20px;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}
.qp-exam-result {
  text-align: right;
  margin-left: 16px;
}
.qp-exam-rate {
  font-size: 22px;
  font-weight: 800;
  line-height: 1;
}
.qp-exam-rate-label {
  font-size: 11px;
  color: #94A3B8;
  margin-top: 2px;
}
.qp-exam-arrow {
  margin-left: 16px;
  color: #93C5FD;
  font-size: 18px;
}

/* ===== 移动端适配 ===== */
@media (max-width: 900px) {
  .quiz-layout {
    flex-direction: column;
  }
  .quiz-left {
    width: 100%;
    /* 移动端是纵向堆叠，不需要桌面端那 32px 错位 */
    padding-top: 0;
  }
  .qp-progress-card {
    position: static;
  }
  .qp-progress-toggle {
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: #FFFFFF;
    border-radius: 12px;
    box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
    padding: 12px 16px;
    margin-bottom: 12px;
    font-size: 14px;
    font-weight: 700;
    color: #2563EB;
    cursor: pointer;
  }
  .qp-toggle-arrow {
    transition: transform 0.25s;
  }
  .qp-toggle-arrow.is-open {
    transform: rotate(180deg);
  }
  .qp-analytics-grid {
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  }
}
</style>


