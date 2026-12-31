<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { quizApi } from '@/api/quiz'
import { ElMessage } from 'element-plus'

/**
 * 试卷预览弹窗（共享）：考试管理「预览」与练习管理「预览」共用。
 * 平铺每题完整详情：题型/分值/难度 + 题干 + 选项（正确答案高亮）+ 答案 + 解析。
 */
const props = defineProps<{
  modelValue: boolean
  examId: number | null
}>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

interface PreviewQuestion {
  question_id: number
  stem: string
  type: string
  options: string[]
  answer: string
  analysis: string
  difficulty: string
  knowledge_point: string
  score: number | null
  order_num: number
}

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const loading = ref(false)
const examTitle = ref('')
const examMeta = ref<{ total_score: number | null; time_limit: number | null; status: string; question_count: number }>({
  total_score: null,
  time_limit: null,
  status: '',
  question_count: 0,
})
const questions = ref<PreviewQuestion[]>([])

const statusText = computed(() => {
  const s = examMeta.value.status
  return s === 'published' ? '已发布' : s === 'closed' ? '已关闭' : '草稿'
})

watch(visible, (v) => {
  if (v && props.examId) loadExam(props.examId)
})

async function loadExam(examId: number) {
  loading.value = true
  questions.value = []
  try {
    const res: any = await quizApi.getExam(examId)
    const exam = res.data || res
    examTitle.value = exam?.title || ''
    examMeta.value = {
      total_score: exam?.total_score ?? null,
      time_limit: exam?.time_limit ?? null,
      status: exam?.status || '',
      question_count: (exam?.questions || []).length,
    }
    questions.value = (exam?.questions || []).map((q: any, i: number) => ({
      question_id: q.question_id ?? q.id ?? i,
      stem: q.stem || '',
      type: q.type || '',
      options: parseOptions(q.options),
      answer: q.answer || '',
      analysis: q.analysis || '',
      difficulty: q.difficulty || '',
      knowledge_point: firstTag(q.tags),
      score: q.score ?? null,
      order_num: q.order_num ?? i,
    }))
  } catch (e: any) {
    ElMessage.error('加载试卷详情失败：' + (e?.message || '接口异常'))
  } finally {
    loading.value = false
  }
}

function parseOptions(raw: unknown): string[] {
  if (raw == null) return []
  if (Array.isArray(raw)) return raw.map(String)
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw)
      return Array.isArray(parsed) ? parsed.map(String) : raw.trim() ? [raw] : []
    } catch {
      return raw.trim() ? [raw] : []
    }
  }
  return []
}

function firstTag(raw: unknown): string {
  if (raw == null) return ''
  if (Array.isArray(raw)) return raw.length ? String(raw[0]) : ''
  if (typeof raw === 'string') {
    try {
      const arr = JSON.parse(raw)
      return Array.isArray(arr) && arr.length ? String(arr[0]) : ''
    } catch {
      return ''
    }
  }
  return ''
}

function typeLabel(t: string) {
  const map: Record<string, string> = {
    choice: '选择题',
    fill: '填空题',
    judge: '判断题',
    fill_blank: '填空题',
    true_false: '判断题',
    single_choice: '选择题',
    multiple_choice: '多选题',
    short_answer: '简答题',
  }
  return map[t] || t || '—'
}

function diffLabel(d: string) {
  return d === 'easy' ? '简单' : d === 'hard' ? '困难' : d ? '中等' : ''
}

function diffTagType(d: string) {
  return d === 'easy' ? 'success' : d === 'hard' ? 'danger' : 'warning'
}

/** 判断选项是否为正确答案（兼容「A」/「A.文本」/全文匹配） */
function isCorrectOption(opt: string, answer?: string) {
  if (!answer) return false
  const a = String(answer).trim()
  const o = String(opt).trim()
  if (!a || !o) return false
  if (o === a) return true
  const strip = (s: string) => s.replace(/^[A-Za-z][.、．]\s*/, '')
  return o.startsWith(a + '.') || o.startsWith(a + '、') || o.startsWith(a + '．') || strip(o) === strip(a)
}
</script>

<template>
  <el-dialog v-model="visible" title="试卷预览" width="760px" append-to-body class="epd-dialog">
    <div v-loading="loading" class="epd-body">
      <template v-if="!loading">
        <div class="epd-head">
          <div class="epd-title">{{ examTitle || '未命名试卷' }}</div>
          <div class="epd-meta">
            <span>总分：{{ examMeta.total_score ?? '—' }}</span>
            <span>题量：{{ examMeta.question_count }}</span>
            <span v-if="examMeta.time_limit">限时：{{ examMeta.time_limit }} 分钟</span>
            <el-tag size="small" :type="examMeta.status === 'published' ? 'success' : examMeta.status === 'closed' ? 'info' : 'warning'">
              {{ statusText }}
            </el-tag>
          </div>
        </div>

        <div v-if="questions.length === 0" class="epd-empty">该试卷暂无题目</div>

        <div v-else class="epd-list">
          <div v-for="(q, i) in questions" :key="q.question_id" class="epd-q">
            <div class="epd-q-head">
              <span class="epd-q-idx">第 {{ i + 1 }} 题</span>
              <el-tag size="small" effect="plain">{{ typeLabel(q.type) }}</el-tag>
              <span v-if="q.score != null" class="epd-q-score">{{ q.score }} 分</span>
              <el-tag v-if="q.difficulty" size="small" effect="plain" :type="diffTagType(q.difficulty)">{{ diffLabel(q.difficulty) }}</el-tag>
              <span v-if="q.knowledge_point" class="epd-q-kp">{{ q.knowledge_point }}</span>
            </div>
            <div class="epd-q-stem">{{ q.stem }}</div>
            <div v-if="q.options && q.options.length" class="epd-q-opts">
              <div
                v-for="(o, oi) in q.options"
                :key="oi"
                class="epd-opt"
                :class="{ correct: isCorrectOption(o, q.answer) }"
              >
                <span>{{ o }}</span>
                <span v-if="isCorrectOption(o, q.answer)" class="epd-opt-mark">✓ 正确答案</span>
              </div>
            </div>
            <div class="epd-q-line"><span class="k">答案</span><span class="v strong">{{ q.answer || '—' }}</span></div>
            <div class="epd-q-line"><span class="k">解析</span><span class="v">{{ q.analysis || '暂无解析' }}</span></div>
          </div>
        </div>
      </template>
    </div>
  </el-dialog>
</template>

<style scoped>
.epd-body { max-height: 62vh; overflow-y: auto; padding-right: 4px; }
.epd-head { margin-bottom: 14px; }
.epd-title { font-size: 16px; font-weight: 700; color: #1f2330; }
.epd-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 14px; margin-top: 6px; font-size: 13px; color: #6b7280; }
.epd-empty { text-align: center; color: #98a0b3; padding: 40px 0; }
.epd-list { display: flex; flex-direction: column; gap: 12px; }
.epd-q { border: 1px solid #eef0f4; border-radius: 10px; padding: 14px 16px; }
.epd-q-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.epd-q-idx { font-size: 13px; font-weight: 700; color: #4f46e5; }
.epd-q-score { font-size: 12.5px; color: #6b7280; }
.epd-q-kp { font-size: 12px; color: #98a0b3; }
.epd-q-stem { font-size: 14px; color: #1f2330; line-height: 1.7; margin-bottom: 8px; }
.epd-q-opts { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
.epd-opt { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; border: 1px solid #eef0f4; border-radius: 8px; font-size: 13px; color: #475569; }
.epd-opt.correct { border-color: #86efac; background: #f0fdf4; color: #15803d; font-weight: 600; }
.epd-opt-mark { font-size: 11.5px; color: #16a34a; flex-shrink: 0; }
.epd-q-line { display: flex; gap: 10px; font-size: 13px; line-height: 1.7; margin-top: 4px; }
.epd-q-line .k { flex-shrink: 0; width: 36px; color: #98a0b3; }
.epd-q-line .v { color: #475569; }
.epd-q-line .v.strong { color: #1f2330; font-weight: 600; }
</style>
