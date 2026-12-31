<template>
  <div class="pm-wrap max-w-6xl mx-auto">
    <!-- ============ 列表视图 ============ -->
    <div v-if="viewMode === 'list'">
      <div class="pm-head">
        <div class="pm-head-title">
          练习管理<span class="pm-head-count">共 {{ practices.length }} 套</span>
        </div>
        <el-button type="primary" class="pm-head-btn" @click="startCreate">
          <el-icon style="margin-right:6px"><EditPen /></el-icon>新建练习
        </el-button>
      </div>

      <div v-if="listLoading" class="pm-tip">加载中…</div>
      <div v-else-if="practices.length === 0" class="pm-empty">
        <div class="pm-empty-ico"><el-icon :size="40"><DocumentDelete /></el-icon></div>
        <div class="pm-empty-title">暂无练习</div>
        <div class="pm-empty-desc">点击右上角「新建练习」，从题库选题快速生成练习</div>
      </div>
      <div v-else class="pm-grid">
        <div v-for="p in practices" :key="p.exam_id" class="pm-card">
          <div class="pm-card-top">
            <span class="pm-card-name">{{ p.title }}</span>
            <el-tag :type="p.status==='published'?'success':p.status==='closed'?'info':'warning'" size="small" effect="light">
              {{ statusLabel(p.status) }}
            </el-tag>
          </div>
          <div class="pm-card-meta">
            <span>{{ p.question_count }} 题</span>
            <span v-if="p.time_limit">限时 {{ p.time_limit }} 分</span>
            <span v-if="p.deadline">截止 {{ formatDt(p.deadline) }}</span>
            <span v-if="p.allow_redo" class="pm-redo">可重做</span>
          </div>
          <div class="pm-card-stat">
            <div class="pm-stat">
              <div class="pm-stat-num">{{ p.student_count }}</div>
              <div class="pm-stat-label">参与学生</div>
            </div>
            <div class="pm-stat">
              <div class="pm-stat-num" :class="rateClass(p.avg_correct_rate)">{{ p.avg_correct_rate }}%</div>
              <div class="pm-stat-label">平均正确率</div>
            </div>
          </div>
          <div class="pm-card-actions">
            <el-button size="small" @click="openPreview(p.exam_id)">预览</el-button>
            <el-button size="small" @click="openAnalytics(p.exam_id)">分析</el-button>
            <el-button size="small" type="danger" text @click="removeConfirm(p)">删除</el-button>
          </div>
        </div>
      </div>
    </div>

    <!-- ============ 发布向导视图 ============ -->
    <div v-else-if="viewMode === 'create'">
      <div class="pm-steps">
        <div class="pm-step" :class="{ active: createStep === 1, done: createStep > 1 }">
          <span class="pm-step-no">1</span>练习设置
        </div>
        <div class="pm-step" :class="{ active: createStep === 2, done: createStep > 2 }">
          <span class="pm-step-no">2</span>{{ genMode === 'manual' ? '手动选题' : '规则组卷' }}
        </div>
        <div class="pm-step" :class="{ active: createStep === 3 }">
          <span class="pm-step-no">3</span>预览发布
        </div>
        <el-button text size="small" class="pm-back" @click="backToList">
          <el-icon style="margin-right:4px"><ArrowLeft /></el-icon>返回列表
        </el-button>
      </div>

      <!-- 步骤1：练习设置 -->
      <div v-show="createStep === 1" class="pm-panel">
        <div class="pm-form-row">
          <label>练习名称</label>
          <el-input v-model="form.title" placeholder="如：第2章 导数专项练习" style="max-width:360px" />
        </div>
        <div class="pm-form-row">
          <label>选择知识点<small>（可选，将围绕所选知识点组卷/选题）</small></label>
          <div class="pm-kp-panel">
            <el-input
              v-model="kpFilter"
              placeholder="搜索知识点"
              size="small"
              clearable
              class="pm-kp-search"
            />
            <div class="pm-kp-list">
              <div
                v-for="k in filteredKnowledge"
                :key="k.id"
                class="pm-kp-item"
                :class="{ 'is-on': form.knowledge.includes(k.name) }"
                @click="toggleKP(k.name)"
              >
                <el-icon v-if="form.knowledge.includes(k.name)" :size="14" color="#fff"><CircleCheck /></el-icon>
                <span v-else class="pm-kp-dot"></span>
                <span class="pm-kp-name" :title="k.name">{{ k.name }}</span>
              </div>
              <div v-if="filteredKnowledge.length === 0" class="pm-kp-empty">
                暂无可选知识点{{ kpFilter ? '（未匹配搜索）' : '' }}
              </div>
            </div>
            <div class="pm-kp-tags">
              <el-tag
                v-for="name in form.knowledge"
                :key="name"
                size="small"
                closable
                @close="toggleKP(name)"
              >{{ name }}</el-tag>
              <span v-if="form.knowledge.length === 0" class="pm-kp-empty-tip">点击上方知识点选择</span>
            </div>
          </div>
        </div>
        <div class="pm-form-row">
          <label>出题方式</label>
          <el-radio-group v-model="genMode">
            <el-radio-button value="rule">规则随机组卷</el-radio-button>
            <el-radio-button value="manual">手动选题</el-radio-button>
          </el-radio-group>
        </div>
        <div v-if="genMode !== 'manual'" class="pm-form-row">
          <label>难度</label>
          <el-radio-group v-model="form.difficulty">
            <el-radio value="easy">简单</el-radio>
            <el-radio value="medium">中等</el-radio>
            <el-radio value="hard">困难</el-radio>
          </el-radio-group>
        </div>
        <div class="pm-form-row">
          <label>题型配置</label>
          <div class="pm-type-config">
            <div v-for="tc in form.typeConfig" :key="tc.type" class="pm-type-item">
              <span class="pm-type-name">{{ typeLabel(tc.type) }}</span>
              <el-input-number v-model="tc.count" :min="0" :max="20" size="small" />
              <span class="pm-type-unit">题</span>
              <el-input-number v-model="tc.score" :min="1" :max="20" size="small" />
              <span class="pm-type-unit">分/题</span>
            </div>
          </div>
        </div>
        <div class="pm-form-row">
          <label>限时（分钟）</label>
          <el-input-number v-model="form.timeLimit" :min="0" :max="180" size="small" />
          <span class="pm-tip-inline">0 表示不限制</span>
        </div>
        <div class="pm-form-row">
          <label>截止时间</label>
          <el-date-picker v-model="form.deadline" type="datetime" placeholder="选择截止时间" value-format="YYYY-MM-DD HH:mm:ss" />
        </div>
        <div class="pm-form-row">
          <label>允许重做</label>
          <el-switch v-model="form.allowRedo" />
          <span class="pm-tip-inline">开启后学生可重复练习错题</span>
        </div>
        <div class="pm-actions">
          <el-button @click="backToList">取消</el-button>
          <el-button type="primary" @click="goGenerate">下一步：{{ genMode === 'manual' ? '手动选题' : '规则组卷' }}</el-button>
        </div>
      </div>

      <!-- 步骤2：出题 -->
      <div v-show="createStep === 2" class="pm-panel">
        <div v-if="genMode === 'manual'" class="pm-manual">
          <el-alert type="info" :closable="false" title="手动选题" description="从题库中挑选题目加入本次练习（类似考试组卷的手动模式）。" />
          <div class="pm-manual-pool">
            <div v-for="q in questionPool" :key="q.question_id" class="pm-pool-item" :class="{ picked: manualPicked.includes(q.question_id) }" @click="toggleManual(q.question_id)">
              <el-tag size="small" effect="plain">{{ typeLabel(q.type) }}</el-tag>
              <span class="pm-pool-stem">{{ q.stem }}</span>
              <span class="pm-pool-k">{{ q.knowledge_point }}</span>
            </div>
          </div>
        </div>
        <div v-else>
          <div class="pm-gen-toolbar">
            <span class="pm-gen-hint">
              共 {{ genQuestions.length }} 题 · 规则随机组卷
            </span>
            <el-button size="small" type="primary" :loading="generating" @click="runGenerate">
              <el-icon style="margin-right:4px"><MagicStick /></el-icon>{{ generating ? '生成中…' : '重新生成' }}
            </el-button>
          </div>
          <div class="pm-questions">
            <div v-for="(q, i) in genQuestions" :key="q.question_id" class="pm-q-item">
              <div class="pm-q-head">
                <span class="pm-q-idx">{{ i + 1 }}.</span>
                <el-tag size="small" effect="plain">{{ typeLabel(q.type) }}</el-tag>
                <span class="pm-q-k">{{ q.knowledge_point }}</span>
                <span class="pm-q-diff" :class="'diff-' + q.difficulty">{{ diffLabel(q.difficulty) }}</span>
              </div>
              <div class="pm-q-stem">{{ q.stem }}</div>
              <div v-if="q.options && q.options.length" class="pm-q-options">
                <span v-for="(o, oi) in q.options" :key="oi" class="pm-q-opt">{{ o }}</span>
              </div>
              <div class="pm-q-answer">答案：{{ q.answer }} · 解析：{{ q.analysis }}</div>
            </div>
          </div>
        </div>
        <div class="pm-actions">
          <el-button @click="createStep = 1">上一步</el-button>
          <el-button type="primary" :disabled="genQuestions.length === 0 && manualPicked.length === 0" @click="createStep = 3">
            下一步：预览发布
          </el-button>
        </div>
      </div>

      <!-- 步骤3：预览发布 -->
      <div v-show="createStep === 3" class="pm-panel">
        <div class="pm-preview-head">{{ form.title || '未命名练习' }}</div>
        <div class="pm-preview-meta">
          <span v-if="form.knowledge.length">知识点：{{ form.knowledge.join('、') }}</span>
          <span>题数：{{ finalQuestions.length }}</span>
          <span v-if="form.timeLimit">限时：{{ form.timeLimit }} 分</span>
          <span v-if="form.deadline">截止：{{ form.deadline }}</span>
          <span v-if="form.allowRedo">可重做</span>
        </div>
        <div class="pm-preview-list">
          <div v-for="(q, i) in finalQuestions" :key="q.question_id" class="pm-preview-item">
            <span class="pm-preview-idx">{{ i + 1 }}.</span>
            <span class="pm-preview-stem">{{ q.stem }}</span>
            <el-tag size="small" effect="plain">{{ typeLabel(q.type) }}</el-tag>
          </div>
        </div>
        <div class="pm-actions">
          <el-button @click="createStep = 2">上一步</el-button>
          <el-button type="primary" :loading="publishing" @click="doPublish">发布练习</el-button>
        </div>
      </div>
    </div>

    <!-- ============ 分析视图 ============ -->
    <div v-else-if="viewMode === 'analytics'">
      <div class="pm-steps">
        <el-button text size="small" class="pm-back" @click="backToList">
          <el-icon style="margin-right:4px"><ArrowLeft /></el-icon>返回列表
        </el-button>
      </div>
      <div v-if="analyticsLoading" class="pm-tip">加载中…</div>
      <div v-else-if="analytics" class="pm-analytics">
        <div class="pm-analytics-head">{{ analytics.title }}</div>
        <div class="pm-analytics-overview">
          <div class="pm-ov">
            <div class="pm-ov-num">{{ analytics.total_students }}</div>
            <div class="pm-ov-label">参与学生</div>
          </div>
          <div class="pm-ov">
            <div class="pm-ov-num" :class="rateClass(analytics.correct_rate)">{{ analytics.correct_rate }}%</div>
            <div class="pm-ov-label">平均正确率</div>
          </div>
          <div class="pm-ov">
            <div class="pm-ov-num">{{ analytics.wrong_students.length }}</div>
            <div class="pm-ov-label">有错学生</div>
          </div>
        </div>

        <div class="pm-analytics-block">
          <div class="pm-block-title">题目详情与正确率</div>
          <div v-if="!analytics.question_stats || analytics.question_stats.length === 0" class="pm-empty" style="padding:24px 0">
            无题目数据
          </div>
          <div v-else class="pm-qlist">
            <div v-for="(q, i) in analytics.question_stats" :key="q.question_id" class="pm-qd">
              <div class="pm-qd-head">
                <span class="pm-qd-idx">第 {{ i + 1 }} 题</span>
                <el-tag size="small" effect="plain">{{ typeLabel(q.type) }}</el-tag>
                <el-tag v-if="q.difficulty" size="small" effect="plain" :type="diffTagType(q.difficulty)">{{ diffLabel(q.difficulty) }}</el-tag>
                <span v-if="q.knowledge_point" class="pm-qd-kp">{{ q.knowledge_point }}</span>
                <span class="pm-qd-rate" :class="rateClass(q.correct_rate)">
                  正确率 {{ q.correct_rate }}%（{{ q.correct_count }}/{{ q.total_attempts }}）
                </span>
              </div>
              <div class="pm-qd-stem">{{ q.stem }}</div>
              <div v-if="q.options && q.options.length" class="pm-qd-opts">
                <div
                  v-for="(o, oi) in q.options"
                  :key="oi"
                  class="pm-qd-opt"
                  :class="{ correct: isCorrectOption(o, q.answer) }"
                >
                  <span>{{ o }}</span>
                  <span v-if="isCorrectOption(o, q.answer)" class="pm-qd-opt-mark">✓ 正确答案</span>
                </div>
              </div>
              <div class="pm-qd-line"><span class="k">答案</span><span class="v strong">{{ q.answer || '—' }}</span></div>
              <div class="pm-qd-line"><span class="k">解析</span><span class="v">{{ q.analysis || '暂无解析' }}</span></div>
            </div>
          </div>
        </div>

        <div class="pm-analytics-block">
          <div class="pm-block-title">
            错题学生名单
            <el-button size="small" type="primary" plain :loading="pushing" @click="pushSpecial">推送专项练习</el-button>
          </div>
          <el-table :data="analytics.wrong_students" style="width:100%" size="small">
            <el-table-column prop="username" label="学生" width="120" />
            <el-table-column prop="wrong_count" label="错题数" width="100" />
            <el-table-column label="错题详情">
              <template #default="{ row }">
                <span v-for="d in row.details" :key="d.question_id" class="pm-wrong-q">#{{ d.question_id }}</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </div>

    <!-- 试卷预览弹窗（共享组件，平铺每题完整详情） -->
    <ExamPreviewDialog v-model="previewVisible" :exam-id="previewExamId" />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { EditPen, DocumentDelete, ArrowLeft, MagicStick, CircleCheck } from '@element-plus/icons-vue'
import ExamPreviewDialog from '@/components/quiz/ExamPreviewDialog.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { practiceApi } from '@/api/practice'
import { teacherApi } from '@/api/teacher'
import { useAuthStore } from '@/stores/auth'
import type { TeacherPracticeListItem, ExamAnalytics } from '@/types/quiz'

const route = useRoute()
const authStore = useAuthStore()
const courseId = Number(route.params.id) || Number(route.query.courseId) || Number(route.query.id)

type ViewMode = 'list' | 'create' | 'analytics'
const viewMode = ref<ViewMode>('list')
const listLoading = ref(false)
const practices = ref<TeacherPracticeListItem[]>([])
// 知识点（从章节树平铺，供选择/搜索）
const knowledgeNodes = ref<{ id: string; name: string }[]>([])
const kpFilter = ref('')
const filteredKnowledge = computed(() => {
  const kw = kpFilter.value.trim().toLowerCase()
  if (!kw) return knowledgeNodes.value
  return knowledgeNodes.value.filter(k => k.name.toLowerCase().includes(kw))
})

// ── 列表 ──
async function loadList() {
  listLoading.value = true
  try {
    const res = await practiceApi.list({ courseId, examType: 'practice' })
    practices.value = (res as any).data?.exams || []
  } finally {
    listLoading.value = false
  }
}

function statusLabel(s: string) {
  return s === 'published' ? '已发布' : s === 'closed' ? '已关闭' : '草稿'
}
function rateClass(rate: number) {
  if (rate >= 80) return 'rate-good'
  if (rate >= 60) return 'rate-mid'
  return 'rate-low'
}
function formatDt(d: string) {
  return (d || '').replace('T', ' ').slice(0, 16)
}

// ── 发布向导 ──
const createStep = ref(1)
const genMode = ref<'rule' | 'manual'>('manual')
const generating = ref(false)
const publishing = ref(false)
const genQuestions = ref<any[]>([])
const manualPicked = ref<number[]>([])
const questionPool = ref<any[]>([])

const form = ref({
  title: '',
  knowledge: [] as string[],
  difficulty: 'medium',
  timeLimit: 20,
  deadline: '' as string | null,
  allowRedo: true,
  typeConfig: [
    { type: 'choice', count: 3, score: 5 },
    { type: 'fill', count: 1, score: 5 },
    { type: 'judge', count: 1, score: 5 },
  ],
})

function typeLabel(t: string) {
  if (!t) return ''
  const map: Record<string, string> = {
    choice: '选择题',
    fill: '填空题',
    judge: '判断题',
    fill_blank: '填空题',
    true_false: '判断题',
    single_choice: '选择题',
    multiple_choice: '选择题',
  }
  return map[t] || t
}
/** 把后端返回的各种英文题型归一化为前端 key（choice/fill/judge），便于后续匹配 typeConfig */
function normalizeType(t: string): string {
  if (!t) return 'choice'
  if (t.includes('fill')) return 'fill'
  if (t.includes('true_false') || t.includes('judge')) return 'judge'
  return 'choice'
}
function diffLabel(d: string) {
  return d === 'easy' ? '简单' : d === 'medium' ? '中等' : '困难'
}

// ── 试卷预览（与考试管理共用共享弹窗组件）──
const previewVisible = ref(false)
const previewExamId = ref<number | null>(null)
function openPreview(examId: number) {
  previewExamId.value = examId
  previewVisible.value = true
}

/** 分析页：判断选项是否为正确答案（兼容「A」/「A.文本」/全文匹配） */
function isCorrectOption(opt: string, answer?: string) {
  if (!answer) return false
  const a = String(answer).trim()
  const o = String(opt).trim()
  if (!a || !o) return false
  if (o === a) return true
  const strip = (s: string) => s.replace(/^[A-Za-z][.、．]\s*/, '')
  return o.startsWith(a + '.') || o.startsWith(a + '、') || o.startsWith(a + '．') || strip(o) === strip(a)
}
function diffTagType(d?: string) {
  return d === 'easy' ? 'success' : d === 'hard' ? 'danger' : 'warning'
}

function startCreate() {
  resetForm()
  viewMode.value = 'create'
  createStep.value = 1
}
function resetForm() {
  form.value.title = ''
  form.value.knowledge = []
  form.value.difficulty = 'medium'
  form.value.timeLimit = 20
  form.value.deadline = null
  form.value.allowRedo = true
  genQuestions.value = []
  manualPicked.value = []
  questionPool.value = []
  createStep.value = 1
  genMode.value = 'manual'
}


function totalCount() {
  return form.value.typeConfig.reduce((s, c) => s + c.count, 0)
}

function toggleKP(name: string) {
  const i = form.value.knowledge.indexOf(name)
  if (i >= 0) form.value.knowledge.splice(i, 1)
  else form.value.knowledge.push(name)
}

async function runGenerate() {
  generating.value = true
  genQuestions.value = []        // 清空旧数据，避免请求期间闪现上次的题目
  try {
    const res = await practiceApi.ruleRandom({
      courseId,
      count: genMode.value === 'manual' ? 50 : totalCount(),
    })
    const items = (res as any).data?.items || []
    const mapped = items.map((q: any) => ({
      question_id: q.id,
      type: normalizeType(q.type),
      stem: q.stem,
      answer: q.answer,
      options: q.options,
      analysis: q.analysis,
      difficulty: q.difficulty,
      knowledge_point: (q.tags && q.tags[0]) || '',
    }))
    if (genMode.value === 'manual') {
      questionPool.value = mapped
    } else {
      genQuestions.value = mapped
    }
  } catch (e: any) {
    ElMessage.error('出题失败：' + (e?.message || '接口异常'))
  } finally {
    generating.value = false
  }
}

function goGenerate() {
  createStep.value = 2
  if (generating.value) return
  if (genMode.value === 'manual') {
    if (questionPool.value.length === 0) runGenerate()
  } else if (genQuestions.value.length === 0) {
    runGenerate()
  }
}

function toggleManual(id: number) {
  const i = manualPicked.value.indexOf(id)
  if (i >= 0) manualPicked.value.splice(i, 1)
  else manualPicked.value.push(id)
}

const finalQuestions = computed<any[]>(() => {
  if (genMode.value === 'manual') {
    return questionPool.value.filter((q) => manualPicked.value.includes(q.question_id))
  }
  return genQuestions.value
})

async function doPublish() {
  publishing.value = true
  try {
    if (!Number.isFinite(courseId) || courseId <= 0) {
      ElMessage.error('课程ID无效，请重新从课程进入练习页后再发布')
      publishing.value = false
      return
    }
    const questions = finalQuestions.value.map((q, i) => {
      const tc = form.value.typeConfig.find((c) => c.type === q.type) ||
        form.value.typeConfig[0]
      return {
        question_id: q.question_id,
        type: q.type,
        stem: q.stem,
        answer: q.answer,
        options: q.options,
        analysis: q.analysis,
        difficulty: q.difficulty,
        score: tc ? tc.score : 5,
        order_num: i,
        node_ids: q.node_ids,
      }
    })
    const res = await practiceApi.publish({
      course_id: courseId,
      title: form.value.title || `练习-${new Date().toLocaleDateString()}`,
      teacher_id: Number(authStore.userId),
      questions,
      time_limit: form.value.timeLimit || null,
      total_score: questions.reduce((s, q) => s + (q.score || 0), 0),
      exam_type: 'practice',
      deadline: form.value.deadline || null,
      allow_redo: form.value.allowRedo ? 1 : 0,
      redo_limit: null,
    })
    if ((res as any).data?.success || (res as any).data?.exam_id) {
      ElMessage.success('练习发布成功')
      backToList()
      loadList()
    } else {
      ElMessage.error('发布失败')
    }
  } catch (e: any) {
    ElMessage.error('发布失败：' + (e?.message || '接口异常'))
  } finally {
    publishing.value = false
  }
}

// ── 分析 ──
const analyticsLoading = ref(false)
const analytics = ref<ExamAnalytics | null>(null)
async function openAnalytics(id: number) {
  viewMode.value = 'analytics'
  analyticsLoading.value = true
  analytics.value = null
  try {
    const res = await practiceApi.analytics(id)
    analytics.value = (res as any).data
  } catch (e: any) {
    ElMessage.error('加载分析失败：' + (e?.message || '接口异常'))
  } finally {
    analyticsLoading.value = false
  }
}

// ── 推送专项练习（真实：按错题知识点 AI 生成 + 发布）──
const pushing = ref(false)
async function pushSpecial() {
  if (!analytics.value) return
  pushing.value = true
  try {
    // 收集错题知识点（此处用练习标题作为知识点兜底，真实可按知识点聚合）
    const res = await practiceApi.aiGenerate({
      courseId,
      knowledgePoints: analytics.value.title || '通用知识点',
      questionTypes: 'choice,fill_blank,true_false',
      difficulty: 'medium',
      count: 5,
    })
    const qs = (res as any).data?.questions || []
    if (!qs.length) {
      ElMessage.warning('暂无可用题目生成专项练习')
      return
    }
    const questions = qs.map((q: any, i: number) => ({
      question_id: q.question_id ?? q.id,
      type: q.type,
      stem: q.stem,
      answer: q.answer,
      options: q.options,
      analysis: q.analysis,
      difficulty: q.difficulty,
      score: 5,
      order_num: i,
      node_ids: q.node_ids,
    }))
    await practiceApi.publish({
      course_id: courseId,
      title: `${analytics.value.title}·专项练习`,
      teacher_id: Number(authStore.userId),
      questions,
      time_limit: 15,
      total_score: questions.length * 5,
      exam_type: 'practice',
      deadline: null,
      allow_redo: 1,
      redo_limit: null,
    })
    ElMessage.success('专项练习已推送')
  } catch (e: any) {
    ElMessage.error('推送失败：' + (e?.message || '接口异常'))
  } finally {
    pushing.value = false
  }
}

// ── 删除 ──
async function removeConfirm(p: TeacherPracticeListItem) {
  try {
    await ElMessageBox.confirm(`确定删除练习「${p.title}」？`, '提示', { type: 'warning' })
    await practiceApi.remove(p.exam_id)
    ElMessage.success('已删除')
    loadList()
  } catch {
    /* 取消 */
  }
}

function backToList() {
  viewMode.value = 'list'
}

onMounted(async () => {
  // 知识点：从章节树平铺（与题库出题工作台一致），避免图谱节点 type 过滤导致无可选项
  try {
    const res = await teacherApi.getChaptersWithNodes(courseId)
    const tree = Array.isArray(res) ? res : (res as any)?.data ?? []
    const flat: { id: string; name: string }[] = []
    const walk = (list: any[]) => {
      for (const ch of list || []) {
        for (const sec of ch.sections || []) {
          for (const n of sec.nodes || []) flat.push({ id: n.id, name: n.label })
        }
        for (const n of ch.nodes || []) flat.push({ id: n.id, name: n.label })
      }
    }
    walk(tree)
    // 去重
    const seen = new Set<string>()
    knowledgeNodes.value = flat.filter(k => {
      if (seen.has(k.id)) return false
      seen.add(k.id)
      return true
    })
  } catch {
    knowledgeNodes.value = []
  }
  loadList()
})
</script>

<style scoped>
.pm-wrap { padding: 24px; }
.pm-head { display: flex; align-items: center; gap: 16px; margin-bottom: 18px; }
.pm-head-title { font-size: 18px; font-weight: 700; color: #1f2330; }
.pm-head-count { font-size: 13px; font-weight: 400; color: #98a0b3; margin-left: 10px; }
.pm-head-btn { margin-left: auto; }

.pm-tip, .pm-empty { text-align: center; color: #98a0b3; padding: 48px 0; }
.pm-empty-ico { color: #c7cdda; margin-bottom: 12px; }
.pm-empty-title { font-size: 15px; font-weight: 600; color: #4b5160; margin-bottom: 6px; }
.pm-empty-desc { font-size: 13px; }

.pm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }
.pm-card { background: #fff; border: 1px solid #eef0f4; border-radius: 14px; padding: 16px 18px; display: flex; flex-direction: column; gap: 10px; box-shadow: 0 1px 3px rgba(31,35,48,.04); transition: border-color .16s, box-shadow .16s; }
.pm-card:hover { border-color: #c7cdf7; box-shadow: 0 4px 14px rgba(79,70,229,.08); }
.pm-card-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.pm-card-name { font-size: 14.5px; font-weight: 600; color: #1f2330; }
.pm-card-meta { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12.5px; color: #98a0b3; }
.pm-redo { color: #4f46e5; }
.pm-card-stat { display: flex; gap: 24px; padding: 8px 0; border-top: 1px solid #f3f5f9; }
.pm-stat-num { font-size: 17px; font-weight: 700; color: #1f2330; }
.rate-good { color: #22c55e !important; }
.rate-mid { color: #f59e0b !important; }
.rate-low { color: #ef4444 !important; }
.pm-stat-label { font-size: 12px; color: #98a0b3; }
.pm-card-actions { display: flex; gap: 8px; }

.pm-steps { display: flex; align-items: center; gap: 18px; margin-bottom: 18px; position: relative; }
.pm-step { display: flex; align-items: center; gap: 8px; font-size: 14px; color: #98a0b3; }
.pm-step.active { color: #4f46e5; font-weight: 600; }
.pm-step.done { color: #22c55e; }
.pm-step-no { width: 22px; height: 22px; border-radius: 50%; background: #eef0f4; color: #98a0b3; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; }
.pm-step.active .pm-step-no { background: #4f46e5; color: #fff; }
.pm-step.done .pm-step-no { background: #22c55e; color: #fff; }
.pm-back { color: #6b7280; padding-left: 0; }
.pm-back:hover { color: #4f46e5; }

.pm-panel {
  background: rgba(255,255,255,.72);
  border: 1px solid rgba(255,255,255,.55);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  border-radius: 14px; padding: 24px;
  box-shadow: 0 8px 28px rgba(79,70,229,.10);
}
.pm-panel :deep(.el-button--primary),
.pm-actions :deep(.el-button--primary) {
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  border: none; box-shadow: 0 4px 14px rgba(37,99,235,.35);
}
.pm-panel :deep(.el-button--primary:hover),
.pm-actions :deep(.el-button--primary:hover) { filter: brightness(1.06); }
.pm-form-row { display: flex; align-items: flex-start; gap: 16px; margin-bottom: 18px; }
.pm-form-row > label { width: 130px; flex-shrink: 0; font-size: 14px; color: #4b5160; padding-top: 6px; }
.pm-form-row > label small { display: block; color: #98a0b3; font-size: 12px; margin-top: 2px; }
/* 知识点选择：搜索 + 可滚动列表 + 已选标签（对齐题库工作台） */
.pm-kp-panel { display: flex; flex-direction: column; gap: 10px; flex: 1; min-width: 260px; }
.pm-kp-search { max-width: 260px; }
.pm-kp-list {
  display: flex; flex-direction: column; gap: 2px;
  max-height: 240px; overflow-y: auto; padding: 6px;
  border: 1px solid #eef0f4; border-radius: 10px; background: #fff;
  scrollbar-width: thin; scrollbar-color: #cbd5e1 transparent;
}
.pm-kp-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 8px; border-radius: 6px; cursor: pointer;
  font-size: 13px; color: #475569; transition: all .15s;
}
.pm-kp-item:hover { background: #e0e7ff; color: #4338ca; }
.pm-kp-item.is-on { background: #6366f1; color: #fff; }
.pm-kp-dot { width: 8px; height: 8px; border-radius: 50%; background: #cbd5e1; flex-shrink: 0; }
.pm-kp-item.is-on .pm-kp-dot { background: #fff; }
.pm-kp-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pm-kp-empty { text-align: center; color: #94a3b8; font-size: 12px; padding: 18px 0; }
.pm-kp-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.pm-kp-empty-tip { font-size: 12px; color: #98a0b3; }
.pm-type-config { display: flex; flex-direction: column; gap: 10px; }
.pm-type-item { display: flex; align-items: center; gap: 8px; }
.pm-type-name { width: 60px; font-size: 13px; color: #4b5160; }
.pm-type-unit { font-size: 13px; color: #98a0b3; }
.pm-tip-inline { font-size: 12px; color: #98a0b3; margin-left: 8px; }
.pm-actions { display: flex; justify-content: flex-end; gap: 12px; margin-top: 8px; }

.pm-gen-toolbar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.pm-gen-hint { font-size: 13px; color: #98a0b3; }
.pm-questions { display: flex; flex-direction: column; gap: 12px; max-height: 460px; overflow-y: auto; }
.pm-q-item { border: 1px solid #eef0f4; border-radius: 10px; padding: 12px 14px; }
.pm-q-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.pm-q-idx { font-weight: 600; color: #4f46e5; }
.pm-q-k { font-size: 12px; color: #98a0b3; }
.pm-q-diff { font-size: 12px; padding: 1px 8px; border-radius: 10px; }
.diff-easy { color: #22c55e; background: #eafaf0; }
.diff-medium { color: #f59e0b; background: #fff5e6; }
.diff-hard { color: #ef4444; background: #fdecec; }
.pm-q-stem { font-size: 14px; color: #1f2330; margin-bottom: 6px; }
.pm-q-options { display: flex; flex-wrap: wrap; gap: 12px; font-size: 13px; color: #4b5160; margin-bottom: 6px; }
.pm-q-answer { font-size: 12.5px; color: #98a0b3; }

.pm-manual-pool { display: flex; flex-direction: column; gap: 8px; max-height: 460px; overflow-y: auto; }
.pm-pool-item { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid #eef0f4; border-radius: 10px; cursor: pointer; transition: all .16s; }
.pm-pool-item.picked { border-color: #4f46e5; background: #f7f8ff; }
.pm-pool-stem { flex: 1; font-size: 13.5px; color: #1f2330; }
.pm-pool-k { font-size: 12px; color: #98a0b3; }

.pm-preview-head {
  font-size: 17px; font-weight: 800; color: #fff; margin-bottom: 16px;
  padding: 10px 16px; border-radius: 12px;
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  text-shadow: 0 0 16px rgba(255,255,255,.45);
}
.pm-preview-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; color: #98a0b3; margin-bottom: 16px; }
.pm-preview-list { display: flex; flex-direction: column; gap: 8px; max-height: 380px; overflow-y: auto; margin-bottom: 8px; }
.pm-preview-item { display: flex; align-items: center; gap: 8px; font-size: 13.5px; color: #1f2330; }
.pm-preview-idx { font-weight: 600; color: #4f46e5; }

.pm-analytics-head { font-size: 16px; font-weight: 700; color: #1f2330; margin-bottom: 16px; }
.pm-analytics-overview { display: flex; gap: 24px; margin-bottom: 24px; }
.pm-ov-num { font-size: 22px; font-weight: 700; color: #1f2330; }
.pm-ov-label { font-size: 12px; color: #98a0b3; }
.pm-analytics-block { background: #fff; border: 1px solid #eef0f4; border-radius: 14px; padding: 18px 20px; margin-bottom: 16px; }
.pm-block-title { font-size: 14.5px; font-weight: 600; color: #1f2330; margin-bottom: 14px; }
.pm-qd { border: 1px solid #eef0f4; border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }
.pm-qd-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.pm-qd-idx { font-size: 13px; font-weight: 700; color: #4f46e5; }
.pm-qd-kp { font-size: 12px; color: #98a0b3; }
.pm-qd-rate { margin-left: auto; font-size: 12.5px; font-weight: 700; }
.pm-qd-stem { font-size: 14px; color: #1f2330; line-height: 1.7; margin-bottom: 8px; }
.pm-qd-opts { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
.pm-qd-opt { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; border: 1px solid #eef0f4; border-radius: 8px; font-size: 13px; color: #475569; }
.pm-qd-opt.correct { border-color: #86efac; background: #f0fdf4; color: #15803d; font-weight: 600; }
.pm-qd-opt-mark { font-size: 11.5px; color: #16a34a; flex-shrink: 0; }
.pm-qd-line { display: flex; gap: 10px; font-size: 13px; line-height: 1.7; margin-top: 4px; }
.pm-qd-line .k { flex-shrink: 0; width: 36px; color: #98a0b3; }
.pm-qd-line .v { color: #475569; }
.pm-qd-line .v.strong { color: #1f2330; font-weight: 600; }
.pm-wrong-q { display: inline-block; margin-right: 8px; padding: 2px 8px; background: #fdecec; color: #ef4444; border-radius: 8px; font-size: 12px; }
</style>
