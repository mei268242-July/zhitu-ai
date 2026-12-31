<template>
  <!-- 悬浮容器（可拖动） -->
  <div
    class="ai-adjust-shell fixed z-50 select-none"
    :style="{ left: posX + 'px', top: posY + 'px' }"
  >
    <!-- 收缩状态：明确文字入口，避免悬浮圆球遮挡内容。 -->
    <div
      v-if="!expanded"
      class="ai-adjust-trigger"
      @mousedown="onDragStart"
      @click="onToggleExpand"
      title="AI调整学习路径"
    >
      <el-icon :size="17" color="#fff"><MagicStick /></el-icon>
      <span>调整学习路径</span>
    </div>

    <!-- 展开状态：对话窗口 -->
    <div
      v-else
      class="ai-adjust-dialog"
    >
      <!-- 标题栏（可拖动） -->
      <div
        class="flex items-center justify-between px-4 py-2.5 bg-gradient-to-r from-blue-600 to-blue-400 cursor-move"
        @mousedown="onDragStart"
      >
        <div class="flex items-center gap-2 text-white text-sm font-semibold">
          <el-icon :size="16"><MagicStick /></el-icon>
          AI 调整学习路径
        </div>
        <el-icon
          class="text-white cursor-pointer hover:bg-white/20 rounded p-0.5"
          :size="16"
          @click="collapsePanel"
        >
          <Close />
        </el-icon>
      </div>

      <div class="dialog-body">
        <section class="chat-column">
          <div class="chat-scroll">
            <div v-if="messages.length === 0" class="chat-empty">
              <b>告诉系统你想怎样调整路径</b>
              <p>无需大模型，支持“重新学习X”“跳过X”“精简到4步”“每天40分钟”等。</p>
            </div>
            <div v-for="(msg, i) in messages" :key="i" class="message-row" :class="msg.role">
              <span>{{ msg.content }}</span>
            </div>
            <div v-if="loading" class="loading-state">
              <el-icon class="is-loading text-blue-500" :size="20"><Loading /></el-icon>
              <p>正在重新计算并校验路径…</p>
            </div>
          </div>
        </section>

        <section class="comparison-panel">
          <header><div><b>调整前后对比</b><span>只有路径真实变化才标记成功</span></div><i v-if="lastComparison" :class="lastComparison.changed ? 'changed' : 'unchanged'">{{ lastComparison.changed ? '已变化' : '无变化' }}</i></header>
          <div v-if="lastComparison" class="comparison-content">
            <div class="compare-columns">
              <div><label>调整前 · {{ lastComparison.beforeMinutes }}分钟</label><p><span v-for="item in lastComparison.before" :key="item.nodeId">{{ item.nodeName }}</span></p></div>
              <strong>→</strong>
              <div><label>调整后 · {{ lastComparison.afterMinutes }}分钟</label><p><span v-for="item in lastComparison.after" :key="item.nodeId">{{ item.nodeName }}</span></p></div>
            </div>
            <div class="change-summary"><b>调整说明</b><p>{{ lastComparison.explanation }}</p><small v-if="lastComparison.added.length">新增：{{ lastComparison.added.map(item => item.nodeName).join('、') }}</small><small v-if="lastComparison.removed.length">移除：{{ lastComparison.removed.map(item => item.nodeName).join('、') }}</small><small v-if="lastComparison.moved.length">换序：{{ lastComparison.moved.map(item => item.nodeName).join('、') }}</small></div>
          </div>
          <div v-else class="comparison-empty"><span>⇄</span><p>提交要求后，这里会展示调整前后的知识点、时间和变化原因。</p></div>
        </section>
      </div>

      <!-- 快捷指令 -->
      <div class="px-3 py-2 flex flex-wrap gap-1.5 border-t border-gray-100">
        <el-button
          v-for="shortcut in shortcuts"
          :key="shortcut.label"
          size="small"
          round
          :disabled="loading"
          @click="useShortcut(shortcut)"
        >
          {{ shortcut.label }}
        </el-button>
      </div>

      <!-- 输入框 -->
      <div class="p-3 border-t border-gray-100 flex gap-2">
        <el-input
          v-model="inputText"
          size="small"
          placeholder="输入调整需求..."
          :disabled="loading"
          @keyup.enter="handleSend"
        />
        <el-button
          type="primary"
          size="small"
          :loading="loading"
          @click="handleSend"
        >
          发送
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { MagicStick, Close, Loading } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { studentApi } from '@/api/student'
import type { LearningPathResponse } from '@/types/api'

const props = defineProps<{
  courseId: number
  mode: string
  currentPath: string[]
}>()

const emit = defineEmits<{
  'adjust-success': [data: LearningPathResponse]
  'adjust-error': []
}>()

const authStore = useAuthStore()

const expanded = ref(false)
const loading = ref(false)
const inputText = ref('')
const messages = ref<Array<{ role: 'user' | 'ai'; content: string }>>([])
const lastComparison = ref<NonNullable<LearningPathResponse['comparison']> | null>(null)

// 拖动状态
const posX = ref(Math.max(16, window.innerWidth - 180))
const posY = ref(Math.max(16, window.innerHeight - 78))
let dragging = false
let dragStartX = 0
let dragStartY = 0
let posStartX = 0
let posStartY = 0
let hasDragged = false
let collapsedPosX = posX.value
let collapsedPosY = posY.value

const shortcuts = [
  { label: '🎯 重点复习', instruction: '请重点安排我学习薄弱知识点，把正确率低的知识点提前并增加学习时间' },
  { label: '⏭️ 跳过已会', instruction: '请跳过我已经掌握的知识点，只保留学习中或未掌握的内容' },
  { label: '📐 精简路径', instruction: '时间紧张，请精简路径，只保留考试范围内的核心知识点' },
  { label: '🔄 恢复默认', instruction: '恢复默认学习路径' },
]

function onDragStart(e: MouseEvent) {
  dragging = true
  hasDragged = false
  dragStartX = e.clientX
  dragStartY = e.clientY
  posStartX = posX.value
  posStartY = posY.value
  document.addEventListener('mousemove', onDragMove)
  document.addEventListener('mouseup', onDragEnd)
}

function onDragMove(e: MouseEvent) {
  if (!dragging) return
  const dx = e.clientX - dragStartX
  const dy = e.clientY - dragStartY
  if (Math.abs(dx) > 3 || Math.abs(dy) > 3) hasDragged = true
  posX.value = Math.max(12, Math.min(window.innerWidth - (expanded.value ? 760 : 170), posStartX + dx))
  posY.value = Math.max(12, Math.min(window.innerHeight - 60, posStartY + dy))
}

function onDragEnd() {
  dragging = false
  document.removeEventListener('mousemove', onDragMove)
  document.removeEventListener('mouseup', onDragEnd)
}

function onToggleExpand() {
  // 如果刚拖动过，不触发展开
  if (hasDragged) {
    hasDragged = false
    return
  }
  // 记录小按钮原来的锚点。大窗口为了完整显示可以临时向左上移动，
  // 但收起后必须回到这个位置，不能把临时坐标遗留给按钮。
  collapsedPosX = posX.value
  collapsedPosY = posY.value
  expanded.value = true
  posX.value = Math.max(12, Math.min(posX.value, window.innerWidth - 780))
  posY.value = Math.max(12, Math.min(posY.value, window.innerHeight - 590))
}

function collapsePanel() {
  expanded.value = false
  posX.value = Math.max(12, Math.min(collapsedPosX, window.innerWidth - 170))
  posY.value = Math.max(12, Math.min(collapsedPosY, window.innerHeight - 60))
}

function useShortcut(shortcut: { label: string; instruction: string }) {
  inputText.value = shortcut.instruction
  handleSend()
}

async function handleSend() {
  const instruction = inputText.value.trim()
  if (!instruction || loading.value || !authStore.userId) return

  messages.value.push({ role: 'user', content: instruction })
  inputText.value = ''
  loading.value = true

  try {
    const res = await studentApi.adjustLearningPath(
      authStore.userId,
      props.courseId,
      instruction,
      props.mode,
      props.currentPath,
    )

    const data = res.data
    if (data.learningPath && data.learningPath.length > 0) {
      lastComparison.value = data.comparison || null
      const comparison = data.comparison
      const content = comparison?.changed
        ? `路径已根据你的要求重新计算：${comparison.explanation}。预计用时由${comparison.beforeMinutes}分钟调整为${comparison.afterMinutes}分钟。`
        : `系统已理解你的要求，但重新计算后路径没有变化。${comparison?.explanation || '当前顺序仍是满足前置关系和学习证据的最优结果。'}`
      messages.value.push({
        role: 'ai',
        content,
      })
      if (comparison?.changed) emit('adjust-success', data)
    } else {
      messages.value.push({ role: 'ai', content: data.comparison?.explanation || '没有生成可执行的调整结果，请使用课程图谱中的完整知识点名称。' })
      emit('adjust-error')
    }
  } catch {
    messages.value.push({ role: 'ai', content: '路径调整失败，请稍后重试；当前路径没有改变。' })
    emit('adjust-error')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.ai-adjust-trigger{display:flex;align-items:center;gap:8px;padding:11px 15px;border:1px solid rgba(255,255,255,.3);border-radius:12px;color:#fff;background:#2563EB;box-shadow:0 9px 24px rgba(37,99,235,.25);font-size:12px;font-weight:750;cursor:pointer;transition:.18s}.ai-adjust-trigger:hover{transform:translateY(-2px);background:#1D4ED8}.ai-adjust-dialog{width:min(780px,calc(100vw - 24px));overflow:hidden;border:1px solid #dde0ea;border-radius:17px;background:#fff;box-shadow:0 22px 60px rgba(37,42,76,.24)}
.dialog-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,.9fr);height:390px;background:#f7f8fb}.chat-column{min-width:0;border-right:1px solid #e3e5ed}.chat-scroll{box-sizing:border-box;height:100%;overflow-y:auto;padding:15px}.chat-empty{display:flex;height:100%;flex-direction:column;align-items:center;justify-content:center;color:#8b91a3;text-align:center}.chat-empty b{color:#4b5165;font-size:14px}.chat-empty p{max-width:300px;margin:7px 0 0;font-size:11px;line-height:1.55}.message-row{display:flex;margin-bottom:10px}.message-row.user{justify-content:flex-end}.message-row span{display:inline-block;max-width:84%;padding:9px 11px;border:1px solid #e0e3eb;border-radius:11px;color:#596075;background:#fff;font-size:12px;line-height:1.55}.message-row.user span{border-color:#2563EB;color:#fff;background:#2563EB}.loading-state{padding:15px;color:#8b91a3;text-align:center;font-size:11px}.loading-state p{margin:5px 0 0}
.comparison-panel{padding:15px;overflow-y:auto;background:#fff}.comparison-panel>header{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.comparison-panel header b,.comparison-panel header span{display:block}.comparison-panel header b{color:#34394c;font-size:13px}.comparison-panel header span{margin-top:3px;color:#989eae;font-size:10px}.comparison-panel header i{padding:4px 7px;border-radius:6px;font-size:10px;font-style:normal;font-weight:750}.comparison-panel header i.changed{color:#15803d;background:#dcfce7}.comparison-panel header i.unchanged{color:#a16207;background:#fef3c7}.comparison-content{margin-top:13px}.compare-columns{display:grid;grid-template-columns:1fr 18px 1fr;align-items:start;gap:6px}.compare-columns>strong{padding-top:28px;color:#9aa0b0;text-align:center}.compare-columns>div{min-width:0;padding:10px;border:1px solid #e6e8ef;border-radius:10px;background:#fafbfc}.compare-columns label{color:#2563EB;font-size:10px;font-weight:750}.compare-columns p{display:flex;flex-wrap:wrap;gap:4px;margin:8px 0 0}.compare-columns p span{padding:4px 6px;border-radius:6px;color:#62697b;background:#eceef4;font-size:9px}.change-summary{margin-top:11px;padding:10px;border-radius:10px;background:#F0F7FF}.change-summary b{color:#2563EB;font-size:10px}.change-summary p{margin:5px 0;color:#555c70;font-size:11px;line-height:1.5}.change-summary small{display:block;margin-top:4px;color:#7e8597;font-size:10px}.comparison-empty{display:flex;height:310px;flex-direction:column;align-items:center;justify-content:center;color:#9aa0b0;text-align:center}.comparison-empty span{font-size:29px}.comparison-empty p{max-width:230px;margin:8px 0 0;font-size:11px;line-height:1.55}
@media(max-width:800px){.ai-adjust-shell{left:12px!important;right:12px;top:auto!important;bottom:12px}.ai-adjust-trigger{margin-left:auto}.ai-adjust-dialog{width:100%}.dialog-body{grid-template-columns:1fr;height:60vh}.chat-column{min-height:230px;border-right:0;border-bottom:1px solid #e3e5ed}.comparison-panel{max-height:280px}.comparison-empty{height:170px}}
</style>
