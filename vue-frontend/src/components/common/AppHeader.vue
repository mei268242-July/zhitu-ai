<template>
  <header class="h-14 bg-white border-b border-gray-200 flex items-center justify-between px-6 shrink-0">
    <div class="flex items-center gap-3">
      <router-link to="/" class="text-base font-bold text-blue-600 no-underline">知途AI</router-link>
      <el-tag :type="role === 'teacher' ? 'warning' : 'success'" size="small" effect="plain" round>
        {{ role === 'teacher' ? '教师端' : '学生端' }}
      </el-tag>
    </div>
    <div class="flex items-center gap-3">
      <span class="text-xs text-gray-400">{{ role === 'teacher' ? '教学工作台' : '学习工作台' }}</span>
      <button type="button" class="text-xs text-gray-500 hover:text-blue-600" @click="toggleFullscreen">{{ fullscreenActive ? '退出全屏' : '全屏展示' }}</button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { onMounted, onUnmounted, ref } from 'vue'
defineProps<{ role: 'teacher' | 'student' }>()
const fullscreenActive = ref(false)
function syncFullscreen() { fullscreenActive.value = Boolean(document.fullscreenElement) }
onMounted(() => {
  syncFullscreen()
  document.addEventListener('fullscreenchange', syncFullscreen)
})
onUnmounted(() => document.removeEventListener('fullscreenchange', syncFullscreen))
async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await document.documentElement.requestFullscreen()
    syncFullscreen()
  } catch {
    ElMessage.info('当前浏览器不支持全屏展示，请使用浏览器的全屏功能。')
  }
}
</script>

<style>
/* Keep the actual workspace at 16:9 on taller laptop displays during demos. */
html:fullscreen { font-size: 22px; }
html:fullscreen .h-screen { height: min(100vh, 56.25vw); }
html:fullscreen .student-sidebar .nav-item { font-size: 18px; }
html:fullscreen .task-header,
html:fullscreen .target-strip,
html:fullscreen .question-layout { max-width: 1900px; }
html:fullscreen .question-card h2 { font-size: 26px; }
html:fullscreen .option-list button { font-size: 18px; padding: 18px; }
html:fullscreen .question-meta,
html:fullscreen .answer-feedback p,
html:fullscreen .answer-feedback small { font-size: 16px; }
html:fullscreen .task-header h1 { font-size: 30px; }
/* Enlarge text rather than CSS zoom, so graph pointer coordinates stay correct. */
html:fullscreen .personal-path-page > .path-hero,
html:fullscreen .personal-path-page .path-workspace { width: min(1900px, 100%); }
html:fullscreen .personal-path-page :is(p,span,small,b,strong,button,label,input,select,summary) { font-size: 18px !important; }
html:fullscreen .personal-path-page :is(h1,h2) { font-size: 27px !important; }
html:fullscreen .personal-path-page :is(h3,h4) { font-size: 23px !important; }
html:fullscreen .personal-path-page .path-chip { max-width: 240px; }
html:fullscreen .personal-path-page .score-list > div { grid-template-columns: 110px minmax(0, 1fr) 60px; }
html:fullscreen .personal-path-page .score-list > div > span { white-space: nowrap; }
</style>
