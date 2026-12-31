<template>
  <div class="flex items-center gap-4">
    <!-- 录音按钮 -->
    <el-button
      v-if="!isRecording && !recordedBlob"
      type="primary"
      size="large"
      circle
      @click="$emit('start')"
    >
      <el-icon size="20"><Microphone /></el-icon>
    </el-button>

    <!-- 录音中 -->
    <template v-if="isRecording">
      <div class="flex items-center gap-2">
        <div class="w-3 h-3 rounded-full bg-red-500 animate-pulse" />
        <span class="text-red-500 font-medium">录音中...</span>
        <span class="text-gray-500">{{ formatDuration(recordDuration) }}</span>
      </div>
      <el-button type="danger" size="large" circle @click="$emit('stop')">
        <el-icon size="20"><VideoPause /></el-icon>
      </el-button>
    </template>

    <!-- 录音完成 -->
    <template v-if="recordedBlob && !isRecording">
      <div class="flex items-center gap-2">
        <audio :src="audioUrl" controls class="h-8" />
      </div>
      <el-button text type="primary" @click="$emit('reset')">
        <el-icon><Refresh /></el-icon> 重新录制
      </el-button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  isRecording: boolean
  recordedBlob: Blob | null
  recordDuration: number
}>()

defineEmits<{
  start: []
  stop: []
  reset: []
}>()

const audioUrl = computed(() => {
  if (props.recordedBlob) {
    return URL.createObjectURL(props.recordedBlob)
  }
  return ''
})

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`
}
</script>
