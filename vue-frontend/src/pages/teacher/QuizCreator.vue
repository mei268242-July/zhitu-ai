<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { quizApi } from '@/api/quiz'
import { teacherApi } from '@/api/teacher'
import {
  Plus, Search, ArrowUp, ArrowDown, Delete, View, Promotion,
  CircleCheck, Collection, ArrowLeft,
  Loading, List as IconList, EditPen, Document,
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'

const route = useRoute()
const authStore = useAuthStore()
// 课程 ID 来源：独立页从 URL search（?courseId=）读取（hash 模式下更可靠），
// 主应用内嵌路由（history）用 route.params.id 兜底
function courseIdFromSearch(): string | null {
  try {
    return new URLSearchParams(window.location.search).get('courseId')
  } catch {
    return null
  }
}
// 独立页入口：从 URL search 读取图谱透传的知识点 nodeIds（逗号分隔），
// 与 courseId 来源保持一致，避免 hash 路由下 route.query 读不到
function nodeIdsFromSearch(): string[] {
  try {
    const raw = new URLSearchParams(window.location.search).get('nodeIds')
    if (!raw) return []
    return raw.split(',').map(s => s.trim()).filter(Boolean)
  } catch {
    return []
  }
}
const courseId = computed(() => {
  const raw = courseIdFromSearch() ?? route.params.id
  const n = Number(raw)
  return Number.isFinite(n) ? n : NaN
})
const courseValid = computed(() => Number.isFinite(courseId.value) && courseId.value > 0)
const userId = authStore.userId!

interface Props {
  initialNodeIds?: string[]
}
const props = defineProps<Props>()

// ─── 难度/题型常量 ───
const DIFFS = [
  { label: '简单', value: 'easy', color: '#10b981' },
  { label: '中等', value: 'medium', color: '#f59e0b' },
  { label: '困难', value: 'hard', color: '#ef4444' },
  { label: '混合', value: 'mixed', color: '#6366f1' },
]
const TYPE_LABEL: Record<string, string> = { choice: '选择题', true_false: '判断题', fill_blank: '填空题', short_answer: '简答题' }
const TYPE_COLOR: Record<string, string> = {
  choice: '#6366f1', true_false: '#10b981', fill_blank: '#0ea5e9', short_answer: '#f59e0b',
}

// ─── 知识点（左侧）数据来源：自己加载章节树 ───
interface ChapterItem { id: number; title: string; sections?: ChapterItem[]; nodes?: any[] }
interface TreeNode { key: string; label: string; type: 'all' | 'chapter' | 'section' | 'node'; chapterId?: number; nodeId?: string; children?: TreeNode[] }
const treeNodes = ref<TreeNode[]>([])
const nodeOptions = ref<Array<{ label: string; value: string }>>([])
const chapterList = ref<Array<{ id: number; title: string }>>([])
const loadingNodes = ref(false)

async function loadChapterTree() {
  if (!courseValid.value) return
  loadingNodes.value = true
  try {
    const tree = ((await teacherApi.getChaptersWithNodes(courseId.value))?.data || []) as ChapterItem[]
    const build = (items: ChapterItem[], prefix: string): TreeNode[] =>
      (items || []).map((item) => {
        const label = prefix ? `${prefix} / ${item.title}` : item.title
        const children: TreeNode[] = []
        if (item.nodes?.length) {
          children.push(...item.nodes.map((n: any) => ({
            key: `node:${n.nodeId ?? n.id}`, label: n.label ?? n.title, type: 'node' as const, nodeId: n.nodeId ?? n.id,
          })))
        }
        if (item.sections?.length) children.push(...build(item.sections, label))
        return { key: `chapter:${item.id}`, label, type: 'chapter' as const, chapterId: item.id, children: children.length ? children : undefined }
      })
    treeNodes.value = build(tree, '')
    nodeOptions.value = treeNodes.value.flatMap(t => t.children || []).filter(c => c.type === 'node').map(c => ({ label: c.label, value: c.nodeId! }))
    chapterList.value = tree.flatMap(t => [{ id: t.id, title: t.title }, ...(t.sections || []).map(s => ({ id: s.id, title: s.title }))])
  } catch { /* ignore */ }
  finally { loadingNodes.value = false }
}

// ─── 知识点选择（左侧）───
const nodeFilter = ref('')
const selectedNodeIds = ref<string[]>([])
const localCustomNodes = ref<Array<{ label: string; value: string }>>([])
const showAddInput = ref(false)
const newKPInput = ref('')

const availableNodes = computed(() => [...nodeOptions.value, ...localCustomNodes.value])

const filteredNodes = computed(() => {
  if (!nodeFilter.value.trim()) return availableNodes.value
  const kw = nodeFilter.value.trim().toLowerCase()
  return availableNodes.value.filter(n => n.label.toLowerCase().includes(kw))
})

const selectedKPsText = computed(() => {
  const labels = selectedNodeIds.value.map(id => {
    const n = availableNodes.value.find(o => o.value === id)
    return n ? n.label.split(' > ').pop() : ''
  }).filter(Boolean)
  return labels.join('、')
})

function toggleNode(id: string) {
  const idx = selectedNodeIds.value.indexOf(id)
  if (idx >= 0) {
    selectedNodeIds.value.splice(idx, 1)
  } else {
    selectedNodeIds.value.push(id)
  }
}

function addCustomKP() {
  const txt = newKPInput.value.trim()
  if (!txt) return
  const fakeId = `custom_${Date.now()}`
  localCustomNodes.value.push({ label: txt, value: fakeId })
  selectedNodeIds.value.push(fakeId)
  newKPInput.value = ''
  showAddInput.value = false
}

// ─── AI 模板卡（中栏，AI 智能出题）───
interface TemplateCard {
  key: string
  label: string
  icon: any
  count: number
  difficulty: string
  loading: boolean
}
const cards = ref<TemplateCard[]>([
  { key: 'choice', label: '选择题', icon: IconList, count: 3, difficulty: 'mixed', loading: false },
  { key: 'true_false', label: '判断题', icon: CircleCheck, count: 3, difficulty: 'mixed', loading: false },
  { key: 'fill_blank', label: '填空题', icon: EditPen, count: 3, difficulty: 'mixed', loading: false },
  { key: 'short_answer', label: '简答题', icon: Document, count: 3, difficulty: 'mixed', loading: false },
])

async function generateByCard(card: TemplateCard) {
  if (selectedNodeIds.value.length === 0) {
    ElMessage.warning('请先在左侧选择知识点')
    return
  }
  card.loading = true
  try {
    const res = await quizApi.generateQuestions({
      courseId: courseId.value,
      createdBy: userId,
      knowledgePoints: selectedKPsText.value,
      questionTypes: card.key,
      difficulty: card.difficulty,
      count: card.count,
    })
    const qs = res.data?.questions || []
    if (qs.length === 0) {
      ElMessage.warning('AI 未生成题目，请调整知识点或重试')
    } else {
      qs.forEach((q: any) => {
        basket.value.push({
          question_id: q.id,
          type: q.type || card.key,
          stem: q.stem || '',
          answer: q.answer || '',
          options: q.options,
          analysis: q.analysis || '',
          difficulty: q.difficulty || card.difficulty,
          score: defaultScore(q.type || card.key),
          order_num: basket.value.length + 1,
          source: 'ai',
          node_ids: q.node_ids || [],
        })
      })
      ElMessage.success(`AI 生成 ${qs.length} 道${card.label}，已加入草稿篮`)
    }
  } catch (e: any) {
    const msg = e?.response?.data?.detail || e?.message || '未知错误'
    ElMessage.error('AI 出题失败: ' + msg)
  } finally {
    card.loading = false
  }
}

// ─── 自定义录入（手动出题）───
const activeTab = ref('choice')
const manualOpen = ref(false)   // 默认折叠，突出 AI 出题区
function toggleManual() {
  manualOpen.value = !manualOpen.value
}
const customForm = ref({
  type: 'choice',
  stem: '', answer: '', options: '', analysis: '',
  difficulty: 'medium', score: 5,
})

function onTabChange(key: string) {
  customForm.value.type = key
}

function defaultScore(type: string): number {
  return type === 'short_answer' ? 10 : type === 'fill_blank' ? 5 : type === 'true_false' ? 2 : 4
}

const saving = ref(false)
async function addCustomToBasket() {
  const f = customForm.value
  if (!f.stem.trim() || !f.answer.trim()) {
    ElMessage.warning('题干和答案不能为空')
    return
  }
  if (selectedNodeIds.value.length === 0) {
    ElMessage.warning('请先在左侧选择知识点')
    return
  }
  saving.value = true
  try {
    const res = await quizApi.createQuestion({
      courseId: courseId.value,
      createdBy: userId,
      type: f.type,
      stem: f.stem,
      answer: f.answer,
      options: f.type === 'choice' && f.options.trim()
        ? f.options.split('\n').filter(s => s.trim()) : undefined,
      analysis: f.analysis,
      difficulty: f.difficulty,
      nodeIds: selectedNodeIds.value.filter(id => !id.startsWith('custom_')),
    })
    const qid = res.data?.question_id
    if (!qid) throw new Error('未返回题目ID')
    basket.value.push({
      question_id: qid,
      type: f.type,
      stem: f.stem,
      answer: f.answer,
      options: f.type === 'choice' && f.options.trim()
        ? f.options.split('\n').filter(s => s.trim()) : undefined,
      analysis: f.analysis,
      difficulty: f.difficulty,
      score: f.score,
      order_num: basket.value.length + 1,
      source: 'manual',
      node_ids: [...selectedNodeIds.value],
    })
    ElMessage.success('题目已入库并加入草稿篮')
    customForm.value = {
      type: f.type, stem: '', answer: '', options: '',
      analysis: '', difficulty: 'medium', score: defaultScore(f.type),
    }
  } catch (e: any) {
    const msg = e?.response?.data?.detail || e?.message || '未知错误'
    ElMessage.error('录入失败: ' + msg)
  } finally {
    saving.value = false
  }
}

// ─── 草稿篮 ───
interface BasketItem {
  question_id: number
  type: string
  stem: string
  answer: string
  options?: any
  analysis?: string
  difficulty: string
  score: number
  order_num: number
  source: 'ai' | 'manual'
  node_ids?: string[] // 该题所属知识点 id（用于标记已生成）
}
const basket = ref<BasketItem[]>([])

const totalScore = computed(() => basket.value.reduce((s, q) => s + (q.score || 0), 0))
const basketCount = computed(() => basket.value.length)

// ─── 试卷构成统计（右侧面板）───
const TYPE_ORDER = ['choice', 'true_false', 'fill_blank', 'short_answer']
const typeStats = computed(() =>
  TYPE_ORDER.map(t => ({
    type: t,
    label: TYPE_LABEL[t] || t,
    color: TYPE_COLOR[t] || '#94a3b8',
    count: basket.value.filter(q => q.type === t).length,
  }))
)
const DIFF_ORDER = [
  { value: 'easy', label: '简单', color: '#10b981' },
  { value: 'medium', label: '中等', color: '#f59e0b' },
  { value: 'hard', label: '困难', color: '#ef4444' },
  { value: 'mixed', label: '混合', color: '#6366f1' },
]
const difficultyStats = computed(() =>
  DIFF_ORDER.map(d => ({
    ...d,
    count: basket.value.filter(q => q.difficulty === d.value).length,
  }))
)
const aiCount = computed(() => basket.value.filter(q => q.source === 'ai').length)
const manualCount = computed(() => basket.value.filter(q => q.source === 'manual').length)

const parseCustomOptions = computed(() => {
  if (customForm.value.type !== 'choice') return []
  return (customForm.value.options || '')
    .split('\n')
    .map((s: string) => s.trim())
    .filter((s: string) => Boolean(s))
    .map((s: string) => s.replace(/^[A-Za-z][.、)）]?\s*/, ''))
})

function moveUp(idx: number) {
  if (idx <= 0) return
  const arr = basket.value
  ;[arr[idx], arr[idx - 1]] = [arr[idx - 1], arr[idx]]
  arr.forEach((q, i) => q.order_num = i + 1)
}
function moveDown(idx: number) {
  if (idx >= basket.value.length - 1) return
  const arr = basket.value
  ;[arr[idx], arr[idx + 1]] = [arr[idx + 1], arr[idx]]
  arr.forEach((q, i) => q.order_num = i + 1)
}
function removeFromBasket(idx: number) {
  basket.value.splice(idx, 1)
  basket.value.forEach((q, i) => q.order_num = i + 1)
}
function clearBasket() {
  ElMessageBox.confirm('确认清空草稿篮？已入库的题目不会被删除，仅移出当前试卷', '提示', { type: 'warning' })
    .then(() => { basket.value = []; ElMessage.success('已清空') })
    .catch(() => {})
}

// ─── 预览 ───
const showPreview = ref(false)

// ─── 发布 ───
const publishForm = ref({ title: '', totalScore: 100, description: '' })
const publishing = ref(false)

watch(basketCount, (n) => {
  publishForm.value.totalScore = totalScore.value || 100
})

async function publishExam() {
  if (basket.value.length === 0) {
    ElMessage.warning('草稿篮为空，请先生成或录入题目')
    return
  }
  // 过滤掉缺少有效 question_id 的题目，避免发布到后端后报错
  const validBasket = basket.value.filter(
    (q) => q && Number.isFinite(Number(q.question_id)) && Number(q.question_id) > 0,
  )
  if (validBasket.length === 0) {
    ElMessage.error('草稿篮中的题目缺少有效ID，请重新生成题目后再发布')
    return
  }
  if (validBasket.length !== basket.value.length) {
    ElMessage.warning(`已忽略 ${basket.value.length - validBasket.length} 道无效题目（缺少题目ID）`)
  }
  if (!publishForm.value.title.trim()) {
    ElMessage.warning('请填写试卷标题')
    return
  }
  publishing.value = true
  try {
    const res = await quizApi.createExam({
      courseId: courseId.value,
      title: publishForm.value.title,
      description: publishForm.value.description,
      totalScore: totalScore.value,
      createdBy: userId,
      questions: validBasket.map((q, i) => ({
        question_id: Number(q.question_id),
        score: q.score,
        order_num: i + 1,
      })),
    })
    const eid = res.data?.exam_id
    ElMessage.success(`试卷已创建（ID: ${eid}），状态为草稿，可在试卷列表发布给学生`)
    basket.value = []
    localStorage.removeItem(draftKey.value)
    sessionStorage.removeItem(draftKey.value)
    publishForm.value = { title: '', totalScore: 100, description: '' }
    showPreview.value = false
    // 新标签页模式：通知源页面刷新并关闭本标签
    notifySourceAndClose()
  } catch (e: any) {
    const msg = e?.response?.data?.detail || e?.message || '未知错误'
    ElMessage.error('发布失败: ' + msg)
  } finally {
    publishing.value = false
  }
}

const draftKey = computed(() => `quiz_basket_draft_${courseId.value}`)

function handleSaveDraft() {
  localStorage.setItem(draftKey.value, JSON.stringify({
    basket: basket.value,
    publishForm: publishForm.value,
  }))
  ElMessage.success('草稿已暂存到本地')
}

function goBack() {
  // 独立标签页模式：直接关闭本标签即可返回源页面
  window.close()
}

// 通知源页面（题库/组卷）刷新，并关闭本出题标签
function notifySourceAndClose() {
  try {
    const evt = `quiz_creator_published_${courseId.value}`
    localStorage.setItem(evt, String(Date.now()))
    localStorage.removeItem(evt)
    localStorage.setItem(evt, String(Date.now()))
  } catch { /* ignore */ }
  // 给源页留出接收 storage 事件的时间
  window.setTimeout(() => window.close(), 600)
}

onMounted(async () => {
  if (!courseValid.value) {
    ElMessage.error('课程 ID 无效，请从题库管理或组卷页进入出题工作台')
    return
  }
  await loadChapterTree()
  // 合并内嵌路由 props 与独立页 URL 透传的 nodeIds，去重后回填选中知识点
  const initial = [...(props.initialNodeIds || []), ...nodeIdsFromSearch()]
  if (initial.length) {
    selectedNodeIds.value = [...new Set(initial)]
  }
  activeTab.value = 'choice'
  // 编辑模式：从列表页带 examId 进入，加载已有试卷题目进草稿篮
  const editExamId = route.query.examId
  if (editExamId) {
    try {
      const res = await quizApi.getExam(Number(editExamId))
      const exam = (res as any).data?.exam || (res as any).data
      if (exam?.questions?.length) {
        basket.value = exam.questions.map((q: any, i: number) => ({
          question_id: q.id,
          type: q.type,
          stem: q.stem,
          answer: q.answer,
          options: typeof q.options === 'string' ? JSON.parse(q.options || '[]') : (q.options || []),
          analysis: q.analysis,
          difficulty: q.difficulty,
          knowledge_point: q.knowledge_point || (q.tags && q.tags[0]) || '',
          score: q.score ?? 5,
        }))
        if (exam.title) publishForm.value.title = exam.title
        ElMessage.success(`已载入试卷「${exam.title}」用于编辑`)
      }
      return
    } catch (e) {
      ElMessage.error('载入试卷失败，请重新从列表进入编辑')
    }
  }
  // 读取草稿：优先 localStorage（跨标签页/关闭保留），兼容旧 sessionStorage 数据
  const saved = localStorage.getItem(draftKey.value) || sessionStorage.getItem(draftKey.value)
  if (saved && basket.value.length === 0) {
    try {
      const parsed = JSON.parse(saved)
      basket.value = Array.isArray(parsed?.basket) ? parsed.basket : []
      if (parsed?.publishForm) publishForm.value = parsed.publishForm
    } catch {
      localStorage.removeItem(draftKey.value)
      sessionStorage.removeItem(draftKey.value)
    }
  }
})
</script>

<template>
  <div class="qc-page">
    <div class="qc-header">
      <div class="qc-title">
        <el-button :icon="ArrowLeft" circle plain @click="goBack" title="返回" />
        <span class="qc-brand-ico"><el-icon :size="18" color="#fff"><Collection /></el-icon></span>
        <span>出题工作台</span>
        <el-tag size="small" type="info" round effect="dark">草稿篮 {{ basketCount }} 题</el-tag>
        <el-tag size="small" type="warning" round effect="dark">合计 {{ totalScore }} 分</el-tag>
      </div>
      <div class="qc-header-actions">
        <el-button :icon="View" class="qc-grad-btn" @click="showPreview = true" :disabled="basketCount === 0">预览试卷</el-button>
        <el-button :icon="Collection" @click="handleSaveDraft" :disabled="basketCount === 0" plain>存草稿</el-button>
      </div>
    </div>

    <!-- ═══ 试卷标题条（整体页面上方）═══ -->
    <div class="qc-titlebar">
      <span class="qc-titlebar-label">📋 试卷标题</span>
      <el-input
        v-model="publishForm.title"
        class="qc-titlebar-input"
        placeholder="请输入试卷标题（发布时使用）"
        size="large"
        clearable
        maxlength="60"
        show-word-limit
      />
      <span v-if="publishForm.title.trim()" class="qc-titlebar-hint">
        {{ basketCount }} 题 · {{ totalScore }} 分
      </span>
    </div>

    <div class="qc-body">
      <!-- ═══ 左栏：知识点 ═══ -->
      <section class="qc-col qc-col--left">
        <div class="qc-col-head">
          <span class="qc-col-title">知识点</span>
          <el-tag size="small" type="primary" round>{{ selectedNodeIds.length }} 已选</el-tag>
        </div>
        <div class="qc-search">
          <el-input v-model="nodeFilter" placeholder="搜索知识点" size="small" :prefix-icon="Search" clearable />
        </div>
        <div class="qc-node-list">
          <div
            v-for="n in filteredNodes"
            :key="n.value"
            class="qc-node-item"
            :class="{
              'is-active': selectedNodeIds.includes(n.value)
            }"
            @click="toggleNode(n.value)"
          >
            <el-icon v-if="selectedNodeIds.includes(n.value)" :size="14" color="#fff"><CircleCheck /></el-icon>
            <span v-else class="qc-node-dot" :style="{ background: '#cbd5e1' }"></span>
            <span class="qc-node-label" :title="n.label">{{ n.label }}</span>
          </div>
          <div v-if="filteredNodes.length === 0" class="qc-empty">无知识点数据</div>
        </div>
        <div class="qc-selected">
          <div class="qc-selected-head" @click="showAddInput = !showAddInput">
            <el-icon :size="12"><Plus /></el-icon>
            <span>添加新知识点</span>
          </div>
          <div v-if="showAddInput" class="qc-add-input">
            <el-input v-model="newKPInput" size="small" placeholder="输入知识点名，回车添加" @keyup.enter="addCustomKP">
              <template #append><el-button :icon="Plus" @click="addCustomKP" /></template>
            </el-input>
          </div>
          <div class="qc-tags">
            <el-tag
              v-for="id in selectedNodeIds"
              :key="id"
              size="small"
              closable
              @close="toggleNode(id)"
            >{{ (nodeOptions.find(o => o.value === id)?.label || '').split(' > ').pop() }}</el-tag>
            <span v-if="selectedNodeIds.length === 0" class="qc-empty-tip">点击上方知识点选择</span>
          </div>
        </div>
      </section>

      <!-- ═══ 中栏：AI 智能出题 ═══ -->
      <section class="qc-col qc-col--mid">
        <div class="qc-col-head">
          <span class="qc-col-title">AI 智能出题</span>
          <span class="qc-col-sub">选中知识点后点击卡片一键生成</span>
        </div>
        <div class="qc-cards">
          <div
            v-for="card in cards"
            :key="card.key"
            class="qc-template-card"
            :style="{ '--card-color': TYPE_COLOR[card.key] }"
          >
            <div class="qc-tc-head">
              <el-icon :size="22"><component :is="card.icon" /></el-icon>
              <span class="qc-tc-name">{{ card.label }}</span>
            </div>
            <div class="qc-tc-config">
              <div class="qc-tc-row">
                <span class="qc-tc-label">数量</span>
                <el-input-number v-model="card.count" :min="1" :max="20" size="small" />
              </div>
              <div class="qc-tc-row">
                <span class="qc-tc-label">难度</span>
                <el-select v-model="card.difficulty" size="small" style="width:96px">
                  <el-option v-for="d in DIFFS" :key="d.value" :label="d.label" :value="d.value" />
                </el-select>
              </div>
            </div>
            <el-button
              type="primary"
              class="qc-tc-gen is-ai-grad"
              :loading="card.loading"
              :icon="card.loading ? Loading : Promotion"
              @click="generateByCard(card)"
            >
              {{ card.loading ? '生成中...' : `生成${card.label}` }}
            </el-button>
          </div>
        </div>

        <!-- ═══ 中栏下段：手动出题（可折叠）═══ -->
        <div class="qc-manual-fold">
          <div class="qc-mf-head" @click="toggleManual">
            <span class="qc-mf-title">📝 手动出题</span>
            <span class="qc-mf-hint">填写题目并加入草稿篮</span>
            <el-icon :size="14" class="qc-mf-arrow" :class="{ 'qc-mf-arrow--open': manualOpen }">
              <ArrowDown />
            </el-icon>
          </div>
          <div v-show="manualOpen" class="qc-mf-body">
            <el-tabs v-model="activeTab" class="qc-tabs" @tab-change="onTabChange">
              <el-tab-pane v-for="t in ['choice','true_false','fill_blank','short_answer']" :key="t" :label="TYPE_LABEL[t]" :name="t" />
            </el-tabs>
            <div class="qc-form">
              <div class="qc-form-item">
                <label>题干</label>
                <el-input v-model="customForm.stem" type="textarea" :rows="3" placeholder="输入题干..." />
              </div>
              <div v-if="customForm.type === 'choice'" class="qc-form-item">
                <label>选项 <span class="qc-hint">每行一个</span></label>
                <el-input v-model="customForm.options" type="textarea" :rows="4" placeholder="A. 选项一&#10;B. 选项二" />
              </div>
              <div class="qc-form-item">
                <label>答案</label>
                <el-input v-model="customForm.answer" placeholder="正确答案" />
              </div>
              <div class="qc-form-item">
                <label>解析</label>
                <el-input v-model="customForm.analysis" type="textarea" :rows="2" />
              </div>
              <div class="qc-form-row">
                <div class="qc-form-item qc-form-item--half">
                  <label>难度</label>
                  <el-select v-model="customForm.difficulty" size="small">
                    <el-option v-for="d in DIFFS.slice(0,3)" :key="d.value" :label="d.label" :value="d.value" />
                  </el-select>
                </div>
                <div class="qc-form-item qc-form-item--half">
                  <label>分值</label>
                  <el-input-number v-model="customForm.score" :min="1" :max="50" size="small" />
                </div>
              </div>
            </div>
            <div class="qc-live-preview" v-if="customForm.stem.trim()">
              <div class="qc-lp-head"><el-icon :size="13"><View /></el-icon><span>实时预览</span></div>
              <div class="qc-lp-body">
                <p class="qc-lp-stem">{{ customForm.stem }}</p>
                <div v-if="customForm.type === 'choice' && parseCustomOptions.length" class="qc-lp-opts">
                  <div v-for="(opt, i) in parseCustomOptions" :key="i" class="qc-lp-opt">{{ opt }}</div>
                </div>
                <div v-if="customForm.answer.trim()" class="qc-lp-ans"><label>答案：</label>{{ customForm.answer }}</div>
              </div>
            </div>
            <el-button
              type="success"
              class="qc-add-basket"
              :icon="Plus"
              :loading="saving"
              @click="addCustomToBasket"
            >录入并加入草稿篮</el-button>
          </div>
        </div>
      </section>

      <!-- ═══ 右栏：试卷构成 ═══ -->
      <section class="qc-col qc-col--right">
        <div class="qc-col-head">
          <span class="qc-col-title">试卷构成</span>
          <el-tag size="small" type="primary" round>{{ basketCount }} 题</el-tag>
        </div>

        <!-- 概览 -->
        <div class="qc-overview">
          <div class="qc-ov-item">
            <span class="qc-ov-num">{{ basketCount }}</span>
            <span class="qc-ov-label">总题数</span>
          </div>
          <div class="qc-ov-item">
            <span class="qc-ov-num qc-ov-num--score">{{ totalScore }}</span>
            <span class="qc-ov-label">总分</span>
          </div>
          <div class="qc-ov-item">
            <span class="qc-ov-num">{{ aiCount }} / {{ manualCount }}</span>
            <span class="qc-ov-label">AI / 手动</span>
          </div>
        </div>

        <!-- 题型分布 -->
        <div class="qc-stat">
          <div class="qc-stat-title">题型分布</div>
          <div v-for="t in typeStats" :key="t.type" class="qc-stat-row">
            <span class="qc-stat-name">{{ t.label }}</span>
            <div class="qc-stat-bar">
              <div
                class="qc-stat-bar-fill"
                :style="{ width: basketCount ? (t.count / basketCount * 100) + '%' : '0%', background: t.color }"
              ></div>
            </div>
            <span class="qc-stat-count">{{ t.count }}</span>
          </div>
        </div>

        <!-- 难度分布 -->
        <div class="qc-stat">
          <div class="qc-stat-title">难度分布</div>
          <div v-for="d in difficultyStats" :key="d.value" class="qc-stat-row">
            <span class="qc-stat-name">{{ d.label }}</span>
            <div class="qc-stat-bar">
              <div
                class="qc-stat-bar-fill"
                :style="{ width: basketCount ? (d.count / basketCount * 100) + '%' : '0%', background: d.color }"
              ></div>
            </div>
            <span class="qc-stat-count">{{ d.count }}</span>
          </div>
        </div>
      </section>
    </div>

    <!-- ═══ 底部草稿篮 ═══ -->
    <div class="qc-basket">
      <div class="qc-basket-head">
        <span class="qc-basket-title">
          <el-icon><Collection /></el-icon>
          草稿篮
          <el-tag size="small" round>{{ basketCount }} 题 / {{ totalScore }} 分</el-tag>
        </span>
        <div class="qc-basket-actions">
          <el-button text type="danger" :icon="Delete" :disabled="basketCount === 0" @click="clearBasket">清空</el-button>
        </div>
      </div>
      <div class="qc-basket-track" v-if="basketCount > 0">
        <div v-for="(q, idx) in basket" :key="q.question_id" class="qc-basket-card" :style="{ '--qc': TYPE_COLOR[q.type] }">
          <div class="qc-bc-top">
            <span class="qc-bi-no">{{ idx + 1 }}</span>
            <el-tag size="small" effect="dark" :style="{ backgroundColor: TYPE_COLOR[q.type], borderColor: TYPE_COLOR[q.type] }">{{ TYPE_LABEL[q.type] || q.type }}</el-tag>
            <el-tag size="small" :type="q.source === 'ai' ? 'primary' : 'success'">{{ q.source === 'ai' ? 'AI' : '手动' }}</el-tag>
            <el-button :icon="Delete" size="small" type="danger" text class="qc-bc-del" @click="removeFromBasket(idx)" />
          </div>
          <div class="qc-bi-stem" :title="q.stem">{{ q.stem }}</div>
          <div class="qc-bc-bottom">
            <span class="qc-bi-score">
              <label>分值</label>
              <el-input-number v-model="q.score" :min="1" :max="50" size="small" controls-position="right" style="width:88px" />
            </span>
            <el-button-group>
              <el-button :icon="ArrowUp" size="small" :disabled="idx === 0" @click="moveUp(idx)" />
              <el-button :icon="ArrowDown" size="small" :disabled="idx === basketCount - 1" @click="moveDown(idx)" />
            </el-button-group>
          </div>
        </div>
      </div>
      <div v-else class="qc-basket-empty">
        <el-icon :size="32" color="#cbd5e1"><Collection /></el-icon>
        <p>草稿篮为空</p>
        <span>从中间手动出题区录入题目，加入草稿篮后在此组卷发布</span>
      </div>
      <div class="qc-publish-bar" v-if="basketCount > 0">
        <div class="qc-publish-form">
          <el-input v-model="publishForm.title" placeholder="试卷标题" size="small" style="width:200px" />
          <el-input v-model="publishForm.description" placeholder="试卷说明（可选）" size="small" style="width:240px" />
        </div>
        <el-button
          type="primary"
          size="default"
          :icon="Promotion"
          :loading="publishing"
          @click="showPreview = true"
        >预览并发布试卷</el-button>
      </div>
    </div>

    <!-- ═══ 预览弹窗 ═══ -->
    <el-dialog v-model="showPreview" title="试卷预览" width="860px" append-to-body class="qc-preview-dialog">
      <div class="qc-preview">
        <h3 class="qc-preview-title">{{ publishForm.title || '未命名试卷' }}</h3>
        <p class="qc-preview-meta">共 {{ basketCount }} 题 · 合计 {{ totalScore }} 分</p>
        <div class="qc-preview-list">
          <div v-for="(q, idx) in basket" :key="q.question_id" class="qc-preview-q">
            <div class="qc-pq-head">
              <span class="qc-pq-no">{{ idx + 1 }}.</span>
              <el-tag size="small" effect="dark" :style="{ backgroundColor: TYPE_COLOR[q.type], borderColor: TYPE_COLOR[q.type] }">{{ TYPE_LABEL[q.type] }}</el-tag>
              <span class="qc-pq-score">({{ q.score }} 分)</span>
            </div>
            <p class="qc-pq-stem">{{ q.stem }}</p>
            <div v-if="q.type === 'choice' && q.options" class="qc-pq-opts">
              <div v-for="(opt, i) in (Array.isArray(q.options) ? q.options : [])" :key="i" class="qc-pq-opt">{{ opt }}</div>
            </div>
            <div class="qc-pq-ans"><label>答案：</label>{{ q.answer }}</div>
            <div v-if="q.analysis" class="qc-pq-ans"><label>解析：</label>{{ q.analysis }}</div>
          </div>
        </div>
      </div>
      <template #footer>
        <el-button @click="showPreview = false">继续编辑</el-button>
        <el-button type="primary" :icon="Promotion" :loading="publishing" @click="publishExam">确认发布为草稿试卷</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.qc-page {
  display: flex; flex-direction: column;
  height: 100%; width: 100%;
  box-sizing: border-box;
  background:
    radial-gradient(1100px 600px at 12% -8%, #e0e7ff 0%, transparent 55%),
    radial-gradient(900px 500px at 100% 0%, #dbeafe 0%, transparent 50%),
    linear-gradient(180deg, #f5f7ff 0%, #eef2fb 100%);
}
.qc-header {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 20px;
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  border-bottom: none;
  box-shadow: 0 6px 20px rgba(79,70,229,.18);
}
.qc-title {
  display: flex; align-items: center; gap: 10px;
  font-weight: 800; font-size: 17px; color: #fff;
  text-shadow: 0 0 16px rgba(255,255,255,.45);
}
.qc-title .qc-brand-ico {
  width: 30px; height: 30px; border-radius: 9px;
  background: rgba(255,255,255,.18); display: inline-flex;
  align-items: center; justify-content: center;
}
.qc-header-actions { display: flex; gap: 10px; }
.qc-header-actions :deep(.el-button) {
  border-radius: 9px; font-weight: 600;
}
.qc-header-actions :deep(.el-button:not(.el-button--primary)) {
  background: rgba(255,255,255,.16); border-color: rgba(255,255,255,.35);
  color: #fff;
}
.qc-header-actions :deep(.el-button:not(.el-button--primary):hover) {
  background: rgba(255,255,255,.28); color: #fff;
}
.qc-header-actions :deep(.el-button .el-icon),
.qc-header-actions :deep(.el-button [class*="el-icon"]) { color: inherit; }

/* 试卷标题条 */
.qc-titlebar {
  display: flex; align-items: center; gap: 12px;
  padding: 10px 18px;
  background: rgba(255,255,255,.85);
  border-bottom: 1px solid #e2e8f0;
  backdrop-filter: blur(8px);
}
.qc-titlebar-label { font-size: 14px; font-weight: 700; color: #1e293b; white-space: nowrap; }
.qc-titlebar-input { width: 420px; max-width: 60vw; }
.qc-titlebar-hint { font-size: 12px; color: #94a3b8; white-space: nowrap; }

.qc-body {
  flex: 1; min-height: 0;
  display: grid;
  grid-template-columns: 220px 1fr 300px;
  gap: 14px;
  padding: 14px 18px;
  overflow: hidden;
}
.qc-col {
  display: flex; flex-direction: column;
  background: rgba(255,255,255,.72);
  border: 1px solid rgba(255,255,255,.55);
  border-radius: 14px;
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 8px 28px rgba(79,70,229,.10);
  overflow: hidden;
}
.qc-grad-btn {
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  border: none; color: #fff; font-weight: 600; border-radius: 9px;
  box-shadow: 0 4px 14px rgba(37,99,235,.35);
}
.qc-grad-btn:hover { filter: brightness(1.06); color: #fff; }
.qc-col--mid {
  background: rgba(255,255,255,.72);
  border: 1px solid rgba(255,255,255,.55);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 8px 28px rgba(79,70,229,.10);
  overflow-y: auto; min-height: 0;
  display: flex; flex-direction: column;
}
/* 右栏：试卷构成 */
.qc-col--right {
  background: rgba(255,255,255,.85);
  overflow-y: auto; min-height: 0;
  padding-bottom: 8px;
}
.qc-col--right::-webkit-scrollbar { width: 6px; }
.qc-col--right::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }
.qc-overview {
  display: flex; gap: 8px; padding: 12px 14px;
  border-bottom: 1px solid #eef0f4;
}
.qc-ov-item {
  flex: 1; text-align: center; background: #f8faff;
  border: 1px solid #eef0f4; border-radius: 10px; padding: 8px 4px;
}
.qc-ov-num { font-size: 18px; font-weight: 800; color: #4f46e5; display: block; }
.qc-ov-num--score { color: #f59e0b; }
.qc-ov-label { font-size: 11px; color: #94a3b8; }
.qc-stat { padding: 10px 14px; border-bottom: 1px solid #eef0f4; }
.qc-stat-title { font-size: 12px; font-weight: 700; color: #475569; margin-bottom: 8px; }
.qc-stat-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.qc-stat-name { width: 40px; font-size: 12px; color: #64748b; flex-shrink: 0; }
.qc-stat-bar { flex: 1; height: 8px; background: #eef0f4; border-radius: 4px; overflow: hidden; }
.qc-stat-bar-fill { height: 100%; border-radius: 4px; transition: width .3s; }
.qc-stat-count { width: 20px; text-align: right; font-size: 12px; font-weight: 700; color: #475569; flex-shrink: 0; }

/* 预览弹窗：蓝渐变头部 + 毛玻璃 body */
.qc-preview-dialog :deep(.el-dialog__header) {
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  padding: 16px 22px; margin: 0;
  border-radius: 12px 12px 0 0;
}
.qc-preview-dialog :deep(.el-dialog__title) {
  color: #fff; font-weight: 800; font-size: 18px;
  text-shadow: 0 0 16px rgba(255,255,255,.45);
}
.qc-preview-dialog :deep(.el-dialog__headerbtn .el-dialog__close) { color: #fff; }
.qc-preview-dialog :deep(.el-dialog__body) {
  background: rgba(255,255,255,.72);
  backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
  padding: 0;
}
.qc-col--mid::-webkit-scrollbar { width: 6px; }
.qc-col--mid::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }

/* AI 智能出题卡片区 */
.qc-cards {
  flex: 1; min-height: 0;
  padding: 14px;
  display: grid;
  grid-template-columns: repeat(auto-fill, 250px);
  grid-auto-rows: 170px;
  gap: 14px;
  justify-content: start;
  align-content: start;
}
.qc-template-card {
  background: #fff; border-radius: 12px; padding: 10px 12px;
  border: 1px solid #e2e8f0; border-left: 4px solid var(--card-color);
  box-shadow: 0 1px 3px rgba(0,0,0,.04);
  transition: all .2s;
  display: flex; flex-direction: column; gap: 8px;
  overflow: hidden;
}
.qc-template-card:hover { box-shadow: 0 6px 18px rgba(99,102,241,.16); transform: translateY(-1px); }
.qc-tc-head { display: flex; align-items: center; gap: 8px; color: var(--card-color); }
.qc-tc-head .el-icon { background: color-mix(in srgb, var(--card-color) 12%, #fff); border-radius: 9px; padding: 5px; }
.qc-tc-name { font-weight: 700; font-size: 14px; color: #1e293b; }
.qc-tc-config { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 10px; }
.qc-tc-row { display: flex; align-items: center; justify-content: space-between; }
.qc-tc-label { font-size: 12px; color: #64748b; }
.qc-tc-gen { width: 100%; margin-top: auto; height: 30px; }
.qc-tc-gen.is-ai-grad {
  background: linear-gradient(135deg, var(--card-color) 0%, color-mix(in srgb, var(--card-color) 72%, #fff) 100%);
  border: none; color: #fff; font-weight: 600;
}
.qc-col-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px; border-bottom: 1px solid #e2e8f0;
}
.qc-col-title { font-weight: 700; font-size: 14px; color: #1e293b; }
.qc-col-sub { font-size: 11px; color: #94a3b8; }

/* 左栏 */
.qc-col--left {
  min-height: 0;
  max-height: calc(100vh - 180px);  /* 顶部 header + padding + 底部安全区 */
  height: 560px;                     /* 兜底固定高度，保证滚动条出现 */
  align-self: start;                 /* grid 中不被 stretch 撑高 */
}
.qc-search { padding: 8px 10px; flex-shrink: 0; }
.qc-node-list {
  flex: 1; min-height: 0; overflow-y: auto; padding: 0 10px 8px;
  scrollbar-width: thin; scrollbar-color: #cbd5e1 transparent;
}
.qc-node-list::-webkit-scrollbar { width: 6px; }
.qc-node-list::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }
.qc-node-list::-webkit-scrollbar { width: 6px; }
.qc-node-list::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }
.qc-node-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 8px; border-radius: 6px; cursor: pointer;
  font-size: 12px; color: #475569; transition: all .15s;
  margin-bottom: 2px;
}
.qc-node-item:hover { background: #e0e7ff; color: #4338ca; }
.qc-node-item.is-active { background: #6366f1; color: #fff; }
.qc-node-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.qc-node-label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.qc-empty { text-align: center; color: #94a3b8; font-size: 12px; padding: 20px 0; }
.qc-selected { border-top: 1px dashed #e2e8f0; padding: 8px 10px; }
.qc-selected-head {
  display: flex; align-items: center; gap: 4px;
  font-size: 12px; color: #6366f1; cursor: pointer; margin-bottom: 6px;
}
.qc-add-input { margin-bottom: 8px; }
.qc-tags { display: flex; flex-wrap: wrap; gap: 4px; max-height: 80px; overflow-y: auto; }
.qc-empty-tip { font-size: 11px; color: #cbd5e1; }

/* 手动录入（折叠体内） */
.qc-tabs { padding: 0 12px; }
.qc-tabs :deep(.el-tabs__header) { margin: 0; }
.qc-form { flex: 1; overflow-y: auto; padding: 8px 12px; }
.qc-form-item { margin-bottom: 10px; }
.qc-form-item > label { display: block; font-size: 12px; color: #64748b; margin-bottom: 4px; font-weight: 600; }
.qc-hint { color: #cbd5e1; font-weight: 400; }
.qc-form-row { display: flex; gap: 10px; }
.qc-form-item--half { flex: 1; }
.qc-add-basket { margin: 8px 12px 12px; }

/* 手动出题折叠（次要入口） */
.qc-manual-fold { margin: 12px; border: 1px solid #e2e6f0; border-radius: 12px; background: #f8f9ff; overflow: hidden; }
.qc-mf-head { display: flex; align-items: center; gap: 8px; padding: 10px 14px; cursor: pointer; transition: background .15s; }
.qc-mf-head:hover { background: #eef1ff; }
.qc-mf-title { font-size: 13px; font-weight: 700; color: #4f46e5; }
.qc-mf-hint { font-size: 11px; color: #b0b6c3; flex: 1; }
.qc-mf-arrow { color: #94a3b8; transition: transform .25s ease; }
.qc-mf-arrow--open { transform: rotate(180deg); }
.qc-mf-body { padding: 0 4px 4px; border-top: 1px solid #eef0f4; max-height: 42vh; overflow-y: auto; }
.qc-mf-body::-webkit-scrollbar { width: 6px; }
.qc-mf-body::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }
.qc-mf-body .qc-form { padding: 10px 12px 0; }

/* 右栏实时预览 */
.qc-live-preview { margin: 0 12px 12px; border: 1px solid #e0e7ff; border-radius: 10px; background: #f8faff; padding: 10px 12px; }
.qc-lp-head { display: flex; align-items: center; gap: 4px; font-size: 12px; font-weight: 700; color: #4f46e5; margin-bottom: 6px; }
.qc-lp-stem { font-size: 13px; color: #1f2330; line-height: 1.6; white-space: pre-wrap; }
.qc-lp-opts { margin: 6px 0 0 4px; }
.qc-lp-opt { font-size: 12px; color: #475569; padding: 1px 0; }
.qc-lp-ans { font-size: 12px; color: #16a34a; margin-top: 6px; }
.qc-lp-ans label { color: #16a34a; font-weight: 600; }

/* 草稿篮（横向滚动） */
.qc-basket {
  border-top: 1px solid #e2e8f0; padding: 10px 16px; background: #fff;
  max-height: 28vh; overflow-y: auto;
}
.qc-basket-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.qc-basket-title { display: flex; align-items: center; gap: 6px; font-weight: 700; font-size: 13px; color: #1e293b; }
.qc-basket-track {
  display: flex; gap: 10px; overflow-x: auto; padding-bottom: 6px;
  scroll-snap-type: x proximity;
}
.qc-basket-track::-webkit-scrollbar { height: 6px; }
.qc-basket-track::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 3px; }
.qc-basket-card {
  flex: 0 0 230px; scroll-snap-align: start;
  border: 1px solid #e2e8f0; border-top: 3px solid var(--qc);
  border-radius: 10px; padding: 10px; background: #fff;
  display: flex; flex-direction: column; gap: 8px;
}
.qc-bc-top { display: flex; align-items: center; gap: 6px; }
.qc-bc-del { margin-left: auto; }
.qc-bi-no { width: 22px; height: 22px; border-radius: 50%; background: #6366f1; color: #fff;
  display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700; flex-shrink: 0; }
.qc-bi-stem { font-size: 12px; color: #475569; line-height: 1.5; max-height: 54px; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.qc-bc-bottom { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.qc-bi-score { display: flex; align-items: center; gap: 4px; }
.qc-bi-score label { font-size: 11px; color: #94a3b8; }
.qc-basket-empty { text-align: center; padding: 24px 0; color: #94a3b8; }
.qc-basket-empty p { margin: 8px 0 4px; font-size: 13px; }
.qc-basket-empty span { font-size: 11px; }
.qc-publish-bar {
  display: flex; align-items: center; justify-content: space-between;
  margin-top: 10px; padding-top: 10px; border-top: 1px dashed #e2e8f0;
}
.qc-publish-form { display: flex; gap: 8px; }

/* 预览 */
.qc-preview { padding: 20px 24px; }
.qc-preview-title { font-size: 22px; font-weight: 700; text-align: center; margin: 0 0 6px; }
.qc-preview-meta { text-align: center; color: #64748b; font-size: 14px; margin: 0 0 18px; }
.qc-preview-list { max-height: 60vh; overflow-y: auto; scrollbar-width: thin; scrollbar-color: #cbd5e1 transparent; }
.qc-preview-list::-webkit-scrollbar { width: 8px; }
.qc-preview-list::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 4px; }
.qc-preview-q { padding: 14px 16px; border: 1px solid #e2e8f0; border-radius: 10px; margin-bottom: 12px; }
.qc-pq-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.qc-pq-no { font-weight: 700; color: #1e293b; font-size: 15px; }
.qc-pq-score { margin-left: auto; color: #f59e0b; font-size: 14px; }
.qc-pq-stem { font-size: 16px; color: #1e293b; line-height: 1.6; margin: 0 0 10px; }
.qc-pq-opts { margin: 6px 0 10px 18px; }
.qc-pq-opt { font-size: 14px; color: #475569; padding: 3px 0; }
.qc-pq-ans { font-size: 14px; color: #475569; padding: 3px 0; line-height: 1.6; }
.qc-pq-ans label { color: #6366f1; font-weight: 600; }
</style>


