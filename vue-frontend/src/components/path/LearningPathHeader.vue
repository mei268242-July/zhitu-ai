<template>
  <section class="path-hero">
    <header class="hero-header">
      <div class="hero-copy">
        <span class="eyebrow">PERSONAL LEARNING PATH</span>
        <h1>你的个性化学习路径</h1>
        <p>系统会根据掌握情况、知识依赖和可用时间，动态安排最合适的下一步。</p>
      </div>

      <div class="header-actions">
        <span class="evidence-state" :class="confidence >= .6 ? 'good' : 'limited'">
          <i />
          {{ confidence >= .6 ? '学习依据充分' : '依据较少，将先诊断' }}
        </span>
        <button class="secondary-button" type="button" @click="showAdvanced = !showAdvanced">
          {{ showAdvanced ? '收起规划依据' : '查看规划依据' }}
        </button>
      </div>
    </header>

    <div class="planner-bar">
      <label class="goal-field">
        <span>本次学习目标</span>
        <input
          :value="learningGoal"
          placeholder="例如：掌握 TCP 拥塞控制"
          @input="$emit('update:learningGoal', ($event.target as HTMLInputElement).value)"
          @keyup.enter="$emit('generate')"
        />
      </label>

      <label class="time-field">
        <span>可用时间</span>
        <select
          :value="dailyMinutes"
          @change="$emit('update:dailyMinutes', Number(($event.target as HTMLSelectElement).value))"
        >
          <option :value="30">30 分钟</option>
          <option :value="60">60 分钟</option>
          <option :value="90">90 分钟</option>
          <option :value="120">120 分钟</option>
          <option :value="180">180 分钟</option>
        </select>
      </label>

      <button class="primary-button" type="button" :disabled="loading" @click="$emit('generate')">
        <span>{{ loading ? '正在智能规划' : '一键生成学习路径' }}</span>
        <b aria-hidden="true">{{ loading ? '…' : '→' }}</b>
      </button>
    </div>

    <div v-if="showAdvanced" class="advanced-panel">
      <div class="advanced-heading"><div><h2>为什么这样安排</h2><p>系统自动分析学习证据，无需选择策略。</p></div></div>
      <p v-if="modeImpact" class="mode-impact"><b>本次变化</b>{{ modeImpact }}</p>
      <details v-if="algorithmDetails.masteryFormula" class="algorithm-details">
        <summary>查看算法说明</summary>
        <p>{{ algorithmDetails.strategy }}</p>
        <p>{{ algorithmDetails.masteryFormula }}</p>
        <p>{{ algorithmDetails.constraint }}</p>
      </details>
    </div>

    <footer v-if="totalNodes" class="plan-overview">
      <div class="metric">
        <span>路径任务</span>
        <strong>{{ totalNodes }} 项</strong>
      </div>
      <div class="metric">
        <span>预计用时</span>
        <strong>{{ remainingMinutes || 0 }} 分钟</strong>
      </div>
      <span class="overview-note">规划会随学习结果自动更新</span>
      <span v-if="validationPassed" class="validation-badge">✓ 双层校验通过</span>
      <button class="refresh-link" type="button" :disabled="loading" @click="$emit('generate')">
        {{ loading ? '更新中…' : '重新规划' }}
      </button>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{
  courseId: number
  learningGoal: string
  dailyMinutes: number
  loading: boolean
  confidence: number
  totalNodes: number
  remainingMinutes: number
  currentNode: string | null
  weakCount: number
  wrongCount: number
  examCount: number
  summary: string
  modeImpact: string
  profileSummary: {
    knownNodes?: number
    weakNodes?: number
    unknownNodes?: number
    evidenceCoverage?: number
  }
  algorithmDetails: {
    masteryFormula?: string
    targetMastery?: number
    examUrgency?: number
    constraint?: string
    strategy?: string
  }
  validationPassed?: boolean
}>()

defineEmits<{
  'update:learningGoal': [value: string]
  'update:dailyMinutes': [value: number]
  generate: []
}>()

const showAdvanced = ref(false)
</script>

<style scoped>
.path-hero{overflow:hidden;margin-bottom:14px;border:1px solid #e3e6ee;border-radius:15px;background:#fff;box-shadow:0 6px 22px rgba(31,35,70,.05)}
.hero-header{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;padding:16px 20px 11px;background:linear-gradient(135deg,#fff 55%,#EFF6FF)}
.eyebrow{display:block;margin-bottom:5px;color:#2563EB;font-size:9px;font-weight:800;letter-spacing:.14em}.hero-copy h1{margin:0;color:#222638;font-size:21px;font-weight:850;line-height:1.25}.hero-copy p{margin:5px 0 0;color:#747b8f;font-size:11px;line-height:1.5}
.header-actions{display:flex;align-items:center;gap:10px}.evidence-state{display:flex;align-items:center;gap:7px;padding:8px 11px;border-radius:9px;font-size:12px;white-space:nowrap}.evidence-state i{width:7px;height:7px;border-radius:50%}.evidence-state.good{color:#15803d;background:#f0fdf4}.evidence-state.good i{background:#22c55e}.evidence-state.limited{color:#a16207;background:#fefce8}.evidence-state.limited i{background:#eab308}
.secondary-button,.primary-button,.refresh-link,.mode-card{font:inherit;cursor:pointer}.secondary-button{padding:9px 12px;border:1px solid #dfe3f0;border-radius:9px;color:#2563EB;background:#fff;font-size:12px;font-weight:700}.secondary-button:hover{border-color:#93C5FD;background:#F4F9FF}
.planner-bar{display:grid;grid-template-columns:minmax(260px,1fr) 130px auto;align-items:stretch;gap:0;margin:0 20px 11px;border:1px solid #dfe2ef;border-radius:11px;background:#fff;box-shadow:0 3px 12px rgba(43,48,83,.04)}.goal-field,.time-field{padding:9px 12px}.goal-field span,.time-field span{display:block;margin-bottom:3px;color:#8a91a3;font-size:10px;font-weight:700}.goal-field input,.time-field select{width:100%;border:0;outline:0;color:#303447;background:transparent;font-size:13px}.goal-field input::placeholder{color:#b0b5c1}.time-field{border-left:1px solid #e7e9f1}.primary-button{display:flex;align-items:center;justify-content:center;gap:10px;margin:5px;padding:0 15px;border:0;border-radius:8px;color:#fff;background:#2563EB;font-size:12px;font-weight:800;box-shadow:0 5px 12px rgba(37,99,235,.18)}.primary-button:hover{background:#1D4ED8}.primary-button:disabled,.refresh-link:disabled{cursor:not-allowed;opacity:.55}.primary-button b{font-size:16px}
.proof-strip{display:grid;grid-template-columns:minmax(250px,1fr) repeat(3,minmax(105px,.34fr));align-items:center;margin:0 26px 14px;padding:10px 13px;border:1px solid #e8e9f3;border-radius:12px;background:#F5F9FF}.proof-strip>div{padding:2px 14px;border-left:1px solid #e5e7ef}.proof-strip .proof-intro{display:flex;align-items:center;gap:10px;padding-left:0;border-left:0}.proof-intro>span{display:grid;place-items:center;width:32px;height:32px;border-radius:9px;color:#fff;background:#2563EB}.proof-intro p,.proof-intro b,.proof-intro small,.proof-strip>div>b,.proof-strip>div>span{display:block;margin:0}.proof-intro b{color:#3a3f52;font-size:12px}.proof-intro small{margin-top:3px;color:#8b91a2;font-size:10px}.proof-strip>div>b{color:#2563EB;font-size:16px}.proof-strip>div>span{margin-top:2px;color:#7c8395;font-size:10px}
.advanced-panel{margin:0 28px 22px;padding:18px;border:1px solid #e5e7f0;border-radius:14px;background:#fafbfe}.advanced-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:13px}.advanced-heading h2{margin:0;color:#34384a;font-size:14px}.advanced-heading p{margin:4px 0 0;color:#8f96a8;font-size:11px}.advanced-heading>span{color:#6f768a;font-size:11px}.mode-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:9px}.mode-card{display:flex;position:relative;align-items:center;gap:9px;padding:12px;border:1px solid #e1e4ed;border-radius:11px;background:#fff;text-align:left;transition:.18s}.mode-card:hover{transform:translateY(-1px);border-color:#BFDBFE}.mode-card.active{border-color:#60A5FA;background:#EEF5FF;box-shadow:inset 0 0 0 1px #BFDBFE}.mode-icon{display:grid;flex:0 0 auto;place-items:center;width:32px;height:32px;border-radius:9px;color:#2563EB;background:#DBEAFE;font-weight:800}.mode-copy{min-width:0}.mode-copy strong,.mode-copy small{display:block}.mode-copy strong{color:#3d4255;font-size:12px}.mode-copy small{overflow:hidden;margin-top:3px;color:#8c93a5;font-size:10px;white-space:nowrap;text-overflow:ellipsis}.mode-card i{position:absolute;top:7px;right:8px;color:#2563EB;font-size:10px}
.exam-context{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:12px;padding-top:12px;border-top:1px solid #e5e7f0}.exam-context label{color:#73798b;font-size:11px;font-weight:700}.exam-context input,.exam-context select{display:block;width:100%;margin-top:6px;padding:8px;border:1px solid #dfe2ec;border-radius:8px;color:#3d4253;background:#fff;font-size:12px}.mode-impact{margin:12px 0 0;padding:9px 10px;border-radius:8px;color:#697087;background:#F0F7FF;font-size:11px}.mode-impact b{margin-right:8px;color:#2563EB}.algorithm-details{margin-top:12px;padding:10px 12px;border:1px solid #e1e4ed;border-radius:9px;color:#73798b;background:#fff;font-size:11px}.algorithm-details summary{cursor:pointer;color:#2563EB;font-weight:700}.algorithm-details p{margin:7px 0 0;line-height:1.5}
.plan-overview{display:flex;align-items:center;gap:14px;padding:9px 20px;border-top:1px solid #eceef4;background:#fafbfc}.metric{padding-right:14px;border-right:1px solid #e1e4eb}.metric span,.metric strong{display:block}.metric span{color:#9299aa;font-size:9px}.metric strong{margin-top:2px;color:#3f4558;font-size:12px}.overview-note{flex:1;color:#8b91a2;font-size:10px}.refresh-link{padding:6px 0;border:0;color:#2563EB;background:transparent;font-size:11px;font-weight:750;white-space:nowrap}
.validation-badge{padding:4px 7px;border-radius:6px;color:#15803d;background:#dcfce7;font-size:10px;font-weight:700;white-space:nowrap}
@media(max-width:1100px){.proof-strip{grid-template-columns:minmax(220px,1fr) repeat(3,minmax(90px,.4fr))}}
@media(max-width:900px){.hero-header{align-items:flex-start;flex-direction:column}.mode-grid{grid-template-columns:1fr 1fr}.plan-summary{display:none}.planner-bar{grid-template-columns:1fr 130px}.primary-button{grid-column:1/-1;min-height:42px}.advanced-heading>span{display:none}.proof-strip{grid-template-columns:1fr 1fr 1fr}.proof-intro{grid-column:1/-1}}
@media(max-width:600px){.hero-header{padding:20px 18px 16px}.hero-copy h1{font-size:21px}.header-actions{width:100%;justify-content:space-between}.planner-bar,.advanced-panel,.proof-strip{margin-left:18px;margin-right:18px}.planner-bar{grid-template-columns:1fr}.time-field{border-top:1px solid #e7e9f1;border-left:0}.mode-grid,.exam-context{grid-template-columns:1fr}.proof-strip{grid-template-columns:1fr 1fr}.proof-intro{grid-column:1/-1}.proof-strip>div{border-left:0}.plan-overview{padding:13px 18px;gap:12px}.metric{padding-right:12px}.current-metric,.plan-overview .plan-summary{display:none}}
</style>
