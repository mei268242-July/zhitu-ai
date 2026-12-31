<template>
  <div
    class="teacher-iconbar"
    :class="{ collapsed: collapsed }"
  >
    <!-- 顶部：折叠/展开按钮 -->
    <div class="iconbar-top" :class="{ 'justify-start': !collapsed }">
      <button
        class="collapse-btn"
        :title="collapsed ? '展开功能栏' : '收起功能栏'"
        @click="$emit('toggleCollapse')"
      >
        <el-icon :size="16">
          <Expand v-if="collapsed" />
          <Fold v-else />
        </el-icon>
      </button>
    </div>

    <!-- 导航区（折叠时隐藏） -->
    <nav v-show="!collapsed" class="iconbar-nav">
      <!-- 返回课程列表 -->
      <router-link
        to="/teacher/courses"
        class="nav-item"
        :class="{ active: currentRouteName === 'TeacherCourses' }"
        title="我的课程"
      >
        <el-icon :size="20"><House /></el-icon>
        <span class="nav-label">我的课程</span>
      </router-link>

      <div class="nav-sep" />

      <!-- 课程内导航 -->
      <template v-if="courseId">
        <template v-for="item in courseNavItems" :key="item.key">
          <div
            v-if="item.group"
            class="nav-group"
            :class="{ open: expandedGroups.has(item.key) }"
          >
            <div
              class="nav-item nav-group-head"
              :class="{ active: item.children?.some(child => currentRouteName === child.routeName) }"
              :title="item.label"
              @click="toggleGroup(item.key)"
            >
              <el-icon :size="20"><component :is="item.icon" /></el-icon>
              <span class="nav-label">{{ item.label }}</span>
              <el-icon class="nav-caret" :size="14"><ArrowDown /></el-icon>
            </div>
            <div v-show="expandedGroups.has(item.key)" class="nav-group-children">
              <router-link
                v-for="child in item.children"
                :key="child.key"
                :to="`/teacher/course/${courseId}${child.suffix}`"
                class="nav-item nav-child"
                :class="{ active: currentRouteName === child.routeName }"
                :title="child.label"
              >
                <el-icon :size="16"><component :is="child.icon" /></el-icon>
                <span class="nav-label">{{ child.label }}</span>
              </router-link>
            </div>
          </div>

          <router-link
            v-else
            :to="`/teacher/course/${courseId}${item.suffix}`"
            class="nav-item"
            :class="{ active: currentRouteName === item.routeName }"
            :title="item.label"
          >
            <el-icon :size="20"><component :is="item.icon" /></el-icon>
            <span class="nav-label">{{ item.label }}</span>
          </router-link>
        </template>
      </template>

      <!-- 无课程时提示 -->
      <div
        v-else
        class="nav-item muted"
        title="请先选择课程"
      >
        <el-icon :size="20"><InfoFilled /></el-icon>
        <span class="nav-label">请先选择课程</span>
      </div>
    </nav>
    <AccountCenter :compact="collapsed" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  House,
  Share,
  DataAnalysis,
  Notebook,
  ChatLineSquare,
  Tickets,
  Fold,
  Expand,
  InfoFilled,
  EditPen,
  ArrowDown,
} from '@element-plus/icons-vue'
import AccountCenter from '@/components/common/AccountCenter.vue'

defineProps<{
  collapsed: boolean
  courseId: number | null
}>()

defineEmits<{
  toggleCollapse: []
}>()

const route = useRoute()
const currentRouteName = computed(() => String(route.name || ''))
const expandedGroups = ref<Set<string>>(new Set(['quiz']))

function toggleGroup(key: string) {
  const next = new Set(expandedGroups.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedGroups.value = next
}

const courseNavItems = [
  { key: 'graph',     label: '图谱编辑器', icon: Share,         suffix: '',              routeName: 'TeacherGraphEditor' },
  { key: 'analytics', label: '学情概览',   icon: DataAnalysis,   suffix: '/analytics',    routeName: 'TeacherAnalytics' },
  {
    key: 'quiz',
    label: '题库与组卷',
    icon: Notebook,
    group: true,
    children: [
      { key: 'quiz', label: '题库', icon: Notebook, suffix: '/quiz', routeName: 'QuizManager' },
      { key: 'exam', label: '考试', icon: Tickets, suffix: '/exam', routeName: 'ExamManager' },
      { key: 'practice', label: '练习', icon: EditPen, suffix: '/practice', routeName: 'PracticeManager' },
    ],
  },
  { key: 'exam-analytics', label: '习题集分析', icon: Tickets,    suffix: '/exam-analytics', routeName: 'ExamAnalytics' },
  { key: 'forum',     label: '论坛管理',   icon: ChatLineSquare, suffix: '/forum',        routeName: 'ForumManager' },
]
</script>

<style scoped>
.teacher-iconbar {
  display: flex;
  flex-direction: column;
  width: 140px;
  min-width: 140px;
  background: #ffffff;
  border-right: 1px solid #e5e7eb;
  transition: width 0.25s cubic-bezier(0.4, 0, 0.2, 1), min-width 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  overflow: hidden;
  user-select: none;
}

.teacher-iconbar.collapsed {
  width: 36px;
  min-width: 36px;
}

/* ── 折叠按钮 ── */
.iconbar-top {
  display: flex;
  justify-content: flex-end;
  padding: 10px 8px 6px;
  flex-shrink: 0;
}

.teacher-iconbar.collapsed .iconbar-top {
  justify-content: center;
  padding: 10px 0 6px;
}

.collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #9ca3af;
  cursor: pointer;
  transition: all 0.2s;
}

.collapse-btn:hover {
  background: #f3f4f6;
  color: #4b5563;
}

/* ── 导航区 ── */
.iconbar-nav {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: 6px 8px;
  gap: 1px;
  overflow-y: auto;
  overflow-x: hidden;
}

.iconbar-nav::-webkit-scrollbar {
  display: none;
}

.nav-sep {
  height: 1px;
  background: #e5e7eb;
  margin: 4px 0;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border-radius: 8px;
  color: #6b7280;
  text-decoration: none;
  font-size: 13px;
  white-space: nowrap;
  transition: all 0.15s;
  cursor: pointer;
}

.nav-item:hover {
  background: #f3f4f6;
  color: #374151;
}

.nav-item.active {
  background: #eef2ff;
  color: #4f46e5;
  font-weight: 500;
}

.nav-item.muted {
  cursor: default;
  color: #d1d5db;
}

.nav-group {
  display: flex;
  flex-direction: column;
}

.nav-group-head {
  position: relative;
  cursor: pointer;
  user-select: none;
}

.nav-caret {
  margin-left: auto;
  transition: transform 0.2s;
  color: #9ca3af;
}

.nav-group:not(.open) .nav-caret {
  transform: rotate(-90deg);
}

.nav-group-children {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding-left: 14px;
  margin-top: 1px;
}

.nav-child {
  padding: 8px 10px;
  font-size: 12.5px;
  color: #8b909a;
}

.nav-child::before {
  content: '';
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #cbd2dc;
  margin-right: 8px;
  flex-shrink: 0;
}

.nav-child.active::before {
  background: #4f46e5;
}

.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
