<template>
  <div class="exam-analytics">
    <!-- 页头 -->
    <div class="page-head">
      <div>
        <h2 class="page-title">习题集答题分析</h2>
        <p class="page-sub">查看学生提交情况、逐题正确率与学生排名（点击刷新同步最新作答）</p>
      </div>
      <el-button type="primary" :icon="Refresh" :loading="loading" @click="loadAll">
        刷新数据
      </el-button>
    </div>

    <el-row :gutter="16">
      <!-- 左：习题集列表 -->
      <el-col :xs="24" :md="9">
        <el-card class="panel-card" shadow="never">
          <template #header>
            <span class="card-title">习题集列表</span>
            <span class="card-meta">（{{ examList.length }} 份）</span>
          </template>

          <div v-if="loading && examList.length === 0" class="empty-tip">
            <el-icon class="is-loading"><Loading /></el-icon> 加载中…
          </div>
          <el-empty v-else-if="examList.length === 0" description="暂无习题集" :image-size="80" />

          <ul v-else class="exam-list">
            <li
              v-for="ex in examList"
              :key="ex.exam_id"
              class="exam-item"
              :class="{ active: selectedId === ex.exam_id }"
              @click="selectExam(ex.exam_id)"
            >
              <div class="exam-item-top">
                <span class="exam-name" :title="ex.title">{{ ex.title }}</span>
                <el-tag size="small" :type="ex.student_count > 0 ? 'success' : 'info'" effect="light">
                  {{ ex.student_count }} 人
                </el-tag>
              </div>
              <div class="exam-item-meta">
                <span>{{ ex.question_count }} 题</span>
                <span class="dot">·</span>
                <span>正确率 {{ formatRate(ex.avg_correct_rate) }}</span>
                <span class="dot">·</span>
                <span>{{ statusText(ex.status) }}</span>
              </div>
            </li>
          </ul>
        </el-card>
      </el-col>

      <!-- 右：分析详情 -->
      <el-col :xs="24" :md="15">
        <el-card class="panel-card" shadow="never">
          <template #header>
            <span class="card-title">
              {{ currentExam ? currentExam.title + ' · 答题分析' : '答题分析' }}
            </span>
          </template>

          <div v-if="!selectedId" class="empty-tip">← 请选择左侧习题集查看分析</div>

          <div v-else-if="detailLoading" class="empty-tip">
            <el-icon class="is-loading"><Loading /></el-icon> 加载分析中…
          </div>

          <div v-else-if="!analytics" class="empty-tip">暂无作答数据</div>

          <div v-else class="detail">
            <!-- 概览指标 -->
            <div class="metric-row">
              <div class="metric">
                <div class="metric-val">{{ analytics.total_submissions }}</div>
                <div class="metric-label">提交次数</div>
              </div>
              <div class="metric">
                <div class="metric-val">{{ analytics.total_students }}</div>
                <div class="metric-label">学生数</div>
              </div>
              <div class="metric">
                <div class="metric-val">
                  {{ formatRate(analytics.correct_rate) }}
                </div>
                <div class="metric-label">整体正确率</div>
              </div>
              <div class="metric">
                <div class="metric-val">{{ analytics.fully_correct_count }}</div>
                <div class="metric-label">全对人数</div>
              </div>
            </div>

            <!-- 逐题详情 -->
            <h4 class="section-title">逐题详情与正确率</h4>
            <div v-if="!analytics.question_stats || analytics.question_stats.length === 0" class="empty-tip small">
              无题目数据
            </div>
            <div v-else class="q-stats">
              <div v-for="(qs, i) in analytics.question_stats" :key="qs.question_id" class="q-stat">
                <div class="q-stat-head">
                  <span class="q-idx">第 {{ i + 1 }} 题</span>
                  <el-tag size="small" effect="plain">{{ typeLabel(qs.type) }}</el-tag>
                  <el-tag v-if="qs.difficulty" size="small" effect="plain" :type="diffTagType(qs.difficulty)">{{ diffLabel(qs.difficulty) }}</el-tag>
                  <span v-if="qs.knowledge_point" class="q-kp">{{ qs.knowledge_point }}</span>
                  <span class="q-rate" :class="rateClass(qs.correct_rate)">
                    正确率 {{ formatRate(qs.correct_rate) }}（{{ qs.correct_count }}/{{ qs.total_attempts }}）
                  </span>
                </div>
                <div class="q-stem">{{ qs.stem }}</div>
                <div v-if="qs.options && qs.options.length" class="q-opts">
                  <div
                    v-for="(o, oi) in qs.options"
                    :key="oi"
                    class="q-opt"
                    :class="{ correct: isCorrectOption(o, qs.answer) }"
                  >
                    <span>{{ o }}</span>
                    <span v-if="isCorrectOption(o, qs.answer)" class="q-opt-mark">✓ 正确答案</span>
                  </div>
                </div>
                <div class="q-line"><span class="k">答案</span><span class="v strong">{{ qs.answer || '—' }}</span></div>
                <div class="q-line"><span class="k">解析</span><span class="v">{{ qs.analysis || '暂无解析' }}</span></div>
              </div>
            </div>

            <!-- 学生排名 -->
            <h4 class="section-title">学生排名（按正确率）</h4>
            <div v-if="!analytics.student_results || analytics.student_results.length === 0" class="empty-tip small">
              暂无学生作答
            </div>
            <el-table v-else :data="analytics.student_results" size="small" max-height="320" stripe>
              <el-table-column label="排名" width="64">
                <template #default="{ $index }">
                  <el-tag size="small" :type="$index === 0 ? 'danger' : $index < 3 ? 'warning' : 'info'" effect="plain">
                    {{ $index + 1 }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="username" label="学生" min-width="100" />
              <el-table-column label="答对" width="80">
                <template #default="{ row }">{{ row.correct_count }}/{{ row.total_answered }}</template>
              </el-table-column>
              <el-table-column label="错误" width="80">
                <template #default="{ row }">{{ row.wrong_count }}</template>
              </el-table-column>
              <el-table-column label="正确率" width="100">
                <template #default="{ row }">
                  {{ formatRate(row.correct_rate) }}
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh, Loading } from '@element-plus/icons-vue'
import { quizApi } from '@/api/quiz'
import type { TeacherExamListItem, ExamAnalytics } from '@/types/quiz'

const route = useRoute()
const courseId = computed(() => Number(route.params.id))

const loading = ref(false)
const detailLoading = ref(false)
const examList = ref<TeacherExamListItem[]>([])
const selectedId = ref<number | null>(null)
const analytics = ref<ExamAnalytics | null>(null)

const currentExam = computed(() =>
  examList.value.find(e => e.exam_id === selectedId.value) || null,
)

async function loadAll() {
  if (!courseId.value) {
    ElMessage.warning('请先选择一门课程')
    return
  }
  loading.value = true
  try {
    const res = await quizApi.getTeacherExamList(courseId.value)
    examList.value = res.data.exams || []
    if (selectedId.value && examList.value.some(e => e.exam_id === selectedId.value)) {
      await loadAnalytics(selectedId.value)
    } else if (examList.value.length > 0) {
      await selectExam(examList.value[0].exam_id)
    } else {
      selectedId.value = null
      analytics.value = null
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载习题集失败')
  } finally {
    loading.value = false
  }
}

async function selectExam(examId: number) {
  selectedId.value = examId
  await loadAnalytics(examId)
}

async function loadAnalytics(examId: number) {
  detailLoading.value = true
  analytics.value = null
  try {
    analytics.value = await quizApi.getExamAnalytics(examId).then(r => r.data)
  } catch (e: any) {
    ElMessage.error(e?.message || '加载分析失败')
  } finally {
    detailLoading.value = false
  }
}

function statusText(s: TeacherExamListItem['status']): string {
  return s === 'published' ? '已发布' : s === 'closed' ? '已关闭' : '草稿'
}

// 后端 quiz_service 的正确率契约统一为 0–100，例如 53.7 表示 53.7%。
function formatRate(rate?: number): string {
  if (rate == null || !Number.isFinite(rate)) return '—'
  return `${Math.min(100, Math.max(0, rate)).toFixed(0)}%`
}

function rateClass(rate?: number): string {
  if (rate == null) return ''
  if (rate >= 80) return 'good'
  if (rate >= 60) return 'mid'
  return 'bad'
}

function typeLabel(t?: string) {
  if (!t) return '—'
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
  return map[t] || t
}

function diffLabel(d?: string) {
  return d === 'easy' ? '简单' : d === 'hard' ? '困难' : '中等'
}

function diffTagType(d?: string) {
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

onMounted(loadAll)
</script>

<style scoped>
.exam-analytics {
  padding: 4px;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 16px;
}
.page-title {
  font-size: 20px;
  font-weight: 600;
  color: #1f2937;
  margin: 0 0 4px;
}
.page-sub {
  font-size: 13px;
  color: #9ca3af;
  margin: 0;
}
.panel-card {
  border-radius: 12px;
  border: 1px solid #eef0f4;
  height: calc(100vh - 180px);
}
.card-title {
  font-weight: 600;
  color: #374151;
}
.card-meta {
  font-size: 12px;
  color: #9ca3af;
  margin-left: 4px;
}
.empty-tip {
  color: #9ca3af;
  font-size: 14px;
  text-align: center;
  padding: 40px 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.empty-tip.small {
  padding: 16px 0;
  font-size: 13px;
}

/* 习题集列表 */
.exam-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  height: calc(100% - 44px);
}
.exam-item {
  padding: 12px;
  border-radius: 10px;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.15s;
  margin-bottom: 6px;
}
.exam-item:hover {
  background: #f8fafc;
}
.exam-item.active {
  background: #eef2ff;
  border-color: #c7d2fe;
}
.exam-item-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.exam-name {
  font-weight: 600;
  color: #374151;
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.exam-item-meta {
  font-size: 12px;
  color: #9ca3af;
  display: flex;
  gap: 6px;
  align-items: center;
}
.exam-item-meta .dot {
  color: #d1d5db;
}

/* 详情 */
.detail {
  height: calc(100% - 44px);
  overflow-y: auto;
}
.metric-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-bottom: 20px;
}
.metric {
  background: #f8fafc;
  border-radius: 10px;
  padding: 14px;
  text-align: center;
}
.metric-val {
  font-size: 22px;
  font-weight: 700;
  color: #4f46e5;
}
.metric-label {
  font-size: 12px;
  color: #9ca3af;
  margin-top: 4px;
}
.section-title {
  font-size: 14px;
  font-weight: 600;
  color: #374151;
  margin: 18px 0 10px;
  padding-left: 8px;
  border-left: 3px solid #6366f1;
}
.q-stats {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.q-stat {
  background: #f8fafc;
  border: 1px solid #eef0f4;
  border-radius: 10px;
  padding: 14px 16px;
}
.q-stat-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.q-idx {
  font-weight: 700;
  color: #4f46e5;
  font-size: 13px;
}
.q-kp {
  font-size: 12px;
  color: #9ca3af;
}
.q-rate {
  margin-left: auto;
  font-weight: 700;
  font-size: 12.5px;
}
.q-rate.good { color: #22c55e; }
.q-rate.mid { color: #eab308; }
.q-rate.bad { color: #ef4444; }
.q-stem {
  font-size: 14px;
  color: #1f2937;
  line-height: 1.7;
  margin-bottom: 8px;
}
.q-opts {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}
.q-opt {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  font-size: 13px;
  color: #475569;
  background: #fff;
}
.q-opt.correct {
  border-color: #86efac;
  background: #f0fdf4;
  color: #15803d;
  font-weight: 600;
}
.q-opt-mark {
  font-size: 11.5px;
  color: #16a34a;
  flex-shrink: 0;
}
.q-line {
  display: flex;
  gap: 10px;
  font-size: 13px;
  line-height: 1.7;
  margin-top: 4px;
}
.q-line .k {
  flex-shrink: 0;
  color: #9ca3af;
}
.q-line .v {
  color: #475569;
}
.q-line .v.strong {
  color: #1f2937;
  font-weight: 600;
}
</style>

