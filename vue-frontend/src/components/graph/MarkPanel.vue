<template>
  <el-dialog
    :model-value="visible"
    title="标记知识点"
    width="420px"
    :close-on-click-modal="false"
    @update:model-value="$emit('update:visible', $event)"
  >
    <div v-if="node" class="space-y-4">
      <!-- 节点信息 -->
      <div class="flex items-center gap-2 p-3 bg-gray-50 rounded-lg">
        <div
          class="w-3 h-3 rounded-full shrink-0"
          :style="{ background: node.color || '#D1D5DB' }"
        />
        <span class="font-medium text-gray-800">{{ node.label }}</span>
        <el-tag size="small">{{ node.type || '概念' }}</el-tag>
      </div>

      <!-- 掌握状态 -->
      <div>
        <label class="block text-sm font-medium text-gray-700 mb-2">掌握状态</label>
        <div class="mastery-slider-card">
          <div class="mastery-current">
            <span class="mastery-dot" :style="{ background: currentOption.color }" />
            <div><strong>{{ currentOption.label }}</strong><small>{{ currentOption.description }}</small></div>
            <b>{{ masteryIndex + 1 }}/5</b>
          </div>
          <el-slider
            v-model="masteryIndex"
            :min="0"
            :max="4"
            :step="1"
            :show-tooltip="false"
            :marks="masteryMarks"
            class="mastery-slider"
          />
        </div>
      </div>

      <!-- 考试范围（教师设置，学生只读） -->
      <div class="flex items-center gap-2 p-2 bg-gray-50 rounded-lg">
        <span class="text-sm text-gray-500">考试范围：</span>
        <el-tag :type="selectedExam ? 'danger' : 'info'" size="small" effect="plain">
          {{ selectedExam ? '考' : '不考' }}
        </el-tag>
        <span class="text-xs text-gray-400">由教师设置</span>
      </div>

      <!-- 预览染色效果 -->
      <div class="flex items-center gap-2 p-2 bg-gray-50 rounded text-sm">
        <div
          class="w-4 h-4 rounded-full border"
          :style="{ background: previewColor.fill, borderColor: previewColor.stroke }"
        />
        <span class="text-gray-500">预览效果：</span>
        <span class="font-medium">{{ previewColor.label }}</span>
      </div>
    </div>

    <template #footer>
      <el-button @click="$emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :loading="saving" @click="handleSave">
        保存标记
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { GraphNode } from '@/types/graph'
import { getNodeColor } from '@/utils/colors'

const props = defineProps<{
  visible: boolean
  node: GraphNode | null
  saving: boolean
}>()

const emit = defineEmits<{
  'update:visible': [val: boolean]
  save: [nodeId: string, mastery: string, exam: boolean]
}>()

const selectedMastery = ref<string>('unfamiliar')
const masteryIndex = ref(0)
const selectedExam = ref<boolean>(true)

const masteryOptions = [
  { value: 'unfamiliar', label: '未学习', color: '#EF4444', description: '还没有接触或无法理解' },
  { value: 'aware',      label: '了解', color: '#FACC15', description: '知道基本概念，但还不能独立应用' },
  { value: 'basic',      label: '基本掌握', color: '#84CC16', description: '能够完成基础问题，复杂场景仍需练习' },
  { value: 'proficient', label: '熟练', color: '#34D399', description: '能够独立应用，偶尔出现小错误' },
  { value: 'mastered',   label: '完全掌握', color: '#22C55E', description: '能够稳定应用并向他人解释' },
]
const masteryMarks = { 0: '未学习', 1: '了解', 2: '基本掌握', 3: '熟练', 4: '完全掌握' }
const currentOption = computed(() => masteryOptions[masteryIndex.value])

watch(masteryIndex, index => {
  selectedMastery.value = masteryOptions[index].value
})

// 预览颜色
const previewColor = computed(() =>
  getNodeColor(selectedMastery.value as any, selectedExam.value)
)

// 当节点切换时重置为节点当前状态
watch(
  () => props.node,
  (n) => {
    if (n) {
      selectedMastery.value = n.mastery || 'unfamiliar'
      const index = masteryOptions.findIndex(option => option.value === selectedMastery.value)
      masteryIndex.value = index >= 0 ? index : 0
      selectedExam.value = n.exam ?? true
    }
  }
)

function handleSave() {
  if (!props.node) return
  emit('save', props.node.id, selectedMastery.value, selectedExam.value)
}
</script>

<style scoped>
.mastery-slider-card{padding:14px 15px 20px;border:1px solid #e5e7ef;border-radius:13px;background:linear-gradient(145deg,#fff,#f8f9fc)}.mastery-current{display:flex;align-items:center;gap:10px;margin-bottom:14px}.mastery-dot{width:13px;height:13px;border-radius:50%;box-shadow:0 0 0 4px rgba(37,99,235,.08)}.mastery-current>div{min-width:0;flex:1}.mastery-current strong,.mastery-current small{display:block}.mastery-current strong{color:#303447;font-size:14px}.mastery-current small{margin-top:2px;color:#858c9f;font-size:11px}.mastery-current>b{color:#2563EB;font-size:12px}.mastery-slider{padding:0 8px}.mastery-slider :deep(.el-slider__runway){height:7px;background:linear-gradient(90deg,#ef4444 0%,#facc15 25%,#84cc16 50%,#34d399 75%,#22c55e 100%)}.mastery-slider :deep(.el-slider__bar){height:7px;background:transparent}.mastery-slider :deep(.el-slider__button){width:18px;height:18px;border:3px solid #fff;background:var(--el-color-primary);box-shadow:0 2px 8px rgba(46,51,80,.28)}.mastery-slider :deep(.el-slider__marks-text){width:64px;margin-top:8px;color:#8a91a3;font-size:9px;line-height:1.2;text-align:center;transform:translateX(-50%)}
</style>
