<template>
  <div class="card-base space-y-4">
    <h3 class="text-base font-semibold">📡 拓扑解析结果</h3>

    <!-- 描述 -->
    <p class="text-sm text-gray-600 whitespace-pre-wrap">{{ topology?.description }}</p>

    <!-- 设备表 -->
    <div v-if="topology?.devices?.length">
      <h4 class="text-sm font-medium text-gray-600 mb-2">设备列表</h4>
      <el-table :data="topology.devices" size="small" border stripe>
        <el-table-column prop="name" label="名称" />
        <el-table-column prop="type" label="类型">
          <template #default="{ row }">
            <el-tag size="small">{{ row.type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="config" label="配置摘要" min-width="200">
          <template #default="{ row }">
            <code v-if="row.config" class="text-xs">{{ truncateConfig(row.config) }}</code>
            <span v-else class="text-gray-400">-</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 连线表 -->
    <div v-if="topology?.links?.length">
      <h4 class="text-sm font-medium text-gray-600 mb-2">连线关系</h4>
      <el-table :data="topology.links" size="small" border stripe>
        <el-table-column prop="from" label="源设备" />
        <el-table-column prop="to" label="目标设备" />
        <el-table-column prop="type" label="类型">
          <template #default="{ row }">
            <el-tag v-if="row.type" size="small" type="info">{{ row.type }}</el-tag>
            <span v-else class="text-gray-400">-</span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { TopologyData } from '@/types/lab'

defineProps<{ topology: TopologyData | null }>()

function truncateConfig(config: string, maxLen = 100): string {
  return config.length > maxLen ? config.slice(0, maxLen) + '...' : config
}
</script>
