<template>
  <div class="task-page">
    <header class="task-header">
      <button @click="backToPath">← 返回学习路径</button>
      <div><span>PATH TASK</span><h1>{{ nodeName }}</h1><p>{{ taskTypeLabel }} · 完成后系统将自动调整后续路径</p></div>
      <div class="task-progress"><strong>{{ answeredCount }}/{{ taskQuestions.length }}</strong><span>已完成</span></div>
    </header>

    <div v-if="loading" class="task-state"><el-icon class="is-loading" :size="30"><Loading /></el-icon><p>正在准备当前知识点的练习…</p></div>
    <div v-else-if="questions.length === 0" class="task-state"><strong>当前知识点暂无可用题目</strong><p>请先让教师生成或关联题目。</p><el-button @click="backToPath">返回路径</el-button></div>

    <template v-else>
      <div class="target-strip">
        <span>完成标准</span><strong>至少 {{ requiredCount }} 题 · 正确率达到 {{ targetRate }}%</strong>
        <i :style="{ width: `${Math.min(100, answeredCount / requiredCount * 100)}%` }"></i>
      </div>

      <main class="question-layout">
        <section class="question-card">
          <div class="question-meta"><span>第 {{ currentIndex + 1 }} 题 / {{ taskQuestions.length }}</span><b>{{ difficultyLabel(currentQuestion?.difficulty) }}</b></div>
          <h2>{{ currentQuestion?.stem }}</h2>
          <div v-if="currentQuestion?.type === 'choice'" class="option-list">
            <button v-for="(option, index) in currentQuestion.options || []" :key="index" :class="{ selected: answers[currentQuestion.id] === option }" :disabled="!!results[currentQuestion.id]" @click="answers[currentQuestion.id] = option">
              <span>{{ String.fromCharCode(65 + index) }}</span>{{ option.replace(/^[A-Z][.、．)）:\s]+/i, '') }}
            </button>
          </div>
          <div v-else-if="currentQuestion?.type === 'true_false'" class="option-list horizontal">
            <button v-for="option in ['正确', '错误']" :key="option" :class="{ selected: answers[currentQuestion.id] === option }" :disabled="!!results[currentQuestion.id]" @click="answers[currentQuestion.id] = option">{{ option }}</button>
          </div>
          <el-input v-else v-model="answers[currentQuestion!.id]" type="textarea" :rows="4" :disabled="!!results[currentQuestion!.id]" placeholder="输入你的答案…" />

          <div v-if="currentResult" class="answer-feedback" :class="currentResult.is_correct ? 'correct' : 'wrong'">
            <strong>{{ currentResult.is_correct ? '回答正确' : '还需要巩固' }}</strong><p>{{ currentResult.feedback }}</p><small v-if="currentResult.suggestion">建议：{{ currentResult.suggestion }}</small>
          </div>

          <footer>
            <el-button :disabled="currentIndex === 0" @click="currentIndex--">上一题</el-button>
            <el-button v-if="!currentResult" type="primary" :loading="submitting" :disabled="!answers[currentQuestion!.id]" @click="submitCurrent">提交答案</el-button>
            <el-button v-else-if="currentIndex < taskQuestions.length - 1" type="primary" @click="currentIndex++">下一题</el-button>
            <el-button v-else type="success" :disabled="answeredCount < requiredCount" @click="finishTask">完成并重新规划</el-button>
          </footer>
        </section>

        <aside class="question-nav">
          <h3>任务进度</h3>
          <div class="nav-grid"><button v-for="(_, index) in taskQuestions" :key="index" :class="{ active: currentIndex === index, done: !!results[taskQuestions[index].id], correct: results[taskQuestions[index].id]?.is_correct }" @click="currentIndex = index">{{ index + 1 }}</button></div>
          <div class="live-result"><span>当前正确</span><strong>{{ correctCount }} / {{ answeredCount }}</strong><p>当前正确率 {{ liveCorrectRate }}%</p></div>
        </aside>
      </main>
    </template>

    <el-dialog v-model="resultVisible" width="430px" :close-on-click-modal="false" :show-close="false">
      <div class="result-dialog" :class="taskOutcome?.passed ? 'passed' : 'remediate'">
        <span>{{ taskOutcome?.passed ? '✓' : '↻' }}</span><h2>{{ taskOutcome?.passed ? '任务达标' : '进入补救学习' }}</h2><p>{{ taskOutcome?.message }}</p>
        <div><b>本次正确率 {{ Math.round((taskOutcome?.correctRate || 0) * 100) }}%</b><small v-if="taskOutcome?.masteryStage === 'provisional'">当前为初步掌握，后续还会通过间隔复习验证</small><small v-if="taskOutcome?.masteryStage === 'stable'">已通过多次学习证据验证为稳定掌握</small><small v-if="taskOutcome?.interventionLevel">干预等级 {{ taskOutcome.interventionLevel }}：系统已调整补救方式</small></div>
        <section v-if="taskOutcome?.pathChanges.before?.length || taskOutcome?.pathChanges.after?.length" class="path-diff">
          <p>{{ taskOutcome.pathChanges.reason }}</p>
          <label>调整前</label><div><span v-for="item in taskOutcome.pathChanges.before" :key="`before-${item.nodeId}`">{{ item.nodeName }}</span></div>
          <label>调整后</label><div class="after"><span v-for="item in taskOutcome.pathChanges.after" :key="`after-${item.nodeId}`">{{ item.nodeName }}</span></div>
        </section>
        <el-button type="primary" @click="backToPath">查看更新后的路径</el-button>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { quizApi } from '@/api/quiz'
import { studentApi } from '@/api/student'
import { useAuthStore } from '@/stores/auth'
import type { GradeResult, Question } from '@/types/quiz'
import type { LearningTaskCompleteResponse } from '@/types/api'

const route = useRoute(), router = useRouter(), authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))
const nodeId = computed(() => String(route.query.node_id || ''))
const nodeName = computed(() => String(route.query.node_name || '学习任务'))
const taskType = computed(() => String(route.query.task_type || 'diagnostic'))
const requiredCount = computed(() => Math.max(3, Number(route.query.min_questions || 3)))
const targetRate = computed(() => Math.round(Number(route.query.correct_rate || .8) * 100))
const loading = ref(true), submitting = ref(false), currentIndex = ref(0), resultVisible = ref(false)
const questions = ref<Array<Omit<Question, 'answer'> & { answer?: string }>>([]), answers = reactive<Record<number, string>>({}), results = reactive<Record<number, GradeResult>>({})
const taskOutcome = ref<LearningTaskCompleteResponse | null>(null)
const questionSource = ref('question_bank')
const startedAt = Date.now()
const taskQuestions = computed(() => questions.value.slice(0, Math.max(requiredCount.value, 5)))
const currentQuestion = computed(() => taskQuestions.value[currentIndex.value])
const currentResult = computed(() => currentQuestion.value ? results[currentQuestion.value.id] : undefined)
const answeredCount = computed(() => Object.keys(results).length)
const correctCount = computed(() => Object.values(results).filter(result => result.is_correct).length)
const liveCorrectRate = computed(() => answeredCount.value ? Math.round(correctCount.value / answeredCount.value * 100) : 0)
const taskTypeLabel = computed(() => ({ diagnostic: '快速诊断', review: '复习检测', deliberate_practice: '专项练习', concept_learning: '概念学习' }[taskType.value] || '学习任务'))

onMounted(async () => {
  try {
    const res = await studentApi.ensurePathTaskQuestions({ courseId: courseId.value, nodeId: nodeId.value, nodeName: nodeName.value, taskType: taskType.value, count: Math.max(requiredCount.value, 5) })
    questions.value = res.data?.items || []
    questionSource.value = res.data?.source || 'question_bank'
    if (questionSource.value === 'aigc') ElMessage.success('已根据当前知识点生成针对性练习')
    if (questionSource.value === 'fallback') ElMessage.info('已为你准备基础自测题，可正常完成本步骤')
  }
  catch { ElMessage.error('题目加载失败') } finally { loading.value = false }
})

async function submitCurrent() {
  const question = currentQuestion.value; if (!question || !answers[question.id]) return
  submitting.value = true
  try { results[question.id] = (await quizApi.submitAnswer({ userId: authStore.userId!, questionId: question.id, studentAnswer: answers[question.id], courseId: courseId.value })).data }
  catch { ElMessage.error('答案提交失败') } finally { submitting.value = false }
}

async function finishTask() {
  try {
    const res = await studentApi.completeLearningTask({ userId: authStore.userId!, courseId: courseId.value, nodeId: nodeId.value, taskType: taskType.value, totalQuestions: answeredCount.value, correctCount: correctCount.value, actualMinutes: Math.max(1, Math.round((Date.now() - startedAt) / 60000)), pathId: String(route.query.path_id || ''), mode: String(route.query.mode || 'normal'), learningGoal: String(route.query.goal || '学习课程内容'), dailyMinutes: Number(route.query.minutes || 120), currentPath: String(route.query.current_path || '').split(',').filter(Boolean), examDate: String(route.query.exam_date || ''), targetScore: Number(route.query.target_score || 0), planDays: Number(route.query.plan_days || 1) })
    taskOutcome.value = res.data
    sessionStorage.setItem(`learning-path-replanned:${courseId.value}`, JSON.stringify(res.data.replanned))
    resultVisible.value = true
  } catch { ElMessage.error('任务结果回传失败，请稍后重试') }
}
function backToPath() { router.push({ name: 'StudentPath', params: { id: courseId.value }, query: { replanned: taskOutcome.value ? '1' : undefined } }) }
function difficultyLabel(value?: string) { return ({ easy: '基础', medium: '中等', hard: '挑战' } as Record<string,string>)[value || 'medium'] || '中等' }
</script>

<style scoped>
.task-page{min-height:100%;padding:22px;background:#f6f7fb}.task-header{display:flex;align-items:center;justify-content:space-between;max-width:1050px;margin:0 auto 18px;padding:18px 21px;border:1px solid #e4e7f0;border-radius:17px;background:#fff}.task-header>button{border:0;color:#2563EB;background:transparent;font-size:11px;cursor:pointer}.task-header>div:nth-child(2){flex:1;margin-left:20px}.task-header div>span{color:#2563EB;font-size:8px;font-weight:800;letter-spacing:.15em}.task-header h1{margin:4px 0 0;color:#282c3f;font-size:19px}.task-header p{margin:4px 0 0;color:#9398a8;font-size:9px}.task-progress{text-align:right}.task-progress strong,.task-progress span{display:block}.task-progress strong{color:#2563EB;font-size:18px}.task-progress span{color:#999eac;font-size:8px}.target-strip{position:relative;overflow:hidden;max-width:1050px;margin:0 auto 14px;padding:11px 15px;border-radius:10px;color:#636a7f;background:#EFF6FF;font-size:9px}.target-strip strong{margin-left:9px;color:#1D4ED8}.target-strip i{position:absolute;bottom:0;left:0;height:3px;background:#2563EB}.question-layout{display:grid;grid-template-columns:minmax(0,1fr) 210px;gap:14px;max-width:1050px;margin:auto}.question-card,.question-nav{border:1px solid #e4e7f0;border-radius:17px;background:#fff;box-shadow:0 9px 28px rgba(42,46,78,.06)}.question-card{padding:24px}.question-meta{display:flex;justify-content:space-between;color:#9298a8;font-size:9px}.question-meta b{padding:3px 7px;border-radius:6px;color:#2563EB;background:#EFF6FF}.question-card h2{margin:17px 0;color:#303448;font-size:16px;line-height:1.55}.option-list{display:grid;gap:8px}.option-list.horizontal{grid-template-columns:1fr 1fr}.option-list button{display:flex;align-items:center;gap:10px;padding:11px 13px;border:1px solid #e4e6ed;border-radius:10px;color:#555c70;background:#fff;text-align:left;font-size:10px;cursor:pointer}.option-list button.selected{border-color:#60A5FA;color:#1D4ED8;background:#F0F7FF}.option-list button span{display:grid;place-items:center;width:23px;height:23px;border-radius:7px;background:#f1f2f6;font-size:9px}.answer-feedback{margin-top:15px;padding:12px;border-radius:10px}.answer-feedback.correct{color:#166534;background:#f0fdf4}.answer-feedback.wrong{color:#9a3412;background:#fff7ed}.answer-feedback strong{font-size:11px}.answer-feedback p,.answer-feedback small{display:block;margin:4px 0 0;font-size:9px;line-height:1.45}.question-card footer{display:flex;justify-content:flex-end;gap:7px;margin-top:20px;padding-top:14px;border-top:1px solid #eff0f4}.question-nav{padding:16px}.question-nav h3{margin:0 0 10px;color:#4b5062;font-size:11px}.nav-grid{display:grid;grid-template-columns:repeat(5,1fr);gap:5px}.nav-grid button{height:28px;border:1px solid #e3e5ec;border-radius:7px;color:#858b9d;background:#fff;font-size:9px;cursor:pointer}.nav-grid button.active{border-color:#2563EB;color:#2563EB}.nav-grid button.done{color:#c2410c;background:#fff7ed}.nav-grid button.done.correct{color:#15803d;background:#f0fdf4}.live-result{margin-top:15px;padding:12px;border-radius:10px;background:#f7f8fa}.live-result span,.live-result strong,.live-result p{display:block}.live-result span{color:#969cab;font-size:8px}.live-result strong{margin-top:3px;color:#444a5e;font-size:17px}.live-result p{margin:3px 0 0;color:#777e90;font-size:8px}.task-state{display:flex;min-height:420px;flex-direction:column;align-items:center;justify-content:center;color:#777e91}.task-state p{font-size:10px}.result-dialog{text-align:center}.result-dialog>span{display:grid;width:50px;height:50px;margin:auto;place-items:center;border-radius:50%;color:#fff;font-size:22px}.result-dialog.passed>span{background:#22c55e}.result-dialog.remediate>span{background:#f97316}.result-dialog h2{margin:12px 0 0;color:#35394b}.result-dialog>p{color:#777e91;font-size:10px}.result-dialog>div{display:flex;flex-direction:column;gap:3px;margin:13px 0;padding:11px;border-radius:9px;background:#f7f8fa;font-size:9px}.result-dialog small{color:#8d93a3}.path-diff{margin:12px 0;padding:10px;border:1px solid #e6e8f1;border-radius:10px;text-align:left}.path-diff>p{margin:0 0 8px;color:#656c80;font-size:8px}.path-diff label{display:block;margin:6px 0 4px;color:#9a9fac;font-size:7px;font-weight:800}.path-diff>div{display:flex;overflow-x:auto;gap:4px}.path-diff>div span{flex:0 0 auto;padding:4px 6px;border-radius:6px;color:#7c8293;background:#f0f1f4;font-size:7px}.path-diff>div.after span{color:#1D4ED8;background:#DBEAFE}@media(max-width:760px){.question-layout{grid-template-columns:1fr}.task-header{align-items:flex-start}.task-progress{display:none}.task-page{padding:12px}}
/* Readable typography for a sustained learning task. */
.task-header,.target-strip,.question-layout{max-width:1250px}
.task-header>button{font-size:13px}.task-header div>span{font-size:10px}.task-header h1{font-size:21px}.task-header p{font-size:11px}.task-progress span{font-size:10px}.target-strip{font-size:11px}.question-meta{font-size:11px}.question-card h2{font-size:18px}.option-list button{padding:13px 14px;font-size:13px}.option-list button span{font-size:11px}.answer-feedback strong{font-size:13px}.answer-feedback p,.answer-feedback small{font-size:11px}.question-nav h3{font-size:13px}.nav-grid button{font-size:11px}.live-result span,.live-result p{font-size:10px}.task-state p{font-size:12px}.result-dialog>p{font-size:12px}.result-dialog>div{font-size:11px}.path-diff>p{font-size:10px}.path-diff label,.path-diff>div span{font-size:9px}
</style>
