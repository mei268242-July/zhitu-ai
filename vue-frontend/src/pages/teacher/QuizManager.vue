<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { quizApi } from '@/api/quiz'
import { teacherApi } from '@/api/teacher'
import type { Question } from '@/types/quiz'
import { ElMessage, ElMessageBox } from 'element-plus'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))
const userId = authStore.userId!

const questions = ref<Question[]>([])
const loading = ref(true)
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const showCreateDialog = ref(false)
const editMode = ref(false)
const editingId = ref<number | null>(null)
const createForm = ref({ type: 'choice', stem: '', answer: '', options: '', analysis: '', difficulty: 'medium', nodeIds: '' })

// 筛选
const filterChapter = ref<number | null>(null)
const filterNode = ref('')
const filterType = ref('')
const filterDifficulty = ref('')
const filterKeyword = ref('')
const activeTreeNode = ref<string>('')   // 题库树当前选中节点标识：chapter:<id> / node:<id> / all

// 批量勾选
const selectedIds = ref<Set<number>>(new Set())
const toggleSelect = (id: number, checked: boolean) => {
  if (checked) selectedIds.value.add(id)
  else selectedIds.value.delete(id)
}
const allPageSelected = computed(() =>
  questions.value.length > 0 && questions.value.every(q => selectedIds.value.has(q.id))
)
const toggleSelectAll = (checked: boolean) => {
  if (checked) questions.value.forEach(q => selectedIds.value.add(q.id))
  else questions.value.forEach(q => selectedIds.value.delete(q.id))
}
function clearSelection() { selectedIds.value = new Set() }

// 展开/收起解析
const expandedIds = ref<Set<number>>(new Set())
const toggleExpand = (id: number) => {
  if (expandedIds.value.has(id)) expandedIds.value.delete(id)
  else expandedIds.value.add(id)
}

// 章节/知识点树
interface ChapterItem { id: number; title: string; sections?: ChapterItem[]; nodes?: any[] }
interface TreeNode { key: string; label: string; type: 'all' | 'chapter' | 'section' | 'node'; chapterId?: number; nodeId?: string; children?: TreeNode[] }
const treeNodes = ref<TreeNode[]>([])
const loadingNodes = ref(false)

onMounted(async () => {
  await Promise.all([loadQuestions(), loadChapterTree()])
  // 出题工作台在新标签页打开，不再于本页自动进入；仅清除旧 query 标记（保留 nodeIds 供透传）
  if (route.query.openCreator === '1') {
    const cleaned = { ...route.query }
    delete cleaned.openCreator
    await router.replace({ query: cleaned })
  }
  window.addEventListener('storage', onQuizCreatorStorage)
})

onUnmounted(() => {
  window.removeEventListener('storage', onQuizCreatorStorage)
})

// 在新标签页打开独立出题工作台，透传图谱选中的知识点 nodeIds
function openCreator() {
  const qs = new URLSearchParams({ courseId: String(courseId.value), from: 'quiz' })
  const nids = route.query.nodeIds
  if (nids) qs.set('nodeIds', String(nids))
  window.open(`/quiz-creator.html?${qs.toString()}`, '_blank', 'noopener')
}

// 监听出题标签页发布事件，刷新题库
function onQuizCreatorStorage(e: StorageEvent) {
  if (e.key === `quiz_creator_published_${courseId.value}`) {
    loadQuestions()
    ElMessage.success('出题工作台已发布新试卷，题库已刷新')
  }
}

// ═══ 加载章节树 ═══
async function loadChapterTree() {
  loadingNodes.value = true
  try {
    const tree = ((await teacherApi.getChaptersWithNodes(courseId.value))?.data || []) as ChapterItem[]
    const nodes: TreeNode[] = [{ key: 'all', label: '全部题目', type: 'all' }]
    const build = (items: ChapterItem[], prefix: string): TreeNode[] =>
      items.map(item => {
        const label = prefix + item.title
        const children: TreeNode[] = []
        if (item.nodes?.length) {
          item.nodes.forEach((n: any) => {
            const nodeId = n.id || n.node_id
            if (nodeId) children.push({ key: `node:${nodeId}`, label: `📌 ${n.name || n.label || nodeId}`, type: 'node', nodeId: String(nodeId) })
          })
        }
        if (item.sections?.length) children.push(...build(item.sections, label + ' / '))
        return { key: `chapter:${item.id}`, label, type: 'chapter', chapterId: item.id, children: children.length ? children : undefined }
      })
    nodes.push(...build(tree, ''))
    treeNodes.value = nodes
  } catch { /* ignore */ }
  finally { loadingNodes.value = false }
}

function onTreeNodeClick(node: TreeNode) {
  activeTreeNode.value = node.key
  if (node.type === 'all') { filterChapter.value = null; filterNode.value = '' }
  else if (node.type === 'chapter' || node.type === 'section') {
    filterChapter.value = node.chapterId ?? null
    filterNode.value = ''
  } else if (node.type === 'node') { filterChapter.value = null; filterNode.value = node.nodeId ?? '' }
  onFilterChange()
}

// ═══ 加载题目 ═══
async function loadQuestions() {
  loading.value = true
  clearSelection()
  try {
    const params: Record<string, string | number> = { page: page.value, page_size: pageSize.value }
    if (filterChapter.value) { params.chapter_id = filterChapter.value }
    if (filterNode.value) { params.node_id = filterNode.value }
    if (filterType.value) { params.type = filterType.value }
    if (filterDifficulty.value) { params.difficulty = filterDifficulty.value }
    if (filterKeyword.value) { params.keyword = filterKeyword.value }
    const res = await quizApi.listQuestions(courseId.value, params)
    questions.value = res.data?.items || []
    total.value = res.data?.total || 0
  } catch { /* ignore */ }
  finally { loading.value = false }
}

function onFilterChange() { page.value = 1; loadQuestions() }
function onChapterChange() { filterNode.value = ''; onFilterChange() }

const typeLabels: Record<string, string> = { choice: '选择题', fill_blank: '填空题', true_false: '判断题', short_answer: '简答题' }
const typeTag: Record<string, string> = { choice: 'primary', fill_blank: 'success', true_false: 'warning', short_answer: 'info' }
const diffLabels: Record<string, string> = { easy: '简单', medium: '中等', hard: '困难' }
const diffTag: Record<string, string> = { easy: 'success', medium: 'warning', hard: 'danger' }

// ═══ 手动录入/编辑 ═══
function openCreate() {
  editMode.value = false; editingId.value = null
  createForm.value = { type: 'choice', stem: '', answer: '', options: '', analysis: '', difficulty: 'medium', nodeIds: '' }
  showCreateDialog.value = true
}
function openEdit(q: Question) {
  editMode.value = true; editingId.value = q.id
  let opts = ''
  if (Array.isArray(q.options)) { opts = q.options.join('\n') }
  else if (typeof q.options === 'string') { opts = q.options }
  createForm.value = {
    type: q.type, stem: q.stem || '', answer: q.answer || '',
    options: opts,
    analysis: q.analysis || '', difficulty: q.difficulty || 'medium',
    nodeIds: Array.isArray(q.tags) ? q.tags.join(', ') : '',
  }
  showCreateDialog.value = true
}
async function manualCreate() {
  const form = createForm.value
  if (!form.stem.trim() || !form.answer.trim()) { ElMessage.warning('题干和答案不能为空'); return }
  try {
    if (editMode.value && editingId.value) {
      const p: Record<string, any> = { stem: form.stem, answer: form.answer, analysis: form.analysis, difficulty: form.difficulty }
      if (form.type === 'choice' && form.options.trim()) p.options_json = JSON.stringify(form.options.split('\n').filter(s => s.trim()))
      if (form.nodeIds.trim()) p.node_ids_json = JSON.stringify(form.nodeIds.split(',').map(s => s.trim()).filter(Boolean))
      await quizApi.updateQuestion(editingId.value, p)
      ElMessage.success('题目已更新')
    } else {
      await quizApi.createQuestion({
        courseId: courseId.value, createdBy: userId, type: form.type, stem: form.stem, answer: form.answer,
        options: form.options ? form.options.split('\n').filter(Boolean) : undefined,
        analysis: form.analysis, difficulty: form.difficulty,
        nodeIds: form.nodeIds ? form.nodeIds.split(',').map(s => s.trim()).filter(Boolean) : undefined,
      })
      ElMessage.success('题目已创建')
    }
    showCreateDialog.value = false
    createForm.value = { type: 'choice', stem: '', answer: '', options: '', analysis: '', difficulty: 'medium', nodeIds: '' }
    await loadQuestions()
  } catch (e: any) {
    const msg = e?.response?.data?.detail || e?.message || String(e)
    ElMessage.error((editMode.value ? '更新失败' : '创建失败') + ': ' + msg)
  }
}
async function deleteQ(qid: number) {
  try {
    await ElMessageBox.confirm('确认删除这道题目？', '提示', { type: 'warning' })
    await quizApi.deleteQuestion(qid)
    ElMessage.success('已删除')
    selectedIds.value.delete(qid)
    await loadQuestions()
  } catch { /* cancelled */ }
}
async function batchDelete() {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  try {
    await ElMessageBox.confirm(`确认删除选中的 ${ids.length} 道题目？`, '批量删除', { type: 'warning' })
    await Promise.all(ids.map(id => quizApi.deleteQuestion(id)))
    ElMessage.success(`已删除 ${ids.length} 道题目`)
    clearSelection()
    await loadQuestions()
  } catch { /* cancelled */ }
}
function exportCSV() {
  if (questions.value.length === 0) { ElMessage.warning('当前没有可导出的题目'); return }
  const labels: Record<string, string> = typeLabels
  const diffs: Record<string, string> = diffLabels
  let csv = '﻿题型,题干,答案,解析,难度\n'
  questions.value.forEach(q => csv += `"${labels[q.type]}","${(q.stem||'').replace(/"/g,'""')}","${(q.answer||'').replace(/"/g,'""')}","${(q.analysis||'').replace(/"/g,'""')}","${diffs[q.difficulty]}"\n`)
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}))
  a.download = `题库_课程${courseId.value}.csv`; a.click()
  ElMessage.success('导出成功')
}

// 题库树搜索过滤
const treeKeyword = ref('')
const filteredTree = computed(() => {
  const kw = treeKeyword.value.trim().toLowerCase()
  if (!kw) return treeNodes.value
  const match = (n: TreeNode) => n.label.toLowerCase().includes(kw)
  return treeNodes.value
    .map(node => {
      if (match(node)) return node
      const kids = (node.children || []).filter(match)
      return kids.length ? { ...node, children: kids } : null
    })
    .filter(Boolean) as TreeNode[]
})
</script>

<template>
  <div class="qx-wrap">
    <!-- 顶部操作条 -->
    <div class="qx-appbar">
      <div class="qx-title"><span class="qx-title-dot" />题库管理<span class="qx-title-sub">共 {{ total }} 道</span></div>
      <div class="qx-appbar-actions">
        <el-button size="small" @click="exportCSV">导出 CSV</el-button>
        <el-button size="small" @click="openCreate">+ 快速录入</el-button>
        <el-button type="primary" size="small" class="qx-primary-btn" @click="openCreator">AI 出题工作台</el-button>
      </div>
    </div>

    <!-- 学习通式：左侧题库树 + 右侧卡片区 -->
    <div class="qx-body">
      <!-- 左侧题库树 -->
      <aside class="qx-tree">
        <div class="qx-tree-search">
          <el-input v-model="treeKeyword" placeholder="搜索分类" size="small" clearable prefix-icon="Search" />
        </div>
        <div class="qx-tree-hint">题库分类</div>
        <div v-if="loadingNodes" class="qx-tree-empty">加载中…</div>
        <div v-else-if="filteredTree.length===0" class="qx-tree-empty">无匹配分类</div>
        <div v-else class="qx-tree-list">
          <template v-for="node in filteredTree" :key="node.key">
            <div class="qx-tree-node" :class="{ 'qx-active': activeTreeNode===node.key }" @click="onTreeNodeClick(node)">
              <span class="qx-ico">📚</span><span class="qx-label">{{ node.label }}</span>
              <span v-if="node.children?.length" class="qx-node-tag">{{ node.children.length }}</span>
            </div>
            <template v-if="node.children?.length">
              <div
                v-for="child in node.children" :key="child.key"
                class="qx-tree-node qx-tree-child"
                :class="{ 'qx-active': activeTreeNode===child.key }"
                @click="onTreeNodeClick(child)"
              >
                <span class="qx-ico">{{ child.type==='node' ? '📌' : '📂' }}</span>
                <span class="qx-label">{{ child.label }}</span>
              </div>
            </template>
          </template>
        </div>
      </aside>

      <!-- 右侧：筛选 + 卡片列表 -->
      <section class="qx-cards">
        <!-- 筛选栏 -->
        <div class="qx-filterbar">
          <el-select v-model="filterChapter" placeholder="章节" size="small" clearable style="width:140px" @change="onChapterChange">
            <el-option v-for="n in treeNodes.filter(t=>t.type==='chapter')" :key="n.key" :label="n.label" :value="n.chapterId" />
          </el-select>
          <el-select v-model="filterType" placeholder="题型" size="small" clearable style="width:100px" @change="onFilterChange">
            <el-option label="选择题" value="choice" /><el-option label="填空题" value="fill_blank" />
            <el-option label="判断题" value="true_false" /><el-option label="简答题" value="short_answer" />
          </el-select>
          <el-select v-model="filterDifficulty" placeholder="难度" size="small" clearable style="width:90px" @change="onFilterChange">
            <el-option label="简单" value="easy" /><el-option label="中等" value="medium" /><el-option label="困难" value="hard" />
          </el-select>
          <el-input v-model="filterKeyword" placeholder="搜索题干" size="small" clearable style="width:180px" @clear="onFilterChange" @keyup.enter="onFilterChange" />
          <el-button size="small" @click="onFilterChange">查询</el-button>
        </div>

        <!-- 批量操作条 -->
        <div v-if="selectedIds.size" class="qx-batchbar">
          <span class="qx-batch-count">已选 {{ selectedIds.size }} 道</span>
          <el-button size="small" type="danger" @click="batchDelete">批量删除</el-button>
          <el-button size="small" @click="clearSelection">取消选择</el-button>
        </div>

        <!-- 加载骨架 -->
        <div v-if="loading" class="qx-cards-grid">
          <div v-for="i in 6" :key="i" class="qx-skeleton"><div class="qx-sk-line" style="width:60%" /><div class="qx-sk-line" style="width:90%" /><div class="qx-sk-line" style="width:80%" /></div>
        </div>
        <!-- 空态 -->
        <div v-else-if="questions.length===0" class="qx-empty">
          <div class="qx-empty-ico">🗂️</div>
          <div class="qx-empty-txt">该分类下暂无题目</div>
          <div class="qx-empty-sub">使用「AI 出题工作台」一键生成，或手动录入</div>
          <div class="qx-empty-actions">
            <el-button type="primary" size="small" @click="openCreator">去出题</el-button>
            <el-button size="small" @click="openCreate">手动录入</el-button>
          </div>
        </div>

        <!-- 卡片网格 -->
        <div v-else class="qx-cards-grid mb-3">
          <div
            v-for="q in questions" :key="q.id"
            class="qx-card" :class="{ 'qx-selected': selectedIds.has(q.id) }"
          >
            <el-checkbox class="qx-card-check" :model-value="selectedIds.has(q.id)" @change="(v:any)=>toggleSelect(q.id, v)" />
            <div class="qx-card-top">
              <el-tag :type="(typeTag[q.type] as any)" size="small" effect="light">{{ typeLabels[q.type] }}</el-tag>
              <el-tag :type="(diffTag[q.difficulty] as any)" size="small" effect="light">{{ diffLabels[q.difficulty] }}</el-tag>
              <span class="qx-src" :class="q.source==='ai' ? 'qx-src-ai' : 'qx-src-manual'">{{ q.source==='ai'?'AI':'手动' }}</span>
              <span v-if="q.tags?.length" class="qx-tags">{{ q.tags.join(', ') }}</span>
            </div>
            <p class="qx-card-q">{{ q.stem }}</p>
            <div v-if="expandedIds.has(q.id)" class="qx-detail">
              <div v-if="q.options?.length" class="qx-detail-row"><span class="qx-detail-label">选项：</span>
                <span v-for="(o,oi) in q.options" :key="oi" class="qx-opt">{{ String.fromCharCode(65+oi) }}. {{ o }}</span>
              </div>
              <div class="qx-detail-row"><span class="qx-detail-label">答案：</span><span class="qx-ans">{{ q.answer }}</span></div>
              <div v-if="q.analysis" class="qx-detail-row"><span class="qx-detail-label">解析：</span>{{ q.analysis }}</div>
            </div>
            <div class="qx-card-actions">
              <el-button size="small" text @click="toggleExpand(q.id)">{{ expandedIds.has(q.id) ? '收起' : '详情' }}</el-button>
              <el-button size="small" text type="primary" @click="openEdit(q)">编辑</el-button>
              <el-button size="small" type="danger" text @click="deleteQ(q.id)">删除</el-button>
            </div>
          </div>
        </div>

        <div v-if="total > pageSize" class="qx-pager">
          <el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="total" :page-sizes="[10,20,50]" layout="total,sizes,prev,pager,next" size="small" @current-change="loadQuestions" @size-change="loadQuestions" />
        </div>
      </section>
    </div>

    <!-- 手动录入/编辑弹窗（保持原有） -->
    <el-dialog v-model="showCreateDialog" :title="editMode ? '编辑题目' : '手动录入题目'" width="600px" :close-on-click-modal="false">
      <el-form label-width="80px">
        <el-form-item label="题型"><el-select v-model="createForm.type" class="w-full"><el-option label="选择题" value="choice" /><el-option label="填空题" value="fill_blank" /><el-option label="判断题" value="true_false" /><el-option label="简答题" value="short_answer" /></el-select></el-form-item>
        <el-form-item label="题干"><el-input v-model="createForm.stem" type="textarea" :rows="2" /></el-form-item>
        <el-form-item v-if="createForm.type==='choice'" label="选项"><el-input v-model="createForm.options" type="textarea" :rows="4" placeholder="每行一个选项" /></el-form-item>
        <el-form-item label="答案"><el-input v-model="createForm.answer" placeholder="正确答案" /></el-form-item>
        <el-form-item label="解析"><el-input v-model="createForm.analysis" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="难度"><el-select v-model="createForm.difficulty" class="w-full"><el-option label="简单" value="easy" /><el-option label="中等" value="medium" /><el-option label="困难" value="hard" /></el-select></el-form-item>
        <el-form-item label="知识点"><el-input v-model="createForm.nodeIds" placeholder="逗号分隔知识点ID" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" @click="manualCreate">{{ editMode ? '保存修改' : '保存' }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.qx-wrap { background: #f5f6fa; min-height: 100%; padding: 0 0 16px; }
.qx-appbar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 16px 24px; background: #fff; border-bottom: 1px solid #eef0f4;
}
.qx-title { font-size: 18px; font-weight: 700; color: #1f2330; display: flex; align-items: baseline; gap: 10px; }
.qx-title-dot { display: inline-block; width: 8px; height: 18px; background: linear-gradient(180deg,#6366f1,#4f46e5); border-radius: 4px; margin-right: 2px; vertical-align: -3px; }
.qx-title-sub { font-size: 13px; font-weight: 400; color: #98a0b3; }
.qx-appbar-actions { display: flex; gap: 10px; }
.qx-primary-btn { background: linear-gradient(135deg,#6366f1,#4f46e5); border: none; box-shadow: 0 4px 12px rgba(79,70,229,.25); }

.qx-body { display: flex; gap: 16px; padding: 16px 24px; align-items: flex-start; }
.qx-tree {
  width: 300px; flex-shrink: 0; background: #fff; border: 1px solid #eef0f4;
  border-radius: 14px; padding: 14px; max-height: 74vh; overflow: auto;
  box-shadow: 0 1px 3px rgba(31,35,48,.04);
}
.qx-tree-search { margin-bottom: 8px; }
.qx-tree-hint { font-size: 12px; color: #98a0b3; margin: 2px 0 8px; padding-left: 2px; }
.qx-tree-empty { color: #98a0b3; font-size: 13px; text-align: center; padding: 24px 0; }
.qx-tree-list { display: flex; flex-direction: column; }
.qx-tree-node {
  display: flex; align-items: center; gap: 8px; padding: 7px 10px; margin: 2px 0;
  border-radius: 8px; cursor: pointer; font-size: 13.5px; color: #3a3f4b;
  transition: background .15s, color .15s; border-left: 3px solid transparent;
}
.qx-tree-node:hover { background: #eef2ff; }
.qx-tree-child { padding-left: 26px; font-size: 13px; color: #5a6072; }
.qx-tree-node.qx-active {
  background: #eef2ff; color: #4f46e5; font-weight: 700; border-left-color: #4f46e5;
}
.qx-tree-node .qx-ico { font-size: 15px; opacity: .85; }
.qx-tree-node .qx-label { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qx-node-tag { font-size: 11px; color: #98a0b3; background: #f1f3f8; border-radius: 6px; padding: 1px 6px; }

.qx-cards { flex: 1; min-width: 0; }
.qx-filterbar { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; }
.qx-batchbar {
  display: flex; align-items: center; gap: 12px; margin-bottom: 12px;
  padding: 8px 14px; background: #eef2ff; border: 1px solid #e0e7ff; border-radius: 10px;
}
.qx-batch-count { color: #4f46e5; font-weight: 700; font-size: 13px; }

.qx-cards-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 14px; }
.qx-card {
  position: relative; border: 1px solid #eef0f4; border-radius: 12px; padding: 14px;
  background: #fff; transition: box-shadow .18s, transform .18s, border-color .18s;
  display: flex; flex-direction: column;
  height: 210px; overflow: hidden;
}
.qx-card:hover { box-shadow: 0 8px 24px rgba(79,70,229,.10); transform: translateY(-2px); }
.qx-card.qx-selected { border-color: #4f46e5; background: #fbfbff; box-shadow: 0 0 0 2px rgba(79,70,229,.15); }
.qx-card-check { position: absolute; top: 12px; right: 12px; }
.qx-card-top { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; padding-right: 28px; flex-wrap: wrap; flex-shrink: 0; }
.qx-src { font-size: 11px; border-radius: 6px; padding: 1px 6px; }
.qx-src-ai { color: #7c3aed; background: #f3e8ff; }
.qx-src-manual { color: #0e7490; background: #cffafe; }
.qx-tags { font-size: 11px; color: #6366f1; }
.qx-card-q { font-size: 14px; line-height: 1.6; color: #1f2330; font-weight: 600; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; flex-shrink: 0; }
.qx-detail { margin-top: 8px; background: #f7f8fc; border-radius: 8px; padding: 10px; font-size: 13px; color: #5a6072; flex: 1; min-height: 0; overflow-y: auto; }
.qx-detail-row { margin-bottom: 4px; }
.qx-detail-label { color: #98a0b3; }
.qx-opt { display: inline-block; margin-right: 12px; }
.qx-ans { color: #16a34a; font-weight: 600; }
.qx-card-actions { margin-top: auto; padding-top: 8px; display: flex; gap: 6px; border-top: 1px dashed #eef0f4; flex-shrink: 0; }

.qx-empty { text-align: center; padding: 56px 0; color: #98a0b3; }
.qx-empty-ico { font-size: 46px; opacity: .5; }
.qx-empty-txt { margin-top: 10px; font-size: 15px; color: #5a6072; }
.qx-empty-sub { margin-top: 4px; font-size: 13px; }
.qx-empty-actions { margin-top: 16px; display: flex; gap: 10px; justify-content: center; }

.qx-skeleton { border: 1px solid #eef0f4; border-radius: 12px; padding: 14px; background: #fff; height: 110px; }
.qx-sk-line { height: 12px; border-radius: 6px; background: linear-gradient(90deg,#eef0f4 25%,#f6f7fb 37%,#eef0f4 63%); background-size: 400% 100%; margin-bottom: 10px; animation: qx-sk 1.4s ease infinite; }
@keyframes qx-sk { 0% { background-position: 100% 0 } 100% { background-position: -100% 0 } }

.qx-pager { display: flex; justify-content: center; margin-top: 8px; }
:deep(.el-pagination) { justify-content: center; }
</style>



