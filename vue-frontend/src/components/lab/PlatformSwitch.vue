<template>
  <div class="flex items-center gap-2">
    <span class="text-sm text-gray-500">平台：</span>
    <el-switch
      :model-value="modelValue"
      active-text="eNSP"
      active-value="ensp"
      inactive-text="PT"
      inactive-value="pt"
      active-color="#ef4444"
      inactive-color="#3b82f6"
      @update:model-value="$emit('update:modelValue', $event)"
    />
  </div>
</template>

<script setup lang="ts">
defineProps<{ modelValue: string }>()
defineEmits<{ 'update:modelValue': [val: string] }>()
</script>
