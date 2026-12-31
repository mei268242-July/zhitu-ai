<template>
  <div class="flex flex-col h-full overflow-hidden bg-gradient-to-b from-blue-50/60 to-transparent">
    <!-- V2: 知识点标签徽章 -->
    <div v-if="topic" class="flex items-center gap-2 px-4 py-2 bg-blue-50 border-b border-blue-100">
      <el-tag type="info" size="default" closable @close="$emit('clear-topic')">
        📚 {{ topic }}
      </el-tag>
      <span class="text-xs text-gray-400">当前聚焦此知识点</span>
    </div>

    <!-- V9: 模式切换开关 -->
    <div v-if="showModeSwitch !== false" class="flex items-center justify-between px-4 py-2 border-b border-blue-100/60 bg-white/70 backdrop-blur-sm">
      <div class="flex items-center gap-1 bg-white rounded-lg border border-blue-200 p-0.5 shadow-sm">
        <button
          class="px-3 py-1 text-xs rounded-md transition-colors"
          :class="chatMode === 'guided' ? 'bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm' : 'text-gray-500 hover:text-gray-700'"
          @click="$emit('update:chatMode', 'guided')"
        >🔍 引导模式</button>
        <button
          class="px-3 py-1 text-xs rounded-md transition-colors"
          :class="chatMode === 'direct' ? 'bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm' : 'text-gray-500 hover:text-gray-700'"
          @click="$emit('update:chatMode', 'direct')"
        >💬 普通模式</button>
      </div>
      <span class="text-xs text-gray-400">
        {{ chatMode === 'guided' ? 'AI 将引导你逐步思考' : 'AI 将直接给出完整回答' }}
      </span>
    </div>

    <!-- 消息列表 -->
    <div ref="msgContainer" class="flex-1 overflow-y-auto min-h-0 p-4 scrollbar-thin">
      <template v-if="messages.length === 0">
        <!-- V19: 空状态美化：渐变欢迎卡片 -->
        <div class="h-full flex-center">
          <div class="w-full max-w-xl">
            <!-- 欢迎头卡 -->
            <div class="relative overflow-hidden rounded-2xl p-6 mb-5 text-white hero-card">
              <div class="relative z-10">
                <div class="flex items-center gap-3 mb-2">
                  <div class="w-11 h-11 rounded-full bg-white/20 backdrop-blur flex-center shadow-inner">
                    <el-icon size="22"><ChatDotRound /></el-icon>
                  </div>
                  <div>
                    <div class="text-lg font-bold leading-tight">AI 实验指导助教</div>
                    <div class="text-xs text-blue-100">基于本地拓扑解析 · 实验问答</div>
                  </div>
                </div>
                <div class="text-[13px] leading-relaxed text-blue-50/90 mt-2">
                  上传 .pkt、.pka 或 .topo 文件可先查看完整的本地拓扑报告；随后在同一对话中提问，普通模式直接回答，引导模式逐步带你验证。
                </div>
              </div>
              <!-- 装饰圆 -->
              <div class="hero-deco hero-deco-1"></div>
              <div class="hero-deco hero-deco-2"></div>
              <div class="hero-deco hero-deco-3"></div>
            </div>

            <!-- 快捷问题 -->
            <div class="text-xs font-medium text-gray-400 mb-2 px-1">💡 试试这样问</div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <button
                v-for="q in quickQuestions"
                :key="q"
                class="quick-q"
                @click="$emit('send', q)"
              >
                <span class="w-6 h-6 rounded-md bg-blue-50 text-blue-500 flex-center shrink-0">
                  <el-icon :size="13"><QuestionFilled /></el-icon>
                </span>
                <span class="text-left leading-snug">{{ q }}</span>
                <el-icon :size="13" class="ml-auto text-gray-300 shrink-0"><Right /></el-icon>
              </button>
            </div>

            <!-- 学习建议标签 -->
            <div class="flex flex-wrap gap-2 mt-5 justify-center">
              <span v-for="tip in tips" :key="tip" class="tip-chip">{{ tip }}</span>
            </div>
          </div>
        </div>
      </template>
      <template v-else>
        <MessageBubble
          v-for="msg in messages"
          :key="msg.id"
          :message="msg"
          @ask="$emit('send', $event)"
        />
        <!-- 流式输出指示 -->
        <div v-if="isStreaming" class="flex items-center gap-2 text-gray-400 text-sm ml-11">
          <span class="typing-dot"></span>
          <span class="typing-dot"></span>
          <span class="typing-dot"></span>
          <span class="ml-1">AI 正在思考</span>
          <!-- V20: 停止生成 -->
          <button class="stop-btn" @click="$emit('stop-streaming')">
            <el-icon :size="12"><VideoPause /></el-icon> 停止
          </button>
        </div>
      </template>
    </div>

    <!-- 输入区 -->
    <ChatInput
      :disabled="isStreaming"
      :loading="isStreaming"
      :show-skip-guidance="messages.length > 0 && chatMode === 'guided'"
      :show-file-upload="uploadMode === 'file' || uploadMode === 'all'"
      :show-screenshot="uploadMode === 'screenshot' || uploadMode === 'all'"
      :show-voice="uploadMode === 'voice' || uploadMode === 'all'"
      :file-accept="fileAccept"
      :recording="recording"
      @send="(text, file, fileType) => $emit('send', text, file, fileType)"
      @skip-guidance="$emit('skip-guidance')"
      @toggle-voice="$emit('toggle-voice')"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import MessageBubble from './MessageBubble.vue'
import ChatInput from './ChatInput.vue'
import { QuestionFilled, Right, VideoPause } from '@element-plus/icons-vue'
import type { Message } from '@/types/chat'

const props = defineProps<{
  messages: Message[]
  isStreaming: boolean
  topic?: string          // V2: 知识点标签
  chatMode?: 'guided' | 'direct'  // V9: 对话模式
  showModeSwitch?: boolean
  uploadMode?: 'none' | 'file' | 'screenshot' | 'voice' | 'all'  // V2: 上传模式
  fileAccept?: string     // V2: 接受的文件类型
  recording?: boolean     // V2: 是否正在录音
}>()

defineEmits<{
  send: [text: string, file?: File, fileType?: string]
  'skip-guidance': []
  'clear-topic': []
  'toggle-voice': []
  'stop-streaming': []    // V20: 停止生成
  'update:chatMode': [mode: 'guided' | 'direct']
}>()

const msgContainer = ref<HTMLElement | null>(null)

watch(() => props.messages.length, async () => {
  await nextTick()
  if (msgContainer.value) {
    msgContainer.value.scrollTop = msgContainer.value.scrollHeight
  }
})

const quickQuestions = computed(() => {
  if (props.topic) {
    return [
      `${props.topic} 的核心概念是什么？`,
      `${props.topic} 在实际中如何应用？`,
      `${props.topic} 的学习重难点有哪些？`,
      `${props.topic} 和其他知识点有什么关联？`,
    ]
  }
  return [
    '解析拓扑文件',
    '这个实验做得对吗？',
    '说一下这个实验的思路',
    '如何验证实验结果？',
  ]
})

const tips = ['📁 本地解析拓扑', '🧭 可切换引导与普通模式', '🔎 基于当前实验对话回答', '🧪 依据实测配置和连线']
</script>

<style scoped>
/* 打字机圆点动画 */
.typing-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #93c5fd;
  animation: typingBounce 1.2s infinite ease-in-out;
}
.typing-dot:nth-child(2) { animation-delay: 0.15s; }
.typing-dot:nth-child(3) { animation-delay: 0.3s; }
@keyframes typingBounce {
  0%, 80%, 100% { transform: translateY(0); opacity: 0.5; }
  40% { transform: translateY(-4px); opacity: 1; }
}

/* V20: 停止生成按钮 */
.stop-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  color: #dc2626;
  background: #fef2f2;
  border: 1px solid #fecaca;
  cursor: pointer;
  transition: all 0.15s;
}
.stop-btn:hover { background: #fee2e2; border-color: #f87171; }

/* 欢迎卡片渐变头部 */
.hero-card {
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 45%, #7c3aed 100%);
  box-shadow: 0 10px 30px rgba(37, 99, 235, 0.28);
}
.hero-deco {
  position: absolute;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.10);
}
.hero-deco-1 { width: 160px; height: 160px; right: -40px; top: -60px; }
.hero-deco-2 { width: 90px; height: 90px; right: 90px; bottom: -40px; background: rgba(255,255,255,0.08); }
.hero-deco-3 { width: 40px; height: 40px; left: 40%; bottom: -12px; background: rgba(255,255,255,0.12); }

/* 快捷问题卡片 */
.quick-q {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 13px;
  color: #374151;
  background: #fff;
  border: 1px solid #e5e7eb;
  cursor: pointer;
  transition: all 0.18s;
  box-shadow: 0 1px 3px rgba(0,0,0,0.04);
}
.quick-q:hover {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1e40af;
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.12);
}

/* 学习建议标签 */
.tip-chip {
  font-size: 11px;
  padding: 3px 10px;
  border-radius: 999px;
  color: #2563eb;
  background: #eff6ff;
  border: 1px solid #dbeafe;
}
</style>
