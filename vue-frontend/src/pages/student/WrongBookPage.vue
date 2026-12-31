<script setup lang="ts">
import { ref, onMounted, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { quizApi, remediationApi } from '@/api/quiz'
import type {
  WrongBookItem, GradeResult, RemediationBundle,
  RemediationQuestionItem, RemediationSubmitResult, RemediationRetest,
} from '@/types/quiz'
import { formatTime } from '@/utils/format'
import { ElMessage } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const courseId = computed(() => Number(route.params.id))
const filterNodeId = computed(() => typeof route.query.node_id === 'string' ? route.query.node_id : undefined)
const userId = authStore.userId!

const items = ref<WrongBookItem[]>([])
const loading = ref(true)
const redoingId = ref<number | null>(null)
const redoAnswer = ref('')
const redoResult = ref<GradeResult | null>(null)

/* ===== 新增：统计概览（纯前端，不动后端） ===== */
// 已掌握计数：本页会话内「重做正确 / 标记已掌握」的数量
const masteredCount = ref(0)
// 本会话已掌握的题目留档：这些题已被移出 items，但「已掌握」分类要能把它们列出来
const masteredItems = ref<WrongBookItem[]>([])

/* ===== 顶部统计卡：可点击的分类筛选（与题型 Tab 叠加生效） ===== */
type FilterScope = 'all' | 'need_review' | 'mastered'
const filterScope = ref<FilterScope>('all')
/** 再点一次当前分类＝取消、回到「全部」；点「总错题数」永远是全部 */
function selectScope(scope: FilterScope) {
  filterScope.value = (scope !== 'all' && filterScope.value === scope) ? 'all' : scope
}
const scopeEmptyText = computed(() => {
  if (filterScope.value === 'mastered') return '本会话还没有标记为已掌握的题'
  if (filterScope.value === 'need_review') return '暂无待复习错题（错误 ≥ 2 次）'
  return '该题型暂无错题'
})

/* ===== 新增：题型筛选 ===== */
type FilterType = 'all' | 'choice' | 'fill_blank' | 'true_false' | 'short_answer'
const filterType = ref<FilterType>('all')
const filterTabs = [
  { value: 'all', label: '全部' },
  { value: 'choice', label: '选择题' },
  { value: 'fill_blank', label: '填空题' },
  { value: 'true_false', label: '判断题' },
  { value: 'short_answer', label: '简答题' },
] as const

/* ===== 新增：解析展开状态 / 重做答案记录 ===== */
const viewingAnalysis = ref<Set<number>>(new Set())
const redoHistory = ref<Record<number, string>>({})

/**
 * 卡片「你的答案」取值优先级：
 * ① 本次页面内重做的答案（实时）→ ② 后端返回的「最近一次有实际内容的作答」
 * → ③ bundle 里的同一字段。
 * 之前只读 ①，没重做过就恒显示「（暂无记录，重做后展示）」，
 * 学生会误以为「系统说我没作答」。
 */
function myAnswer(item: WrongBookItem): string {
  return (
    redoHistory.value[item.id] ||
    item.student_answer ||
    bundles.value[item.id]?.wrong?.student_answer ||
    '（暂无记录）'
  )
}

/* ===== 题型元信息：标签 + 配色（蓝/紫/橙/绿） ===== */
const TYPE_META: Record<string, { label: string; color: string; bg: string }> = {
  choice: { label: '选择题', color: '#3B82F6', bg: '#DBEAFE' },
  fill_blank: { label: '填空题', color: '#8B5CF6', bg: '#EDE9FE' },
  true_false: { label: '判断题', color: '#F59E0B', bg: '#FEF3C7' },
  short_answer: { label: '简答题', color: '#10B981', bg: '#D1FAE5' },
}
function typeMeta(t?: string) {
  return TYPE_META[t || 'choice'] || TYPE_META.choice
}

// 排序控制：默认按错误次数（多→少）（原有逻辑不动）
type SortKey = 'wrong_desc' | 'wrong_asc' | 'time_desc' | 'time_asc'
const sortKey = ref<SortKey>('wrong_desc')
const sortOptions = [
  { value: 'wrong_desc', label: '错误次数（多→少）' },
  { value: 'wrong_asc', label: '错误次数（少→多）' },
  { value: 'time_desc', label: '时间（近→远）' },
  { value: 'time_asc', label: '时间（远→近）' },
]
const sortedItems = computed<WrongBookItem[]>(() => {
  const arr = [...items.value]
  switch (sortKey.value) {
    case 'wrong_asc':
      arr.sort((a, b) => a.wrong_count - b.wrong_count)
      break
    case 'time_desc':
      arr.sort((a, b) => new Date(b.last_wrong_at).getTime() - new Date(a.last_wrong_at).getTime())
      break
    case 'time_asc':
      arr.sort((a, b) => new Date(a.last_wrong_at).getTime() - new Date(b.last_wrong_at).getTime())
      break
    case 'wrong_desc':
    default:
      arr.sort((a, b) => b.wrong_count - a.wrong_count)
  }
  return arr
})

/* ===== 统计：总错题数 / 待复习 / 各题型数量 ===== */
const needReviewCount = computed(() => items.value.filter(i => i.wrong_count >= 2).length)
const typeCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = { all: items.value.length, choice: 0, fill_blank: 0, true_false: 0, short_answer: 0 }
  for (const it of items.value) {
    const t = it.type || 'choice'
    counts[t] = (counts[t] || 0) + 1
  }
  return counts
})

/* ===== 筛选后的列表（顶部统计分类 + 题型 Tab 叠加过滤，作用在排序结果之上） ===== */
/** 题型维度过滤 */
function byType(list: WrongBookItem[]) {
  if (filterType.value === 'all') return list
  return list.filter(i => (i.type || 'choice') === filterType.value)
}
/** 顶部统计分类维度：「待复习」＝ 错误 ≥ 2 次 */
const scopedItems = computed<WrongBookItem[]>(() => {
  if (filterScope.value === 'need_review') return sortedItems.value.filter(i => i.wrong_count >= 2)
  return sortedItems.value
})
const filteredItems = computed<WrongBookItem[]>(() => byType(scopedItems.value))
/** 「已掌握」分类列表（本会话已掌握，已从 items 移除，单独留档） */
const masteredFiltered = computed<WrongBookItem[]>(() => byType(masteredItems.value))

onMounted(async () => {
  try {
    const res = await quizApi.getWrongBook(userId, courseId.value, filterNodeId.value)
    items.value = res.data || []
  } catch { ElMessage.warning('加载错题本失败') }
  finally { loading.value = false }
  // 卡片在 loading 置 false 后才挂载，深链定位放到列表渲染之后再执行
  await applyDeepLink()
})

/**
 * 深链定位：`?wrong_id=<错题ID>&tab=<detail|diagnosis|explanation|variants>`。
 * 由仪表盘「补救中心 → 查看针对讲解」等入口跳入时，直接展开对应卡片并切到指定标签页。
 * 目标错题不在当前列表（如已订正被过滤）时静默忽略。
 */
async function applyDeepLink() {
  const wrongId = Number(route.query.wrong_id)
  if (!wrongId) return
  const item = items.value.find(i => i.id === wrongId)
  if (!item) return
  const tabs: CardTab[] = ['detail', 'diagnosis', 'explanation', 'variants']
  const tab = String(route.query.tab || 'explanation') as CardTab
  switchTab(item, tabs.includes(tab) ? tab : 'explanation')
  await nextTick()
  document.getElementById(`wb-card-${item.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

// 点击知识点标签跳转到图谱并定位该节点
function knowledgeLabel(name: string, id: string) {
  return name === id && /^kg_[a-f0-9]{16}$/i.test(id) ? '历史知识点（待关联）' : name
}
function goToNode(nodeId: string, name?: string) {
  if (name === nodeId && /^kg_[a-f0-9]{16}$/i.test(nodeId)) {
    ElMessage.info('此历史知识点尚未关联到当前图谱，请教师复核关联。')
    return
  }
  if (!nodeId) return
  router.push({
    path: `/student/course/${courseId.value}/graph`,
    query: { node_id: nodeId },
  })
}

/** 重做提交中标记：请求未返回前锁定按钮，避免重复点击反复提交 */
const redoSubmitting = ref(false)

async function redo(item: WrongBookItem) {
  redoingId.value = item.question_id
  redoAnswer.value = ''
  redoResult.value = null
  redoSubmitting.value = false
}

/** 选项作答键：优先取选项自带的字母前缀（如 "A."），否则按序号生成 A/B/C/D */
const OPTION_LETTERS = 'ABCDEFGH'
function optionKey(index: number, opt: string): string {
  const m = /^([A-Za-z])\s*[.、．:：)]/.exec(opt || '')
  if (m) return m[1].toUpperCase()
  return OPTION_LETTERS[index] || String(index + 1)
}

/**
 * 提交后立刻刷新该错题的数据（错误次数 / 最近错误时间 / 知识点等），无需手动刷新页面。
 * - 错题主体：重新拉列表并按 id 就地合并到原对象，保留卡片展开态与作答态；
 * - 补救包：若该题已加载过补救包，一并用返回体刷新（状态标签 / 达标进度 / 复测调度）。
 * 刷新失败只静默降级，不打断作答流程。
 */
async function refreshWrongItem(item: WrongBookItem) {
  try {
    const res = await quizApi.getWrongBook(userId, courseId.value, filterNodeId.value)
    const latest = (res.data || []).find(i => i.id === item.id)
    if (latest) Object.assign(item, latest)
  } catch { /* 保留本地数据 */ }
  await refreshBundle(item)
}

/** 刷新该题的补救包（状态标签 / 达标进度 / 复测调度 / 诊断等级）；未加载过则跳过 */
async function refreshBundle(item: WrongBookItem) {
  if (!bundles.value[item.id]) return
  try {
    const res = await remediationApi.getBundle(item.id)
    bundles.value = { ...bundles.value, [item.id]: res.data }
  } catch { /* 保留本地数据 */ }
}

async function submitRedo(item: WrongBookItem) {
  // 作答为空 / 正在提交 / 本轮已出判分结果：直接忽略，避免重复提交
  if (!redoAnswer.value || redoSubmitting.value || redoResult.value) return
  redoSubmitting.value = true
  try {
    const res = await quizApi.redoWrongQuestion(item.id, userId, redoAnswer.value)
    redoResult.value = res.data
    // 记录本次重做答案，用于卡片「你的答案」展示
    redoHistory.value[item.id] = redoAnswer.value
    if (res.data?.is_correct) {
      item.is_redo_correct = true
      // 同上：留档给「已掌握」分类
      if (!masteredItems.value.some(i => i.id === item.id)) masteredItems.value.push(item)
      masteredCount.value += 1
      ElMessage.success('重做正确，已从错题本移除！')
      setTimeout(() => {
        items.value = items.value.filter(i => i.id !== item.id)
        redoingId.value = null
        redoResult.value = null
      }, 1500)
    } else {
      // 答错：后端已累加错误次数并刷新最近错误时间，这里立刻回拉数据刷新卡片，免手动刷新页面
      await refreshWrongItem(item)
    }
  } catch { ElMessage.error('提交失败') }
  finally { redoSubmitting.value = false }
}

function cancelRedo() {
  redoingId.value = null
  redoAnswer.value = ''
  redoResult.value = null
  redoSubmitting.value = false
}

/* ===== 新增：标记已掌握（纯前端；后端无独立接口，永久移除请重做正确） ===== */
function markMastered(item: WrongBookItem) {
  // 留档：这一项马上会从 items 移除，但顶部「已掌握」分类要能把它列出来
  if (!masteredItems.value.some(i => i.id === item.id)) masteredItems.value.push(item)
  items.value = items.value.filter(i => i.id !== item.id)
  masteredCount.value += 1
  if (redoingId.value === item.question_id) cancelRedo()
  ElMessage.success('已标记为掌握（本页会话生效，刷新后恢复；如需永久移除请重做正确）')
}

/* ===== 新增：解析展开 / 收起 ===== */
function toggleAnalysis(id: number) {
  const s = new Set(viewingAnalysis.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  viewingAnalysis.value = s
}
function isAnalysisOpen(id: number) { return viewingAnalysis.value.has(id) }

/** 卡片右上角的补救状态（未加载补救包时不展示） */
function remState(item: WrongBookItem): string {
  return bundles.value[item.id]?.remediation_state || ''
}
function remStateLabel(item: WrongBookItem): string {
  return bundles.value[item.id]?.remediation_state_label || ''
}

/* ===== 新增：错误次数圆点可视化（最多 5 个实心） ===== */
function dotCount(c: number) { return Math.min(c, 5) }
/** 严重程度分级：1-2 次蓝、3-4 次橙、≥5 次红（与「待复习 ≥2 次」口径呼应，仅做视觉分级） */
function dotLevel(c: number): 'low' | 'mid' | 'high' {
  if (c >= 5) return 'high'
  if (c >= 3) return 'mid'
  return 'low'
}

/* ============================================================
 * 错题驱动学习闭环：卡片四标签页
 * 错题详情 / 错因诊断 / 针对讲解 / 举一反三
 * 默认停留在「错题详情」，不改动原有重做与解析交互
 * ============================================================ */
type CardTab = 'detail' | 'diagnosis' | 'explanation' | 'variants'
const TAB_META: Array<{ value: CardTab; label: string; icon: string }> = [
  { value: 'detail', label: '错题详情', icon: '📝' },
  { value: 'diagnosis', label: '错因诊断', icon: '🔍' },
  { value: 'explanation', label: '针对讲解', icon: '📖' },
  { value: 'variants', label: '举一反三', icon: '🎯' },
]

const activeTab = ref<Record<number, CardTab>>({})
const bundles = ref<Record<number, RemediationBundle>>({})
const bundleLoading = ref<Record<number, boolean>>({})
const generating = ref<Record<number, boolean>>({})
const variantAnswers = ref<Record<number, Record<number, string>>>({})
const variantResults = ref<Record<number, Record<number, RemediationSubmitResult>>>({})
const submittingVariant = ref<number | null>(null)

type ExplainLevel = 'brief' | 'full' | 'evidence'
const LEVEL_META: Array<{ key: ExplainLevel; label: string }> = [
  { key: 'brief', label: '30 秒速览' },
  { key: 'full', label: '完整讲解' },
  { key: 'evidence', label: '教材原文' },
]
const expandedLevel = ref<Record<number, ExplainLevel>>({})

/** 补救状态配色（与设计方案 7.1 状态机一致） */
const STATE_META: Record<string, { color: string; bg: string }> = {
  pending: { color: '#64748B', bg: '#F1F5F9' },
  diagnosed: { color: '#2563EB', bg: '#DBEAFE' },
  remediating: { color: '#F59E0B', bg: '#FEF3C7' },
  corrected: { color: '#0EA5E9', bg: '#E0F2FE' },
  provisional_passed: { color: '#10B981', bg: '#D1FAE5' },
  stable: { color: '#059669', bg: '#A7F3D0' },
  failed: { color: '#EF4444', bg: '#FEE2E2' },
}
function stateMeta(state?: string) {
  return STATE_META[state || 'pending'] || STATE_META.pending
}

function tabOf(item: WrongBookItem): CardTab {
  return activeTab.value[item.id] || 'detail'
}
function switchTab(item: WrongBookItem, tab: CardTab) {
  activeTab.value = { ...activeTab.value, [item.id]: tab }
  if ((tab === 'diagnosis' || tab === 'explanation' || tab === 'variants') && !bundles.value[item.id]) {
    void loadBundle(item)
  }
  if (tab === 'variants' && !variantAnswers.value[item.id]) {
    variantAnswers.value = { ...variantAnswers.value, [item.id]: {} }
  }
}
function bundleOf(item: WrongBookItem): RemediationBundle | null {
  return bundles.value[item.id] || null
}
function answerOf(wrongId: number, qid: number): string {
  return (variantAnswers.value[wrongId] || {})[qid] || ''
}
function setAnswer(wrongId: number, qid: number, value: string) {
  variantAnswers.value = {
    ...variantAnswers.value,
    [wrongId]: { ...(variantAnswers.value[wrongId] || {}), [qid]: value },
  }
}
function resultOf(wrongId: number, qid: number): RemediationSubmitResult | null {
  return (variantResults.value[wrongId] || {})[qid] || null
}
function levelOf(item: WrongBookItem): ExplainLevel {
  return expandedLevel.value[item.id] || 'brief'
}
function setLevel(item: WrongBookItem, level: ExplainLevel) {
  expandedLevel.value = { ...expandedLevel.value, [item.id]: level }
}

async function loadBundle(item: WrongBookItem) {
  bundleLoading.value = { ...bundleLoading.value, [item.id]: true }
  try {
    const res = await remediationApi.getBundle(item.id)
    bundles.value = { ...bundles.value, [item.id]: res.data }
  } catch {
    ElMessage.warning('补救包加载失败，可稍后重试')
  } finally {
    bundleLoading.value = { ...bundleLoading.value, [item.id]: false }
  }
}

async function generateBundle(item: WrongBookItem, force = false) {
  generating.value = { ...generating.value, [item.id]: true }
  try {
    const res = await remediationApi.generate(item.id, force)
    bundles.value = { ...bundles.value, [item.id]: res.data }
    ElMessage.success(force ? '讲解已重新生成' : '补救包已生成：错因诊断 + 针对讲解 + 3 道举一反三')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '生成失败，请稍后重试')
  } finally {
    generating.value = { ...generating.value, [item.id]: false }
  }
}

/** 补充讲解（举例 / 易混对比）：复用既有 generate 接口，只带 focus 参数，不重算诊断与讲解 */
const focusLoading = ref<Record<string, boolean>>({})

async function generateFocus(item: WrongBookItem, focus: 'example' | 'compare') {
  const key = `${item.id}:${focus}`
  if (focusLoading.value[key]) return
  focusLoading.value = { ...focusLoading.value, [key]: true }
  try {
    const res = await remediationApi.generate(item.id, false, focus)
    bundles.value = { ...bundles.value, [item.id]: res.data }
    ElMessage.success(focus === 'example' ? '举例说明已生成' : '易混对比已生成')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '生成失败，请稍后重试')
  } finally {
    focusLoading.value = { ...focusLoading.value, [key]: false }
  }
}

async function submitVariant(item: WrongBookItem, question: RemediationQuestionItem) {
  const wrongId = item.id
  const answer = answerOf(wrongId, question.question_id)
  if (!answer) {
    ElMessage.warning('请先填写答案')
    return
  }
  submittingVariant.value = question.question_id
  try {
    const retestStarted = bundles.value[wrongId]?.retest?.state === 'started'
    const retestRes = retestStarted
      ? (await remediationApi.submitRetest(wrongId, question.question_id, answer)).data
      : null
    const res = retestRes ?? (await remediationApi.submit(wrongId, question.question_id, answer)).data
    variantResults.value = {
      ...variantResults.value,
      [wrongId]: { ...(variantResults.value[wrongId] || {}), [question.question_id]: res },
    }
    const current = bundles.value[wrongId]
    if (current) {
      bundles.value = {
        ...bundles.value,
        [wrongId]: {
          ...current,
          evaluation: res.evaluation,
          remediation_state: res.remediation_state,
          remediation_state_label: res.remediation_state_label,
          ...(retestRes
            ? { retest: retestRes.retest.finished ? { active: false } : current.retest }
            : {}),
        },
      }
    }
    if (retestRes?.retest.finished) {
      const rate = Math.round(retestRes.retest.correct_rate * 100)
      if (retestRes.retest.passed) {
        ElMessage.success(`间隔复测通过（本轮正确率 ${rate}%），该知识点已稳定掌握！`)
      } else {
        ElMessage.warning(`间隔复测未通过（本轮正确率 ${rate}%），已回流重新补救（补救等级已提高）`)
      }
      // 复测结算会改动状态机与补救等级，回拉补救包让卡片状态标签 / 诊断等级立即同步
      await refreshBundle(item)
    } else if (res.grade.is_correct) {
      ElMessage.success('答对了')
    } else {
      ElMessage.warning('答错了，先看「针对讲解」再试一次')
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '提交失败')
  } finally {
    submittingVariant.value = null
  }
}

/* ===== 间隔复测（设计方案 6.2/7.1）===== */
const startingRetest = ref<Record<number, boolean>>({})

function isRetestStarted(item: WrongBookItem): boolean {
  return bundles.value[item.id]?.retest?.state === 'started'
}

function formatDue(value?: string | null): string {
  return value ? String(value).replace('T', ' ') : ''
}

/** 复测通过线文案：优先用后端透出的 pass_rate（设计方案 7.2 为 80%） */
function retestPassText(retest?: RemediationRetest): string {
  return `${Math.round((retest?.pass_rate ?? 0.8) * 100)}%`
}

async function startRetest(item: WrongBookItem) {
  startingRetest.value = { ...startingRetest.value, [item.id]: true }
  try {
    const res = await remediationApi.startRetest(item.id)
    const current = bundles.value[item.id]
    if (current) {
      bundles.value = {
        ...bundles.value,
        [item.id]: { ...current, retest: res.data.retest },
      }
    }
    ElMessage.success('间隔复测已开始：完成足够题数且全部正确即稳定掌握')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '开始复测失败')
  } finally {
    startingRetest.value = { ...startingRetest.value, [item.id]: false }
  }
}

/** 进入 AI 反向学习：复用既有反向教学页面（按知识点定位） */
function goReverseTeaching(item: WrongBookItem) {
  const nodeId = bundleOf(item)?.wrong.node_ids?.[0]
  if (!nodeId) {
    ElMessage.warning('该错题未关联知识点，无法进入反向教学')
    return
  }
  const node = item.kp_nodes?.find(k => k.id === nodeId)
  router.push({
    path: `/student/course/${courseId.value}/path/reverse-teaching`,
    query: { node_id: nodeId, node_name: node?.name || nodeId },
  })
}
</script>

<template>
  <div class="wrong-book-page">
    <!-- 顶部标题栏 -->
    <div class="wb-header">
      <div class="wb-title-row">
        <h2 class="wb-title">📕 {{ filterNodeId ? '当前知识点错题' : '错题本' }}</h2>
        <span v-if="items.length > 0" class="wb-count-badge">共 {{ items.length }} 题</span>
      </div>
      <el-button v-if="filterNodeId" size="small" class="wb-all-btn" @click="$router.push(`/student/course/${courseId}/wrong-book`)">查看全部错题</el-button>
    </div>

    <div v-if="loading" class="wb-loading">
      <el-icon class="is-loading" :size="28"><Loading /></el-icon>
    </div>

    <!-- 空状态：友好提示页 -->
    <div v-else-if="items.length === 0" class="wb-empty">
      <div class="wb-empty-box">
        <div class="wb-empty-icon">🎉</div>
        <p class="wb-empty-title">没有错题，继续加油！</p>
        <p class="wb-empty-desc">保持练习，把每个知识点都牢牢掌握</p>
      </div>
    </div>

    <div v-else>
      <!-- ① 统计概览卡片（可点击＝分类筛选，与下方题型 Tab 叠加生效） -->
      <div class="wb-stats">
        <div
          class="wb-stat-card"
          :class="{ 'wb-stat-card--active': filterScope === 'all' }"
          role="button"
          tabindex="0"
          title="点击查看全部错题"
          @click="selectScope('all')"
          @keydown.enter="selectScope('all')"
        >
          <div class="wb-stat-value wb-stat-blue">{{ items.length }}</div>
          <div class="wb-stat-label">总错题数</div>
        </div>
        <div
          class="wb-stat-card"
          :class="{ 'wb-stat-card--active wb-stat-card--active-orange': filterScope === 'need_review' }"
          role="button"
          tabindex="0"
          title="点击只看待复习的错题（错误 ≥ 2 次）"
          @click="selectScope('need_review')"
          @keydown.enter="selectScope('need_review')"
        >
          <div class="wb-stat-value wb-stat-orange">{{ needReviewCount }}</div>
          <div class="wb-stat-label">待复习（错误 ≥ 2 次）</div>
        </div>
        <div
          class="wb-stat-card"
          :class="{ 'wb-stat-card--active wb-stat-card--active-green': filterScope === 'mastered' }"
          role="button"
          tabindex="0"
          title="点击只看本会话已掌握的错题"
          @click="selectScope('mastered')"
          @keydown.enter="selectScope('mastered')"
        >
          <div class="wb-stat-value wb-stat-green">{{ masteredCount }}</div>
          <div class="wb-stat-label">已掌握（本页会话）</div>
        </div>
      </div>

      <!-- ② 题型筛选 Tab + 排序 -->
      <div class="wb-toolbar">
        <div class="wb-filter-tabs">
          <button
            v-for="tab in filterTabs"
            :key="tab.value"
            class="wb-filter-tab"
            :class="{ 'wb-filter-tab--active': filterType === tab.value }"
            :style="filterType === tab.value && tab.value !== 'all' ? { background: typeMeta(tab.value).bg, color: typeMeta(tab.value).color, borderColor: typeMeta(tab.value).color } : {}"
            @click="filterType = tab.value"
          >
            {{ tab.label }}
            <span class="wb-filter-count">{{ typeCounts[tab.value] || 0 }}</span>
          </button>
        </div>
        <div class="wb-sort-bar">
          <span class="wb-sort-label">排序</span>
          <el-select v-model="sortKey" size="small" class="wb-sort-select">
            <el-option
              v-for="opt in sortOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </div>
      </div>

      <!-- ③-A「已掌握」分类：本会话标记/重做正确的题（已不在错题列表里，简化只读展示） -->
      <div v-if="filterScope === 'mastered'" class="wb-list">
        <div v-if="masteredFiltered.length === 0" class="wb-empty wb-empty-small">
          📭 {{ scopeEmptyText }}
        </div>
        <div
          v-for="item in masteredFiltered"
          :key="`m-${item.id}`"
          class="wb-card wb-card--mastered"
        >
          <div class="wb-card-top">
            <span
              class="wb-type-tag"
              :style="{ background: typeMeta(item.type).bg, color: typeMeta(item.type).color }"
            >{{ typeMeta(item.type).label }}</span>
            <span class="wb-mastered-badge">✅ 本会话已掌握</span>
          </div>
          <p class="wb-stem">{{ item.stem }}</p>
          <div class="wb-answer-row">
            <span class="wb-answer-label wb-answer-right-label">正确答案</span>
            <span class="wb-answer-text wb-answer-right">{{ item.answer }}</span>
          </div>
        </div>
      </div>

      <!-- 筛选后无结果 -->
      <div v-else-if="filteredItems.length === 0" class="wb-empty wb-empty-small">
        📭 {{ scopeEmptyText }}
      </div>

      <!-- ③ 错题卡片列表 -->
      <div v-else class="wb-list">
        <div
          v-for="item in filteredItems"
          :key="item.id"
          :id="`wb-card-${item.id}`"
          class="wb-card"
          :class="{ 'wb-card-active': redoingId === item.question_id }"
        >
          <!-- 顶部：彩色题型标签 + 错误次数圆点 -->
          <div class="wb-card-top">
            <span
              class="wb-type-tag"
              :style="{ background: typeMeta(item.type).bg, color: typeMeta(item.type).color }"
            >{{ typeMeta(item.type).label }}</span>
            <span class="wb-wrong-count">
              <span class="wb-dots" :class="`wb-dots--${dotLevel(item.wrong_count)}`">
                <span
                  v-for="i in 5"
                  :key="i"
                  class="wb-dot"
                  :class="{ 'wb-dot--on': i <= dotCount(item.wrong_count) }"
                ></span>
                <span v-if="item.wrong_count > 5" class="wb-dot-plus" title="错误次数已超过 5 次">+</span>
              </span>
              错误 <strong>{{ item.wrong_count }}</strong> 次
            </span>
          </div>

          <!-- 四标签页：错题详情 / 错因诊断 / 针对讲解 / 举一反三 -->
          <div class="wb-tabs">
            <button
              v-for="tab in TAB_META"
              :key="tab.value"
              class="wb-tab"
              :class="{ 'wb-tab--active': tabOf(item) === tab.value }"
              @click="switchTab(item, tab.value)"
            >{{ tab.icon }} {{ tab.label }}</button>
            <span
              v-if="remStateLabel(item)"
              class="wb-state-tag"
              :style="{ background: stateMeta(remState(item)).bg, color: stateMeta(remState(item)).color }"
            >{{ remStateLabel(item) }}</span>
          </div>

          <!-- 标签页①：错题详情（原有内容与交互保持不变） -->
          <template v-if="tabOf(item) === 'detail'">
          <!-- 题目 -->
          <p class="wb-stem">{{ item.stem }}</p>

          <!-- 答案对比：你的答案（红） / 正确答案（绿） -->
          <div class="wb-answer-row">
            <span class="wb-answer-label wb-answer-wrong-label">你的答案</span>
            <span class="wb-answer-text wb-answer-wrong">{{ myAnswer(item) }}</span>
          </div>
          <!-- 重做期间隐藏正确答案，避免直接照抄；提交后（有判分结果）重新显示便于对照 -->
          <div v-if="redoingId !== item.question_id || redoResult" class="wb-answer-row">
            <span class="wb-answer-label wb-answer-right-label">正确答案</span>
            <span class="wb-answer-text wb-answer-right">{{ item.answer }}</span>
          </div>

          <!-- 关联知识点（来自题目 question_kp_tags + 已发布图谱名称） -->
          <div class="wb-kp-row">
            <span class="wb-kp-icon">📌</span>
            <div v-if="item.kp_nodes && item.kp_nodes.length" class="wb-kp-tags">
              <span
                v-for="kp in item.kp_nodes"
                :key="kp.id"
                class="wb-kp-tag"
                :title="`查看知识点：${knowledgeLabel(kp.name, kp.id)}`"
                @click="goToNode(kp.id, kp.name)"
              >{{ knowledgeLabel(kp.name, kp.id) }}</span>
            </div>
            <span v-else class="wb-kp-text">关联知识点：暂无关联知识点</span>
          </div>

          <!-- 学习信息：累计错误次数 / 最近错误时间（设计方案 5.1） -->
          <div class="wb-meta-row">
            <span class="wb-meta">❗ 累计错误 <strong>{{ item.wrong_count }}</strong> 次</span>
            <span class="wb-meta" :title="String(item.last_wrong_at || '')">
              🕓 最近错误 {{ item.last_wrong_at ? formatTime(item.last_wrong_at) : '暂无记录' }}
            </span>
          </div>

          <!-- 重做区域（原有逻辑保留；重做时在当前卡片内重新显示题目选项） -->
          <div v-if="redoingId === item.question_id" class="wb-redo-area">
            <div v-if="item.options && item.options.length" class="wb-redo-options">
              <button
                v-for="(opt, i) in item.options"
                :key="i"
                class="wb-redo-option"
                :class="{ 'wb-redo-option--active': redoAnswer === optionKey(i, opt) }"
                :disabled="!!redoResult"
                @click="redoAnswer = optionKey(i, opt)"
              >{{ opt }}</button>
            </div>
            <el-input
              v-if="item.type !== 'short_answer'"
              v-model="redoAnswer"
              placeholder="请输入你的答案..."
              size="small"
              :disabled="!!redoResult"
            />
            <el-input
              v-else
              v-model="redoAnswer"
              type="textarea" :rows="2"
              placeholder="请输入你的回答..."
              :disabled="!!redoResult"
            />
            <div class="wb-redo-actions">
              <el-button
                size="small" class="wb-submit-btn"
                :loading="redoSubmitting"
                :disabled="!redoAnswer || redoSubmitting || !!redoResult"
                @click="submitRedo(item)"
              >
                提交重做
              </el-button>
              <el-button size="small" class="wb-cancel-btn" :disabled="redoSubmitting" @click="cancelRedo">取消</el-button>
            </div>
            <div
              v-if="redoResult"
              class="wb-redo-result"
              :class="redoResult.is_correct ? 'wb-result-correct' : 'wb-result-wrong'"
            >
              {{ redoResult.feedback }}
            </div>
          </div>

          <!-- 操作按钮行：重做（主） / 标记已掌握（次） / 查看解析（文字） -->
          <div v-else class="wb-card-actions">
            <el-button size="small" class="wb-redo-btn" @click="redo(item)">🔄 重做</el-button>
            <el-button size="small" class="wb-master-btn" @click="markMastered(item)">✓ 标记已掌握</el-button>
            <button class="wb-analysis-btn" @click="toggleAnalysis(item.id)">
              {{ isAnalysisOpen(item.id) ? '收起解析 ▲' : '查看解析 ▼' }}
            </button>
          </div>

          <!-- 解析展开区 -->
          <div v-if="isAnalysisOpen(item.id)" class="wb-analysis-panel">
            <p class="wb-analysis-title">📖 解析</p>
            <p class="wb-analysis-content">{{ item.analysis || '暂无解析' }}</p>
          </div>
          </template>

          <!-- 标签页②：错因诊断 -->
          <div v-else-if="tabOf(item) === 'diagnosis'" class="wb-tab-panel">
            <template v-for="b in [bundleOf(item)]" :key="`diag-${item.id}`">
              <div v-if="!b" class="wb-panel-tip">补救包加载中…</div>
              <div v-else-if="!b.diagnosis" class="wb-panel-empty">
                <p class="wb-panel-empty-text">
                  还没有错因诊断。生成补救包后，系统会结合你的作答、知识点定义与教材证据分析错在哪里。
                </p>
                <el-button
                  size="small" class="wb-gen-btn" :loading="generating[item.id]"
                  @click="generateBundle(item)"
                >生成补救包（诊断 + 讲解 + 举一反三）</el-button>
              </div>
              <div v-else class="wb-diag">
                <div class="wb-diag-head">
                  <span class="wb-diag-type">{{ b.diagnosis.error_type }}</span>
                  <span class="wb-diag-level">补救等级 {{ b.diagnosis.remediation_level }} / 3</span>
                  <span class="wb-diag-conf">置信度 {{ Math.round(b.diagnosis.confidence * 100) }}%</span>
                </div>
                <p class="wb-diag-text">{{ b.diagnosis.diagnosis }}</p>
                <p v-if="b.diagnosis.low_confidence" class="wb-diag-warn">
                  {{ b.diagnosis.source === 'ai' ? 'AI 推断，仅供参考' : '系统规则推断，仅供参考' }}
                </p>
                <div v-if="(b.diagnosis.missing_nodes || []).length" class="wb-diag-block">
                  <p class="wb-block-title">可能缺失的前置知识</p>
                  <div class="wb-kp-tags">
                    <span
                      v-for="n in b.diagnosis.missing_nodes" :key="n.id"
                      class="wb-kp-tag" :title="`查看知识点：${knowledgeLabel(n.name, n.id)}`"
                      @click="goToNode(n.id, n.name)"
                    >{{ knowledgeLabel(n.name, n.id) }} ↗</span>
                  </div>
                </div>
                <div v-if="(b.diagnosis.evidence || []).length" class="wb-diag-block">
                  <p class="wb-block-title">诊断依据</p>
                  <ul class="wb-evidence">
                    <li v-for="(e, i) in b.diagnosis.evidence" :key="i">{{ e }}</li>
                  </ul>
                </div>
                <div class="wb-panel-actions">
                  <el-button
                    size="small" class="wb-ghost-btn"
                    :disabled="!b.wrong.node_ids.length"
                    @click="goToNode(b.wrong.node_ids[0])"
                  >🔗 前往图谱查看</el-button>
                  <el-button size="small" class="wb-ghost-btn" @click="goReverseTeaching(item)">
                    🔁 进入 AI 反向学习
                  </el-button>
                  <el-button
                    size="small" class="wb-ghost-btn" :loading="generating[item.id]"
                    @click="generateBundle(item, true)"
                  >↻ 重新诊断</el-button>
                </div>
              </div>
            </template>
          </div>

          <!-- 标签页③：针对讲解（30 秒速览 / 完整讲解 / 教材原文） -->
          <div v-else-if="tabOf(item) === 'explanation'" class="wb-tab-panel">
            <template v-for="b in [bundleOf(item)]" :key="`exp-${item.id}`">
              <div v-if="!b" class="wb-panel-tip">补救包加载中…</div>
              <div v-else-if="!b.package" class="wb-panel-empty">
                <p class="wb-panel-empty-text">
                  生成补救包后，这里会给出三层讲解：先看 30 秒速览，再看完整讲解，
                  最后核对教材原文与图谱关系。
                </p>
                <el-button
                  size="small" class="wb-gen-btn" :loading="generating[item.id]"
                  @click="generateBundle(item)"
                >生成补救包</el-button>
              </div>
              <div v-else class="wb-exp">
                <p v-if="b.package.cause_summary" class="wb-exp-cause">
                  错因速览：{{ b.package.cause_summary }}
                </p>
                <div class="wb-level-tabs">
                  <button
                    v-for="lv in LEVEL_META"
                    :key="lv.key"
                    class="wb-level-tab"
                    :class="{ 'wb-level-tab--active': levelOf(item) === lv.key }"
                    @click="setLevel(item, lv.key)"
                  >{{ lv.label }}</button>
                </div>
                <div class="wb-level-body">
                  <p v-if="levelOf(item) === 'brief'" class="wb-level-text">
                    {{ b.package.brief_explanation || '暂无内容' }}
                  </p>
                  <p v-else-if="levelOf(item) === 'full'" class="wb-level-text">
                    {{ b.package.full_explanation || '暂无内容' }}
                  </p>
                  <p v-else class="wb-level-text">
                    {{ b.package.evidence || '教材未给出该结论的直接表述' }}
                  </p>
                </div>
                <!-- 补充讲解：举例说明 / 易混对比（设计方案 5.3 的两个入口，独立存储不覆盖主打解） -->
                <div v-if="b.package.focus_notes?.example" class="wb-focus-block">
                  <p class="wb-focus-title">💡 举例说明</p>
                  <p class="wb-focus-text">{{ b.package.focus_notes.example }}</p>
                </div>
                <div v-if="b.package.focus_notes?.compare" class="wb-focus-block">
                  <p class="wb-focus-title">⚖️ 易混对比</p>
                  <p class="wb-focus-text">{{ b.package.focus_notes.compare }}</p>
                </div>
                <p v-if="b.reverse_teaching_goal" class="wb-exp-goal">
                  反向学习目标：{{ b.reverse_teaching_goal }}
                </p>
                <div class="wb-panel-actions">
                  <el-button
                    size="small" class="wb-ghost-btn"
                    :disabled="!b.wrong.node_ids.length"
                    @click="goToNode(b.wrong.node_ids[0])"
                  >🔗 查看图谱关系</el-button>
                  <el-button size="small" class="wb-ghost-btn" @click="goReverseTeaching(item)">
                    🔁 换我讲给 AI 听
                  </el-button>
                  <el-button
                    size="small" class="wb-ghost-btn" :loading="generating[item.id]"
                    @click="generateBundle(item, true)"
                  >↻ 换一种方式讲</el-button>
                  <el-button
                    size="small" class="wb-ghost-btn"
                    :loading="!!focusLoading[`${item.id}:example`]"
                    @click="generateFocus(item, 'example')"
                  >💡 给我举例</el-button>
                  <el-button
                    size="small" class="wb-ghost-btn"
                    :loading="!!focusLoading[`${item.id}:compare`]"
                    @click="generateFocus(item, 'compare')"
                  >⚖️ 对比易混知识</el-button>
                </div>
              </div>
            </template>
          </div>

          <!-- 标签页④：举一反三（同构 / 变式 / 迁移，达标需 ≥3 题且 ≥80%） -->
          <div v-else class="wb-tab-panel">
            <template v-for="b in [bundleOf(item)]" :key="`var-${item.id}`">
              <div v-if="!b" class="wb-panel-tip">补救包加载中…</div>
              <div v-else-if="!b.questions.length" class="wb-panel-empty">
                <p class="wb-panel-empty-text">
                  生成补救包后，会针对这道错题给出 3 道练习：同构题 → 变式题 → 迁移题。
                </p>
                <el-button
                  size="small" class="wb-gen-btn" :loading="generating[item.id]"
                  @click="generateBundle(item)"
                >生成补救包</el-button>
              </div>
              <div v-else class="wb-variants">
                <div class="wb-eval-bar">
                  <span>已作答 {{ b.evaluation.total }} 题</span>
                  <span>正确率 {{ Math.round(b.evaluation.correct_rate * 100) }}%</span>
                  <span>连续答对 {{ b.evaluation.streak }} 题</span>
                  <span
                    class="wb-eval-state"
                    :class="b.evaluation.passed ? 'wb-eval-pass' : 'wb-eval-pending'"
                  >
                    {{ b.evaluation.passed
                      ? '已达标（临时通过）'
                      : `未达标：需 ≥${b.evaluation.min_questions} 题且 ≥${Math.round(b.evaluation.threshold * 100)}%` }}
                  </span>
                </div>
                <!-- 仍容易出错的题型（设计方案 5.4；由后端 evaluate_remediation 的 weak_types 提供） -->
                <p
                  v-if="b.evaluation.weak_types && b.evaluation.weak_types.length"
                  class="wb-weak-tip"
                >
                  ⚠️ 仍易错题型：
                  <span
                    v-for="w in b.evaluation.weak_types"
                    :key="w.type"
                    class="wb-weak-tag"
                  >{{ typeMeta(w.type).label }} · 正确率 {{ Math.round(w.correct_rate * 100) }}%</span>
                </p>

                <!-- 间隔复测面板（临时通过 24h 后开放，设计方案 6.2/7.1） -->
                <div
                  v-if="b.remediation_state === 'provisional_passed' && b.retest?.active"
                  class="wb-retest-panel"
                >
                  <p v-if="b.retest.state === 'waiting'" class="wb-retest-tip">
                    🕓 已临时通过。间隔复测将于 {{ formatDue(b.retest.due_at) }} 开放（临时通过 24 小时后），按期巩固才能真正掌握。
                  </p>
                  <template v-else-if="b.retest.state === 'ready'">
                    <p class="wb-retest-tip">
                      ✅ 复测时间已到：完成 ≥{{ b.retest.min_questions }} 题且正确率达到 {{ retestPassText(b.retest) }} 即记为「稳定掌握」；未达标会回流为「待重新补救」。
                    </p>
                    <el-button
                      size="small" class="wb-submit-btn"
                      :loading="startingRetest[item.id]"
                      @click="startRetest(item)"
                    >开始间隔复测（第 {{ b.retest.round }} 轮）</el-button>
                  </template>
                  <p v-else class="wb-retest-tip">
                    🔁 间隔复测进行中（第 {{ b.retest.round }} 轮）：完成 ≥{{ b.retest.min_questions }} 题且正确率达到 {{ retestPassText(b.retest) }} 即稳定掌握。
                  </p>
                </div>

                <div v-for="q in b.questions" :key="q.question_id" class="wb-variant-card">
                  <div class="wb-variant-top">
                    <span class="wb-variant-tag">{{ q.variant_label }}</span>
                    <span class="wb-variant-order">第 {{ q.order_num }} 题</span>
                  </div>
                  <p class="wb-variant-stem">{{ q.stem }}</p>
                  <ul v-if="q.options && q.options.length" class="wb-variant-options">
                    <li v-for="(opt, i) in q.options" :key="i">{{ opt }}</li>
                  </ul>
                  <div class="wb-variant-answer">
                    <el-input
                      v-if="q.type !== 'short_answer'"
                      size="small"
                      :model-value="answerOf(item.id, q.question_id)"
                      placeholder="请输入你的答案..."
                      :disabled="!!resultOf(item.id, q.question_id)"
                      @update:model-value="(v: string) => setAnswer(item.id, q.question_id, v)"
                    />
                    <el-input
                      v-else
                      type="textarea" :rows="2" size="small"
                      :model-value="answerOf(item.id, q.question_id)"
                      placeholder="请输入你的回答..."
                      :disabled="!!resultOf(item.id, q.question_id)"
                      @update:model-value="(v: string) => setAnswer(item.id, q.question_id, v)"
                    />
                    <el-button
                      size="small" class="wb-submit-btn"
                      :loading="submittingVariant === q.question_id"
                      :disabled="!answerOf(item.id, q.question_id) || !!resultOf(item.id, q.question_id)"
                      @click="submitVariant(item, q)"
                    >提交</el-button>
                  </div>
                  <div
                    v-if="resultOf(item.id, q.question_id)"
                    class="wb-variant-result"
                    :class="resultOf(item.id, q.question_id)?.grade.is_correct ? 'wb-result-correct' : 'wb-result-wrong'"
                  >
                    {{ resultOf(item.id, q.question_id)?.grade.feedback || '已提交' }}
                  </div>
                </div>

                <p class="wb-variant-note">
                  原题重做正确只记为「已订正」；这里达到 {{ Math.round(b.evaluation.threshold * 100) }}%
                  才记为「已临时通过」，稳定掌握还需要后续间隔复测。
                </p>
              </div>
            </template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* === 错题本页面 — 蓝白主色调（升级版） === */
.wrong-book-page {
  background: #EFF6FF;
  min-height: 100%;
  padding: 20px 24px;
}

/* 顶部标题栏 */
.wb-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}
.wb-title-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
}
.wb-title {
  font-size: 28px;
  font-weight: 700;
  color: #1E293B;
  margin: 0;
}
.wb-count-badge {
  font-size: 14px;
  font-weight: 600;
  color: #2563EB;
  background: #DBEAFE;
  padding: 2px 14px;
  border-radius: 20px;
}
.wb-all-btn {
  border-color: #2563EB !important;
  color: #2563EB !important;
  border-radius: 8px;
}
.wb-all-btn:hover {
  background: #DBEAFE !important;
}

/* 加载 / 空状态 */
.wb-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 80px 0;
  color: #2563EB;
}
.wb-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 60px 0;
}
.wb-empty-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  background: #FFFFFF;
  border-radius: 20px;
  padding: 48px 64px;
  box-shadow: 0 4px 24px rgba(37, 99, 235, 0.10);
}
.wb-empty-icon {
  font-size: 56px;
  margin-bottom: 12px;
}
.wb-empty-title {
  font-size: 20px;
  font-weight: 700;
  color: #1E293B;
  margin: 0 0 6px;
}
.wb-empty-desc {
  font-size: 14px;
  color: #94A3B8;
  margin: 0;
}
.wb-empty-small {
  padding: 40px 0;
  font-size: 16px;
  color: #94A3B8;
}

/* ① 统计概览卡片 */
.wb-stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.wb-stat-card {
  background: #FFFFFF;
  border-radius: 16px;
  padding: 18px 24px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  border: 1px solid #DBEAFE;
  display: flex;
  align-items: center;
  justify-content: space-between;
  /* 这三张卡现在是可以点的分类筛选 */
  cursor: pointer;
  user-select: none;
  transition: box-shadow 0.2s, transform 0.15s, border-color 0.2s, background 0.2s;
}
.wb-stat-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 6px 20px rgba(37, 99, 235, 0.16);
}
.wb-stat-card:focus-visible {
  outline: 2px solid #2563EB;
  outline-offset: 2px;
}
/* 选中态：按分类用对应主色描边 + 淡色底，一眼看出当前筛的是哪一类 */
.wb-stat-card--active {
  border-color: #2563EB;
  background: #F5F9FF;
  box-shadow: 0 6px 20px rgba(37, 99, 235, 0.18);
}
.wb-stat-card--active-orange {
  border-color: #F59E0B;
  background: #FFFBF3;
  box-shadow: 0 6px 20px rgba(245, 158, 11, 0.18);
}
.wb-stat-card--active-green {
  border-color: #10B981;
  background: #F3FCF8;
  box-shadow: 0 6px 20px rgba(16, 185, 129, 0.18);
}

/* 「已掌握」分类下的只读卡片与徽章 */
.wb-card--mastered {
  border-color: #BBF7D0;
  background: linear-gradient(180deg, #F7FEFB, #FFFFFF);
}
.wb-mastered-badge {
  font-size: 12px;
  font-weight: 700;
  color: #059669;
  background: #ECFDF5;
  border: 1px solid #A7F3D0;
  border-radius: 999px;
  padding: 3px 10px;
}
.wb-stat-value {
  font-size: 36px;
  font-weight: 800;
  line-height: 1.1;
  font-family: 'Segoe UI', system-ui, sans-serif;
}
.wb-stat-blue { color: #2563EB; }
.wb-stat-orange { color: #F59E0B; }
.wb-stat-green { color: #10B981; }
.wb-stat-label {
  font-size: 13px;
  color: #475569;
  font-weight: 500;
  max-width: 130px;
  text-align: right;
  line-height: 1.4;
}

/* ② 工具栏：筛选 Tab + 排序 */
.wb-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}
.wb-filter-tabs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.wb-filter-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #FFFFFF;
  border: 1px solid #DBEAFE;
  border-radius: 10px;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 500;
  color: #475569;
  cursor: pointer;
  transition: all 0.2s ease;
}
.wb-filter-tab:hover {
  border-color: #93C5FD;
  color: #2563EB;
}
.wb-filter-tab--active {
  background: #DBEAFE !important;
  color: #2563EB !important;
  border-color: #2563EB !important;
  font-weight: 600;
}
.wb-filter-count {
  background: rgba(255, 255, 255, 0.85);
  border-radius: 20px;
  padding: 0 8px;
  font-size: 12px;
  font-weight: 700;
  line-height: 18px;
}
.wb-filter-tab--active .wb-filter-count {
  background: rgba(255, 255, 255, 0.9);
}
.wb-sort-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}
.wb-sort-label {
  font-size: 14px;
  color: #94A3B8;
  font-weight: 500;
}
:deep(.wb-sort-select .el-input__wrapper) {
  border: 1px solid #2563EB;
  border-radius: 8px;
  box-shadow: none;
}
:deep(.wb-sort-select .el-input__wrapper:hover) {
  border-color: #1D4ED8;
}

/* ③ 错题卡片 */
.wb-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.wb-card {
  background: #FFFFFF;
  border-radius: 16px;
  box-shadow: 0 2px 12px rgba(37, 99, 235, 0.08);
  padding: 20px 24px;
  transition: box-shadow 0.2s, transform 0.2s;
  border: 1px solid transparent;
}
.wb-card:hover {
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.14);
  transform: translateY(-1px);
}
.wb-card-active {
  border: 2px solid #2563EB;
  box-shadow: 0 4px 20px rgba(37, 99, 235, 0.16);
}

/* 卡片顶部：题型标签 + 错误次数 */
.wb-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.wb-type-tag {
  display: inline-block;
  padding: 3px 14px;
  border-radius: 20px;
  font-size: 13px;
  font-weight: 600;
}
.wb-wrong-count {
  font-size: 13px;
  color: #94A3B8;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.wb-wrong-count strong {
  color: #2563EB;
  font-size: 16px;
  font-weight: 700;
}
/* 错误次数圆点可视化 ●●●○○：最多点亮 5 个；颜色按严重程度分级（1-2 次蓝 / 3-4 次橙 / ≥5 次红），超过 5 次在点后加「+」 */
.wb-dots {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.wb-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #E2E8F0;
  display: inline-block;
}
.wb-dot--on {
  background: #2563EB;
}
.wb-dots--mid .wb-dot--on {
  background: #F59E0B;
}
.wb-dots--high .wb-dot--on {
  background: #EF4444;
}
.wb-dot-plus {
  margin-left: 1px;
  color: #EF4444;
  font-size: 12px;
  font-weight: 800;
  line-height: 1;
}

/* 题目 */
.wb-stem {
  font-size: 15px;
  color: #1E293B;
  margin: 0 0 12px;
  line-height: 1.6;
}

/* 答案对比行 */
.wb-answer-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 6px;
}
.wb-answer-label {
  flex-shrink: 0;
  font-size: 13px;
  font-weight: 600;
  padding: 1px 10px;
  border-radius: 6px;
}
.wb-answer-wrong-label {
  background: #FEE2E2;
  color: #EF4444;
}
.wb-answer-right-label {
  background: #D1FAE5;
  color: #10B981;
}
.wb-answer-text {
  font-size: 14px;
  line-height: 1.5;
}
.wb-answer-wrong {
  color: #EF4444;
  font-weight: 500;
}
.wb-answer-right {
  color: #10B981;
  font-weight: 600;
}

/* 关联知识点 */
.wb-kp-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 8px 0 4px;
  padding-top: 8px;
  border-top: 1px dashed #E2E8F0;
}
.wb-kp-icon { font-size: 12px; }
.wb-kp-text {
  font-size: 12px;
  color: #94A3B8;
}
.wb-kp-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.wb-kp-tag {
  padding: 2px 10px;
  font-size: 12px;
  line-height: 20px;
  border-radius: 999px;
  background: #EFF6FF;
  color: #2563EB;
  border: 1px solid #BFDBFE;
  cursor: pointer;
  transition: all .15s;
}
.wb-kp-tag:hover {
  background: #DBEAFE;
  border-color: #60A5FA;
}

/* 学习信息行：累计错误次数 / 最近错误时间 */
.wb-meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin: 8px 0 0;
}
.wb-meta {
  font-size: 12px;
  color: #94A3B8;
}
.wb-meta strong {
  color: #2563EB;
  font-weight: 700;
}

/* 重做区域（原有样式微调） */
.wb-redo-area {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid #DBEAFE;
}
/* 重做选项：点击选项即作答（填入答案输入框） */
.wb-redo-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}
.wb-redo-option {
  text-align: left;
  padding: 6px 12px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #fff;
  font-size: 13px;
  color: #475569;
  line-height: 1.5;
  cursor: pointer;
  transition: border-color .15s, background .15s, color .15s;
}
.wb-redo-option:hover:not(:disabled) {
  border-color: #93C5FD;
  background: #F0F6FF;
}
.wb-redo-option--active {
  border-color: #2563EB;
  background: #DBEAFE;
  color: #2563EB;
  font-weight: 600;
}
.wb-redo-option:disabled {
  cursor: default;
  opacity: .85;
}
.wb-redo-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.wb-submit-btn {
  background: linear-gradient(135deg, #2563EB, #1D4ED8) !important;
  border: none !important;
  color: #fff !important;
  border-radius: 8px !important;
  font-weight: 600;
}
.wb-submit-btn:hover {
  opacity: 0.9;
}
.wb-submit-btn.is-disabled {
  opacity: 0.5;
}
.wb-cancel-btn {
  border-color: #2563EB !important;
  color: #2563EB !important;
  border-radius: 8px !important;
}
.wb-cancel-btn:hover {
  background: #DBEAFE !important;
}
.wb-redo-result {
  margin-top: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 13px;
}
.wb-result-correct {
  background: #D1FAE5;
  color: #059669;
}
.wb-result-wrong {
  background: #FFF0F0;
  color: #E8636F;
}

/* 操作按钮行：重做（主）/ 标记已掌握（次）/ 查看解析（文字） */
.wb-card-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid #EFF6FF;
}
.wb-redo-btn {
  background: linear-gradient(135deg, #2563EB, #1D4ED8) !important;
  border: none !important;
  color: #fff !important;
  border-radius: 8px !important;
  font-weight: 600;
  flex-shrink: 0;
}
.wb-redo-btn:hover {
  opacity: 0.9;
}
.wb-master-btn {
  background: #D1FAE5 !important;
  border: 1px solid #10B981 !important;
  color: #059669 !important;
  border-radius: 8px !important;
  font-weight: 600;
  flex-shrink: 0;
}
.wb-master-btn:hover {
  background: #A7F3D0 !important;
}
.wb-analysis-btn {
  border: none;
  background: transparent;
  color: #2563EB;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  padding: 6px 8px;
  border-radius: 6px;
  transition: background 0.2s;
  margin-left: auto;
}
.wb-analysis-btn:hover {
  background: #DBEAFE;
}

/* 解析展开区 */
.wb-analysis-panel {
  margin-top: 12px;
  padding: 12px 16px;
  background: #F8FAFF;
  border: 1px solid #DBEAFE;
  border-radius: 10px;
}
.wb-analysis-title {
  font-size: 13px;
  font-weight: 700;
  color: #2563EB;
  margin: 0 0 6px;
}
.wb-analysis-content {
  font-size: 14px;
  color: #475569;
  line-height: 1.7;
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}

/* ============================================================
   错题驱动学习闭环：四标签页与补救面板
   ============================================================ */
.wb-tabs {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 12px 0 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid #EEF2F7;
  flex-wrap: wrap;
}
.wb-tab {
  border: none;
  background: transparent;
  padding: 5px 12px;
  border-radius: 8px;
  font-size: 13px;
  color: #64748B;
  cursor: pointer;
  transition: background .16s, color .16s;
}
.wb-tab:hover { background: #F1F5F9; color: #334155; }
.wb-tab--active { background: #DBEAFE; color: #2563EB; font-weight: 600; }
.wb-state-tag {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 999px;
}

.wb-tab-panel { animation: wb-fade .18s ease; }
@keyframes wb-fade {
  from { opacity: 0; transform: translateY(2px); }
  to { opacity: 1; transform: none; }
}

.wb-panel-tip, .wb-panel-empty { padding: 14px 0; }
.wb-panel-empty-text { font-size: 13px; color: #64748B; line-height: 1.7; margin: 0 0 10px; }
.wb-gen-btn { background: #2563EB; border-color: #2563EB; color: #fff; }
.wb-panel-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
.wb-ghost-btn { border-color: #CBD5E1; color: #475569; background: #fff; }

/* 错因诊断 */
.wb-diag-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.wb-diag-type {
  font-size: 13px;
  font-weight: 700;
  color: #B45309;
  background: #FEF3C7;
  padding: 3px 12px;
  border-radius: 8px;
}
.wb-diag-level, .wb-diag-conf { font-size: 12px; color: #64748B; }
.wb-diag-text { font-size: 14px; color: #334155; line-height: 1.7; margin: 0 0 8px; }
.wb-diag-warn { font-size: 12px; color: #B45309; margin: 0 0 8px; }
.wb-diag-block { margin-top: 10px; }
.wb-block-title { font-size: 13px; font-weight: 600; color: #475569; margin: 0 0 6px; }
.wb-evidence { margin: 0; padding-left: 18px; font-size: 13px; color: #64748B; line-height: 1.7; }

/* 针对讲解 */
.wb-exp-cause {
  font-size: 13px;
  color: #1E293B;
  background: #F8FAFF;
  border-left: 3px solid #2563EB;
  padding: 8px 12px;
  border-radius: 6px;
  margin: 0 0 12px;
}
.wb-level-tabs { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
.wb-level-tab {
  border: 1px solid #E2E8F0;
  background: #fff;
  color: #64748B;
  padding: 4px 12px;
  border-radius: 8px;
  font-size: 12px;
  cursor: pointer;
}
.wb-level-tab--active {
  border-color: #2563EB;
  color: #2563EB;
  background: #F0F6FF;
  font-weight: 600;
}
.wb-level-body {
  background: #FAFBFD;
  border: 1px solid #EEF2F7;
  border-radius: 10px;
  padding: 12px 14px;
}
.wb-level-text {
  font-size: 14px;
  color: #334155;
  line-height: 1.75;
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
.wb-exp-goal { font-size: 12px; color: #0EA5E9; margin: 10px 0 0; }
/* 补充讲解：举例说明 / 易混对比（设计方案 5.3） */
.wb-focus-block {
  margin-top: 10px;
  padding: 10px 14px;
  border-radius: 10px;
  background: #F5F3FF;
  border: 1px solid #DDD6FE;
}
.wb-focus-title {
  font-size: 13px;
  font-weight: 700;
  color: #6D28D9;
  margin: 0 0 6px;
}
.wb-focus-text {
  font-size: 14px;
  color: #334155;
  line-height: 1.75;
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 举一反三 */
.wb-eval-bar {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 13px;
  color: #64748B;
  margin-bottom: 12px;
}
.wb-eval-state { font-weight: 600; }
.wb-eval-pass { color: #10B981; }
.wb-eval-pending { color: #F59E0B; }
/* 仍易错题型提示 */
.wb-weak-tip {
  font-size: 12px;
  color: #B45309;
  margin: 0 0 12px;
  line-height: 1.8;
}
.wb-weak-tag {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 10px;
  border-radius: 999px;
  background: #FEF3C7;
  color: #B45309;
  font-weight: 600;
}
.wb-variant-card {
  border: 1px solid #EEF2F7;
  border-radius: 10px;
  padding: 12px 14px;
  margin-bottom: 10px;
  background: #fff;
}
.wb-variant-top { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.wb-variant-tag {
  font-size: 12px;
  font-weight: 600;
  color: #2563EB;
  background: #DBEAFE;
  padding: 2px 10px;
  border-radius: 6px;
}
.wb-variant-order { font-size: 12px; color: #94A3B8; }
.wb-variant-stem { font-size: 14px; color: #1E293B; line-height: 1.6; margin: 0 0 6px; }
.wb-variant-options {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 13px;
  color: #475569;
  line-height: 1.8;
}
.wb-variant-answer { display: flex; gap: 8px; align-items: flex-start; }
.wb-variant-result {
  margin-top: 8px;
  font-size: 13px;
  padding: 8px 12px;
  border-radius: 8px;
  line-height: 1.6;
}
.wb-variant-note { font-size: 12px; color: #94A3B8; margin: 8px 0 0; line-height: 1.6; }

/* 间隔复测面板 */
.wb-retest-panel {
  border: 1px solid #A7F3D0;
  background: #F0FDF9;
  border-radius: 10px;
  padding: 10px 14px;
  margin-bottom: 12px;
}
.wb-retest-tip {
  font-size: 13px;
  color: #047857;
  line-height: 1.7;
  margin: 0 0 8px;
}
.wb-retest-panel .wb-submit-btn { margin-left: 0; }
</style>
