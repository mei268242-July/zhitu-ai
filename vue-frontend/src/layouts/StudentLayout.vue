<template>
  <div class="h-screen flex flex-col">
    <!-- 顶栏 -->
    <AppHeader role="student" />

    <div class="flex flex-1 overflow-hidden">
      <!-- 侧栏 -->
      <div class="student-sidebar" :class="{ collapsed: navCollapsed }">
        <div class="sidebar-toggle-row">
          <button
            class="sidebar-toggle"
            type="button"
            :title="navCollapsed ? '展开导航栏' : '收起导航栏'"
            :aria-label="navCollapsed ? '展开导航栏' : '收起导航栏'"
            @click="navCollapsed = !navCollapsed"
          >
            <el-icon><Expand v-if="navCollapsed" /><Fold v-else /></el-icon>
            <span v-if="!navCollapsed">收起导航</span>
          </button>
        </div>

        <!-- 课程选择 -->
        <div v-show="!navCollapsed" class="p-4 border-b border-gray-100">
          <el-select
            :model-value="courseStore.currentCourseId"
            placeholder="选择课程"
            size="default"
            class="w-full"
            @change="handleCourseChange"
          >
            <el-option
              v-for="c in courseStore.courses"
              :key="c.id"
              :label="c.name"
              :value="c.id"
            />
          </el-select>
        </div>

        <!-- 功能导航 -->
        <div v-if="courseStore.currentCourseId" class="flex-1 overflow-y-auto p-2">
          <template v-for="item in navItems" :key="item.path">
            <!-- 分组标题 -->
            <div
              v-if="item.group && !navCollapsed"
              class="px-2 pt-3 pb-1 text-xs text-gray-400 font-medium uppercase tracking-wide"
            >
              {{ item.group }}
            </div>
            <router-link
              :to="resolveNavPath(item)"
              class="nav-item"
              :class="{ active: $route.name === item.name, secondary: item.secondary }"
              :title="navCollapsed ? item.label : undefined"
            >
              <el-icon><component :is="item.icon" /></el-icon>
              <span v-if="!navCollapsed">{{ item.label }}</span>
            </router-link>
          </template>
        </div>

        <!-- 无课程时提示 -->
        <div v-else class="flex-1 flex-center p-4">
          <span class="text-xs text-gray-400">请选择或加入课程</span>
        </div>
        <AccountCenter :compact="navCollapsed" />
      </div>

      <!-- 主内容区 -->
      <main ref="mainContentRef" class="flex-1 min-w-0 min-h-0 overflow-auto bg-[#EFF6FF]">
        <router-view v-slot="{ Component }">
          <keep-alive :include="cachedStudentPages" :max="6">
            <component :is="Component" />
          </keep-alive>
        </router-view>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { markRaw, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChatDotRound, ChatLineSquare, Edit, Expand, Fold, Guide, HomeFilled, Monitor, Notebook, PieChart, Share } from '@element-plus/icons-vue'
import AppHeader from '@/components/common/AppHeader.vue'
import AccountCenter from '@/components/common/AccountCenter.vue'
import { useCourseStore } from '@/stores/course'
import { useAuthStore } from '@/stores/auth'
import { studentApi } from '@/api/student'
import type { Course } from '@/types/course'

const router = useRouter()
const route = useRoute()
const courseStore = useCourseStore()
const authStore = useAuthStore()
const navCollapsed = ref(false)
const mainContentRef = ref<HTMLElement | null>(null)

// A bookmarked learning page must also populate the course switcher.
onMounted(async () => {
  if (courseStore.hasCourses || !authStore.userId) return
  try {
    const response = await studentApi.getCourses(authStore.userId)
    courseStore.setCourses(response.data)
  } catch (error) {
    console.error('课程列表加载失败', error)
  }
})

// Direct navigation and bookmarks must keep the sidebar on the displayed course.
watch([() => route.params.id, () => courseStore.courses], ([id]) => {
  const numeric = Number(id)
  if (!Number.isFinite(numeric) || numeric <= 0) return
  courseStore.ensureCourseId(numeric)
  const course = courseStore.courses.find(c => c.id === numeric)
  if (course) courseStore.setCurrentCourse(course)
}, { immediate: true })

// 智能问答与实验指导需要更宽的对话空间：进入时自动收起。
// 用户在页面内手动展开后不会被重复强制收起；切换到其他功能时恢复展开。
watch(
  () => route.name,
  name => { navCollapsed.value = ['StudentChat', 'LabChat'].includes(String(name || '')) },
  { immediate: true },
)

// 所有学生页共用同一个可滚动 main。若上一页有滚动位置，路由切换后浏览器会
// 原样保留，表现为整个知识图谱向下偏移；刷新页面才会回到 0。切页后统一归零。
watch(
  () => route.name,
  async () => {
    await nextTick()
    mainContentRef.value?.scrollTo({ top: 0, left: 0, behavior: 'auto' })
  },
  { flush: 'post' },
)

// 导航项配置
const navItems = [
  { path: '/student/course/:id/home',      name: 'StudentHome',      label: '学习首页',   group: '学习', icon: markRaw(HomeFilled) },
  { path: '/student/course/:id/graph',     name: 'StudentGraph',     label: '知识图谱',   group: '',      icon: markRaw(Share) },
  { path: '/student/course/:id/chat',      name: 'StudentChat',      label: '智能对话',   group: '',      icon: markRaw(ChatDotRound) },
  { path: '/student/course/:id/path',      name: 'StudentPath',      label: '学习路径',   group: '',      icon: markRaw(Guide) },
  { path: '/student/course/:id/path/reverse-teaching', name: 'ReverseTeaching', label: 'AI反向学习', group: '', icon: markRaw(ChatLineSquare), secondary: true },
  { path: '/student/course/:id/dashboard', name: 'StudentDashboard', label: '学习仪表盘', group: '',      icon: markRaw(PieChart) },
  { path: '/student/course/:id/quiz',      name: 'Quiz',              label: '做题练习',   group: '练习', icon: markRaw(Edit) },
  { path: '/student/course/:id/wrong-book',name: 'WrongBook',         label: '错题本',     group: '',      icon: markRaw(Notebook) },
  { path: '/student/course/:id/forum',     name: 'Forum',             label: '课程论坛',   group: '社区', icon: markRaw(ChatLineSquare) },
  { path: '/student/course/:id/lab/chat',  name: 'LabChat',           label: '实验指导',   group: '实验模式', icon: markRaw(Monitor) },
]
const cachedStudentPages = ['LearningPathPage', 'ReverseTeachingPage', 'GraphBrowsePage']

function resolveNavPath(item: typeof navItems[number]) {
  const path = item.path.replace(':id', String(courseStore.currentCourseId))
  if (item.name !== 'ReverseTeaching') return path
  try {
    const context = JSON.parse(sessionStorage.getItem(`reverse-teaching-context:${courseStore.currentCourseId}`) || '{}')
    return { path, query: { node_id: context.nodeId || undefined, node_name: context.nodeName || undefined } }
  } catch { return path }
}

function handleCourseChange(courseId: number) {
  const course = courseStore.courses.find(c => c.id === courseId)
  if (course) {
    courseStore.setCurrentCourse(course)
    router.push(`/student/course/${courseId}/home`)
  }
}
</script>

<style scoped>
.student-sidebar {
  display: flex;
  width: 14rem;
  flex: 0 0 14rem;
  flex-direction: column;
  border-right: 1px solid #e5e7eb;
  background: #fff;
  transition: width .2s ease, flex-basis .2s ease;
}
.student-sidebar.collapsed { width: 3.75rem; flex-basis: 3.75rem; }
.sidebar-toggle-row { display: flex; flex-shrink: 0; padding: 8px; border-bottom: 1px solid #f3f4f6; }
.sidebar-toggle {
  display: flex; width: 100%; height: 32px; align-items: center; justify-content: center; gap: 7px;
  border: 0; border-radius: 8px; color: #64748b; background: #f8fafc; font-size: 12px; cursor: pointer;
}
.sidebar-toggle:hover { color: #2563eb; background: #eff6ff; }
.nav-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 14px;
  color: #4b5563;
  text-decoration: none;
  transition: all 0.15s;
  margin-bottom: 2px;
}
.student-sidebar.collapsed .nav-item { justify-content: center; padding: 9px; }
.student-sidebar.collapsed .nav-item.secondary { margin-left: 0; }
.student-sidebar.collapsed .nav-item.secondary:before { display: none; }
.nav-item:hover { background: #f3f4f6; color: #1f2937; }
.nav-item.active { background: #dbeafe; color: #2563eb; font-weight: 500; }
.nav-item.secondary{position:relative;margin-left:26px;padding:6px 10px;font-size:12px;color:#73798b}.nav-item.secondary:before{position:absolute;left:-13px;top:-8px;width:10px;height:22px;border-left:1px solid #d9dce6;border-bottom:1px solid #d9dce6;border-radius:0 0 0 7px;content:''}.nav-item.secondary.active{color:#2563eb;background:#eff6ff}
</style>
