<script setup lang="ts">
import { computed } from 'vue'
import type { QuizType } from '@/types/quiz'

const props = defineProps<{
  type: QuizType
  stem: string
  options?: string[] | string
  modelValue?: string
  disabled?: boolean
  showResult?: boolean
  correctAnswer?: string
  // V2.3 新增（可选）：关联知识点 / 掌握度 / 图谱跳转
  knowledgePoints?: string[]
  mastery?: string
  // 作答模式头部信息（可选）：第几题 / 共几题 / 分值 / 难度
  index?: number
  total?: number
  score?: number
  difficulty?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'view-graph': [kp: string]
}>()

// 防御 options 可能是字符串
const safeOptions = computed(() => {
  const o = props.options
  if (!o) return []
  if (Array.isArray(o)) return o
  if (typeof o === 'string') {
    try { const p = JSON.parse(o); if (Array.isArray(p)) return p } catch {}
    return o.split('\n').filter(Boolean)
  }
  return []
})

function onChoiceSelect(opt: string) {
  if (!props.disabled) emit('update:modelValue', opt)
}

function getOptionLetter(idx: number) {
  return String.fromCharCode(65 + idx)
}

function isCorrectChoice(opt: string) {
  return props.showResult && props.correctAnswer && opt.startsWith(props.correctAnswer + '.')
}

function isWrongChoice(opt: string) {
  return props.showResult && props.modelValue === opt && !isCorrectChoice(opt)
}

// 判断题：提交后正确/错误状态
function isTFCorrect(val: string) {
  return props.showResult && props.correctAnswer === val
}
function isTFWrong(val: string) {
  return props.showResult && props.modelValue === val && props.correctAnswer !== val
}

// 掌握度标签颜色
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

// 填空题/简答题：el-input 的 input 事件直接回传字符串值，
// 用计算属性代理 v-model，避免手动取 e.target.value 导致的写入失败
const textValue = computed({
  get: () => props.modelValue ?? '',
  set: (v: string) => emit('update:modelValue', v),
})

// ── 头部元信息（题号 / 题型 / 分值 / 难度）──
const TYPE_LABELS: Record<string, string> = {
  choice: '选择题',
  true_false: '判断题',
  fill_blank: '填空题',
  short_answer: '简答题',
}
const DIFF_LABELS: Record<string, string> = { easy: '简单', medium: '中等', hard: '困难' }
const typeLabel = computed(() => TYPE_LABELS[props.type] || props.type)
const diffLabel = computed(() => DIFF_LABELS[props.difficulty || ''] || '')
const hasMeta = computed(() => Boolean(props.index || props.score || diffLabel.value))
</script>

<template>
  <div class="question-card">
    <!-- 题号 / 题型 / 分值 / 难度（父组件传入 index 时显示） -->
    <div v-if="hasMeta" class="qc-meta">
      <span v-if="index" class="qc-index">
        第 {{ index }} 题<span v-if="total"> / {{ total }}</span>
      </span>
      <span class="qc-chip qc-type">{{ typeLabel }}</span>
      <span v-if="score" class="qc-chip qc-score">{{ score }} 分</span>
      <span v-if="diffLabel" class="qc-chip qc-diff" :class="'diff-' + (difficulty || '')">{{ diffLabel }}</span>
    </div>

    <div class="question-stem">
      {{ stem }}
    </div>

    <!-- 选择题 -->
    <div v-if="type === 'choice'" class="options">
      <div
        v-for="(opt, idx) in safeOptions"
        :key="idx"
        class="option-item"
        :class="[
          disabled ? 'option-disabled' : 'option-hoverable',
          isCorrectChoice(opt)
            ? 'option-correct'
            : isWrongChoice(opt)
            ? 'option-wrong'
            : modelValue === opt
            ? 'option-selected'
            : 'option-default',
        ]"
        @click="onChoiceSelect(opt)"
      >
        <span class="option-radio"
          :class="[
            modelValue === opt ? 'radio-checked' : 'radio-unchecked',
            isCorrectChoice(opt) ? 'radio-correct' : '',
            isWrongChoice(opt) ? 'radio-wrong' : '',
          ]">
          <span v-if="modelValue === opt" class="radio-dot"
            :class="[isCorrectChoice(opt) ? 'dot-correct' : '', isWrongChoice(opt) ? 'dot-wrong' : '']"></span>
        </span>
        <span class="option-letter">{{ getOptionLetter(idx) }}.</span>
        <span class="option-text">{{ opt.replace(/^[A-D][.、]\s*/, '') }}</span>
        <span v-if="isCorrectChoice(opt)" class="option-result-tag tag-correct">✓</span>
        <span v-else-if="isWrongChoice(opt)" class="option-result-tag tag-wrong">✗</span>
      </div>
    </div>

    <!-- 判断题 -->
    <div v-else-if="type === 'true_false'" class="tf-options">
      <div
        class="tf-option"
        :class="[
          isTFCorrect('true') ? 'option-correct'
            : isTFWrong('true') ? 'option-wrong'
            : modelValue === 'true' ? 'option-selected' : 'option-default option-hoverable',
        ]"
        @click="emit('update:modelValue', 'true')"
      >
        <span class="option-radio"
          :class="[
            modelValue === 'true' ? 'radio-checked' : 'radio-unchecked',
            isTFCorrect('true') ? 'radio-correct' : '',
            isTFWrong('true') ? 'radio-wrong' : '',
          ]">
          <span v-if="modelValue === 'true'" class="radio-dot"
            :class="[isTFCorrect('true') ? 'dot-correct' : '', isTFWrong('true') ? 'dot-wrong' : '']"></span>
        </span>
        <span>正确</span>
      </div>
      <div
        class="tf-option"
        :class="[
          isTFCorrect('false') ? 'option-correct'
            : isTFWrong('false') ? 'option-wrong'
            : modelValue === 'false' ? 'option-selected' : 'option-default option-hoverable',
        ]"
        @click="emit('update:modelValue', 'false')"
      >
        <span class="option-radio"
          :class="[
            modelValue === 'false' ? 'radio-checked' : 'radio-unchecked',
            isTFCorrect('false') ? 'radio-correct' : '',
            isTFWrong('false') ? 'radio-wrong' : '',
          ]">
          <span v-if="modelValue === 'false'" class="radio-dot"
            :class="[isTFCorrect('false') ? 'dot-correct' : '', isTFWrong('false') ? 'dot-wrong' : '']"></span>
        </span>
        <span>错误</span>
      </div>
    </div>

    <!-- 填空题 / 简答题 -->
    <div v-else class="answer-input">
      <el-input
        v-if="type === 'fill_blank'"
        v-model="textValue"
        :disabled="disabled"
        placeholder="请输入答案（多个空用「；」分隔）"
        clearable
      />
      <el-input
        v-else
        v-model="textValue"
        :disabled="disabled"
        type="textarea"
        :rows="4"
        placeholder="请输入你的回答..."
      />
    </div>

    <!-- 关联知识点（可选，父组件传入时显示） -->
    <div v-if="knowledgePoints && knowledgePoints.length" class="kp-row">
      <span class="kp-label">📌 关联知识点</span>
      <span
        v-for="kp in knowledgePoints"
        :key="kp"
        class="kp-tag"
        @click="emit('view-graph', kp)"
      >
        {{ kp }} <span class="kp-link">🔗</span>
      </span>
      <span v-if="mastery" class="kp-mastery" :style="{ backgroundColor: masteryColor(mastery) }">
        {{ mastery }}
      </span>
    </div>
  </div>
</template>

<style scoped>
/* === 题目卡片 — 蓝白高级感（#2563EB 系） === */
.question-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 24px 28px;
  min-height: 140px;
  transition: box-shadow 0.25s, transform 0.25s;
}
.question-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.14);
}

/* 题号 / 题型 / 分值 / 难度 头部 */
.qc-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.qc-index {
  font-size: 15px;
  font-weight: 800;
  color: #2563EB;
  margin-right: 2px;
}
.qc-chip {
  padding: 3px 10px;
  border-radius: 20px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}
.qc-type {
  background: #EFF6FF;
  color: #2563EB;
}
.qc-score {
  background: #F0FDF4;
  color: #059669;
}
.qc-diff.diff-easy { background: #ECFDF5; color: #10B981; }
.qc-diff.diff-medium { background: #FFFBEB; color: #D97706; }
.qc-diff.diff-hard { background: #FEF2F2; color: #EF4444; }

.question-stem {
  font-size: 17px;
  font-weight: 600;
  color: #1E293B;
  margin-bottom: 20px;
  line-height: 1.7;
}

/* 选择题选项 */
.options {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.option-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 18px;
  border-radius: 14px;
  border: 2px solid transparent;
  cursor: pointer;
  transition: all 0.2s;
  position: relative;
}
.option-default {
  border-color: #DBEAFE;
  background: #F8FAFF;
}
.option-hoverable:hover {
  border-color: #93C5FD;
  background: #EFF6FF;
  transform: translateY(-1px);
}
.option-disabled {
  cursor: default;
}
.option-selected {
  border-color: #2563EB;
  background: #EFF6FF;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}
.option-correct {
  border-color: #10B981;
  background: #ECFDF5;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.12);
}
.option-wrong {
  border-color: #EF4444;
  background: #FEF2F2;
  box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.10);
}

/* 单选圆圈 */
.option-radio {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 2px solid #CBD5E1;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: border-color 0.2s;
}
.radio-checked {
  border-color: #2563EB;
}
.radio-correct {
  border-color: #10B981;
}
.radio-wrong {
  border-color: #EF4444;
}
.radio-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #2563EB;
}
.dot-correct {
  background: #10B981;
}
.dot-wrong {
  background: #EF4444;
}

.option-letter {
  font-weight: 700;
  font-size: 14px;
  color: #475569;
  flex-shrink: 0;
}
.option-text {
  font-size: 14px;
  color: #1E293B;
  flex: 1;
}
.option-result-tag {
  font-size: 14px;
  font-weight: 800;
  flex-shrink: 0;
}
.tag-correct {
  color: #10B981;
}
.tag-wrong {
  color: #EF4444;
}

/* 判断题 */
.tf-options {
  display: flex;
  gap: 16px;
}
.tf-option {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 28px;
  border-radius: 14px;
  border: 2px solid transparent;
  cursor: pointer;
  transition: all 0.2s;
  font-size: 15px;
  color: #1E293B;
}

/* 填空/简答输入框 */
.answer-input :deep(.el-input__wrapper) {
  border-radius: 12px;
  box-shadow: 0 0 0 1px #DBEAFE;
}
.answer-input :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px #93C5FD;
}
.answer-input :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 2px #2563EB;
}
.answer-input :deep(.el-textarea__inner) {
  border-radius: 12px;
  border-color: #DBEAFE;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.answer-input :deep(.el-textarea__inner:focus) {
  border-color: #2563EB;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.12);
}

/* 关联知识点行 */
.kp-row {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px dashed #DBEAFE;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.kp-label {
  font-size: 12px;
  font-weight: 700;
  color: #94A3B8;
  flex-shrink: 0;
}
.kp-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 12px;
  border-radius: 20px;
  background: #DBEAFE;
  color: #2563EB;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.kp-tag:hover {
  background: #BFDBFE;
  transform: translateY(-1px);
}
.kp-link {
  font-size: 10px;
}
.kp-mastery {
  padding: 3px 10px;
  border-radius: 20px;
  color: #fff;
  font-size: 11px;
  font-weight: 600;
}
</style>


