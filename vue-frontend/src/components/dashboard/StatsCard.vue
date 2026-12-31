<template>
  <div
    class="card-base flex items-center gap-4 transition-shadow hover:shadow-md"
    :class="{ 'cursor-pointer': clickable }"
    @click="handleClick"
  >
    <div
      class="w-12 h-12 rounded-xl flex-center shrink-0"
      :style="{ background: bgColor }"
    >
      <el-icon :size="20" :color="iconColor">
        <component :is="icon" />
      </el-icon>
    </div>
    <div class="flex-1 min-w-0">
      <div class="text-2xl font-bold text-gray-800">{{ value }}</div>
      <div class="text-sm text-gray-500">{{ label }}</div>
      <!-- 进度条（掌握率等需要展示进度的场景） -->
      <div v-if="progress !== undefined" class="mt-2">
        <el-progress
          :percentage="Math.min(progress, 100)"
          :color="progressColor || '#2563EB'"
          :stroke-width="6"
          :show-text="false"
        />
        <span v-if="progressText" class="text-xs text-gray-400 mt-1 block">{{ progressText }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { Component } from 'vue'

const props = defineProps<{
  label: string
  value: string | number
  icon: Component
  bgColor?: string
  iconColor?: string
  /** V3 新增：进度值 0-100，用于掌握率等 */
  progress?: number
  /** V3 新增：进度条颜色 */
  progressColor?: string
  /** V3 新增：进度条下方文字 */
  progressText?: string
  /** V3 新增：是否可点击 */
  clickable?: boolean
}>()

const emit = defineEmits<{
  (e: 'click'): void
}>()

function handleClick() {
  if (props.clickable) {
    emit('click')
  }
}
</script>
