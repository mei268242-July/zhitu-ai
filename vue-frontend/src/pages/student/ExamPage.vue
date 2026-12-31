<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { quizApi } from '@/api/quiz'
import QuestionCard from '@/components/quiz/QuestionCard.vue'
import type { ExamDetail, ExamSubmitResult, ExamSubmitDetail, RedoQuestion, ChapterAnalytics } from '@/types/quiz'
import { ElMessage, ElMessageBox } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const examId = computed(() => Number(route.params.eid))
const courseId = computed(() => Number(route.params.id))
const userId = authStore.userId!

// 页面状态
const loading = ref(true)
const submitting = ref(false)
const examDetail = ref<ExamDetail | null>(null)
const submitResult = ref<ExamSubmitResult | null>(null)

// 答题模式状态
const mode = ref<'view' | 'taking' | 'redo'>('view')
const takingQuestions = ref<RedoQuestion[]>([])
const currentIndex = ref(0)
const answers = ref<Record<string, string>>({})

// V2.3：交卷后知识点掌握度（实时更新展示）
const masteries = ref<ChapterAnalytics[]>([])
// V2.3：做题轨迹弹窗
const showTrajectoryDialog = ref(false)
const trajectoryDetail = ref<ExamSubmitDetail | null>(null)

onMounted(fetchExamDetail)

async function fetchExamDetail() {
  loading.value = true
  try {
    const res = await quizApi.getExamDetailWithStatus(examId.value, userId)
    examDetail.value = res.data
  } catch {
    ElMessage.error('加载试卷失败')
  } finally {
    loading.value = false
  }
}

// V2.3：交卷后重新拉取章节学情 → 掌握度实时更新
async function loadMastery() {
  try {
    const res = await quizApi.getChapterAnalytics(courseId.value, userId)
    masteries.value = res.data?.chapters || []
  } catch {
    /* 静默失败，不影响主流程 */
  }
}

const currentQuestion = computed(() => takingQuestions.value[currentIndex.value] || null)
const progress = computed(() =>
  takingQuestions.value.length > 0
    ? `${currentIndex.value + 1} / ${takingQuestions.value.length}`
    : '0 / 0'
)
const answeredCount = computed(() => Object.keys(answers.value).length)

// ── 开始做题 ──
function startExam() {
  if (!examDetail.value) return
  mode.value = 'taking'
  takingQuestions.value = examDetail.value.questions.map(q => ({
    question_id: q.question_id,
    type: q.type,
    stem: q.stem,
    options: q.options,
    difficulty: q.difficulty,
    score: q.score,
    order_num: q.order_num,
    // V2.3：附带关联知识点（QuestionCard 展示 + 图谱跳转）
    node_ids: q.node_ids,
    knowledge_points: q.knowledge_points,
  }))
  currentIndex.value = 0
  answers.value = {}
}

// ── 重做 ──
async function startRedo() {
  try {
    await ElMessageBox.confirm('确定要重做这份习题吗？题目顺序将被打乱。', '重做确认', {
      confirmButtonText: '确定重做',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  loading.value = true
  try {
    const res = await quizApi.redoExam(examId.value, userId)
    mode.value = 'redo'
    takingQuestions.value = res.data.questions
    currentIndex.value = 0
    answers.value = {}
    submitResult.value = null
  } catch {
    ElMessage.error('获取重做试卷失败')
  } finally {
    loading.value = false
  }
}

// ── 下一题 / 上一题 ──
function goNext() {
  if (currentIndex.value < takingQuestions.value.length - 1) {
    currentIndex.value++
  }
}
function goPrev() {
  if (currentIndex.value > 0) currentIndex.value--
}
function goToQuestion(idx: number) {
  currentIndex.value = idx
}

// ── 提交整份试卷 ──
async function submitAll() {
  const unanswered = takingQuestions.value.length - answeredCount.value
  if (unanswered > 0) {
    try {
      await ElMessageBox.confirm(
        `还有 ${unanswered} 题未作答，确定要提交吗？`,
        '提交确认',
        { confirmButtonText: '确定提交', cancelButtonText: '继续作答', type: 'warning' }
      )
    } catch {
      return
    }
  }

  submitting.value = true
  try {
    const res = await quizApi.submitExam(examId.value, userId, answers.value)
    submitResult.value = res.data
    mode.value = 'view'
    // 重新加载详情
    await fetchExamDetail()
    // V2.3：掌握度实时更新
    loadMastery()
    ElMessage.success('批改完成！')
  } catch {
    ElMessage.error('提交失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}

// ── 返回题库首页 ──
function goBack() {
  router.push(`/student/course/${courseId.value}/quiz`)
}

// ── V2.3：做题轨迹 ──
const trajectoryNodes = computed(() => {
  if (!submitResult.value) return []
  return submitResult.value.details.map((d, i) => ({
    index: i + 1,
    question_id: d.question_id,
    is_correct: d.is_correct,
  }))
})

function findStem(qid: number): string {
  return examDetail.value?.questions.find(q => q.question_id === qid)?.stem || ''
}

function openTrajectory(node: { question_id: number }) {
  const d = submitResult.value?.details.find(x => x.question_id === node.question_id)
  if (d) {
    trajectoryDetail.value = d
    showTrajectoryDialog.value = true
  }
}

// ── V2.3：错题知识点推荐 ──
const recommendKps = computed(() => {
  if (!examDetail.value || !submitResult.value) return []
  const wrongIds = new Set(
    submitResult.value.details.filter(d => !d.is_correct).map(d => d.question_id)
  )
  const map: Record<string, string> = {} // 知识点名 → node_id
  for (const q of examDetail.value.questions) {
    if (!wrongIds.has(q.question_id)) continue
    const ids = q.node_ids || []
    const names = q.knowledge_points || ids
    ids.forEach((nid, i) => {
      const name = names[i] || nid
      if (!(name in map)) map[name] = nid
    })
  }
  return Object.entries(map).map(([name, node_id]) => ({ name, node_id }))
})

// ── V2.3：图谱跳转 ──
function goGraphByNode(nodeId: string) {
  router.push(`/student/course/${courseId.value}/graph?node_id=${encodeURIComponent(nodeId)}`)
}

/**
 * AI 反馈是否只是把「解析」原样复述了一遍（常见于答对题：
 * feedback = 「回答正确。」+ analysis 全文）。逐字重复时只展示解析，
 * 避免回顾页同一句话出现两遍（蓝框/灰框各一遍）。
 */
function feedbackDuplicatesAnalysis(analysis?: string, feedback?: string): boolean {
  if (!analysis || !feedback) return false
  const norm = (s: string) => s.replace(/\s+/g, '')
  const fb = norm(feedback).replace(/^(回答正确|回答错误|回答部分正确|答对了|答错了)[。！!.,，]/, '')
  const an = norm(analysis)
  if (!fb || !an) return false
  return fb === an || fb.includes(an) || an.includes(fb)
}

function onViewGraph(kp: string) {
  const q = currentQuestion.value
  const idx = q?.knowledge_points?.indexOf(kp) ?? -1
  const nid = idx >= 0 ? q?.node_ids?.[idx] : kp
  if (nid) goGraphByNode(nid)
}

// ── 辅助函数 ──
function statusLabel(status: string): string {
  const map: Record<string, string> = {
    completed: '已完成',
    in_progress: '进行中',
    not_started: '未开始',
  }
  return map[status] || status
}

function typeLabel(type: string): string {
  const map: Record<string, string> = {
    choice: '选择题',
    fill_blank: '填空题',
    true_false: '判断题',
    short_answer: '简答题',
  }
  return map[type] || type
}

// V2.3：掌握度配色
function masteryColor(mastery: string): string {
  const map: Record<string, string> = {
    '已掌握': '#10B981',
    '基本掌握': '#2563EB',
    '需巩固': '#F59E0B',
    '薄弱': '#EF4444',
    '未练习': '#94A3B8',
  }
  return map[mastery] || '#94A3B8'
}

function ringColor(answered: number, rate: number): string {
  if (answered === 0) return '#CBD5E1'
  if (rate >= 80) return '#2563EB'
  if (rate >= 60) return '#60A5FA'
  return '#EF4444'
}
</script>

<template>
  <div class="page-container h-full flex flex-col exam-page">
    <div v-if="loading" class="flex-center flex-1">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
    </div>

    <template v-else>
      <!-- ===== 答题模式 ===== -->
      <!-- ep-frame：统一栏宽（题干行长可控），flex 纵向 + min-height:0 保证
           「顶栏 / 题目区(内滚) / 底部操作条」整体收进一屏，快速跳转不再被裁出视口 -->
      <template v-if="mode === 'taking' || mode === 'redo'">
        <div class="ep-frame">
          <!-- 顶部信息栏 -->
          <div class="ep-topbar">
            <div>
              <h2 class="ep-topbar-title">{{ mode === 'redo' ? '🔄 重做' : '📝 答题中' }}</h2>
              <span class="ep-topbar-sub">
                {{ examDetail?.title }} | 已答 {{ answeredCount }} / {{ takingQuestions.length }}
              </span>
            </div>
            <el-button type="danger" size="small" :loading="submitting" @click="submitAll">
              交卷
            </el-button>
          </div>

          <!-- 题目区域（切换平滑过渡，独立滚动） -->
          <div class="ep-stage">
            <Transition name="qslide" mode="out-in">
              <QuestionCard
                v-if="currentQuestion"
                :key="currentQuestion.question_id"
                :type="currentQuestion.type"
                :stem="currentQuestion.stem"
                :options="currentQuestion.options"
                v-model="answers[currentQuestion.question_id.toString()]"
                :knowledge-points="currentQuestion.knowledge_points"
                :index="currentIndex + 1"
                :total="takingQuestions.length"
                :score="currentQuestion.score"
                :difficulty="currentQuestion.difficulty"
                @view-graph="onViewGraph"
              />
            </Transition>
          </div>

          <!-- 底部操作条：上一题 / 题号跳转 + 进度 / 下一题或交卷（合并为一行，不再被挤出视口） -->
          <div class="ep-navbar">
            <el-button :disabled="currentIndex === 0" @click="goPrev">上一题</el-button>

            <div class="ep-dots-wrap">
              <div class="ep-dots">
                <span
                  v-for="(q, idx) in takingQuestions"
                  :key="q.question_id"
                  class="ep-dot"
                  :class="{
                    current: idx === currentIndex,
                    answered: Boolean(answers[q.question_id.toString()]) && idx !== currentIndex,
                  }"
                  :title="`第 ${idx + 1} 题`"
                  @click="goToQuestion(idx)"
                >
                  {{ idx + 1 }}
                </span>
              </div>
              <span class="ep-progress">{{ progress }} · 已答 {{ answeredCount }} 题</span>
            </div>

            <el-button
              v-if="currentIndex < takingQuestions.length - 1"
              type="primary"
              @click="goNext"
            >
              下一题 →
            </el-button>
            <el-button
              v-else
              type="danger"
              :loading="submitting"
              @click="submitAll"
            >
              提交试卷
            </el-button>
          </div>
        </div>
      </template>

      <!-- ===== 查看模式 ===== -->
      <template v-else-if="examDetail">
        <!-- 顶部信息栏 -->
        <div class="flex items-center justify-between mb-4">
          <div class="flex items-center gap-3">
            <el-button text @click="goBack">
              <el-icon><ArrowLeft /></el-icon> 返回
            </el-button>
            <div>
              <h2 class="text-lg font-bold">{{ examDetail.title }}</h2>
              <span class="text-sm text-gray-500">
                {{ examDetail.total_questions }} 题 |
                总分 {{ examDetail.total_score }} |
                {{ statusLabel(examDetail.status) }}
              </span>
            </div>
          </div>
          <!-- 重做只对已完成的试卷有意义；未开始时显示「开始做题」，不显示重做入口 -->
          <el-button
            v-if="examDetail.status === 'completed'"
            type="primary"
            size="small"
            @click="startRedo"
          >
            🔄 重做
          </el-button>
        </div>

        <!-- 批改结果横幅 -->
        <div v-if="submitResult" class="mb-4 p-4 rounded-lg" :class="submitResult.correct_rate >= 60 ? 'bg-green-50 border border-green-200' : 'bg-red-50 border border-red-200'">
          <div class="flex items-center gap-3">
            <span class="text-3xl">{{ submitResult.correct_rate >= 60 ? '🎉' : '💪' }}</span>
            <div>
              <div class="text-lg font-bold" :class="submitResult.correct_rate >= 60 ? 'text-green-700' : 'text-red-700'">
                本次批改完成！正确率 {{ submitResult.correct_rate }}%
              </div>
              <div class="text-sm text-gray-500">
                答对 {{ submitResult.correct_count }} / {{ submitResult.total }} 题
              </div>
            </div>
          </div>
        </div>

        <!-- ===== V2.3：做题轨迹 ===== -->
        <div v-if="submitResult && trajectoryNodes.length" class="exam-card ep-trajectory">
          <div class="exam-card-title">🛤️ 做题轨迹</div>
          <div class="trajectory-row">
            <template v-for="(node, i) in trajectoryNodes" :key="node.question_id">
              <div
                class="trajectory-node"
                :class="node.is_correct ? 'tn-correct' : 'tn-wrong'"
                @click="openTrajectory(node)"
              >
                <span class="tn-icon">{{ node.is_correct ? '✓' : '✗' }}</span>
                <span class="tn-num">{{ node.index }}</span>
              </div>
              <div
                v-if="i < trajectoryNodes.length - 1"
                class="trajectory-line"
                :class="node.is_correct ? 'tl-correct' : 'tl-wrong'"
              ></div>
            </template>
          </div>
          <div class="trajectory-legend">
            <span class="legend-item"><i class="legend-dot ld-correct"></i>答对</span>
            <span class="legend-item"><i class="legend-dot ld-wrong"></i>答错</span>
            <span class="trajectory-tip">点击节点查看题目详情</span>
          </div>
        </div>

        <!-- ===== V2.3：错题知识点推荐 ===== -->
        <div v-if="submitResult" class="exam-card ep-recommend">
          <div class="exam-card-title">💡 建议复习</div>
          <template v-if="recommendKps.length">
            <div class="recommend-tags">
              <span
                v-for="rk in recommendKps"
                :key="rk.node_id"
                class="recommend-tag"
                @click="goGraphByNode(rk.node_id)"
              >
                {{ rk.name }} 🔗
              </span>
            </div>
            <div class="recommend-tip">点击知识点可跳转到知识图谱定位复习</div>
          </template>
          <div v-else class="recommend-empty">全部答对，无需复习 🎉</div>
        </div>

        <!-- ===== V2.3：知识点掌握度实时更新 ===== -->
        <div v-if="masteries.length" class="exam-card ep-mastery">
          <div class="exam-card-title">📈 知识点掌握度已更新</div>
          <div class="mastery-grid">
            <div v-for="ch in masteries" :key="ch.chapter_id" class="mastery-item">
              <div class="mastery-name">{{ ch.title }}</div>
              <div class="mastery-rate-row">
                <Transition name="pop" mode="out-in">
                  <span
                    :key="ch.correct_rate"
                    class="mastery-rate"
                    :style="{ color: ringColor(ch.answered, ch.correct_rate) }"
                  >
                    {{ ch.answered > 0 ? ch.correct_rate + '%' : '--' }}
                  </span>
                </Transition>
                <span class="mastery-tag" :style="{ backgroundColor: masteryColor(ch.mastery) }">
                  {{ ch.mastery }}
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- 未开始状态：显示开始做题按钮 -->
        <div v-if="examDetail.status === 'not_started' && !submitResult" class="flex-1 flex-center flex-col gap-4">
          <span class="text-5xl">📝</span>
          <h3 class="text-xl font-bold text-gray-700">{{ examDetail.title }}</h3>
          <p class="text-gray-500">共 {{ examDetail.total_questions }} 题，总分 {{ examDetail.total_score }} 分</p>
          <el-button type="primary" size="large" @click="startExam">
            开始做题 →
          </el-button>
        </div>

        <!-- 已完成 / 进行中状态：显示题目列表 -->
        <div v-else class="flex-1 overflow-auto">
          <!-- 正确率概览 -->
          <div v-if="examDetail.status !== 'not_started'" class="mb-4 p-4 bg-blue-50 rounded-lg border border-blue-100">
            <div class="flex items-center justify-between">
              <div>
                <span class="text-sm text-gray-500">总正确率</span>
                <span class="text-2xl font-bold ml-2" :class="examDetail.correct_rate >= 60 ? 'text-green-600' : 'text-red-500'">
                  {{ examDetail.correct_rate }}%
                </span>
              </div>
              <div class="text-sm text-gray-500">
                答对 {{ examDetail.correct_count }} / {{ examDetail.total_questions }} 题
              </div>
            </div>
          </div>

          <!-- 题目列表 -->
          <div class="space-y-3">
            <div
              v-for="(q, idx) in examDetail.questions"
              :key="q.question_id"
              class="p-4 rounded-lg border"
              :class="q.is_correct === false ? 'border-red-200 bg-red-50' : q.is_correct === true ? 'border-green-100 bg-white' : 'border-gray-100 bg-white'"
            >
              <!-- 题目头部 -->
              <div class="flex items-center gap-2 mb-2">
                <span
                  class="w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold"
                  :class="q.is_correct === false ? 'bg-red-500 text-white' : q.is_correct === true ? 'bg-green-500 text-white' : 'bg-gray-200 text-gray-600'"
                >
                  {{ idx + 1 }}
                </span>
                <span class="text-xs px-2 py-0.5 rounded bg-gray-100 text-gray-500">{{ typeLabel(q.type) }}</span>
                <span class="text-xs text-gray-400">{{ q.score }}分</span>
                <span v-if="q.is_correct === false" class="text-xs text-red-500 font-medium">✗ 答错</span>
                <span v-else-if="q.is_correct === true" class="text-xs text-green-500 font-medium">✓ 正确</span>
                <!-- V2.3：题目关联知识点标签 -->
                <span
                  v-for="kp in (q.knowledge_points || []).slice(0, 2)"
                  :key="kp"
                  class="exam-kp-tag"
                  @click.stop="goGraphByNode((q.node_ids || [])[(q.knowledge_points || []).indexOf(kp)] || kp)"
                >
                  {{ kp }} 🔗
                </span>
              </div>

              <!-- 题干 -->
              <div class="text-sm font-medium text-gray-800 mb-3">{{ q.stem }}</div>

              <!-- 已作答：显示学生答案 + 正确答案 + 解析 -->
              <template v-if="q.student_answer !== null && q.student_answer !== undefined">
                <div class="text-sm mb-2">
                  <span class="text-gray-500">你的答案：</span>
                  <span :class="q.is_correct ? 'text-green-700' : 'text-red-700'">{{ q.student_answer || '(未作答)' }}</span>
                </div>
                <div v-if="q.correct_answer" class="text-sm mb-2">
                  <span class="text-gray-500">正确答案：</span>
                  <span class="text-green-700 font-medium">{{ q.correct_answer }}</span>
                </div>
                <div v-if="q.analysis" class="text-sm text-gray-600 mb-2 bg-gray-50 p-2 rounded">
                  <span class="text-gray-400">📖 解析：</span>{{ q.analysis }}
                </div>
                <!-- AI 反馈只在有增量信息时展示（与解析逐字重复的不再重复渲染） -->
                <div
                  v-if="q.ai_feedback && !feedbackDuplicatesAnalysis(q.analysis, q.ai_feedback)"
                  class="text-sm text-blue-600 bg-blue-50 p-2 rounded"
                >
                  💡 {{ q.ai_feedback }}
                </div>
              </template>

              <!-- 未作答：只显示题目 -->
              <template v-else>
                <div class="text-sm text-gray-400 italic">尚未作答</div>
              </template>
            </div>
          </div>

          <!-- 底部重做按钮 -->
          <div class="mt-6 text-center">
            <el-button type="primary" size="large" @click="startRedo">
              🔄 重做这份习题
            </el-button>
          </div>
        </div>
      </template>
    </template>

    <!-- V2.3：做题轨迹详情弹窗 -->
    <el-dialog v-model="showTrajectoryDialog" title="📋 题目详情" width="480px" class="trajectory-dialog">
      <template v-if="trajectoryDetail">
        <div class="traj-dialog">
          <div class="traj-result-tag" :class="trajectoryDetail.is_correct ? 'tag-ok' : 'tag-no'">
            {{ trajectoryDetail.is_correct ? '✓ 答对' : '✗ 答错' }}
          </div>
          <div class="traj-stem">{{ findStem(trajectoryDetail.question_id) }}</div>
          <div class="traj-row">
            <span class="traj-label">正确答案：</span>
            <span class="traj-ans">{{ trajectoryDetail.correct_answer }}</span>
          </div>
          <div v-if="trajectoryDetail.analysis" class="traj-box traj-analysis">
            <span class="traj-box-label">📖 解析</span>{{ trajectoryDetail.analysis }}
          </div>
          <div v-if="trajectoryDetail.suggestion" class="traj-box traj-suggestion">
            <span class="traj-box-label">💡 建议</span>{{ trajectoryDetail.suggestion }}
          </div>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* === 做题页 — 蓝白高级感（#2563EB 系） === */
.exam-page {
  background: #EFF6FF;
  padding: 20px 24px;
  /* 关键：h-full(=100%) + padding 时必须是 border-box，
     否则实际高度=视口+40px，底部操作条/题号跳转被推出屏外约 30px */
  box-sizing: border-box;
  overflow: auto;
}

/* 答题模式顶部信息栏 */
.ep-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 14px 20px;
  margin-bottom: 16px;
}
.ep-topbar-title {
  font-size: 18px;
  font-weight: 700;
  color: #1E293B;
  margin: 0;
}
.ep-topbar-sub {
  font-size: 13px;
  color: #94A3B8;
}

/* ===== 答题模式整体框架 =====
   三段式：顶栏(固定) / 题目区(弹性+内滚) / 底部操作条(固定)。
   关键是 flex 链路上每一层都要 min-height:0，否则任何一段内容偏高都会把
   底部操作条和题号跳转条挤出视口（旧版正是这样被裁掉的）。 */
.ep-frame {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  max-width: 920px;
  margin: 0 auto;
}
.ep-stage {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 2px 2px 12px;
}
.ep-stage > * {
  width: 100%;
}

/* 底部操作条：上一题 / 题号跳转+进度 / 下一题·交卷，一行收纳 */
.ep-navbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: #FFFFFF;
  border-radius: 14px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 10px 16px;
  margin-top: 14px;
}
.ep-dots-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.ep-dots {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
}
.ep-dot {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  cursor: pointer;
  border: 1px solid #DBEAFE;
  background: #F8FAFF;
  color: #64748B;
  transition: all 0.15s;
  user-select: none;
}
.ep-dot:hover {
  border-color: #93C5FD;
  background: #EFF6FF;
}
.ep-dot.answered {
  background: #DCFCE7;
  border-color: #86EFAC;
  color: #15803D;
}
.ep-dot.current {
  background: #2563EB;
  border-color: #2563EB;
  color: #FFFFFF;
  font-weight: 700;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.35);
}
.ep-progress {
  font-size: 12px;
  color: #94A3B8;
  white-space: nowrap;
}

/* 题目切换过渡动画 */
.qslide-enter-active,
.qslide-leave-active {
  transition: all 0.25s ease;
}
.qslide-enter-from {
  opacity: 0;
  transform: translateX(28px);
}
.qslide-leave-to {
  opacity: 0;
  transform: translateX(-28px);
}

/* ===== V2.3：交卷结果卡片通用 ===== */
.exam-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 18px 22px;
  margin-bottom: 16px;
}
.exam-card-title {
  font-size: 15px;
  font-weight: 700;
  color: #1E293B;
  margin-bottom: 14px;
}

/* 做题轨迹 */
.trajectory-row {
  display: flex;
  align-items: center;
  overflow-x: auto;
  padding: 6px 2px;
}
.trajectory-node {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  position: relative;
  transition: transform 0.2s, box-shadow 0.2s;
}
.trajectory-node:hover {
  transform: scale(1.12);
}
.tn-correct {
  background: #ECFDF5;
  border: 2px solid #10B981;
  color: #10B981;
}
.tn-wrong {
  background: #FEF2F2;
  border: 2px solid #EF4444;
  color: #EF4444;
}
.tn-icon {
  font-size: 15px;
  font-weight: 800;
}
.tn-num {
  position: absolute;
  bottom: -6px;
  right: -6px;
  background: #FFFFFF;
  border: 1px solid #DBEAFE;
  border-radius: 10px;
  font-size: 10px;
  font-weight: 700;
  color: #475569;
  padding: 0 4px;
  line-height: 14px;
}
.trajectory-line {
  width: 36px;
  height: 3px;
  border-radius: 2px;
  flex-shrink: 0;
}
.tl-correct {
  background: #A7F3D0;
}
.tl-wrong {
  background: #FECACA;
}
.trajectory-legend {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-top: 12px;
  font-size: 12px;
  color: #94A3B8;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  display: inline-block;
}
.ld-correct {
  background: #10B981;
}
.ld-wrong {
  background: #EF4444;
}
.trajectory-tip {
  margin-left: auto;
  font-size: 11px;
}

/* 建议复习 */
.recommend-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.recommend-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 6px 14px;
  border-radius: 20px;
  background: #DBEAFE;
  color: #2563EB;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.recommend-tag:hover {
  background: #BFDBFE;
  transform: translateY(-1px);
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.15);
}
.recommend-tip {
  font-size: 11px;
  color: #94A3B8;
  margin-top: 10px;
}
.recommend-empty {
  font-size: 14px;
  color: #10B981;
  font-weight: 600;
  padding: 6px 0;
}

/* 掌握度实时更新 */
.mastery-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 10px;
}
.mastery-item {
  background: #F8FAFF;
  border: 1px solid #DBEAFE;
  border-radius: 12px;
  padding: 10px 14px;
}
.mastery-name {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mastery-rate-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.mastery-rate {
  font-size: 20px;
  font-weight: 800;
  line-height: 1;
}
.mastery-tag {
  padding: 2px 10px;
  border-radius: 20px;
  color: #fff;
  font-size: 11px;
  font-weight: 600;
}

/* 掌握度数字跳动动画 */
.pop-enter-active {
  transition: all 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.pop-enter-from {
  transform: scale(1.5);
  opacity: 0;
}

/* 查看模式下题目标签 */
.exam-kp-tag {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 1px 8px;
  border-radius: 12px;
  background: #DBEAFE;
  color: #2563EB;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}
.exam-kp-tag:hover {
  background: #BFDBFE;
}

/* 轨迹详情弹窗 */
.traj-dialog {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.traj-result-tag {
  align-self: flex-start;
  padding: 3px 12px;
  border-radius: 20px;
  font-size: 13px;
  font-weight: 700;
  color: #fff;
}
.tag-ok {
  background: #10B981;
}
.tag-no {
  background: #EF4444;
}
.traj-stem {
  font-size: 15px;
  font-weight: 600;
  color: #1E293B;
  line-height: 1.6;
}
.traj-row {
  font-size: 13px;
  color: #475569;
}
.traj-ans {
  color: #10B981;
  font-weight: 700;
}
.traj-box {
  font-size: 13px;
  color: #475569;
  background: #F8FAFF;
  border-radius: 10px;
  padding: 10px 12px;
  line-height: 1.6;
}
.traj-box-label {
  font-weight: 700;
  color: #2563EB;
  margin-right: 6px;
}
.traj-suggestion {
  background: #EFF6FF;
}

/* 移动端适配 */
@media (max-width: 640px) {
  .exam-page {
    padding: 12px;
  }
  .ep-navbar {
    flex-wrap: wrap;
  }
  .ep-dots-wrap {
    order: 3;
    width: 100%;
  }
  .mastery-grid {
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  }
  .trajectory-line {
    width: 22px;
  }
}
</style>


