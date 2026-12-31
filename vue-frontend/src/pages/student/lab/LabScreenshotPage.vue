<template>
  <div class="page-container">
    <h1 class="text-xl font-bold text-gray-800 mb-6">📸 截图分析</h1>

    <div class="mb-4">
      <PlatformSwitch v-model="labStore.platform" />
    </div>

    <!-- 上传区 -->
    <div class="card-base mb-6">
      <el-upload
        drag
        :auto-upload="false"
        :on-change="handleImageSelect"
        :accept="'.png,.jpg,.jpeg,.gif,.webp,.bmp'"
        :limit="1"
        :show-file-list="false"
      >
        <div class="p-8">
          <el-icon class="text-4xl text-gray-300 mb-3" size="48"><PictureFilled /></el-icon>
          <p class="text-gray-600">拖拽截图到此处，或点击上传 / Ctrl+V 粘贴</p>
          <p class="text-xs text-gray-400 mt-1">支持 PNG / JPG / BMP 等常见图片格式</p>
        </div>
      </el-upload>
    </div>

    <!-- 加载 -->
    <div v-if="labStore.isLoading" class="flex-center py-8">
      <el-result icon="info" title="AI 正在分析截图..." sub-title="识别拓扑、配置和错误">
        <template #icon><el-icon class="animate-spin" size="40"><Loading /></el-icon></template>
      </el-result>
    </div>

    <!-- 结果 -->
    <GuidancePanel v-if="labStore.guidance && !labStore.isLoading" :guidance="labStore.guidance" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import PlatformSwitch from '@/components/lab/PlatformSwitch.vue'
import GuidancePanel from '@/components/lab/GuidancePanel.vue'
import { useLabStore } from '@/stores/lab'
import { useAuthStore } from '@/stores/auth'
import { labApi } from '@/api/lab'

const route = useRoute()
const labStore = useLabStore()
const authStore = useAuthStore()
const courseId = computed(() => Number(route.params.id))

async function handleImageSelect(uploadFile: any) {
  const file = uploadFile.raw
  if (!file) return

  labStore.setLoading(true)
  labStore.clear()

  try {
    const res = await labApi.uploadScreenshot(
      file, authStore.userId!, courseId.value, labStore.platform
    )
    // 后端已统一返回 LabGuidance 结构：answer/steps/cisco_commands/huawei_commands/verification/corrections
    labStore.setGuidance({
      answer: res.data.answer || '',
      steps: res.data.steps || [],
      ciscoCommands: res.data.cisco_commands || [],
      huaweiCommands: res.data.huawei_commands || [],
      verification: res.data.verification || '',
      corrections: res.data.corrections || [],
    })
  } catch { /* handled */ } finally {
    labStore.setLoading(false)
  }
}

// Ctrl+V 粘贴截图
function handlePaste(e: ClipboardEvent) {
  const items = e.clipboardData?.items
  if (!items) return
  for (const item of items) {
    if (item.type.startsWith('image/')) {
      const blob = item.getAsFile()
      if (blob) {
        // 模拟 upload event
        handleImageSelect({ raw: blob })
      }
      break
    }
  }
}

onMounted(() => document.addEventListener('paste', handlePaste))
onUnmounted(() => document.removeEventListener('paste', handlePaste))
</script>
