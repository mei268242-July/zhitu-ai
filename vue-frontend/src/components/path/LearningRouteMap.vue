<template>
  <section class="learning-plan">
    <div v-if="loading" class="state-panel">
      <span class="spinner"></span>
      <strong>正在为你安排今天的学习任务</strong>
      <p>结合掌握情况、知识依赖和可用时间生成路线…</p>
    </div>

    <div v-else-if="!pathNodes.length" class="state-panel">
      <span class="empty-icon">⌁</span>
      <strong>当前目标已经完成</strong>
      <p>你可以更换学习目标，或选择自由探索模式继续学习。</p>
    </div>

    <template v-else>
      <div v-if="schedule.length > 1" class="day-plan">
        <div v-for="day in schedule" :key="day.day"><span>第 {{ day.day }} 天</span><strong>{{ day.steps.length }}项 · {{ day.estimatedMinutes }}分钟</strong><small>{{ day.steps.map(step => step.nodeName).join(' → ') }}</small></div>
      </div>

      <div class="route-toolbar">
        <div>
          <h3>按顺序完成</h3>
          <p>点击任一步骤，右侧会显示对应任务。</p>
        </div>
        <div class="route-actions"><span>{{ pathNodes.length }} 个步骤 · 约 {{ totalMinutes }} 分钟</span><button type="button" @click="$emit('reset-order')">恢复推荐顺序</button></div>
      </div>

      <div class="step-list">
        <article
          v-for="(nodeId, index) in pathNodes"
          :key="`${nodeId}-${index}`"
          class="step-row"
          :class="{
            selected: selectedNodeId === nodeId,
            current: currentNodeId === nodeId,
            completed: isMastered(nodeId),
          }"
          @click="$emit('select', nodeId)"
        >
          <div class="step-rail">
            <span class="step-dot">{{ isMastered(nodeId) ? '✓' : index + 1 }}</span>
            <i v-if="index < pathNodes.length - 1"></i>
          </div>

          <div class="step-card">
            <div class="step-main">
              <div class="step-title-row">
                <span class="task-icon" :class="taskTone(nodeId)">{{ taskIcon(nodeId) }}</span>
                <div>
                  <h4>{{ nodeLabel(nodeId) }}</h4>
                  <span>{{ taskLabel(nodeId) }}</span>
                </div>
              </div>
              <div class="step-status" :class="statusTone(nodeId)">{{ statusLabel(nodeId) }}</div>
            </div>

            <div class="step-facts">
              <span>◷ {{ timeFor(nodeId) }} 分钟</span>
              <span v-if="stepFor(nodeId)?.evidence.examScope" class="exam">考试重点</span>
              <span v-if="stepFor(nodeId)?.subKnowledge?.length">{{ stepFor(nodeId)?.subKnowledge?.length }} 个小知识点</span>
            </div>
            <div class="step-controls">
              <button type="button" :disabled="index === 0" @click.stop="moveStep(index, -1)">上移</button>
              <button type="button" :disabled="index === pathNodes.length - 1" @click.stop="moveStep(index, 1)">下移</button>
              <button type="button" @click.stop="toggleDetails(nodeId)">{{ expandedNodes.has(nodeId) ? '收起内容' : '查看学习内容' }}</button>
            </div>
            <div v-if="expandedNodes.has(nodeId)" class="knowledge-details">
              <div v-if="stepFor(nodeId)?.subKnowledge?.length" class="sub-knowledge">
                <h5>本步骤包含的小知识点</h5>
                <article v-for="item in stepFor(nodeId)?.subKnowledge" :key="item.nodeId">
                  <span>{{ Math.round(item.mastery * 100) }}%</span><div><b>{{ item.nodeName }}</b><p>{{ item.description }}</p></div>
                </article>
              </div>
              <div class="learning-items">
                <h5>具体学习安排</h5>
                <article v-for="item in stepFor(nodeId)?.learningItems" :key="item.type">
                  <i>{{ item.type === 'concept' ? '1' : item.type === 'example' ? '2' : '3' }}</i><div><b>{{ item.title }} · {{ item.minutes }}分钟</b><p>{{ item.detail }}</p></div>
                </article>
              </div>
            </div>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useGraphStore } from '@/stores/graph'
import type { LearningPathStep } from '@/types/api'

const props = defineProps<{
  pathNodes: string[]
  steps: LearningPathStep[]
  selectedNodeId: string | null
  loading: boolean
  totalMinutes: number
  schedule: Array<{ day: number; estimatedMinutes: number; steps: Array<{ nodeId: string; nodeName: string; taskType: string; estimatedMinutes: number }> }>
}>()

const emit = defineEmits<{ select: [nodeId: string]; start: [nodeId: string]; reorder: [nodeIds: string[]]; 'reset-order': [] }>()

const graphStore = useGraphStore()
const completedCount = computed(() => props.pathNodes.filter(isMastered).length)
const progressPercent = computed(() => Math.round(completedCount.value / Math.max(props.pathNodes.length, 1) * 100))
const currentNodeId = computed(() => props.pathNodes.find(id => !isMastered(id)) || props.pathNodes[0] || null)
const expandedNodes = ref<Set<string>>(new Set())

function toggleDetails(nodeId: string) {
  const next = new Set(expandedNodes.value)
  if (next.has(nodeId)) next.delete(nodeId); else next.add(nodeId)
  expandedNodes.value = next
}

function moveStep(index: number, offset: number) {
  const target = index + offset
  if (target < 0 || target >= props.pathNodes.length) return
  const next = [...props.pathNodes]
  ;[next[index], next[target]] = [next[target], next[index]]
  emit('reorder', next)
}

function graphNode(nodeId: string) { return graphStore.nodes.find(node => node.id === nodeId) }
function stepFor(nodeId: string) { return props.steps.find(step => step.nodeId === nodeId) }
function nodeLabel(nodeId: string) { return graphNode(nodeId)?.label || stepFor(nodeId)?.nodeName || nodeId }
function isMastered(nodeId: string) { return graphNode(nodeId)?.mastery === 'mastered' }
function masteryPercent(nodeId: string) { return Math.round(Math.max(0, Math.min(1, stepFor(nodeId)?.evidence.mastery || 0)) * 100) }
function timeFor(nodeId: string) { return stepFor(nodeId)?.estimatedMinutes || 0 }

function taskLabel(nodeId: string) {
  const labels: Record<LearningPathStep['taskType'], string> = {
    diagnostic: '快速诊断', review: '巩固复习', deliberate_practice: '专项练习', concept_learning: '概念学习',
    // 错题驱动学习闭环：补救任务与链条四个阶段（设计方案 3.8）
    remediation: '错题补救', remediation_concept: '概念补救',
    remediation_practice: '相似题练习', remediation_reverse: '反向教学',
    remediation_retest: '复测巩固',
  }
  return labels[stepFor(nodeId)?.taskType || 'concept_learning']
}

function taskIcon(nodeId: string) {
  const icons: Record<LearningPathStep['taskType'], string> = {
    diagnostic: '?', review: '↻', deliberate_practice: '✦', concept_learning: '▤',
    remediation: '⚑', remediation_concept: '⚑',
    remediation_practice: '⚑', remediation_reverse: '⚑', remediation_retest: '⚑',
  }
  return icons[stepFor(nodeId)?.taskType || 'concept_learning']
}

function taskTone(nodeId: string) { return `task-${stepFor(nodeId)?.taskType || 'concept_learning'}` }
function statusLabel(nodeId: string) {
  if (isMastered(nodeId)) return '已完成'
  if (currentNodeId.value === nodeId) return '进行中'
  if (graphNode(nodeId)?.mastery === 'unfamiliar' || (stepFor(nodeId)?.evidence.wrongCount || 0) > 0) return '需加强'
  return '待学习'
}
function statusTone(nodeId: string) {
  if (isMastered(nodeId)) return 'status-done'
  if (currentNodeId.value === nodeId) return 'status-current'
  if (graphNode(nodeId)?.mastery === 'unfamiliar' || (stepFor(nodeId)?.evidence.wrongCount || 0) > 0) return 'status-weak'
  return 'status-pending'
}
</script>

<style scoped>
.learning-plan{overflow:hidden;min-height:620px;border:1px solid #e6e9f2;border-radius:20px;background:#fff;box-shadow:0 12px 38px rgba(37,42,76,.07)}.day-plan{display:flex;overflow-x:auto;gap:7px;margin:16px 27px 0}.day-plan>div{min-width:145px;padding:9px 10px;border:1px solid #e2e5f1;border-radius:10px;background:#fafbff}.day-plan span,.day-plan strong,.day-plan small{display:block}.day-plan span{color:#2563EB;font-size:8px;font-weight:800}.day-plan strong{margin-top:3px;color:#4d5264;font-size:9px}.day-plan small{overflow:hidden;margin-top:3px;color:#969baa;font-size:7px;white-space:nowrap;text-overflow:ellipsis}
.plan-header{display:flex;align-items:center;justify-content:space-between;padding:25px 27px 19px}.eyebrow{display:block;margin-bottom:5px;color:#2563EB;font-size:9px;font-weight:800;letter-spacing:.17em}.header-copy h2{margin:0;color:#222638;font-size:21px;font-weight:800}.header-copy p{margin:6px 0 0;color:#858ca0;font-size:11px}.progress-copy{text-align:right}.progress-copy strong{display:block;color:#343a55;font-size:23px}.progress-copy span{color:#9aa0b2;font-size:10px}.progress-track{height:5px;margin:0 27px;overflow:hidden;border-radius:99px;background:#edf0f5}.progress-track i{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#2563EB,#60A5FA);transition:width .35s}
.current-task{display:flex;align-items:center;justify-content:space-between;gap:20px;margin:22px 27px;padding:21px 22px;border:1px solid #DBEAFE;border-radius:17px;background:radial-gradient(circle at 90% 10%,rgba(37,99,235,.16),transparent 32%),linear-gradient(135deg,#EEF5FF,#F0F7FF)}.current-main{display:flex;align-items:flex-start;gap:15px;min-width:0}.current-index{display:grid;flex:0 0 auto;place-items:center;width:38px;height:38px;border-radius:12px;color:#fff;background:linear-gradient(135deg,#2563EB,#60A5FA);font-size:15px;font-weight:800;box-shadow:0 8px 18px rgba(37,99,235,.22)}.current-copy{min-width:0}.current-label{display:flex;align-items:center;gap:5px;color:#2563EB;font-size:9px;font-weight:800}.current-label span{width:6px;height:6px;border-radius:50%;background:#2563EB;box-shadow:0 0 0 4px #DBEAFE}.current-copy h3{margin:5px 0 0;color:#272a3e;font-size:18px;font-weight:800}.current-copy p{display:-webkit-box;overflow:hidden;margin:5px 0 0;color:#747b90;font-size:11px;line-height:1.5;-webkit-box-orient:vertical;-webkit-line-clamp:2}.current-meta{display:flex;flex-wrap:wrap;gap:7px;margin-top:10px}.current-meta span{padding:4px 7px;border:1px solid #e1e3f3;border-radius:6px;color:#626a81;background:rgba(255,255,255,.72);font-size:9px}.start-button{flex:0 0 auto;padding:11px 16px;border:0;border-radius:11px;color:#fff;background:#2563EB;font-size:11px;font-weight:700;cursor:pointer;box-shadow:0 8px 18px rgba(37,99,235,.22);transition:.2s}.start-button:hover{transform:translateY(-2px);background:#1D4ED8}.start-button b{margin-left:7px}
.route-toolbar{display:flex;align-items:end;justify-content:space-between;padding:2px 27px 14px}.route-toolbar h3{margin:0;color:#303447;font-size:14px}.route-toolbar p{margin:4px 0 0;color:#9aa0b2;font-size:10px}.route-toolbar>span{color:#697087;font-size:10px}.step-list{padding:0 27px 8px}.step-row{display:grid;grid-template-columns:35px 1fr;cursor:pointer}.step-rail{display:flex;flex-direction:column;align-items:center}.step-dot{z-index:1;display:grid;place-items:center;width:27px;height:27px;border:3px solid #fff;border-radius:50%;color:#7d8498;background:#e8eaf0;font-size:9px;font-weight:800;box-shadow:0 0 0 1px #dfe2ea}.step-rail i{width:2px;min-height:58px;flex:1;background:#e1e4ec}.step-card{margin:0 0 12px 8px;padding:14px 15px 11px;border:1px solid #e8eaf1;border-radius:13px;background:#fff;transition:.18s}.step-card:hover{border-color:#BFDBFE;box-shadow:0 7px 20px rgba(37,99,235,.08)}.selected .step-card{border-color:#93C5FD;background:#F5F9FF;box-shadow:0 8px 22px rgba(37,99,235,.11)}.current .step-dot{color:#fff;background:#2563EB;box-shadow:0 0 0 2px #BFDBFE}.completed .step-dot{color:#fff;background:#22c55e;box-shadow:0 0 0 1px #86efac}.completed .step-rail i{background:#86efac}.step-main{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}.step-title-row{display:flex;align-items:center;gap:9px;min-width:0}.task-icon{display:grid;flex:0 0 auto;place-items:center;width:29px;height:29px;border-radius:8px;font-size:12px;font-weight:800}.task-diagnostic{color:#7c3aed;background:#f3e8ff}.task-review{color:#0369a1;background:#e0f2fe}.task-deliberate_practice{color:#c2410c;background:#ffedd5}.task-concept_learning{color:#4338ca;background:#e0e7ff}.step-title-row h4{overflow:hidden;margin:0;color:#303447;font-size:12px;font-weight:750;white-space:nowrap;text-overflow:ellipsis}.step-title-row>div>span{display:block;margin-top:3px;color:#969cad;font-size:9px}.step-status{flex:0 0 auto;padding:3px 7px;border-radius:99px;font-size:8px;font-weight:700}.status-done{color:#15803d;background:#dcfce7}.status-current{color:#4338ca;background:#e0e7ff}.status-weak{color:#c2410c;background:#ffedd5}.status-pending{color:#64748b;background:#f1f5f9}.step-facts{display:flex;flex-wrap:wrap;gap:11px;margin:11px 0 8px;color:#8a91a3;font-size:9px}.step-facts .exam{color:#b45309}.mini-progress{height:3px;overflow:hidden;border-radius:9px;background:#eef0f5}.mini-progress i{display:block;height:100%;min-width:2px;background:linear-gradient(90deg,#2563EB,#60A5FA)}.selected-tip{display:flex;align-items:center;justify-content:space-between;margin:10px -4px -3px;padding:8px 9px;border-radius:8px;color:#747b90;background:#F0F7FF;font-size:9px}.selected-tip button{border:0;color:#2563EB;background:transparent;font-size:9px;font-weight:800;cursor:pointer}
.route-actions{display:flex;align-items:center;gap:9px;color:#697087;font-size:10px}.route-actions button,.step-controls button{border:0;color:#2563EB;background:transparent;font-size:10px;font-weight:700;cursor:pointer}.step-controls{display:flex;gap:5px;margin-top:7px;padding-top:7px;border-top:1px solid #f0f1f5}.step-controls button{padding:3px 6px;border-radius:5px;background:#F0F7FF}.step-controls button:last-child{margin-left:auto}.step-controls button:disabled{cursor:not-allowed;opacity:.35}.knowledge-details{margin-top:9px;padding:10px;border-radius:9px;background:#f8f9fc}.knowledge-details h5{margin:0 0 7px;color:#4c5265;font-size:11px}.knowledge-details article{display:flex;align-items:flex-start;gap:8px;padding:7px 0;border-top:1px solid #e8eaf0}.knowledge-details article:first-of-type{border-top:0}.knowledge-details article>span,.knowledge-details article>i{display:grid;flex:0 0 auto;place-items:center;min-width:28px;height:22px;border-radius:6px;color:#2563EB;background:#DBEAFE;font-size:9px;font-style:normal}.knowledge-details article b,.knowledge-details article p{display:block;margin:0}.knowledge-details article b{color:#41475a;font-size:11px}.knowledge-details article p{margin-top:3px;color:#838a9c;font-size:10px;line-height:1.45}.learning-items{margin-top:10px}.learning-items article>i{min-width:22px;border-radius:50%;color:#fff;background:#2563EB}
.plan-footer{display:flex;align-items:center;justify-content:center;gap:9px;margin:7px 27px 25px;padding:13px;border:1px dashed #d9dceb;border-radius:12px;background:#fafbfc}.plan-footer>span{display:grid;place-items:center;width:27px;height:27px;border-radius:9px;color:#fff;background:#f59e0b}.plan-footer strong,.plan-footer small{display:block}.plan-footer strong{color:#454a5e;font-size:10px}.plan-footer small{margin-top:2px;color:#a0a5b4;font-size:8px}.state-panel{display:flex;min-height:540px;flex-direction:column;align-items:center;justify-content:center;color:#7b8296}.state-panel strong{margin-top:15px;color:#34384a;font-size:14px}.state-panel p{margin-top:6px;font-size:10px}.spinner{width:46px;height:46px;border:3px solid #DBEAFE;border-top-color:#2563EB;border-radius:50%;animation:spin 1s linear infinite}.empty-icon{display:grid;place-items:center;width:54px;height:54px;border-radius:17px;color:#2563EB;background:#EFF6FF;font-size:30px}@keyframes spin{to{transform:rotate(360deg)}}
/* Readable, action-first hierarchy. The original compact labels were hard to scan. */
  .learning-plan{min-height:0;border-color:#e3e6ee;border-radius:14px;box-shadow:0 6px 20px rgba(37,42,76,.05)}.route-toolbar{padding:15px 18px 10px}.step-list{padding:0 18px 10px}.step-card{border-radius:10px}
.day-plan>div{min-width:165px;padding:11px 12px}.day-plan span{font-size:11px}.day-plan strong{font-size:12px}.day-plan small{font-size:10px}
.eyebrow{font-size:10px}.header-copy p{color:#747b8f;font-size:12px}.progress-copy span{color:#858c9f;font-size:11px}.progress-track{height:6px}
.current-index{width:40px;height:40px;font-size:16px}.current-label{gap:6px;font-size:11px}.current-label span{width:7px;height:7px}.current-copy h3{margin-top:6px;font-size:19px}.current-copy p{margin-top:6px;color:#687085;font-size:12px}.current-meta span{padding:5px 8px;font-size:11px}.start-button{padding:12px 18px;font-size:13px}
  .route-toolbar h3{font-size:14px}.route-toolbar p,.route-toolbar>span{font-size:10px}.step-row{grid-template-columns:31px 1fr}.step-dot{width:25px;height:25px;font-size:10px}.step-rail i{min-height:40px}.step-card{margin:0 0 7px 6px;padding:10px 12px 9px}.task-icon{width:27px;height:27px;font-size:12px}.step-title-row h4{font-size:12px}.step-title-row>div>span{color:#858c9f;font-size:10px}.step-status{padding:3px 7px;font-size:9px}.step-facts{margin:7px 0 0;font-size:10px}.state-panel{min-height:360px}.state-panel strong{font-size:15px}.state-panel p{font-size:12px}
@media(max-width:680px){.plan-header,.current-task,.route-toolbar{align-items:flex-start}.current-task{flex-direction:column}.start-button{width:100%}.step-list{padding:0 16px}.plan-header{padding:22px 18px 18px}.progress-track{margin:0 18px}.current-task{margin:18px;padding:18px}.route-toolbar{padding:0 18px 14px}.plan-footer{margin:7px 18px 22px}.header-copy p,.route-toolbar p{display:none}}
</style>
