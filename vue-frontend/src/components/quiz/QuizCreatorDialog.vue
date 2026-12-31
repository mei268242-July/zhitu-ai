<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Loading, List as IconList, EditPen, Document, Plus,
  Search, ArrowUp, ArrowDown, Delete, View, Promotion,
  CircleCheck, Collection,
} from '@element-plus/icons-vue'
import { quizApi } from '@/api/quiz'

interface Props {
  modelValue: boolean
  courseId: number
  userId: number
  chapterList: any[]
  nodeOptions: Array<{ label: string; value: string }>
  initialNodeIds?: string[]
}
const props = defineProps<Props>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'published'): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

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

// ─── 知识点选择（左侧）───
const nodeFilter = ref('')
const selectedNodeIds = ref<string[]>([])
const localCustomNodes = ref<Array<{ label: string; value: string }>>([])
const showAddInput = ref(false)
const newKPInput = ref('')

const availableNodes = computed(() => [...props.nodeOptions, ...localCustomNodes.value])

const filteredNodes = computed(() => {
  if (!nodeFilter.value.trim()) return availableNodes.value
  const kw = nodeFilter.value.trim().toLowerCase()
  return availableNodes.value.filter(n => n.label.toLowerCase().includes(kw))
})

const selectedKPsText = computed(() => {
  // 把已选 node 的 label 拼接成 knowledge_points 文本（传给 generate）
  const labels = selectedNodeIds.value.map(id => {
    const n = availableNodes.value.find(o => o.value === id)
    return n ? n.label.split(' > ').pop() : ''
  }).filter(Boolean)
  return labels.join('、')
})

function toggleNode(id: string) {
  const idx = selectedNodeIds.value.indexOf(id)
  if (idx >= 0) selectedNodeIds.value.splice(idx, 1)
  else selectedNodeIds.value.push(id)
}

function addCustomKP() {
  const txt = newKPInput.value.trim()
  if (!txt) return
  // 自定义标签仅属于当前出题草稿，不能直接修改父组件传入的 props。
  const fakeId = `custom_${Date.now()}`
  localCustomNodes.value.push({ label: txt, value: fakeId })
  selectedNodeIds.value.push(fakeId)
  newKPInput.value = ''
  showAddInput.value = false
}

// ─── AI 模板卡（中间）───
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
      courseId: props.courseId,
      createdBy: props.userId,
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

// ─── 自定义录入（右侧）───
const activeTab = ref('choice')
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
      courseId: props.courseId,
      createdBy: props.userId,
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
    })
    ElMessage.success('题目已入库并加入草稿篮')
    // 清空表单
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
const saving = ref(false)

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
}
const basket = ref<BasketItem[]>([])

const totalScore = computed(() => basket.value.reduce((s, q) => s + (q.score || 0), 0))
const basketCount = computed(() => basket.value.length)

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
  if (!publishForm.value.title.trim()) {
    ElMessage.warning('请填写试卷标题')
    return
  }
  publishing.value = true
  try {
    const res = await quizApi.createExam({
      courseId: props.courseId,
      title: publishForm.value.title,
      description: publishForm.value.description,
      totalScore: totalScore.value,
      createdBy: props.userId,
      questions: basket.value.map((q, i) => ({
        question_id: q.question_id,
        score: q.score,
        order_num: i + 1,
      })),
    })
    const eid = res.data?.exam_id
    ElMessage.success(`试卷已创建（ID: ${eid}），状态为草稿，可在试卷列表发布给学生`)
    // 清理
    basket.value = []
    sessionStorage.removeItem(draftKey.value)
    publishForm.value = { title: '', totalScore: 100, description: '' }
    showPreview.value = false
    visible.value = false
    emit('published')
  } catch (e: any) {
    const msg = e?.response?.data?.detail || e?.message || '未知错误'
    ElMessage.error('发布失败: ' + msg)
  } finally {
    publishing.value = false
  }
}

// ─── 浮窗打开/关闭重置 ───
watch(visible, (v) => {
  if (v) {
    if (props.initialNodeIds?.length) {
      selectedNodeIds.value = [...new Set(props.initialNodeIds)]
    }
    activeTab.value = 'choice'
    const saved = sessionStorage.getItem(draftKey.value)
    if (saved && basket.value.length === 0) {
      try {
        const parsed = JSON.parse(saved)
        basket.value = Array.isArray(parsed?.basket) ? parsed.basket : []
        if (parsed?.publishForm) publishForm.value = parsed.publishForm
      } catch {
        sessionStorage.removeItem(draftKey.value)
      }
    }
  }
})

const draftKey = computed(() => `quiz_basket_draft_${props.courseId}`)

function handleSaveDraft() {
  sessionStorage.setItem(draftKey.value, JSON.stringify({
    basket: basket.value,
    publishForm: publishForm.value,
  }))
  ElMessage.success('草稿已暂存到本地')
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :show-close="true"
    :close-on-click-modal="false"
    width="92%"
    top="4vh"
    class="quiz-creator-dialog"
    destroy-on-close
  >
    <template #header>
      <div class="qc-header">
        <div class="qc-title">
          <el-icon :size="20" color="#6366f1"><Collection /></el-icon>
          <span>出题工作台</span>
          <el-tag size="small" type="info" round>草稿篮 {{ basketCount }} 题</el-tag>
          <el-tag size="small" type="warning" round>合计 {{ totalScore }} 分</el-tag>
        </div>
        <div class="qc-header-actions">
          <el-button :icon="View" @click="showPreview = true" :disabled="basketCount === 0">预览试卷</el-button>
          <el-button :icon="Collection" @click="handleSaveDraft" :disabled="basketCount === 0" plain>存草稿</el-button>
        </div>
      </div>
    </template>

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
            :class="{ 'is-active': selectedNodeIds.includes(n.value) }"
            @click="toggleNode(n.value)"
          >
            <el-icon v-if="selectedNodeIds.includes(n.value)" :size="14" color="#fff"><CircleCheck /></el-icon>
            <span v-else class="qc-node-dot" :style="{ background: '#cbd5e1' }"></span>
            <span class="qc-node-label" :title="n.label">{{ n.label }}</span>
          </div>
          <div v-if="filteredNodes.length === 0" class="qc-empty">无知识点数据</div>
        </div>
        <!-- 已选标签 -->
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

      <!-- ═══ 中栏：AI 模板卡 ═══ -->
      <section class="qc-col qc-col--mid">
        <div class="qc-col-head">
          <span class="qc-col-title">AI 智能出题</span>
          <span class="qc-col-sub">点击模板卡生成对应题型</span>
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
                <el-select v-model="card.difficulty" size="small">
                  <el-option v-for="d in DIFFS" :key="d.value" :label="d.label" :value="d.value" />
                </el-select>
              </div>
            </div>
            <el-button
              type="primary"
              class="qc-tc-gen"
              :loading="card.loading"
              :icon="card.loading ? Loading : Promotion"
              @click="generateByCard(card)"
            >
              {{ card.loading ? '生成中...' : `生成${card.label}` }}
            </el-button>
          </div>
        </div>
      </section>

      <!-- ═══ 右栏：自定义录入 ═══ -->
      <section class="qc-col qc-col--right">
        <div class="qc-col-head">
          <span class="qc-col-title">自定义出题</span>
          <span class="qc-col-sub">录入后入库并加入草稿篮</span>
        </div>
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
        <el-button
          type="success"
          class="qc-add-basket"
          :icon="Plus"
          :loading="saving"
          @click="addCustomToBasket"
        >录入并加入草稿篮</el-button>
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
      <div class="qc-basket-list" v-if="basketCount > 0">
        <div v-for="(q, idx) in basket" :key="q.question_id" class="qc-basket-item">
          <div class="qc-bi-left">
            <span class="qc-bi-no">{{ idx + 1 }}</span>
            <el-tag size="small" effect="dark" :style="{ backgroundColor: TYPE_COLOR[q.type], borderColor: TYPE_COLOR[q.type] }">{{ TYPE_LABEL[q.type] || q.type }}</el-tag>
            <el-tag size="small" :type="q.source === 'ai' ? 'primary' : 'success'">{{ q.source === 'ai' ? 'AI' : '手动' }}</el-tag>
            <span class="qc-bi-stem" :title="q.stem">{{ q.stem }}</span>
          </div>
          <div class="qc-bi-right">
            <span class="qc-bi-score">
              <label>分值</label>
              <el-input-number v-model="q.score" :min="1" :max="50" size="small" controls-position="right" style="width:90px" />
            </span>
            <el-button-group>
              <el-button :icon="ArrowUp" size="small" :disabled="idx === 0" @click="moveUp(idx)" />
              <el-button :icon="ArrowDown" size="small" :disabled="idx === basketCount - 1" @click="moveDown(idx)" />
            </el-button-group>
            <el-button :icon="Delete" size="small" type="danger" text @click="removeFromBasket(idx)" />
          </div>
        </div>
      </div>
      <div v-else class="qc-basket-empty">
        <el-icon :size="32" color="#cbd5e1"><Collection /></el-icon>
        <p>草稿篮为空</p>
        <span>从中间 AI 模板卡生成题目，或右侧自定义录入</span>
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
    <el-dialog v-model="showPreview" title="试卷预览" width="640px" append-to-body>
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
  </el-dialog>
</template>

<style scoped>
.quiz-creator-dialog :deep(.el-dialog__body) {
  padding: 0;
}
.qc-header {
  display: flex; align-items: center; justify-content: space-between; width: 100%;
}
.qc-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; }
.qc-header-actions { display: flex; gap: 8px; }

.qc-body {
  display: grid;
  grid-template-columns: 220px 1fr 1fr;
  gap: 12px;
  padding: 12px 16px;
  height: 60vh;
  overflow: hidden;
}
.qc-col {
  display: flex; flex-direction: column;
  background: #f8fafc; border-radius: 10px; border: 1px solid #e2e8f0;
  overflow: hidden;
}
.qc-col--mid { background: linear-gradient(180deg, #f5f3ff 0%, #f8fafc 100%); }
.qc-col--right { background: linear-gradient(180deg, #fff7ed 0%, #f8fafc 100%); }
.qc-col-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px; border-bottom: 1px solid #e2e8f0;
}
.qc-col-title { font-weight: 700; font-size: 14px; color: #1e293b; }
.qc-col-sub { font-size: 11px; color: #94a3b8; }

/* 左栏 */
.qc-search { padding: 8px 10px; }
.qc-node-list { flex: 1; overflow-y: auto; padding: 0 10px 8px; }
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

/* 中栏模板卡 */
.qc-cards { flex: 1; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 10px; }
.qc-template-card {
  background: #fff; border-radius: 10px; padding: 12px;
  border: 1px solid #e2e8f0; border-left: 3px solid var(--card-color);
  box-shadow: 0 1px 3px rgba(0,0,0,.04);
  transition: all .2s;
}
.qc-template-card:hover { box-shadow: 0 4px 12px rgba(99,102,241,.15); transform: translateY(-1px); }
.qc-tc-head { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; color: var(--card-color); }
.qc-tc-name { font-weight: 700; font-size: 14px; }
.qc-tc-config { display: flex; flex-direction: column; gap: 8px; margin-bottom: 10px; }
.qc-tc-row { display: flex; align-items: center; justify-content: space-between; }
.qc-tc-label { font-size: 12px; color: #64748b; }
.qc-tc-gen { width: 100%; }

/* 右栏自定义 */
.qc-tabs { padding: 0 12px; }
.qc-tabs :deep(.el-tabs__header) { margin: 0; }
.qc-form { flex: 1; overflow-y: auto; padding: 8px 12px; }
.qc-form-item { margin-bottom: 10px; }
.qc-form-item > label { display: block; font-size: 12px; color: #64748b; margin-bottom: 4px; font-weight: 600; }
.qc-hint { color: #cbd5e1; font-weight: 400; }
.qc-form-row { display: flex; gap: 10px; }
.qc-form-item--half { flex: 1; }
.qc-add-basket { margin: 8px 12px 12px; }

/* 草稿篮 */
.qc-basket {
  border-top: 1px solid #e2e8f0; padding: 10px 16px; background: #fff;
  max-height: 28vh; overflow-y: auto;
}
.qc-basket-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.qc-basket-title { display: flex; align-items: center; gap: 6px; font-weight: 700; font-size: 13px; color: #1e293b; }
.qc-basket-list { display: flex; flex-direction: column; gap: 6px; }
.qc-basket-item {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 10px; background: #f8fafc; border-radius: 8px; border: 1px solid #e2e8f0;
}
.qc-bi-left { display: flex; align-items: center; gap: 8px; flex: 1; min-width: 0; }
.qc-bi-no { width: 22px; height: 22px; border-radius: 50%; background: #6366f1; color: #fff;
  display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700; flex-shrink: 0; }
.qc-bi-stem { font-size: 12px; color: #475569; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
.qc-bi-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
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
.qc-preview-title { font-size: 18px; font-weight: 700; text-align: center; margin: 0 0 4px; }
.qc-preview-meta { text-align: center; color: #64748b; font-size: 12px; margin: 0 0 16px; }
.qc-preview-list { max-height: 50vh; overflow-y: auto; }
.qc-preview-q { padding: 10px; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 8px; }
.qc-pq-head { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.qc-pq-no { font-weight: 700; color: #1e293b; }
.qc-pq-score { margin-left: auto; color: #f59e0b; font-size: 12px; }
.qc-pq-stem { font-size: 13px; color: #1e293b; margin: 0 0 8px; }
.qc-pq-opts { margin: 4px 0 8px 16px; }
.qc-pq-opt { font-size: 12px; color: #475569; padding: 2px 0; }
.qc-pq-ans { font-size: 12px; color: #475569; padding: 2px 0; }
.qc-pq-ans label { color: #6366f1; font-weight: 600; }
</style>
