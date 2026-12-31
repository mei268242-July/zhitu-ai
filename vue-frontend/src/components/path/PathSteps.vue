<template>
  <aside class="coach-panel">
    <div v-if="!selectedNode" class="empty-detail">
      <span>↖</span>
      <strong>选择一个学习步骤</strong>
      <p>查看任务要求、推荐原因和完成标准。</p>
    </div>

    <template v-else>
      <header class="detail-header">
        <div class="header-row">
          <span class="task-badge">{{ taskTypeLabel }}</span>
          <span class="status-badge" :class="statusClass">{{ statusLabel }}</span>
        </div>
        <h2>{{ selectedNode.name }}</h2>
        <p v-if="selectedNode.description">{{ selectedNode.description }}</p>
        <div class="quick-facts">
          <span><b>{{ estimatedTime }}</b> 分钟</span>
          <span><b>{{ masteryPercent }}%</b> 掌握度</span>
        </div>
      </header>

      <nav class="detail-tabs">
        <button :class="{ active: activeTab === 'task' }" @click="activeTab = 'task'">任务说明</button>
        <button :class="{ active: activeTab === 'why' }" @click="activeTab = 'why'">为什么推荐</button>
      </nav>

      <div class="detail-body">
        <template v-if="activeTab === 'task'">
          <section class="focus-card">
            <label>本步骤目标</label>
            <strong>{{ taskGoal }}</strong>
            <p>{{ reasonText || '完成当前任务，为后续知识学习建立稳定基础。' }}</p>
          </section>

          <section v-if="selectedStep?.completionRule" class="section-block">
            <h3>怎样算完成</h3>
            <div class="criteria-list">
              <div><span>练习数量</span><b>至少 {{ selectedStep.completionRule.minQuestions }} 题</b></div>
              <div><span>目标正确率</span><b>≥ {{ Math.round(selectedStep.completionRule.correctRate * 100) }}%</b></div>
              <div><span>提示要求</span><b>{{ selectedStep.completionRule.withoutHint ? '独立完成' : '允许使用提示' }}</b></div>
            </div>
          </section>

          <details v-if="selectedStep?.branch || (selectedStep?.intervention && selectedStep.intervention.level > 0)" class="more-plan-details">
            <summary>查看完成后的安排</summary>
            <section v-if="selectedStep?.branch" class="section-block">
              <div class="branch-flow">
                <div class="branch-card pass">
                  <span>✓ 达标</span>
                  <strong>{{ selectedStep.branch.pass.nextNodeName }}</strong>
                </div>
                <div class="branch-card fail">
                  <span>↻ 未达标</span>
                  <strong>{{ selectedStep.branch.fail.taskName }}</strong>
                  <small>{{ selectedStep.branch.fail.estimatedMinutes }} 分钟后重新评估</small>
                </div>
              </div>
            </section>
            <section v-if="selectedStep?.intervention && selectedStep.intervention.level > 0" class="section-block intervention-card">
              <h3>连续困难干预 · {{ selectedStep.intervention.label }}</h3>
              <span v-for="action in selectedStep.intervention.actions" :key="action">{{ action }}</span>
            </section>
          </details>

          <details class="evidence-details">
            <summary>查看当前学习证据</summary>
            <div class="evidence-grid">
              <div><span>近期正确率</span><b>{{ correctRateText }}</b></div>
              <div><span>关联错题</span><b>{{ selectedStep?.evidence.wrongCount || 0 }} 道</b></div>
              <div><span>考试范围</span><b>{{ selectedStep?.evidence.examScope ? '是' : '否' }}</b></div>
              <div><span>系统置信度</span><b>{{ confidencePercent }}%</b></div>
            </div>
          </details>

          <details v-if="nodeInsight.wrongCount" class="more-plan-details error-profile">
            <summary>查看错因画像（{{ nodeInsight.wrongCount }} 次）</summary>
            <div class="tag-list"><span v-for="tag in nodeInsight.causeTags" :key="tag">{{ tag }}</span></div>
            <p>累计 {{ nodeInsight.wrongCount }} 次错误，其中 {{ nodeInsight.repeatedCount }} 道为重复错误。</p>
            <div v-for="item in nodeInsight.examples" :key="item.questionId" class="error-example"><b>{{ item.stem }}</b><small>{{ item.feedback || `该题已错误 ${item.wrongCount} 次，建议重做并查看解析。` }}</small></div>
          </details>
        </template>

        <template v-else>
          <section class="reason-card">
            <span class="score-ring">{{ recommendationScore }}</span>
            <div><label>推荐得分</label><p>{{ reasonText }}</p></div>
          </section>

          <section v-if="breakdown.length" class="section-block">
            <h3>主要影响因素</h3>
            <div class="score-list">
              <div v-for="item in breakdown" :key="item.key">
                <span>{{ item.label }}</span>
                <i><b :class="item.direction" :style="{ width: contributionWidth(item.contribution) }"></b></i>
                <strong :class="item.direction">{{ item.contribution > 0 ? '+' : '' }}{{ item.contribution }}</strong>
              </div>
            </div>
          </section>

          <section v-if="selectedStep?.dependencies?.length" class="section-block">
            <h3>需要的前置知识</h3>
            <div class="tag-list">
              <span v-for="item in selectedStep.dependencies" :key="item.nodeId" :class="{ ok: item.satisfied }">
                {{ item.satisfied ? '✓' : '!' }} {{ item.nodeName }}
              </span>
            </div>
          </section>

          <section v-if="selectedStep?.unlocks?.length" class="section-block">
            <h3>完成后可以解锁</h3>
            <div class="tag-list unlocks">
              <span v-for="item in selectedStep.unlocks" :key="item.nodeId">{{ item.isGoal ? '★' : '◇' }} {{ item.nodeName }}</span>
            </div>
          </section>

          <section v-if="containedConcepts.length" class="section-block">
            <h3>该知识点包含或关联</h3>
            <div class="tag-list concepts">
              <span v-for="item in containedConcepts" :key="item.related_id">{{ item.related_name }}</span>
            </div>
          </section>

          <details class="model-note">
            <summary>推荐分数是怎样计算的？</summary>
            <p>系统综合掌握缺口、目标相关度、前置解锁价值、薄弱程度、复习紧迫度和考试重要性，并扣除时间成本与学习风险。分数只用于安排顺序，不代表你的能力高低。</p>
          </details>
        </template>

        <details class="context-more">
          <summary>更多学习入口</summary>
          <div class="context-actions">
            <button @click="openGraph">知识详情</button>
            <button @click="openWrongBook">关联错题</button>
            <button @click="openQuiz">练习与考试</button>
          </div>
        </details>
      </div>

      <footer class="action-bar">
        <el-button type="primary" class="start-action" @click="handleStartLearning">开始学习</el-button>
        <el-button type="warning" plain @click="openReverseTeaching">AI反向教学</el-button>
        <el-button @click="openAI">向AI提问</el-button>
        <el-button :type="isMastered ? 'success' : 'default'" :loading="marking" :disabled="isMastered" @click="handleMarkMastered">
          {{ isMastered ? '已掌握' : '标记已掌握' }}
        </el-button>
      </footer>
    </template>
  </aside>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useGraphStore } from '@/stores/graph'
import { studentApi } from '@/api/student'
import type { LearningPathStep, NodeDetail } from '@/types/api'

const props = defineProps<{
  courseId: number
  nodeId: string | null
  reasons: Record<string, string>
  estimatedMinutes: Record<string, number>
  steps: LearningPathStep[]
}>()
const emit = defineEmits<{ 'mark-updated': [nodeId: string]; 'start-task': [nodeId: string] }>()

const router = useRouter()
const authStore = useAuthStore()
const graphStore = useGraphStore()
const nodeDetail = ref<NodeDetail | null>(null)
const marking = ref(false)
const activeTab = ref<'task' | 'why'>('task')
const nodeInsight = ref<{ wrongCount: number; repeatedCount: number; causeTags: string[]; examples: Array<{ questionId: number; stem: string; wrongCount: number; feedback?: string }> }>({ wrongCount: 0, repeatedCount: 0, causeTags: [], examples: [] })

const graphNode = computed(() => props.nodeId ? graphStore.nodes.find(node => node.id === props.nodeId) : null)
const selectedStep = computed(() => props.steps.find(step => step.nodeId === props.nodeId))
const selectedNode = computed(() => {
  if (!props.nodeId) return null
  return {
    name: nodeDetail.value?.name || graphNode.value?.label || selectedStep.value?.nodeName || props.nodeId,
    description: nodeDetail.value?.description || graphNode.value?.description || '',
  }
})
const isMastered = computed(() => graphNode.value?.mastery === 'mastered')
const masteryPercent = computed(() => Math.round((selectedStep.value?.evidence.mastery || 0) * 100))
const confidencePercent = computed(() => Math.round((selectedStep.value?.evidence.confidence || 0) * 100))
const recommendationScore = computed(() => selectedStep.value?.recommendationScore ?? Math.round((selectedStep.value?.score || 0) * 100))
const breakdown = computed(() => (selectedStep.value?.scoreBreakdown || []).slice(0, 7))
const isInProgress = computed(() => ['aware', 'basic', 'proficient', 'learning'].includes(graphNode.value?.mastery || ''))
const statusLabel = computed(() => isMastered.value ? '已掌握' : isInProgress.value ? '学习中' : '待学习')
const statusClass = computed(() => isMastered.value ? 'done' : isInProgress.value ? 'learning' : 'pending')
const taskTypeLabel = computed(() => ({ diagnostic: '快速诊断', review: '巩固复习', deliberate_practice: '专项练习', concept_learning: '概念学习', remediation: '错题补救', remediation_concept: '概念补救', remediation_practice: '相似题练习', remediation_reverse: '反向教学', remediation_retest: '复测巩固' })[selectedStep.value?.taskType || 'concept_learning'])
const taskGoal = computed(() => ({ diagnostic: '先确认真实掌握水平，再决定是否需要完整学习', review: '唤醒已有记忆并恢复稳定掌握', deliberate_practice: '集中解决易错点，形成稳定解题能力', concept_learning: '理解核心概念，并建立与前置知识的联系', remediation: '针对错题补齐概念与变式练习，复测通过后继续原路径', remediation_concept: '先纠正理解偏差、理顺概念，再回到原有路径', remediation_practice: '用同构题与变式题稳住解题方法', remediation_reverse: '把知识点讲给 AI 听，暴露并补上理解漏洞', remediation_retest: '在遗忘临界点做一次复测巩固，确认记忆已恢复' })[selectedStep.value?.taskType || 'concept_learning'])
const reasonText = computed(() => selectedStep.value?.reason || (props.nodeId ? props.reasons[props.nodeId] : '') || '')
const estimatedTime = computed(() => selectedStep.value?.estimatedMinutes || (props.nodeId ? props.estimatedMinutes[props.nodeId] : 0) || 0)
const correctRateText = computed(() => selectedStep.value?.evidence.correctRate == null ? '暂无数据' : `${Math.round(selectedStep.value.evidence.correctRate * 100)}%`)
const containedConcepts = computed(() => (nodeDetail.value?.relations || []).filter(item =>
  ['CONTAINS', 'RELATED', 'APPLICATION'].includes(item.relation),
))

function contributionWidth(value: number) { return `${Math.max(5, Math.min(100, Math.abs(value) * 4))}%` }

watch(() => props.nodeId, async newId => {
  activeTab.value = 'task'
  if (!newId || !props.courseId) { nodeDetail.value = null; return }
  try {
    const [detail, insight] = await Promise.all([
      studentApi.getNodeDetail(props.courseId, newId),
      authStore.userId ? studentApi.getPathNodeInsight(authStore.userId, props.courseId, newId) : Promise.resolve({ data: { wrongCount: 0, repeatedCount: 0, causeTags: [], examples: [] } }),
    ])
    nodeDetail.value = detail.data
    nodeInsight.value = insight.data
  } catch {
    nodeDetail.value = null
    nodeInsight.value = { wrongCount: 0, repeatedCount: 0, causeTags: [], examples: [] }
  }
}, { immediate: true })

function handleStartLearning() {
  if (props.nodeId) emit('start-task', props.nodeId)
}

function openAI() {
  if (!selectedNode.value) return
  router.push({ name: 'StudentChat', params: { id: props.courseId }, query: { topic_tag: selectedNode.value.name } })
}

function openReverseTeaching() {
  if (!props.nodeId || !selectedNode.value) return
  sessionStorage.setItem(`reverse-teaching-context:${props.courseId}`, JSON.stringify({ nodeId: props.nodeId, nodeName: selectedNode.value.name }))
  router.push({
    name: 'ReverseTeaching', params: { id: props.courseId },
    query: { node_id: props.nodeId, node_name: selectedNode.value.name, from_path: '1' },
  })
}

function openGraph() {
  router.push({ name: 'StudentGraph', params: { id: props.courseId }, query: { node_id: props.nodeId || undefined } })
}

function openWrongBook() {
  router.push({ name: 'WrongBook', params: { id: props.courseId }, query: { node_id: props.nodeId || undefined } })
}

function openQuiz() {
  router.push({ name: 'Quiz', params: { id: props.courseId }, query: { topic: selectedNode.value?.name || undefined } })
}

async function handleMarkMastered() {
  if (!props.nodeId || !authStore.userId || isMastered.value) return
  marking.value = true
  const rollback = graphStore.updateNodeMarking(props.nodeId, 'mastered', graphNode.value?.exam ?? null)
  try {
    await studentApi.markKnowledge(authStore.userId, props.courseId, props.nodeId, 'mastered', graphNode.value?.exam ?? false)
    ElMessage.success('已标记为掌握，正在更新后续路径')
    emit('mark-updated', props.nodeId)
  } catch {
    if (rollback) rollback()
    ElMessage.error('标记失败，请重试')
  } finally { marking.value = false }
}
</script>

<style scoped>
.coach-panel{position:sticky;top:16px;display:flex;min-height:620px;max-height:calc(100vh - 32px);flex-direction:column;overflow:hidden;border:1px solid #e6e9f2;border-radius:20px;background:#fff;box-shadow:0 12px 38px rgba(37,42,76,.07)}.empty-detail{display:flex;flex:1;flex-direction:column;align-items:center;justify-content:center;color:#969cad;text-align:center}.empty-detail>span{display:grid;place-items:center;width:48px;height:48px;border-radius:15px;color:#2563EB;background:#EFF6FF;font-size:23px}.empty-detail strong{margin-top:13px;color:#44495c;font-size:13px}.empty-detail p{margin-top:5px;font-size:9px}.detail-header{padding:21px 21px 17px;background:linear-gradient(145deg,#F5F9FF,#EEF5FF)}.header-row{display:flex;align-items:center;justify-content:space-between}.task-badge,.status-badge{padding:4px 8px;border-radius:99px;font-size:8px;font-weight:750}.task-badge{color:#1D4ED8;background:#DBEAFE}.status-badge.done{color:#15803d;background:#dcfce7}.status-badge.learning{color:#1D4ED8;background:#DBEAFE}.status-badge.pending{color:#64748b;background:#f1f5f9}.detail-header h2{margin:10px 0 0;color:#292d40;font-size:18px;font-weight:800;line-height:1.35}.detail-header>p{display:-webkit-box;overflow:hidden;margin:6px 0 0;color:#7d8497;font-size:10px;line-height:1.5;-webkit-box-orient:vertical;-webkit-line-clamp:2}.quick-facts{display:flex;gap:6px;margin-top:13px}.quick-facts span{flex:1;padding:7px 5px;border:1px solid #e6e8f1;border-radius:8px;color:#969cad;background:#fff;text-align:center;font-size:8px}.quick-facts b{display:block;margin-bottom:2px;color:#2563EB;font-size:11px}.detail-tabs{display:grid;grid-template-columns:1fr 1fr;padding:0 16px;border-bottom:1px solid #eceef4}.detail-tabs button{padding:12px 4px 10px;border:0;border-bottom:2px solid transparent;color:#9197a8;background:transparent;font-size:10px;font-weight:700;cursor:pointer}.detail-tabs button.active{border-bottom-color:#2563EB;color:#2563EB}.detail-body{flex:1;overflow-y:auto;padding:15px 17px}.focus-card{padding:13px;border:1px solid #DBEAFE;border-radius:12px;background:#F4F9FF}.focus-card label,.reason-card label{color:#2563EB;font-size:8px;font-weight:800}.focus-card strong{display:block;margin-top:5px;color:#35394e;font-size:11px;line-height:1.45}.focus-card p{margin:6px 0 0;color:#81879a;font-size:9px;line-height:1.55}.section-block{margin-top:16px}.section-block h3{margin:0 0 8px;color:#454a5e;font-size:10px}.criteria-list{display:grid;gap:6px}.criteria-list>div{display:flex;justify-content:space-between;padding:8px 9px;border-radius:8px;color:#8b91a2;background:#f7f8fa;font-size:9px}.criteria-list b{color:#4a5064}.branch-flow{display:grid;gap:6px}.branch-card{display:flex;flex-direction:column;padding:9px 10px;border-radius:9px}.branch-card.pass{border:1px solid #bbf7d0;background:#f0fdf4}.branch-card.fail{border:1px solid #fed7aa;background:#fff7ed}.branch-card span{font-size:8px;font-weight:800}.branch-card.pass span{color:#15803d}.branch-card.fail span{color:#c2410c}.branch-card strong{margin-top:3px;color:#4c5265;font-size:9px}.branch-card small{margin-top:3px;color:#a17462;font-size:8px}.evidence-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px}.evidence-grid>div{padding:9px;border:1px solid #eceef3;border-radius:9px}.evidence-grid span,.evidence-grid b{display:block}.evidence-grid span{color:#9ba0af;font-size:8px}.evidence-grid b{margin-top:3px;color:#4d5265;font-size:10px}.reason-card{display:flex;align-items:flex-start;gap:11px;padding:12px;border:1px solid #DBEAFE;border-radius:12px;background:#F5F9FF}.score-ring{display:grid;flex:0 0 auto;place-items:center;width:43px;height:43px;border-radius:50%;color:#fff;background:linear-gradient(135deg,#2563EB,#60A5FA);font-size:12px;font-weight:800}.reason-card p{margin:4px 0 0;color:#777e91;font-size:9px;line-height:1.5}.score-list{display:grid;gap:7px}.score-list>div{display:grid;grid-template-columns:57px 1fr 30px;align-items:center;gap:6px;color:#808698;font-size:8px}.score-list i{height:5px;overflow:hidden;border-radius:99px;background:#ebedf3}.score-list i b{display:block;height:100%;border-radius:inherit}.score-list .positive{color:#2563EB}.score-list i .positive{background:#2563EB}.score-list .negative{color:#ea580c}.score-list i .negative{background:#fb923c}.score-list strong{text-align:right}.tag-list{display:flex;flex-wrap:wrap;gap:5px}.tag-list span{padding:5px 7px;border-radius:7px;color:#b45309;background:#fef3c7;font-size:8px}.tag-list span.ok{color:#15803d;background:#dcfce7}.tag-list.unlocks span{color:#1D4ED8;background:#DBEAFE}.model-note{margin-top:16px;padding:10px;border-radius:9px;background:#f7f8fa;color:#777e91;font-size:8px}.model-note summary{color:#596075;font-weight:700;cursor:pointer}.model-note p{margin:7px 0 0;line-height:1.6}.action-bar{display:flex;gap:7px;padding:13px 16px;border-top:1px solid #eceef4;background:#fff}.start-action{flex:1}.action-bar :deep(.el-button){font-size:10px}
.context-actions{display:grid;grid-template-columns:repeat(3,1fr);gap:5px;margin-top:8px}.context-actions button{padding:6px 3px;border:1px solid #e2e4f0;border-radius:7px;color:#5d6479;background:#fff;font-size:8px;cursor:pointer}.context-actions button:hover{border-color:#93C5FD;color:#2563EB;background:#F4F9FF}.tag-list.concepts span{color:#0369a1;background:#e0f2fe}
.error-profile>p{margin:7px 0;color:#8a6f61;font-size:8px}.error-example{margin-top:6px;padding:7px 8px;border:1px solid #fee2d5;border-radius:8px;background:#fffaf7}.error-example b,.error-example small{display:block}.error-example b{overflow:hidden;color:#555b6e;font-size:8px;white-space:nowrap;text-overflow:ellipsis}.error-example small{margin-top:3px;color:#9a7665;font-size:7px;line-height:1.4}
.intervention-card{padding:10px;border:1px solid #fed7aa;border-radius:9px;background:#fff7ed}.intervention-card span{display:inline-block;margin:4px 4px 0 0;padding:4px 6px;border-radius:6px;color:#9a3412;background:#ffedd5;font-size:8px}
/* Keep the evidence useful without making the detail panel feel like fine print. */
.coach-panel{min-height:600px;border-color:#e3e6ee;border-radius:16px;box-shadow:0 8px 26px rgba(37,42,76,.06)}.detail-header{padding:20px 20px 16px;background:linear-gradient(145deg,#fff,#F0F7FF)}.detail-body{padding:16px 18px;scrollbar-width:thin;scrollbar-color:#d8dbea transparent}.evidence-details{margin-top:16px;padding:10px 11px;border:1px solid #e8eaf1;border-radius:10px;background:#fafbfc}.evidence-details summary{cursor:pointer;color:#596075;font-size:11px;font-weight:700}.evidence-details .evidence-grid{margin-top:9px}
.empty-detail strong{font-size:14px}.empty-detail p{font-size:11px}.task-badge,.status-badge{padding:5px 9px;font-size:10px}.detail-header h2{font-size:19px}.detail-header>p{color:#6f7689;font-size:12px}.quick-facts span{padding:8px 6px;color:#7f8698;font-size:10px}.quick-facts b{font-size:13px}.context-actions button{padding:7px 4px;font-size:10px}.detail-tabs button{padding:13px 4px 11px;font-size:12px}.focus-card label,.reason-card label{font-size:10px}.focus-card strong{font-size:13px}.focus-card p{font-size:11px}.section-block h3{font-size:12px}.criteria-list>div{padding:9px 10px;font-size:11px}.branch-card span{font-size:10px}.branch-card strong{font-size:11px}.branch-card small{font-size:10px}.evidence-grid span{font-size:10px}.evidence-grid b{font-size:12px}.reason-card p{font-size:11px}.score-list>div{grid-template-columns:68px 1fr 34px;font-size:10px}.tag-list span{font-size:10px}.model-note{font-size:10px}.error-profile>p{font-size:10px}.error-example b{font-size:10px}.error-example small{font-size:9px}.intervention-card span{font-size:10px}.action-bar :deep(.el-button){font-size:11px}
/* 二级详情保持紧凑，并用始终可见的滚动条提示下方仍有内容。 */
.coach-panel{top:12px;min-height:min(540px,calc(100vh - 96px));max-height:calc(100vh - 96px);border-radius:14px;box-shadow:0 6px 20px rgba(37,42,76,.05)}
.detail-header{padding:14px 16px 11px}.detail-header h2{margin-top:7px;font-size:17px}.detail-header>p{margin-top:4px;font-size:10px;-webkit-line-clamp:1}.quick-facts{display:grid;grid-template-columns:1fr 1fr;margin-top:8px}.quick-facts span{padding:6px 5px;font-size:9px}.quick-facts b{display:inline;margin-right:2px;font-size:11px}
.detail-tabs{padding:0 13px}.detail-tabs button{padding:9px 4px 8px;font-size:11px}.detail-body{overflow-y:scroll;padding:12px 13px;scrollbar-gutter:stable;scrollbar-width:auto;scrollbar-color:#b9bfce #f3f4f7}.detail-body::-webkit-scrollbar{width:9px}.detail-body::-webkit-scrollbar-track{background:#f3f4f7}.detail-body::-webkit-scrollbar-thumb{border:2px solid #f3f4f7;border-radius:99px;background:#b9bfce}
.focus-card{padding:11px}.section-block{margin-top:12px}.criteria-list{gap:5px}.criteria-list>div{padding:7px 8px;font-size:10px}.more-plan-details,.context-more{margin-top:12px;padding:9px 10px;border:1px solid #e5e7ef;border-radius:9px;color:#72798c;background:#fafbfc;font-size:10px}.more-plan-details summary,.context-more summary{cursor:pointer;color:#596075;font-weight:700}.more-plan-details .section-block{margin-top:9px}.context-more .context-actions{margin-top:8px}.action-bar{padding:10px 12px}
@media(max-width:1023px){.coach-panel{position:static;max-height:none}.detail-body{max-height:480px}}
</style>
