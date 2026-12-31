<template>
  <Transition name="float-panel">
    <div
      v-if="node"
      class="float-panel"
    >
      <!-- 头部 -->
      <div class="panel-head">
        <div class="flex items-center gap-2 flex-1 min-w-0">
          <span
            class="node-dot"
            :style="{ background: nodeColor }"
          />
          <h3 class="panel-node-name">{{ editingName || node.label }}</h3>
        </div>
        <div class="panel-head-actions">
          <button
            v-if="!isEditing && !readOnly"
            class="icon-btn"
            title="编辑"
            @click="startEdit"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
          </button>
          <button
            v-if="!readOnly"
            class="icon-btn danger"
            title="删除节点"
            @click="handleDeleteClick"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/></svg>
          </button>
          <button class="icon-btn" title="关闭" @click="$emit('close')">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg>
          </button>
        </div>
      </div>

      <!-- 编辑模式 -->
      <div v-if="isEditing" class="panel-body">
        <label class="field-label">名称</label>
        <input
          v-model="editForm.name"
          class="field-input"
          placeholder="知识点名称"
        />
        <label class="field-label">类型</label>
        <select v-model="editForm.type" class="field-select">
          <option value="概念">概念</option>
          <option value="定义">定义</option>
          <option value="定理">定理</option>
          <option value="公式">公式</option>
          <option value="算法">算法</option>
          <option value="实验">实验</option>
        </select>
        <label class="field-label">描述</label>
        <textarea
          v-model="editForm.description"
          class="field-textarea"
          rows="4"
          placeholder="添加描述信息..."
        />
        <label class="field-label">定义</label>
        <textarea v-model="editForm.definition" class="field-textarea" rows="3" placeholder="知识点的正式定义..." />
        <label class="field-label">示例（每行一条）</label>
        <textarea v-model="editForm.examplesText" class="field-textarea" rows="3" placeholder="示例1&#10;示例2" />
        <label class="field-label">相关资源（每行一条）</label>
        <textarea v-model="editForm.resourcesText" class="field-textarea" rows="3" placeholder="教材章节、链接或实验资源" />
        <div class="flex gap-2 mt-3">
          <button class="btn btn-primary" @click="saveEdit">保存</button>
          <button class="btn btn-ghost" @click="cancelEdit">取消</button>
        </div>
      </div>

      <!-- 只读模式 -->
      <div v-else class="panel-body">
        <!-- 基本信息 -->
        <div class="info-grid">
          <div class="info-item">
            <span class="info-label">ID</span>
            <span class="info-value mono">{{ node.id }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">类型</span>
            <span class="type-badge" :style="{ background: nodeColor + '20', color: nodeColor }">
              {{ node.type || '概念' }}
            </span>
          </div>
        </div>

        <!-- 考试范围开关（教师设置） -->
        <div class="info-block">
          <div class="exam-scope-row">
            <span class="info-label">考试范围</span>
            <div class="exam-scope-toggle">
              <button
                :class="['toggle-btn', examScope === true ? 'active is-danger' : '']"
                :disabled="examScopeSaving"
                @click="setExamScope(true)"
              >考</button>
              <button
                :class="['toggle-btn', examScope === false ? 'active is-info' : '']"
                :disabled="examScopeSaving"
                @click="setExamScope(false)"
              >不考</button>
            </div>
          </div>
        </div>

        <!-- 知识说明：简介与正式定义是两个字段，避免把“有简介”误显示成“无内容” -->
        <div class="info-block">
          <span class="info-label">知识简介</span>
          <p v-if="node.description" class="info-desc">{{ node.description }}</p>
          <p v-else-if="node.definition" class="info-desc">{{ node.definition }}</p>
          <p v-else class="info-desc empty">暂无知识说明，可点击编辑补充</p>
        </div>

        <div v-if="node.definition && node.definition !== node.description" class="info-block">
          <span class="info-label">规范定义</span>
          <p class="info-desc">{{ node.definition }}</p>
        </div>
        <div v-else-if="node.description" class="info-block definition-hint">
          <span class="info-label">定义状态</span>
          <p class="info-desc">当前未单独抽取规范定义，已使用知识简介作为说明；可在编辑属性中补充。</p>
        </div>

        <div v-if="node.examples?.length" class="info-block">
          <span class="info-label">示例</span>
          <ul class="info-desc"><li v-for="item in node.examples" :key="item">{{ item }}</li></ul>
        </div>

        <div v-if="node.resources?.length" class="info-block">
          <span class="info-label">相关资源</span>
          <ul class="info-desc"><li v-for="item in node.resources" :key="item">{{ item }}</li></ul>
        </div>

        <div v-if="node.source_text" class="info-block">
          <span class="info-label">原文溯源 · {{ node.source_document || '课程资料' }}</span>
          <p class="info-desc">{{ node.source_text }}</p>
        </div>

        <button
          v-if="hasHierarchyChildren"
          class="btn btn-ghost w-full mt-3"
          type="button"
          @click="emit('toggleExpand', node.id)"
        >
          {{ isExpanded ? '收起下级知识点' : '展开下级知识点' }}
        </button>

        <!-- 关联关系 -->
        <div v-if="relatedEdges.length > 0" class="info-block">
          <span class="info-label">关联关系（{{ relatedEdges.length }}）</span>
          <div class="edge-list">
            <div
              v-for="(edge, i) in relatedEdges"
              :key="i"
              class="edge-item"
            >
              <span class="edge-arrow">{{ edge.direction === 'out' ? '→' : '←' }}</span>
              <span class="edge-rel">{{ edge.label }}</span>
              <span class="edge-arrow">{{ edge.direction === 'out' ? '→' : '←' }}</span>
              <span class="edge-target">{{ edge.target }}</span>
            </div>
          </div>
        </div>

        <!-- 编辑按钮 -->
        <button
          v-if="!readOnly"
          class="btn btn-primary w-full mt-3"
          @click="startEdit"
        >
          编辑属性
        </button>
      </div>
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { GraphNode } from '@/types/graph'
import { useGraphStore } from '@/stores/graph'
import { getRelationLabel } from '@/utils/colors'
import { teacherApi } from '@/api/teacher'
import { ElMessage } from 'element-plus'

const props = defineProps<{
  node: GraphNode | null
  readOnly?: boolean
  courseId?: number
}>()

const emit = defineEmits<{
  close: []
  save: [nodeId: string, data: { name: string; type: string; description: string; definition: string; examples: string[]; resources: string[] }]
  delete: [nodeId: string]
  toggleExpand: [nodeId: string]
}>()

const graphStore = useGraphStore()
const isEditing = ref(false)
const editingName = ref('')

const editForm = ref({ name: '', type: '概念', description: '', definition: '', examplesText: '', resourcesText: '' })

// 节点颜色
const nodeColors: Record<string, string> = {
  '概念': '#6366f1', '定义': '#8b5cf6', '定理': '#ec4899',
  '公式': '#f59e0b', '算法': '#10b981', '实验': '#06b6d4',
}
const nodeColor = computed(() => {
  if (!props.node) return '#6366f1'
  return props.node.color || nodeColors[props.node.type] || '#6366f1'
})

const hasHierarchyChildren = computed(() => {
  if (!props.node) return false
  return graphStore.edges.some(e =>
    e.source === props.node!.id && (e.relation === 'CONTAINS' || e.relation === 'SUB_CONCEPT'),
  )
})
const isExpanded = computed(() => !!props.node && graphStore.expandedSet.has(props.node.id))

// 计算关联的边
const relatedEdges = computed(() => {
  if (!props.node) return []
  const nodeId = props.node.id
  return graphStore.edges
    .filter(e => e.source === nodeId || e.target === nodeId)
    .map(e => {
      const isOut = e.source === nodeId
      const targetNode = graphStore.nodes.find(n => n.id === (isOut ? e.target : e.source))
      return {
        direction: isOut ? 'out' : 'in',
        label: getRelationLabel(e.relation),
        target: targetNode?.label || (isOut ? e.target : e.source),
      }
    })
})

// 编辑操作
function startEdit() {
  if (!props.node) return
  editForm.value = {
    name: props.node.label,
    type: props.node.type || '概念',
    description: props.node.description || '',
    definition: props.node.definition || '',
    examplesText: (props.node.examples || []).join('\n'),
    resourcesText: (props.node.resources || []).join('\n'),
  }
  isEditing.value = true
}

// ======== 考试范围（教师设置） ========
const examScope = ref<boolean>(true)
const examScopeSaving = ref(false)

watch(() => props.node, (n) => {
  if (n) {
    examScope.value = n.exam_scope ?? true
  }
}, { immediate: true })

async function setExamScope(val: boolean) {
  if (!props.node || !props.courseId || examScopeSaving.value) return
  if (examScope.value === val) return
  examScopeSaving.value = true
  const prev = examScope.value
  examScope.value = val // 乐观更新
  try {
    await teacherApi.setNodeExamScope(props.courseId, props.node.id, val)
    // 同步更新 store 中的节点数据
    props.node.exam_scope = val
    props.node.exam = val
    ElMessage.success(`已设置为${val ? '考' : '不考'}`)
  } catch {
    examScope.value = prev // 回滚
    ElMessage.error('设置考试范围失败')
  } finally {
    examScopeSaving.value = false
  }
}

function cancelEdit() {
  isEditing.value = false
}

function saveEdit() {
  if (!props.node) return
  emit('save', props.node.id, {
    name: editForm.value.name,
    type: editForm.value.type,
    description: editForm.value.description,
    definition: editForm.value.definition,
    examples: editForm.value.examplesText.split('\n').map(v => v.trim()).filter(Boolean),
    resources: editForm.value.resourcesText.split('\n').map(v => v.trim()).filter(Boolean),
  })
  editingName.value = editForm.value.name
  isEditing.value = false
}

// 删除操作
async function handleDeleteClick() {
  if (!props.node) return
  emit('delete', props.node.id)
}
</script>

<style scoped>
/* ── 浮动面板（绝对定位在父容器内）── */
.float-panel {
  position: absolute;
  right: 12px;
  top: 12px;
  bottom: 12px;
  width: 340px;
  max-width: calc(100% - 24px);
  background: #ffffff;
  border-radius: 14px;
  box-shadow:
    0 20px 60px rgba(0, 0, 0, 0.15),
    0 0 0 1px rgba(0, 0, 0, 0.06);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 100;
}

/* ── 头部 ── */
.panel-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 14px 16px;
  border-bottom: 1px solid #f3f4f6;
  flex-shrink: 0;
}

.node-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  flex-shrink: 0;
}

.panel-node-name {
  font-size: 15px;
  font-weight: 700;
  color: #1f2937;
  margin: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.panel-head-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.icon-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #9ca3af;
  cursor: pointer;
  transition: all 0.15s;
}

.icon-btn:hover {
  background: #f3f4f6;
  color: #4b5563;
}

.icon-btn.danger:hover {
  background: #fee2e2;
  color: #ef4444;
}

/* ── 主体 ── */
.panel-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.panel-body::-webkit-scrollbar { width: 4px; }
.panel-body::-webkit-scrollbar-thumb {
  background: #e5e7eb;
  border-radius: 2px;
}

/* ── 表单字段 ── */
.field-label {
  display: block;
  font-size: 12px;
  font-weight: 600;
  color: #6b7280;
  margin-bottom: 4px;
  margin-top: 10px;
}

.field-label:first-child { margin-top: 0; }

.field-input,
.field-select,
.field-textarea {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  font-size: 13px;
  color: #374151;
  background: #f9fafb;
  outline: none;
  transition: border-color 0.15s;
  box-sizing: border-box;
  font-family: inherit;
}

.field-input:focus,
.field-select:focus,
.field-textarea:focus {
  border-color: #60A5FA;
  background: #fff;
}

.field-textarea {
  resize: vertical;
  min-height: 80px;
}

/* ── 按钮 ── */
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 8px 16px;
  border: none;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}

.btn-primary {
  background: #2563EB;
  color: #fff;
}

.btn-primary:hover { background: #1D4ED8; }

.btn-ghost {
  background: transparent;
  color: #6b7280;
  border: 1px solid #e5e7eb;
}

.btn-ghost:hover {
  background: #f3f4f6;
  color: #374151;
}

.w-full { width: 100%; }

/* ── 信息网格 ── */
.info-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.info-label {
  font-size: 11px;
  font-weight: 600;
  color: #9ca3af;
  text-transform: uppercase;
  letter-spacing: 0.4px;
}

.info-value {
  font-size: 12px;
  color: #374151;
}

.info-value.mono {
  font-family: 'SF Mono', 'Cascadia Code', 'Consolas', monospace;
  font-size: 11px;
  color: #6b7280;
  word-break: break-all;
}

.type-badge {
  display: inline-block;
  font-size: 12px;
  font-weight: 500;
  padding: 2px 10px;
  border-radius: 6px;
  width: fit-content;
}

/* ── 信息块 ── */
.info-block {
  margin-top: 14px;
}

.info-desc {
  margin: 4px 0 0;
  font-size: 13px;
  color: #4b5563;
  line-height: 1.7;
  white-space: pre-wrap;
}

.info-desc.empty {
  color: #d1d5db;
  font-style: italic;
}

/* ── 边列表 ── */
.edge-list {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 200px;
  overflow-y: auto;
}

.edge-item {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 10px;
  background: #f9fafb;
  border-radius: 6px;
  font-size: 12px;
}

.edge-arrow {
  color: #9ca3af;
  font-size: 11px;
  flex-shrink: 0;
}

.edge-rel {
  color: #2563EB;
  font-weight: 500;
  flex-shrink: 0;
}

.edge-target {
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ── 浮动面板动画 ── */
.float-panel-enter-active {
  transition: all 0.3s cubic-bezier(0.16, 1, 0.3, 1);
}

.float-panel-leave-active {
  transition: all 0.2s cubic-bezier(0.4, 0, 1, 1);
}

.float-panel-enter-from {
  opacity: 0;
  transform: translateX(40px);
}

.float-panel-leave-to {
  opacity: 0;
  transform: translateX(40px);
}

/* ── 考试范围开关 ── */
.exam-scope-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.exam-scope-toggle {
  display: flex;
  gap: 4px;
}

.toggle-btn {
  padding: 4px 14px;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  color: #9ca3af;
  background: #f9fafb;
  cursor: pointer;
  transition: all 0.15s;
}

.toggle-btn:hover:not(:disabled) {
  border-color: #BFDBFE;
  color: #2563EB;
}

.toggle-btn.active.is-danger {
  background: #ef4444;
  border-color: #ef4444;
  color: #fff;
}

.toggle-btn.active.is-info {
  background: #9ca3af;
  border-color: #9ca3af;
  color: #fff;
}

.toggle-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
