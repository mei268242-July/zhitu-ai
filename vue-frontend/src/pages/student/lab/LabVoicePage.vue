<template>
  <div class="page-container">
    <h1 class="text-xl font-bold text-gray-800 mb-6">🎤 语音提问</h1>

    <div class="mb-4">
      <PlatformSwitch v-model="labStore.platform" />
    </div>

    <div class="card-base mb-6">
      <div class="flex-center py-8 flex-col gap-4">
        <p class="text-sm text-gray-500 mb-2">点击按钮开始录音，描述你的实验问题</p>
        <VoiceRecorder
          :is-recording="isRecording"
          :recorded-blob="recordedBlob"
          :record-duration="recordDuration"
          @start="handleStart"
          @stop="handleStop"
          @reset="handleReset"
        />
      </div>
    </div>

    <!-- 转写结果 -->
    <div v-if="transcribedText" class="card-base mb-6">
      <h3 class="text-sm font-medium text-gray-600 mb-2">📝 转写文字</h3>
      <p class="text-gray-700">{{ transcribedText }}</p>
    </div>

    <!-- AI 指导 -->
    <div v-if="labStore.isLoading" class="flex-center py-8">
      <el-result icon="info" title="AI 正在分析你的问题...">
        <template #icon><el-icon class="animate-spin" size="40"><Loading /></el-icon></template>
      </el-result>
    </div>
    <GuidancePanel v-if="labStore.guidance && !labStore.isLoading" :guidance="labStore.guidance" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRoute } from 'vue-router'
import PlatformSwitch from '@/components/lab/PlatformSwitch.vue'
import VoiceRecorder from '@/components/lab/VoiceRecorder.vue'
import GuidancePanel from '@/components/lab/GuidancePanel.vue'
import { useLabStore } from '@/stores/lab'
import { useAuthStore } from '@/stores/auth'
import { useSpeech } from '@/composables/useSpeech'
import { labApi } from '@/api/lab'

const route = useRoute()
const labStore = useLabStore()
const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))

const { isRecording, recordedBlob, recordDuration, startRecording, stopRecording, reset } = useSpeech()
const transcribedText = ref('')

async function handleStart() {
  await startRecording()
}

async function handleStop() {
  const blob = await stopRecording()
  if (!blob) return

  labStore.setLoading(true)

  try {
    const res = await labApi.sendVoice(blob, authStore.userId!, courseId.value, labStore.platform)
    transcribedText.value = res.data.transcribed_text || ''
    labStore.setGuidance({
      answer: res.data.guidance?.answer || '',
      steps: res.data.guidance?.steps || [],
      ciscoCommands: res.data.guidance?.cisco_commands || [],
      huaweiCommands: res.data.guidance?.huawei_commands || [],
      verification: '',
    })
  } catch { /* handled */ } finally {
    labStore.setLoading(false)
  }
}

function handleReset() {
  reset()
  transcribedText.value = ''
  labStore.clear()
}
</script>
