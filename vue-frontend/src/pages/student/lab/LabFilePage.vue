<template>
  <div class="page-container">
    <h1 class="text-xl font-bold text-gray-800 mb-6">🔬 实验文件分析</h1>

    <!-- 平台切换 -->
    <div class="mb-4">
      <PlatformSwitch v-model="labStore.platform" @update:model-value="handlePlatformChange" />
    </div>

    <!-- 上传区 -->
    <div v-if="!labStore.topology" class="card-base mb-6">
      <el-upload
        drag
        :auto-upload="false"
        :on-change="handleFileSelect"
        :accept="'.pkt,.pka,.topo'"
        :limit="1"
      >
        <div class="p-8">
          <el-icon class="text-4xl text-gray-300 mb-3" size="48"><UploadFilled /></el-icon>
          <p class="text-gray-600">拖拽实验文件到此处，或点击上传</p>
          <p class="text-xs text-gray-400 mt-1">支持 .pkt / .pka / .topo</p>
        </div>
      </el-upload>
    </div>

    <!-- 加载状态 -->
    <div v-if="labStore.isLoading" class="flex-center py-12">
      <el-result icon="info" title="正在分析实验拓扑..." sub-title="后端解析 + AI 指导生成中">
        <template #icon><el-icon class="animate-spin" size="40"><Loading /></el-icon></template>
      </el-result>
    </div>

    <!-- 结果展示 -->
    <template v-if="labStore.topology && !labStore.isLoading">
      <TopologyPreview :topology="labStore.topology" class="mb-6" />
      <GuidancePanel v-if="labStore.guidance" :guidance="labStore.guidance" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import PlatformSwitch from '@/components/lab/PlatformSwitch.vue'
import TopologyPreview from '@/components/lab/TopologyPreview.vue'
import GuidancePanel from '@/components/lab/GuidancePanel.vue'
import { useLabStore } from '@/stores/lab'
import { useAuthStore } from '@/stores/auth'
import { labApi } from '@/api/lab'
import type { LabPlatform } from '@/types/lab'

const route = useRoute()
const labStore = useLabStore()
const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))

function handlePlatformChange(value: string) {
  labStore.setPlatform(value as LabPlatform)
}

async function handleFileSelect(uploadFile: any) {
  const file = uploadFile.raw
  if (!file) return

  labStore.setLoading(true)
  labStore.clear()

  try {
    const res = await labApi.uploadFile(
      file, authStore.userId!, courseId.value, labStore.platform
    )
    labStore.setTopology(res.data.topology)
    labStore.setGuidance(res.data.guidance)
  } catch { /* handled */ } finally {
    labStore.setLoading(false)
  }
}
</script>
