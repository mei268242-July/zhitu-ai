<template>
  <div class="page-container">
    <el-button :icon="ArrowLeft" class="mb-4" @click="goBack">返回学情分析</el-button>
    <div class="page-intro mb-6">
      <span class="page-kicker">AI TEACHING ASSISTANT</span>
      <h2>AI 学情问答</h2>
      <p>基于实时班级数据回答教学问题，所有答案均依据算法推导。</p>
    </div>

    <!-- 知识点摘要区 -->
    <div v-if="!loading && knowledgePoints.length > 0" class="card-base mb-6">
      <h3 class="text-base font-semibold mb-3">课程知识点掌握摘要</h3>
      <div class="flex flex-wrap gap-2">
        <span v-for="kp in knowledgePoints.slice(0, 15)" :key="kp.node_id"
          class="px-3 py-1 rounded-full text-xs font-medium cursor-pointer transition-colors hover:opacity-80"
          :style="{ background: kp.mastery_color + '22', color: kp.mastery_color, border: '1px solid ' + kp.mastery_color + '44' }"
          @click="askAbout(kp.label)"
        >
          {{ kp.label }} {{ kp.mastery_rate }}%
        </span>
        <span v-if="knowledgePoints.length > 15" class="text-xs text-gray-400 self-center">
          ...共 {{ knowledgePoints.length }} 个知识点
        </span>
      </div>
    </div>

    <!-- 问答输入区 -->
    <div class="card-base mb-6">
      <h3 class="text-base font-semibold mb-3">提问学情</h3>
      <div class="flex gap-3">
        <el-input
          v-model="question"
          placeholder="例如：子网划分的掌握情况如何？哪些知识点需要重点复习？"
          :prefix-icon="Search"
          size="large"
          clearable
          class="flex-1"
          @keyup.enter="submitQuestion"
        />
        <el-button type="primary" size="large" :loading="asking" @click="submitQuestion">
          查询
        </el-button>
      </div>
      <div class="flex flex-wrap gap-2 mt-3">
        <el-tag v-for="q in quickQuestions" :key="q" class="cursor-pointer" @click="question = q; submitQuestion()">
          {{ q }}
        </el-tag>
      </div>
    </div>

    <!-- 回答区 -->
    <div v-if="answer" class="card-base mb-6">
      <h3 class="text-base font-semibold mb-3">回答</h3>
      <div class="p-4 bg-indigo-50 rounded-lg text-sm text-indigo-800 leading-relaxed whitespace-pre-wrap">
        {{ answer.answer || answer.summary || '暂无回答' }}
      </div>
      <div v-if="answer.evidence && answer.evidence.length" class="mt-3">
        <h4 class="text-xs font-semibold text-gray-500 mb-1">数据依据</h4>
        <ul class="text-xs text-gray-500 list-disc pl-4">
          <li v-for="(ev, i) in answer.evidence" :key="i">{{ ev }}</li>
        </ul>
      </div>
    </div>

    <!-- 历史记录 -->
    <div v-if="history.length > 0" class="card-base">
      <h3 class="text-base font-semibold mb-3">历史查询</h3>
      <div v-for="(item, i) in history" :key="i"
        class="py-2 border-b border-gray-50 last:border-0 cursor-pointer hover:bg-gray-50 px-2 -mx-2 rounded"
        @click="showHistory(item)"
      >
        <div class="text-sm font-medium text-gray-700">Q: {{ item.q }}</div>
        <div class="text-xs text-gray-400 mt-1">{{ item.preview }}...</div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search, ArrowLeft } from '@element-plus/icons-vue'
import { studentApi } from '@/api/student'

const route = useRoute()
const router = useRouter()
const courseId = Number(route.params.id)

const loading = ref(false)
const asking = ref(false)
const question = ref('')
const answer = ref<{ answer?: string; summary?: string; evidence?: string[] } | null>(null)
const knowledgePoints = ref<any[]>([])
const history = ref<{ q: string; answer: any; preview: string }[]>([])

function goBack() {
  // 返回「学情概览」(AnalyticsPage)，而非知识图谱编辑器
  router.push(`/teacher/course/${courseId}/analytics`)
}

function showHistory(item: { q: string; answer: any; preview: string }) {
  question.value = item.q
  answer.value = item.answer
}

const quickQuestions = [
  '全班掌握率最低的知识点有哪些？',
  '哪些学生需要重点关注？',
  '本周教学重点应该放在哪里？',
  '各章节整体掌握情况如何？',
]

function askAbout(label: string) {
  question.value = `「${label}」的掌握情况如何？`
  submitQuestion()
}

async function loadSummary() {
  loading.value = true
  try {
    const res = await studentApi.getKnowledgeMastery(courseId)
    knowledgePoints.value = (res?.data?.knowledge_points || []).sort((a: any, b: any) => a.mastery_rate - b.mastery_rate)
  } catch { /* ignore */ }
  loading.value = false
}

async function submitQuestion() {
  if (!question.value.trim()) return
  asking.value = true
  answer.value = null
  try {
    const res = await studentApi.askTeacherAnalytics(courseId, question.value)
    const data = res?.data || null
    answer.value = data
    history.value.unshift({
      q: question.value,
      answer: data,
      preview: (data?.answer || '').slice(0, 80),
    })
    if (history.value.length > 20) history.value.pop()
  } catch { /* ignore */ }
  asking.value = false
}

onMounted(loadSummary)
</script>

<style scoped>
.page-container { padding: 24px; max-width: 960px; margin: 0 auto; }
.card-base { background: #fff; border-radius: 12px; padding: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); }
.page-intro { margin-bottom: 24px; }
.page-kicker { font-size: 11px; letter-spacing: 2px; color: #6366f1; font-weight: 600; display: block; margin-bottom: 4px; }
</style>

