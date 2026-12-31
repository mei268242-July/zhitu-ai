<template>
  <div class="border-t border-gray-200 bg-white p-4">
    <!-- 已选附件预览 -->
    <div v-if="attachedFile" class="mb-2 flex items-center gap-2 bg-blue-50 rounded-lg px-3 py-2">
      <span class="text-sm">
        <template v-if="attachType === 'file'">📎</template>
        <template v-else>📷</template>
        {{ attachedFile.name }}
      </span>
      <span class="text-xs text-gray-400">({{ formatSize(attachedFile.size) }})</span>
      <el-button text size="small" type="danger" @click="clearAttachment">
        <el-icon><Close /></el-icon>
      </el-button>
    </div>

    <!-- 输入区 -->
    <div class="flex items-end gap-2">
      <textarea
        ref="textareaRef"
        v-model="inputText"
        rows="1"
        :placeholder="attachedFile ? '输入补充说明（可选），然后按 Ctrl+Enter 发送...' : '输入问题，或上传文件/截图后输入说明，Ctrl+Enter 发送...'"
        :disabled="disabled"
        class="flex-1 resize-none border border-gray-300 rounded-lg px-3 py-2 text-sm outline-none focus:border-blue-400 focus:ring-1 focus:ring-blue-200"
        style="max-height:10rem;overflow-y:auto"
        @input="autoResize"
        @keydown.ctrl.enter.prevent="handleSend"
      />
      <el-button
        type="primary"
        :disabled="(!inputText.trim() && !attachedFile) || disabled"
        :loading="loading"
        @click="handleSend"
      >
        <el-icon><Promotion /></el-icon>
      </el-button>
    </div>

    <div class="flex items-center justify-between mt-2">
      <div class="flex items-center gap-2">
        <el-button
          v-if="showSkipGuidance"
          text
          size="small"
          type="warning"
          @click="$emit('skip-guidance')"
        >
          跳过引导，直接回答
        </el-button>
      </div>
      <!-- 右下角上传按钮组 -->
      <div class="flex items-center gap-1">
        <!-- 文件上传 -->
        <template v-if="showFileUpload">
          <input
            ref="fileInputRef"
            type="file"
            :accept="fileAccept"
            style="display:none"
            @change="onFileSelected"
          />
          <el-tooltip content="上传实验文件 (.pkt/.pka/.topo)" placement="top">
            <el-button text size="small" circle :disabled="disabled" @click="fileInputRef?.click()">
              <el-icon :size="18"><FolderOpened /></el-icon>
            </el-button>
          </el-tooltip>
        </template>
        <!-- 截图上传 -->
        <template v-if="showScreenshot">
          <input
            ref="imgInputRef"
            type="file"
            accept="image/*"
            style="display:none"
            @change="onScreenshotSelected"
          />
          <el-tooltip content="上传实验截图" placement="top">
            <el-button text size="small" circle :disabled="disabled" @click="imgInputRef?.click()">
              <el-icon :size="18"><Picture /></el-icon>
            </el-button>
          </el-tooltip>
        </template>
        <!-- 语音输入 -->
        <template v-if="showVoice">
          <el-button
            text size="small" circle
            :disabled="disabled"
            :type="recording ? 'danger' : 'default'"
            @click="$emit('toggle-voice')"
          >
            <el-icon :size="18"><Microphone /></el-icon>
          </el-button>
        </template>
        <span class="text-xs text-gray-400 ml-1">Ctrl + Enter 发送</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, nextTick } from 'vue'

defineProps<{
  disabled?: boolean
  loading?: boolean
  showSkipGuidance?: boolean
  showFileUpload?: boolean
  showScreenshot?: boolean
  showVoice?: boolean
  fileAccept?: string
  recording?: boolean
}>()

const emit = defineEmits<{
  send: [text: string, file?: File, fileType?: string]
  'skip-guidance': []
  'toggle-voice': []
}>()

const inputText = ref('')
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
const imgInputRef = ref<HTMLInputElement | null>(null)
const attachedFile = ref<File | null>(null)
const attachType = ref<'file' | 'screenshot'>('file')

function autoResize() {
  nextTick(() => {
    const el = textareaRef.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 160) + 'px'
  })
}

function handleSend() {
  const text = inputText.value.trim()
  if (!text && !attachedFile.value) return

  if (attachedFile.value) {
    // 有附件：发送文件+文字
    emit('send', text || '请分析此文件', attachedFile.value, attachType.value)
    attachedFile.value = null
  } else {
    // 纯文字
    emit('send', text)
  }
  inputText.value = ''
}

function onFileSelected(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) {
    attachedFile.value = file
    attachType.value = 'file'
  }
  input.value = ''
}

function onScreenshotSelected(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) {
    attachedFile.value = file
    attachType.value = 'screenshot'
  }
  input.value = ''
}

function clearAttachment() {
  attachedFile.value = null
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}
</script>
