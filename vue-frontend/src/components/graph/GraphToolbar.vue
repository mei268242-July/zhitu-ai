<template>
  <div class="flex items-center gap-1 p-2 bg-white border-b border-gray-200">
    <!-- 添加节点 -->
    <el-tooltip content="添加节点 (N)" placement="bottom">
      <el-button size="small" circle @click="$emit('add-node')">
        <el-icon><CirclePlus /></el-icon>
      </el-button>
    </el-tooltip>

    <!-- 添加关系 -->
    <el-tooltip content="添加关系 (R)" placement="bottom">
      <el-button size="small" circle @click="$emit('add-relation')">
        <el-icon><Connection /></el-icon>
      </el-button>
    </el-tooltip>

    <el-divider direction="vertical" />

    <!-- 撤销/重做 -->
    <el-tooltip content="撤销 (Ctrl+Z)" placement="bottom">
      <el-button size="small" circle :disabled="!canUndo" @click="$emit('undo')">
        <el-icon><Back /></el-icon>
      </el-button>
    </el-tooltip>
    <el-tooltip content="重做 (Ctrl+Y)" placement="bottom">
      <el-button size="small" circle :disabled="!canRedo" @click="$emit('redo')">
        <el-icon><Right /></el-icon>
      </el-button>
    </el-tooltip>

    <el-divider direction="vertical" />

    <el-select
      :model-value="layout"
      size="small"
      class="layout-select"
      aria-label="图谱布局"
      @update:model-value="$emit('change-layout', $event)"
    >
      <el-option label="自由关系网（星系团簇）" value="galaxy-compact" />
      <el-option label="疏朗章节星群图（分区展开）" value="clustered-v2" />
      <el-option label="清晰扇面图（层级扇区）" value="clustered" />
      <el-option label="层级瀑布图（纵向分层）" value="tree" />
      <el-option label="紧凑思维环（权重径向）" value="radial" />
      <el-option label="同心层级图（分层圆环）" value="radial-classic" />
    </el-select>

    <el-button size="small" @click="$emit('expand-all')">展开全部</el-button>
    <el-button size="small" @click="$emit('collapse-all')">收起全部</el-button>
    <el-tooltip content="恢复为纵向分层的层级瀑布图" placement="bottom">
      <el-button size="small" @click="$emit('default-layout')">默认布局</el-button>
    </el-tooltip>
    <el-tooltip content="保存当前拖拽后的节点位置，刷新页面后仍然保留" placement="bottom">
      <el-button
        size="small"
        type="primary"
        plain
        :loading="layoutSaving"
        @click="$emit('save-layout')"
      >
        保存布局
      </el-button>
    </el-tooltip>

    <!-- 缩放 -->
    <el-tooltip content="放大 (Ctrl+=)" placement="bottom">
      <el-button size="small" circle @click="$emit('zoom-in')">
        <el-icon><ZoomIn /></el-icon>
      </el-button>
    </el-tooltip>
    <el-tooltip content="缩小 (Ctrl+-)" placement="bottom">
      <el-button size="small" circle @click="$emit('zoom-out')">
        <el-icon><ZoomOut /></el-icon>
      </el-button>
    </el-tooltip>
    <el-tooltip content="适应画布 (Ctrl+0)" placement="bottom">
      <el-button size="small" circle @click="$emit('zoom-fit')">
        <el-icon><FullScreen /></el-icon>
      </el-button>
    </el-tooltip>
    <!-- 图谱优化：重新分布节点，并为多关系边执行贪心贝塞尔避交叉路由 -->
    <el-tooltip content="图谱优化：重新分布节点并优化弧线，减少关系线交叉" placement="bottom">
      <el-button size="small" circle @click="$emit('relayout')">
        <el-icon><Aim /></el-icon>
      </el-button>
    </el-tooltip>

    <el-divider direction="vertical" />

    <!-- 导出（下拉菜单：PNG / SVG / JSON） -->
    <el-dropdown trigger="click" @command="handleExportCommand">
      <span>
        <el-tooltip content="导出图谱" placement="bottom">
          <el-button size="small" circle>
            <el-icon><Download /></el-icon>
          </el-button>
        </el-tooltip>
      </span>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item command="png">导出 PNG 图片</el-dropdown-item>
          <el-dropdown-item command="svg">导出 SVG 矢量图</el-dropdown-item>
          <el-dropdown-item command="json">导出 JSON 数据</el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <el-divider direction="vertical" />

    <el-tooltip content="不满意当前结果时，基于已上传资料重新运行 AI 抽取" placement="bottom">
      <el-button
        size="small"
        type="warning"
        plain
        :loading="regenerating"
        @click="$emit('regenerate')"
      >
        <el-icon v-if="!regenerating" class="mr-1"><Refresh /></el-icon>
        AI 更新图谱
      </el-button>
    </el-tooltip>

    <el-tooltip content="清空当前草稿和上传资料，回到重新上传状态" placement="bottom">
      <el-button
        size="small"
        type="danger"
        plain
        :loading="clearing"
        @click="$emit('clear-all')"
      >
        <el-icon v-if="!clearing" class="mr-1"><Delete /></el-icon>
        一键清除
      </el-button>
    </el-tooltip>

    <!-- 批量操作 -->
    <el-tooltip :content="batchMode ? '退出批量模式' : '批量选择知识点'" placement="bottom">
      <el-button size="small" :type="batchMode ? 'warning' : 'default'" @click="$emit('toggle-batch')">
        <el-icon class="mr-1"><Select /></el-icon>
        {{ batchMode ? '退出批量' : '批量操作' }}
      </el-button>
    </el-tooltip>

    <!-- 出题 -->
    <el-tooltip content="基于图谱出题" placement="bottom">
      <el-button size="small" type="primary" @click="$emit('to-quiz')">
        <el-icon class="mr-1"><EditPen /></el-icon>
        出题
      </el-button>
    </el-tooltip>

    <div class="flex-1" />

    <!-- 删除 -->
    <el-tooltip v-if="showDelete" content="删除选中 (Delete)" placement="bottom">
      <el-button size="small" type="danger" circle @click="$emit('delete-selected')">
        <el-icon><Delete /></el-icon>
      </el-button>
    </el-tooltip>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { Back, Right } from '@element-plus/icons-vue'
import type { GraphLayout } from '@/types/graph'

defineProps<{
  layout: GraphLayout
  showDelete?: boolean
  batchMode?: boolean
  canUndo?: boolean
  canRedo?: boolean
  regenerating?: boolean
  clearing?: boolean
  layoutSaving?: boolean
}>()

const emit = defineEmits<{
  'add-node': []
  'add-relation': []
  'zoom-in': []
  'zoom-out': []
  'zoom-fit': []
  'relayout': []
  'expand-all': []
  'collapse-all': []
  'default-layout': []
  'export-png': []
  'export-svg': []
  'export-json': []
  'delete-selected': []
  'to-quiz': []
  'toggle-batch': []
  'undo': []
  'redo': []
  'regenerate': []
  'clear-all': []
  'save-layout': []
  'change-layout': [mode: GraphLayout]
}>()

function handleExportCommand(command: 'png' | 'svg' | 'json') {
  if (command === 'png') emit('export-png')
  else if (command === 'svg') emit('export-svg')
  else emit('export-json')
}

/** 键盘快捷键处理 */
function handleKeydown(e: KeyboardEvent) {
  // 避免在 input/textarea 中触发
  if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return

  const ctrl = e.ctrlKey || e.metaKey
  if (ctrl) {
    switch (e.key) {
      case '=': case '+': e.preventDefault(); emit('zoom-in'); break
      case '-': e.preventDefault(); emit('zoom-out'); break
      case '0': e.preventDefault(); emit('zoom-fit'); break
      case 's': case 'S': e.preventDefault(); emit('export-png'); break
      case 'z': case 'Z': e.preventDefault(); emit('undo'); break
      case 'y': case 'Y': e.preventDefault(); emit('redo'); break
    }
  } else {
    switch (e.key) {
      case 'n': case 'N': emit('add-node'); break
      case 'r': case 'R': emit('add-relation'); break
      case 'Delete': emit('delete-selected'); break
    }
  }
}

onMounted(() => window.addEventListener('keydown', handleKeydown))
onUnmounted(() => window.removeEventListener('keydown', handleKeydown))
</script>

<style scoped>
.layout-select { width: 196px; }
</style>
