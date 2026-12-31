<script setup lang="ts">
import type { GradeResult } from '@/types/quiz'

const props = defineProps<{
  result: GradeResult
  correctAnswer?: string
  analysis?: string
}>()

const emit = defineEmits<{
  next: []
}>()
</script>

<template>
  <div class="quiz-result p-5 rounded-lg" :class="result.is_correct ? 'bg-green-50 border border-green-200' : 'bg-red-50 border border-red-200'">
    <div class="flex items-center gap-2 mb-3">
      <span v-if="result.is_correct" class="text-2xl">✅</span>
      <span v-else class="text-2xl">❌</span>
      <span class="text-lg font-bold" :class="result.is_correct ? 'text-green-700' : 'text-red-700'">
        {{ result.is_correct ? '回答正确！' : '回答有误' }}
      </span>
      <span class="text-sm text-gray-500 ml-2">得分: {{ result.score }}分</span>
    </div>

    <div class="feedback text-sm text-gray-700 mb-3 whitespace-pre-wrap">
      {{ result.feedback }}
    </div>

    <div v-if="correctAnswer" class="correct-answer text-sm mb-2">
      <span class="text-gray-500">参考答案：</span>
      <span class="font-medium">{{ correctAnswer }}</span>
    </div>

    <div v-if="analysis" class="analysis text-sm text-gray-600 mb-3">
      <span class="text-gray-500">📖 解析：</span>
      {{ analysis }}
    </div>

    <div v-if="result.suggestion" class="suggestion text-sm text-blue-600 bg-blue-50 p-3 rounded-md">
      <span>💡 </span>{{ result.suggestion }}
    </div>

    <div class="mt-4 text-right">
      <el-button type="primary" size="small" @click="emit('next')">
        下一题 →
      </el-button>
    </div>
  </div>
</template>
