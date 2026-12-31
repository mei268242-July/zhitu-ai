<template>
  <teleport to="body">
    <div
      v-if="visible"
      class="fixed inset-0 z-9999 flex items-center justify-center bg-black/20"
    >
      <div class="bg-white rounded-xl px-8 py-6 shadow-xl text-center">
        <el-icon class="animate-spin text-3xl text-blue-500 mb-2" size="32">
          <Loading />
        </el-icon>
        <p class="text-sm text-gray-600">{{ text }}</p>
        <el-progress
          :percentage="progress > 0 ? progress : 45"
          :stroke-width="6"
          :indeterminate="progress <= 0"
          :duration="1.4"
          :show-text="progress > 0"
          class="mt-3 w-250px"
        />
      </div>
    </div>
  </teleport>
</template>

<script setup lang="ts">
withDefaults(defineProps<{
  visible: boolean
  text?: string
  progress?: number
}>(), {
  text: '加载中…',
  progress: 0,
})
</script>
