<template>
  <div class="h-screen flex flex-col bg-gray-50">
    <!-- 顶栏 -->
    <AppHeader role="teacher" />

    <div class="flex flex-1 overflow-hidden">
      <!-- 板块 1：图标导航栏（可折叠，仅影响自身） -->
      <TeacherIconBar
        :collapsed="iconBarCollapsed"
        :course-id="courseStore.currentCourseId"
        @toggle-collapse="toggleIconBar"
      />

      <!-- 板块 2：章节列表面板（仅图谱编辑器页显示） -->
      <ChapterPanel
        v-if="courseStore.currentCourseId && route.name === 'TeacherGraphEditor'"
        ref="chapterPanelRef"
        :course-id="courseStore.currentCourseId"
        :course-name="courseStore.currentCourseName"
        :active-node-id="activeNodeId"
        @upload-click="onUploadClick"
        @entity-click="onEntityClick"
        @entity-delete="onEntityDelete"
        @doc-delete="onDocDelete"
        @refresh-graph="onRefreshGraph"
      />

      <!-- 主内容区 -->
      <main class="flex-1 overflow-auto bg-gray-50">
        <router-view />
      </main>
    </div>

    <!-- 上传文件对话框 -->
    <UploadFileDialog
      v-if="courseStore.currentCourseId"
      :visible="showUploadDialog"
      :course-id="courseStore.currentCourseId"
      :teacher-id="authStore.userId ?? 0"
      :chapter-id="uploadChapter?.id ?? null"
      :chapter-title="uploadChapter?.title ?? ''"
      @close="showUploadDialog = false"
      @uploaded="onUploadDone"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, provide } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import AppHeader from '@/components/common/AppHeader.vue'
import TeacherIconBar from '@/components/teacher/TeacherIconBar.vue'
import ChapterPanel from '@/components/teacher/ChapterPanel.vue'
import UploadFileDialog from '@/components/teacher/UploadFileDialog.vue'
import { useCourseStore } from '@/stores/course'
import { useAuthStore } from '@/stores/auth'
import type { ComponentPublicInstance } from 'vue'

const route = useRoute()
const courseStore = useCourseStore()
const authStore = useAuthStore()

const iconBarCollapsed = ref(false)
const showUploadDialog = ref(false)
const uploadChapter = ref<{ id: number; title: string } | null>(null)
const chapterPanelRef = ref<ComponentPublicInstance<{ refresh: () => void }> | null>(null)

// 跨组件通信：图谱高亮节点
const activeNodeId = ref<string | null>(null)
provide('activeNodeId', activeNodeId)

// 跨组件通信：批量操作状态（左侧面板 + 图谱节点共享选中集合）
const batchMode = ref(false)
const batchSelectedIds = ref<Set<string>>(new Set())
provide('batchMode', batchMode)
provide('batchSelectedIds', batchSelectedIds)

function toggleBatchMode() {
  batchMode.value = !batchMode.value
  if (!batchMode.value) {
    batchSelectedIds.value = new Set()
  }
}

function toggleSharedBatchNode(nodeId: string) {
  const next = new Set(batchSelectedIds.value)
  if (next.has(nodeId)) {
    next.delete(nodeId)
  } else {
    next.add(nodeId)
  }
  batchSelectedIds.value = next
}

function clearSharedBatchSelection() {
  batchSelectedIds.value = new Set()
}

provide('toggleBatchMode', toggleBatchMode)
provide('toggleSharedBatchNode', toggleSharedBatchNode)
provide('clearSharedBatchSelection', clearSharedBatchSelection)

// 跨组件通信：批量操作后触发左侧面板刷新
const refreshPanelTrigger = ref(0)
provide('refreshPanelTrigger', refreshPanelTrigger)

function triggerChapterRefresh() {
  refreshPanelTrigger.value++
}
provide('triggerChapterRefresh', triggerChapterRefresh)

// 跨组件通信：上传/删除后触发图谱画布重新加载
const graphReloadTrigger = ref(0)
provide('graphReloadTrigger', graphReloadTrigger)

function triggerGraphReload() {
  graphReloadTrigger.value++
}
provide('triggerGraphReload', triggerGraphReload)

function toggleIconBar() {
  iconBarCollapsed.value = !iconBarCollapsed.value
}

function onUploadClick(chapter: { id: number; title: string } | null = null) {
  if (!courseStore.currentCourseId) {
    ElMessage.warning('请先选择一门课程')
    return
  }
  uploadChapter.value = chapter
  showUploadDialog.value = true
}

async function onUploadDone(_result: any) {
  showUploadDialog.value = false
  // 上传写库完成后立即进入“图谱加载”进度，避免章节解析期间界面没有反馈。
  triggerGraphReload()

  // 刷新面板：章节已由后端在上传流程内建立（一份文档 = 一个以文件名命名的
  // 章节，文档内节点全部挂为它的分节点），此处不再调用 parse-document-chapter
  // 做二次解析，否则会按文件名再拆出一层章/节，产生重复或空的章节条目。
  chapterPanelRef.value?.refresh()
}

function onEntityClick(nodeId: string) {
  activeNodeId.value = nodeId
}

function onEntityDelete(_nodeId: string) {
  activeNodeId.value = null
}

function onDocDelete(_docId: number) {
  // 刷新章节面板 + 通知图谱画布重新加载
  chapterPanelRef.value?.refresh()
  triggerGraphReload()
}

function onRefreshGraph() {
  // 显式触发图谱画布重新加载
  triggerGraphReload()
}
</script>
