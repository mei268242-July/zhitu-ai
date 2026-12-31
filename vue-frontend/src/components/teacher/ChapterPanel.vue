<template>
  <div class="chapter-panel">
    <!-- 顶部：课程名 -->
    <div class="panel-header">
      <span class="panel-title">{{ courseName }}</span>
    </div>

    <!-- 批量模式提示条 -->
    <div v-if="isBatchMode" class="batch-indicator">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 12l2 2 4-4"/></svg>
      <span>批量选择中</span>
      <span class="batch-count">{{ batchSelectedIds.size }} 个</span>
    </div>

    <!-- 中部：动态章节列表（可滚动） -->
    <div class="panel-body">
      <!-- 章节树：章→节→实体 -->
      <div class="section-block">
        <div class="section-label-row">
          <div class="section-label">知识点目录</div>
          <button v-if="!isBatchMode" class="directory-add" title="新增章" @click="handleAddChapter">+ 章</button>
        </div>

        <!-- 加载中 -->
        <div v-if="loading" class="empty-hint">加载中...</div>

        <!-- 空状态 -->
        <div
          v-else-if="chapters.length === 0"
          class="empty-state"
        >
          <div class="empty-icon">
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#d1d5db" stroke-width="1.5">
              <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
              <polyline points="14 2 14 8 20 8"/>
              <line x1="12" y1="18" x2="12" y2="12"/>
              <line x1="9" y1="15" x2="15" y2="15"/>
            </svg>
          </div>
          <span class="empty-text">上传文件后自动生成</span>
        </div>

        <!-- 章节列表 -->
        <div v-for="ch in sortedChapters" :key="ch.id" class="chapter-group">
          <!-- 章节标题 -->
          <div class="chapter-item" @click="toggleChapter(ch.id)">
            <el-icon :size="14" class="chevron" :class="{ open: openChapters.has(ch.id) }">
              <ArrowRight />
            </el-icon>
            <span class="chapter-title">{{ ch.title }}</span>
            <span class="chapter-count">{{ getChapterNodeCount(ch) }}</span>
            <span v-if="!isBatchMode && ch.id !== 0" class="panel-actions">
              <button class="panel-action" title="新增节" @click.stop="handleAddSection(ch)">+</button>
              <button class="panel-action" title="新增知识点" @click.stop="handleAddEntity(ch.id)">点</button>
              <button class="panel-action" title="修改章名" @click.stop="handleRenameChapter(ch)">改</button>
              <button class="panel-action danger" title="删除整章及章内知识点" @click.stop="handleDeleteChapter(ch)">×</button>
            </span>
          </div>

          <!-- 展开：节 + 实体 -->
          <div v-show="openChapters.has(ch.id)" class="chapter-body">
            <!-- 节列表 -->
            <template v-for="sec in (ch.sections || [])" :key="sec.id">
              <div class="section-item" @click="toggleSection(sec.id)">
                <el-icon :size="12" class="chevron chevron-sm" :class="{ open: openSections.has(sec.id) }">
                  <ArrowRight />
                </el-icon>
                <span class="section-title">{{ sec.title }}</span>
                <span class="section-count">{{ countNodes(sec.nodes || []) }}</span>
                <span v-if="!isBatchMode" class="panel-actions">
                  <button class="panel-action" title="新增知识点" @click.stop="handleAddEntity(sec.id)">+</button>
                  <button class="panel-action" title="修改节名" @click.stop="handleRenameChapter(sec)">改</button>
                  <button class="panel-action danger" title="删除此节及节内知识点" @click.stop="handleDeleteSection(sec, ch)">×</button>
                </span>
              </div>

              <!-- 节下的实体列表 -->
              <div v-show="openSections.has(sec.id)" class="entity-list">
                <div
                  v-for="node in flattenNodes(sec.nodes || [])"
                  :key="node.id"
                  class="entity-item"
                  :class="{
                    active: activeNodeId === node.id && !isBatchMode,
                    selected: isBatchMode && batchSelectedIds.has(node.id)
                  }"
                  @click="handleEntityClick(node)"
                  :style="{ paddingLeft: `${6 + node._depth * 12}px` }"
                >
                  <!-- 批量模式复选框 -->
                  <span v-if="isBatchMode" class="entity-check" :class="{ checked: batchSelectedIds.has(node.id) }">
                    <svg v-if="batchSelectedIds.has(node.id)" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="20 6 9 17 4 12"/></svg>
                  </span>
                  <span
                    v-else
                    class="entity-dot"
                    :style="{ background: getNodeColor(node.type) }"
                  />
                  <span class="entity-name">{{ node.label }}</span>
                  <span v-if="!isBatchMode" class="entity-type">{{ node.type }}</span>
                  <span v-if="!isBatchMode" class="entity-actions">
                    <button class="entity-action" title="修改知识点名称" @click.stop="handleRenameEntity(node)">改</button>
                    <button class="entity-action" title="移动到其他章或节" @click.stop="openMoveDialog(node)">移</button>
                    <button class="entity-action danger" title="删除此知识点" @click.stop="handleDeleteEntity(node)">×</button>
                  </span>
                </div>
                <div v-if="(sec.nodes || []).length === 0" class="empty-hint">暂无知识点</div>
              </div>
            </template>

            <!-- 直接绑定到章的实体（无节时） -->
            <div v-if="(ch.nodes || []).length > 0" class="entity-list">
              <div
                v-for="node in flattenNodes(ch.nodes || [])"
                :key="node.id"
                class="entity-item"
                :class="{
                  active: activeNodeId === node.id && !isBatchMode,
                  selected: isBatchMode && batchSelectedIds.has(node.id)
                }"
                @click="handleEntityClick(node)"
                :style="{ paddingLeft: `${6 + node._depth * 12}px` }"
              >
                <!-- 批量模式复选框 -->
                <span v-if="isBatchMode" class="entity-check" :class="{ checked: batchSelectedIds.has(node.id) }">
                  <svg v-if="batchSelectedIds.has(node.id)" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="20 6 9 17 4 12"/></svg>
                </span>
                <span
                  v-else
                  class="entity-dot"
                  :style="{ background: getNodeColor(node.type) }"
                />
                <span class="entity-name">{{ node.label }}</span>
                <span v-if="!isBatchMode" class="entity-type">{{ node.type }}</span>
                <span v-if="!isBatchMode" class="entity-actions">
                  <button class="entity-action" title="修改知识点名称" @click.stop="handleRenameEntity(node)">改</button>
                  <button class="entity-action" title="移动到其他章或节" @click.stop="openMoveDialog(node)">移</button>
                  <button class="entity-action danger" title="删除此知识点" @click.stop="handleDeleteEntity(node)">×</button>
                </span>
              </div>
            </div>

            <!-- 无节且无直接实体 -->
            <div
              v-if="getChapterNodeCount(ch) === 0"
              v-show="openChapters.has(ch.id)"
              class="empty-hint"
            >
              <span>本章暂无图谱</span>
              <button v-if="ch.id !== 0" class="empty-upload-btn" @click.stop="requestChapterUpload(ch)">上传文件生成</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部：历史版本 + 新加文件 -->
    <div class="panel-footer">
      <!-- 历史版本（点击上拉展开） -->
      <div class="history-section" :class="{ expanded: historyExpanded }">
        <button class="history-toggle" @click="toggleHistory">
          <el-icon :size="12" class="chevron" :class="{ open: historyExpanded }">
            <ArrowRight />
          </el-icon>
          <span>历史文件</span>
          <span v-if="docs.length" class="history-count">{{ docs.length }}</span>
        </button>
        <Transition name="pullup">
          <div v-show="historyExpanded" class="history-popup">
            <div v-if="loadingDocs" class="empty-hint">加载中...</div>
            <div v-else-if="docs.length === 0" class="empty-hint">暂无记录</div>
            <div
              v-for="doc in sortedDocs"
              :key="doc.id"
              class="version-item"
            >
              <button
                class="quality-btn"
                title="抽取质量与人工验证"
                @click.stop="openQuality(doc)"
              >验</button>
              <button
                class="delete-btn"
                title="删除此版本"
                @click.stop="handleDeleteDoc(doc)"
              >
                <el-icon :size="12"><Close /></el-icon>
              </button>
              <span class="version-name" :title="doc.filename">{{ doc.filename }}</span>
              <span
                v-if="doc.parsed?.chapter_title"
                class="version-tag"
              >{{ doc.parsed.chapter_title }}{{ doc.parsed.section_title ? '·' + doc.parsed.section_title : '' }}</span>
            </div>
          </div>
        </Transition>
      </div>

      <!-- 新加文件按钮 -->
      <button class="upload-btn" @click="$emit('uploadClick', null)">
        <el-icon :size="14"><FolderAdd /></el-icon>
        <span>新加文件</span>
      </button>
    </div>

    <el-dialog v-model="moveDialogVisible" title="知识点归类" width="420px" append-to-body>
      <el-form label-width="72px">
        <el-form-item label="知识点"><span>{{ movingNode?.label }}</span></el-form-item>
        <el-form-item label="归入">
          <el-select v-model="moveTargetChapterId" placeholder="请选择章或节" style="width: 100%">
            <el-option
              v-for="option in chapterOptions"
              :key="option.id"
              :label="option.label"
              :value="option.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="moveDialogVisible = false">取消</el-button>
        <el-button type="primary" :disabled="moveTargetChapterId === null" @click="confirmMoveEntity">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="qualityVisible" title="知识抽取质量验证" width="720px" append-to-body>
      <div v-loading="loadingQuality">
        <div v-if="qualityData" class="space-y-3">
          <div class="flex gap-2 flex-wrap">
            <el-tag>自动质量分 {{ qualityData.quality_score ?? '-' }}</el-tag>
            <el-tag :type="qualityData.human_validation?.passes_70_percent ? 'success' : 'warning'">
              人工准确率 {{ qualityData.human_validation?.accuracy ?? '待抽样' }}%
            </el-tag>
            <el-tag>样本 {{ qualityData.human_validation?.sample_size || 0 }} 个</el-tag>
          </div>
          <p class="text-xs text-gray-500">依据节点名称、描述与原文证据判断。建议每章至少验证20个节点。</p>
          <div class="max-h-96 overflow-auto space-y-2">
            <div v-for="node in qualityData.nodes" :key="node.node_id" class="border rounded p-3">
              <div class="flex items-center justify-between gap-2">
                <strong class="text-sm">{{ node.name }}</strong>
                <div class="flex gap-1">
                  <el-button size="small" type="success" plain @click="validateNode(node, true)">正确</el-button>
                  <el-button size="small" type="danger" plain @click="validateNode(node, false)">错误</el-button>
                </div>
              </div>
              <p class="text-xs text-gray-600 mt-1">{{ node.description || '暂无描述' }}</p>
              <p class="text-xs text-blue-600 mt-1">原文：{{ node.source_text || '缺少原文证据' }}</p>
              <el-tag v-if="node.validation" class="mt-2" size="small" :type="node.validation.is_correct ? 'success' : 'danger'">
                已标记{{ node.validation.is_correct ? '正确' : '错误' }}
              </el-tag>
            </div>
          </div>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch, reactive, inject, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, Close, FolderAdd } from '@element-plus/icons-vue'
import { teacherApi } from '@/api/teacher'

const props = defineProps<{
  courseId: number
  courseName: string
  activeNodeId?: string | null
}>()

const emit = defineEmits<{
  uploadClick: [chapter: { id: number; title: string } | null]
  entityClick: [nodeId: string]
  entityDelete: [nodeId: string]
  docDelete: [docId: number]
  refreshGraph: []
}>()

// ======== 注入批量操作共享状态 ========
const batchMode = inject<Ref<boolean>>('batchMode', ref(false))
const batchSelectedIds = inject<Ref<Set<string>>>('batchSelectedIds', ref(new Set()))
const toggleSharedBatchNode = inject<(nodeId: string) => void>('toggleSharedBatchNode', () => {})
const refreshPanelTrigger = inject<Ref<number>>('refreshPanelTrigger', ref(0))

const isBatchMode = computed(() => batchMode.value)

// ======== 状态 ========
const loading = ref(false)
const loadingDocs = ref(false)
const chapters = ref<any[]>([])
const docs = ref<any[]>([])
const openChapters = reactive(new Set<number>())
const openSections = reactive(new Set<number>())
const historyExpanded = ref(false)
const qualityVisible = ref(false)
const loadingQuality = ref(false)
const qualityData = ref<any>(null)
const qualityDocumentId = ref<number | null>(null)
const moveDialogVisible = ref(false)
const movingNode = ref<any>(null)
const moveTargetChapterId = ref<number | null>(null)

const chapterOptions = computed(() => {
  const options: Array<{ id: number; label: string }> = []
  for (const chapter of sortedChapters.value) {
    if (chapter.id === 0) continue
    options.push({ id: chapter.id, label: chapter.title })
    for (const section of (chapter.sections || [])) {
      options.push({ id: section.id, label: `　└ ${section.title}` })
    }
  }
  return options
})

// ======== 排序后章节 ========
const sortedChapters = computed(() => {
  return [...chapters.value].sort((a, b) => {
    // "未分类" 排最后
    if (a.id === 0) return 1
    if (b.id === 0) return -1
    // 按 sort_key 排序
    const ka = a._sortKey || extractSortKey(a.title)
    const kb = b._sortKey || extractSortKey(b.title)
    return compareSortKeys(ka, kb)
  })
})

// ======== 排序后文档 ========
const sortedDocs = computed(() => {
  return [...docs.value].sort((a, b) => {
    const ka = a.parsed?.sort_key || [9999]
    const kb = b.parsed?.sort_key || [9999]
    return compareSortKeys(ka, kb)
  })
})

// ======== 解析中文/数字排序键 ========
function extractSortKey(title: string): (number | string)[] {
  const cnMap: Record<string, number> = {
    '一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
    '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
    '十一': 11, '十二': 12, '十三': 13, '十四': 14, '十五': 15,
    '十六': 16, '十七': 17, '十八': 18, '十九': 19, '二十': 20,
  }
  // 提取所有数字
  const nums = title.match(/\d+/g)
  if (nums) return nums.map(Number)

  // 提取中文数字
  for (const [cn, num] of Object.entries(cnMap)) {
    if (title.includes(cn)) return [num]
  }

  return [9999]
}

function compareSortKeys(a: any[], b: any[]): number {
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const va = a[i] ?? 0
    const vb = b[i] ?? 0
    if (va !== vb) return (typeof va === 'number' && typeof vb === 'number') ? va - vb : String(va).localeCompare(String(vb))
  }
  return 0
}

// ======== 节点颜色 ========
const nodeColors: Record<string, string> = {
  '概念': '#6366f1', '定义': '#8b5cf6', '定理': '#ec4899',
  '公式': '#f59e0b', '算法': '#10b981', '实验': '#06b6d4',
}
function getNodeColor(type: string): string {
  return nodeColors[type] || '#6366f1'
}

// ======== 统计章节节点数 ========
function countNodes(nodes: any[]): number {
  return nodes.reduce((total, node) => total + 1 + countNodes(node.children || []), 0)
}

function flattenNodes(nodes: any[], depth = 0): any[] {
  return nodes.flatMap(node => [
    { ...node, _depth: depth },
    ...flattenNodes(node.children || [], depth + 1),
  ])
}

function getChapterNodeCount(ch: any): number {
  let count = countNodes(ch.nodes || [])
  for (const sec of (ch.sections || [])) {
    count += countNodes(sec.nodes || [])
  }
  return count
}

// ======== 数据加载 ========
async function loadData() {
  loading.value = true
  try {
    // 先获取带节点的章节树
    const res = await teacherApi.getChaptersWithNodes(props.courseId)
    const data = Array.isArray(res) ? res : (res as any)?.data ?? []
    // 为每个章节计算排序键
    for (const ch of data) {
      ch._sortKey = extractSortKey(ch.title)
      for (const sec of (ch.sections || [])) {
        sec._sortKey = extractSortKey(sec.title)
      }
    }
    chapters.value = data
    // 恢复最初版本交互：左侧章节只负责展开/折叠，不再改变画布的数据范围。
    if (data.length > 0 && openChapters.size === 0) {
      const first = data.find((c: any) => c.id !== 0) || data[0]
      openChapters.add(first.id)
      const firstSection = (first.sections || [])[0]
      if (firstSection) openSections.add(firstSection.id)
    }
  } catch {
    chapters.value = []
  } finally {
    loading.value = false
  }

  // 加载文档列表（含解析结果）
  loadDocuments()
}

async function loadDocuments() {
  loadingDocs.value = true
  try {
    const res = await teacherApi.getDocumentsParsed(props.courseId)
    docs.value = Array.isArray(res) ? res : (res as any)?.data ?? []
  } catch {
    docs.value = []
  } finally {
    loadingDocs.value = false
  }
}

// ======== 展开/折叠 ========
function toggleChapter(id: number) {
  if (openChapters.has(id)) {
    openChapters.delete(id)
  } else {
    openChapters.add(id)
  }
}

function requestChapterUpload(ch: any) {
  emit('uploadClick', { id: Number(ch.id), title: String(ch.title || '') })
}

function toggleSection(id: number) {
  if (openSections.has(id)) {
    openSections.delete(id)
  } else {
    openSections.add(id)
  }
}

function toggleHistory() {
  historyExpanded.value = !historyExpanded.value
  if (historyExpanded.value && docs.value.length === 0) {
    loadDocuments()
  }
}

// ======== 实体点击 → 高亮图谱节点 / 批量选择 ========
function handleEntityClick(node: any) {
  if (!node.id) return
  if (isBatchMode.value) {
    // 批量模式：切换选中状态
    toggleSharedBatchNode(node.id)
  } else {
    // 普通模式：高亮图谱节点
    emit('entityClick', node.id)
  }
}

async function promptName(title: string, initialValue = ''): Promise<string | null> {
  try {
    const result = await ElMessageBox.prompt('', title, {
      confirmButtonText: '确定', cancelButtonText: '取消',
      inputValue: initialValue, inputPlaceholder: '请输入名称',
      inputValidator: value => {
        const name = String(value || '').trim()
        if (!name) return '名称不能为空'
        if (name.length > 200) return '名称不能超过 200 个字符'
        return true
      },
    })
    return result.value.trim()
  } catch {
    return null
  }
}

async function handleAddChapter() {
  const name = await promptName('新增章')
  if (!name) return
  try {
    const result: any = await teacherApi.createChapter(props.courseId, name)
    const chapterId = result?.chapter_id ?? result?.data?.chapter_id
    if (chapterId) openChapters.add(chapterId)
    ElMessage.success('章已新增')
    await loadData()
  } catch { ElMessage.error('新增章失败') }
}

async function handleAddSection(chapter: any) {
  const name = await promptName(`在「${chapter.title}」下新增节`)
  if (!name) return
  try {
    const result: any = await teacherApi.createChapter(props.courseId, name, chapter.id)
    const sectionId = result?.chapter_id ?? result?.data?.chapter_id
    openChapters.add(chapter.id)
    if (sectionId) openSections.add(sectionId)
    ElMessage.success('节已新增')
    await loadData()
  } catch { ElMessage.error('新增节失败') }
}

async function handleRenameChapter(chapter: any) {
  const name = await promptName('修改名称', chapter.title)
  if (!name || name === chapter.title) return
  try {
    await teacherApi.renameChapter(chapter.id, props.courseId, name)
    ElMessage.success('名称已修改')
    emit('refreshGraph')
    await loadData()
  } catch { ElMessage.error('修改名称失败') }
}

async function handleAddEntity(chapterId: number) {
  const name = await promptName('新增知识点')
  if (!name) return
  try {
    await teacherApi.addNode(props.courseId, name, '概念', '', chapterId)
    openChapters.add(chapterId)
    openSections.add(chapterId)
    ElMessage.success('知识点已新增')
    emit('refreshGraph')
    await loadData()
  } catch { ElMessage.error('新增知识点失败') }
}

async function handleRenameEntity(node: any) {
  const name = await promptName('修改知识点名称', node.label)
  if (!name || name === node.label) return
  try {
    await teacherApi.editNode(props.courseId, node.id, { name })
    ElMessage.success('知识点名称已修改')
    emit('refreshGraph')
    await loadData()
  } catch { ElMessage.error('修改知识点失败') }
}

function openMoveDialog(node: any) {
  movingNode.value = node
  moveTargetChapterId.value = null
  moveDialogVisible.value = true
}

async function confirmMoveEntity() {
  if (!movingNode.value || moveTargetChapterId.value === null) return
  try {
    await teacherApi.editNode(props.courseId, movingNode.value.id, { chapter_id: moveTargetChapterId.value })
    moveDialogVisible.value = false
    ElMessage.success('知识点已重新归类')
    emit('refreshGraph')
    await loadData()
  } catch { ElMessage.error('知识点归类失败') }
}

// ======== 删除实体 ========
async function handleDeleteEntity(node: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除知识点「${node.label}」？`,
      '删除知识点',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await teacherApi.deleteNode(props.courseId, node.id)
    ElMessage.success('知识点已删除')
    emit('entityDelete', node.id)
    emit('refreshGraph')
    await loadData()
  } catch {
    ElMessage.error('删除失败')
  }
}

// ======== 删除章 ========
async function handleDeleteChapter(ch: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除章「${ch.title}」？其下所有节、知识点及图谱关系都会被一并删除，此操作不可撤销。`,
      '删除章',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await teacherApi.deleteChapter(ch.id, props.courseId)
    openChapters.delete(ch.id)
    ElMessage.success('章节已删除')
    emit('refreshGraph')
    await loadData()
  } catch {
    ElMessage.error('删除失败')
  }
}

// ======== 删除节 ========
async function handleDeleteSection(sec: any, ch: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除节「${sec.title}」？节内知识点及图谱关系都会被一并删除，此操作不可撤销。`,
      '删除节',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await teacherApi.deleteChapter(sec.id, props.courseId)
    openSections.delete(sec.id)
    ElMessage.success('节已删除')
    emit('refreshGraph')
    await loadData()
  } catch {
    ElMessage.error('删除失败')
  }
}

// ======== 删除文档 ========
async function handleDeleteDoc(doc: any) {
  try {
    await ElMessageBox.confirm('确定删除此文件？仅由该文件产生的知识点会同步删除；与其他文件共享的知识点会保留。', '确认删除', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await teacherApi.deleteDocument(doc.id)
    docs.value = docs.value.filter(d => d.id !== doc.id)
    ElMessage.success('已删除')
    emit('docDelete', doc.id)
    // 刷新章节树
    await loadData()
    emit('refreshGraph')
  } catch {
    ElMessage.error('删除失败')
  }
}

async function openQuality(doc: any) {
  qualityDocumentId.value = doc.id
  qualityVisible.value = true
  loadingQuality.value = true
  try {
    const res = await teacherApi.getDocumentQuality(doc.id)
    qualityData.value = res.data
  } catch {
    ElMessage.error('质量报告加载失败，请确认已执行数据库迁移')
  } finally {
    loadingQuality.value = false
  }
}

async function validateNode(node: any, isCorrect: boolean) {
  if (!qualityDocumentId.value) return
  await teacherApi.validateExtractedNode(qualityDocumentId.value, node.node_id, isCorrect)
  await openQuality({ id: qualityDocumentId.value })
  ElMessage.success('验证结果已记录')
}

// ======== 外部可调用的刷新 ========
function refresh() {
  loadData()
}

onMounted(refresh)
watch(() => props.courseId, refresh)
watch(refreshPanelTrigger, () => {
  loadData()
})

defineExpose({ refresh })
</script>

<style scoped>
.chapter-panel {
  display: flex;
  flex-direction: column;
  width: 200px;
  min-width: 200px;
  height: 100%;
  background: #fafbfc;
  border-right: 1px solid #e5e7eb;
}

.panel-header {
  flex-shrink: 0;
  padding: 12px 14px 10px;
  border-bottom: 1px solid #e5e7eb;
  background: #fff;
}

.panel-title {
  font-size: 13px;
  font-weight: 600;
  color: #374151;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* ── 可滚动主体 ── */
.panel-body {
  flex: 1;
  overflow-y: auto;
  padding: 6px 8px;
}

.panel-body::-webkit-scrollbar { width: 4px; }
.panel-body::-webkit-scrollbar-thumb {
  background: #d1d5db; border-radius: 2px;
}

/* ── 区块标题 ── */
.section-block { margin-bottom: 4px; }
.section-label {
  font-size: 11px; font-weight: 600; color: #9ca3af;
  text-transform: uppercase; letter-spacing: 0.5px;
  padding: 4px 0 6px;
}

/* ── 空状态 ── */
.empty-state {
  display: flex; flex-direction: column; align-items: center;
  padding: 20px 8px; gap: 8px;
}
.empty-text { font-size: 12px; color: #d1d5db; }
.empty-hint { font-size: 12px; color: #d1d5db; padding: 4px 6px; }

/* ── 章节列表 ── */
.section-label-row { display: flex; align-items: center; justify-content: space-between; }
.directory-add {
  border: none; border-radius: 5px; padding: 2px 6px; margin-right: 4px;
  background: #eef2ff; color: #4f46e5; font-size: 11px; cursor: pointer;
}
.directory-add:hover { background: #e0e7ff; }
.chapter-group { margin-bottom: 1px; }
.chapter-item {
  display: flex; align-items: center; gap: 4px;
  padding: 6px 6px; border-radius: 6px;
  cursor: pointer; transition: background 0.15s;
}
.chapter-item:hover { background: #eef2ff; }
.chapter-item.active { background: #dbeafe; color: #1d4ed8; }
.empty-upload-btn {
  margin-left: 4px; padding: 2px 6px; border: 1px dashed #93c5fd;
  border-radius: 5px; background: #eff6ff; color: #2563eb; cursor: pointer;
  font-size: 11px;
}
.empty-upload-btn:hover { background: #dbeafe; }
.chapter-title {
  font-size: 13px; color: #374151; font-weight: 500; flex: 1;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.chapter-count {
  font-size: 10px; color: #9ca3af; background: #f3f4f6;
  padding: 0 5px; border-radius: 8px; line-height: 16px; flex-shrink: 0;
}

/* 章节展开体 */
.chapter-body { padding-left: 4px; }

/* ── 节 ── */
.section-item {
  display: flex; align-items: center; gap: 4px;
  padding: 5px 6px; border-radius: 4px; cursor: pointer;
  transition: background 0.15s;
}
.section-item:hover { background: #f3f4f6; }
.section-title {
  font-size: 12px; color: #6b7280; flex: 1;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.section-count {
  font-size: 10px; color: #c4b5fd; flex-shrink: 0;
}

/* ── 实体列表 ── */
.entity-list {
  padding-left: 12px; padding-bottom: 2px;
}
.entity-item {
  display: flex; align-items: center; gap: 6px;
  padding: 4px 6px; border-radius: 4px; cursor: pointer;
  transition: all 0.15s; position: relative;
}
.entity-item:hover { background: #eef2ff; }
.entity-item.active { background: #ede9fe; }

.entity-dot {
  width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0;
}
.entity-name {
  font-size: 12px; color: #4b5563; flex: 1;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.entity-type {
  font-size: 10px; color: #9ca3af; background: #f3f4f6;
  padding: 0 5px; border-radius: 4px; flex-shrink: 0;
  transition: opacity 0.15s;
}
.entity-actions, .panel-actions { display: none; align-items: center; gap: 1px; flex-shrink: 0; }
.entity-action, .panel-action {
  min-width: 18px; height: 18px; border: none; border-radius: 4px;
  background: transparent; color: #818cf8; cursor: pointer;
  align-items: center; justify-content: center; padding: 0 2px; font-size: 10px;
}
.entity-item:hover .entity-type { opacity: 0; }
.entity-item:hover .entity-actions { display: inline-flex; }
.entity-action:hover, .panel-action:hover { background: #e0e7ff; color: #4338ca; }
.entity-action.danger:hover, .panel-action.danger:hover { background: #fee2e2; color: #ef4444; }

.chapter-item:hover .panel-actions,
.section-item:hover .panel-actions { display: inline-flex; }

/* ── 底部：历史版本 + 新加文件 ── */
.panel-footer {
  position: relative; flex-shrink: 0;
  display: flex; align-items: center; gap: 6px;
  padding: 6px 6px; border-top: 1px solid #e5e7eb;
  background: #fff;
}

/* ── 历史版本区块 ── */
.history-section { position: relative; flex-shrink: 0; }
.history-toggle {
  display: inline-flex; align-items: center; gap: 3px;
  padding: 3px 5px; border: none; border-radius: 6px;
  background: #f9fafb; color: #9ca3af;
  font-size: 11px; cursor: pointer; white-space: nowrap;
  transition: all 0.15s;
}
.history-toggle:hover { background: #eef2ff; color: #4f46e5; }
.history-count {
  font-size: 10px; color: #9ca3af; background: #e5e7eb;
  padding: 0 5px; border-radius: 8px; line-height: 16px;
}

/* ── 历史上拉弹窗 ── */
.history-popup {
  position: absolute; bottom: calc(100% + 8px); left: 0;
  width: 175px; max-height: 180px; overflow-y: auto;
  background: #fff; border: 1px solid #e5e7eb; border-radius: 10px;
  box-shadow: 0 -4px 20px rgba(0, 0, 0, 0.1);
  padding: 4px 0;
}
.history-popup::-webkit-scrollbar { width: 3px; }
.history-popup::-webkit-scrollbar-thumb {
  background: #d1d5db; border-radius: 2px;
}

.pullup-enter-active, .pullup-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.pullup-enter-from, .pullup-leave-to {
  opacity: 0; transform: translateY(6px);
}

/* ── 版本条目 ── */
.version-item {
  display: flex; align-items: center; gap: 5px;
  padding: 5px 8px; cursor: default; transition: background 0.15s;
}
.version-item:hover { background: #f9fafb; }
.delete-btn {
  display: flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; padding: 0; border: none;
  border-radius: 4px; background: transparent; color: #d1d5db;
  cursor: pointer; flex-shrink: 0; transition: all 0.15s;
}
.delete-btn:hover { background: #fee2e2; color: #ef4444; }
.quality-btn {
  width: 20px; height: 18px; padding: 0; border: none; border-radius: 4px;
  background: #eef2ff; color: #4f46e5; font-size: 10px; cursor: pointer;
  flex-shrink: 0;
}
.quality-btn:hover { background: #c7d2fe; }
.version-name {
  font-size: 11px; color: #4b5563; flex: 1;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.version-tag {
  font-size: 9px; color: #818cf8; background: #eef2ff;
  padding: 0 4px; border-radius: 3px; line-height: 15px;
  flex-shrink: 0; max-width: 60px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* ── 新加文件按钮 ── */
.upload-btn {
  display: inline-flex; align-items: center; gap: 3px;
  padding: 3px 6px; border: 1px dashed #d1d5db; border-radius: 8px;
  background: #f9fafb; color: #6b7280;
  font-size: 11px; cursor: pointer; white-space: nowrap; flex-shrink: 0;
  transition: all 0.2s;
}
.upload-btn:hover {
  border-color: #818cf8; background: #eef2ff; color: #4f46e5;
}

/* ── chevron 动画 ── */
.chevron {
  flex-shrink: 0; transition: transform 0.2s ease; color: #9ca3af;
}
.chevron.open { transform: rotate(90deg); }
.chevron-sm { color: #d1d5db; }

/* ── 批量模式提示条 ── */
.batch-indicator {
  display: flex; align-items: center; gap: 6px;
  padding: 6px 12px; background: #eff6ff;
  border-bottom: 1px solid #bfdbfe;
  font-size: 11px; color: #1e40af; flex-shrink: 0;
}
.batch-count {
  margin-left: auto; font-weight: 600;
  background: #dbeafe; padding: 1px 7px; border-radius: 8px;
}

/* ── 批量模式复选框 ── */
.entity-check {
  width: 16px; height: 16px; border-radius: 4px;
  border: 2px solid #d1d5db; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  transition: all 0.15s; background: #fff; color: #fff;
}
.entity-check.checked {
  background: #6366f1; border-color: #6366f1; color: #fff;
}
.entity-item.selected {
  background: #eef2ff;
}
.entity-item.selected:hover {
  background: #e0e7ff;
}
</style>
