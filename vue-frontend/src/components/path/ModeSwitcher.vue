<template>
  <div class="flex items-center gap-2">
    <span class="text-sm text-gray-500 mr-1">学习模式：</span>
    <el-radio-group
      :model-value="modelValue"
      size="default"
      @update:model-value="$emit('update:modelValue', $event)"
    >
      <el-radio-button v-for="opt in modes" :key="opt.value" :value="opt.value">
        {{ opt.icon }} {{ opt.label }}
      </el-radio-button>
    </el-radio-group>
  </div>
</template>

<script setup lang="ts">
defineProps<{ modelValue: string }>()
defineEmits<{ 'update:modelValue': [val: string] }>()

const modes = [
  { value: 'normal',   label: '章节学习',   icon: '📖' },
  { value: 'exam',     label: '考试冲刺',   icon: '🎯' },
  { value: 'weakness', label: '查漏补缺',   icon: '🔍' },
  { value: 'explore',  label: '自由探索',   icon: '🗺️' },
]
</script>
