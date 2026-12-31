<template>
  <div class="card-base space-y-4">
    <h3 class="text-base font-semibold">🔬 AI 实验指导</h3>

    <!-- 答案 -->
    <div v-if="guidance?.answer" class="text-sm text-gray-700 whitespace-pre-wrap">
      {{ guidance.answer }}
    </div>

    <!-- 分步指导 -->
    <div v-if="guidance?.steps?.length" class="space-y-3">
      <h4 class="text-sm font-medium text-gray-600">分步操作</h4>
      <div
        v-for="(step, i) in guidance.steps"
        :key="i"
        class="p-3 bg-gray-50 rounded-lg text-sm"
      >
        <span class="font-bold text-blue-500 mr-2">{{ i + 1 }}.</span>
        {{ step }}
      </div>
    </div>

    <!-- 双命令对照 -->
    <div v-if="guidance?.ciscoCommands?.length || guidance?.huaweiCommands?.length" class="space-y-3">
      <h4 class="text-sm font-medium text-gray-600">命令对照</h4>
      <el-table :data="commandRows" size="small" border stripe>
        <el-table-column prop="step" label="步骤" width="60" align="center" />
        <el-table-column prop="cisco" label="Cisco (PT)">
          <template #default="{ row }">
            <code class="text-xs text-blue-600">{{ row.cisco }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="huawei" label="华为 (eNSP)">
          <template #default="{ row }">
            <code class="text-xs text-red-500">{{ row.huawei }}</code>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 验证命令 -->
    <div v-if="guidance?.verification" class="flex items-start gap-2 p-3 bg-green-50 rounded-lg">
      <el-icon color="#16A34A"><CircleCheck /></el-icon>
      <div>
        <span class="text-xs font-medium text-green-700">验证命令：</span>
        <code class="text-xs text-green-800 ml-1">{{ guidance.verification }}</code>
      </div>
    </div>

    <!-- 修正建议 -->
    <div v-if="guidance?.corrections?.length" class="space-y-2">
      <h4 class="text-sm font-medium text-red-600">⚠️ 修正建议</h4>
      <div
        v-for="(c, i) in guidance.corrections"
        :key="i"
        class="p-2 bg-red-50 rounded text-sm text-red-700"
      >
        {{ c }}
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { LabGuidance } from '@/types/lab'

const props = defineProps<{ guidance: LabGuidance | null }>()

const commandRows = computed(() => {
  if (!props.guidance) return []
  const cisco = props.guidance.ciscoCommands || []
  const huawei = props.guidance.huaweiCommands || []
  const maxLen = Math.max(cisco.length, huawei.length)
  return Array.from({ length: maxLen }, (_, i) => ({
    step: i + 1,
    cisco: cisco[i] || '-',
    huawei: huawei[i] || '-',
  }))
})
</script>
