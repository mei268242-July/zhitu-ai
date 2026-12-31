<template>
  <div class="page-container">
    <div class="flex items-center justify-between mb-6">
      <h1 class="text-xl font-bold text-gray-800">我的课程</h1>
      <div class="flex gap-3">
        <el-input
          v-model="joinCode"
          placeholder="输入6位课程码"
          class="w-40"
          size="default"
          maxlength="6"
        >
          <template #append>
            <el-button @click="handleJoin">加入</el-button>
          </template>
        </el-input>
      </div>
    </div>

    <div v-loading="loading" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
      <div
        v-for="course in courses"
        :key="course.id"
        class="card-base cursor-pointer hover:shadow-md transition-shadow"
        @click="enterCourse(course)"
      >
        <h3 class="text-base font-semibold text-gray-800 mb-2">{{ course.name }}</h3>
        <p v-if="course.description" class="text-sm text-gray-500 mb-3 line-clamp-2">{{ course.description }}</p>
        <div class="flex items-center gap-4 text-xs text-gray-400 mb-3">
          <span><el-icon><Document /></el-icon> {{ course.nodeCount }} 个知识点</span>
          <span><el-icon><User /></el-icon> {{ course.studentCount }} 名同学</span>
        </div>
        <!-- 进度条 -->
        <div class="flex items-center gap-2">
          <el-progress :percentage="course.progress ?? 0" :stroke-width="6" />
          <span class="text-xs text-gray-400">课程码: {{ course.courseCode }}</span>
        </div>
      </div>

      <div v-if="!loading && courses.length === 0" class="col-span-full flex-center py-16">
        <el-result icon="info" title="尚未加入任何课程" sub-title="输入课程码加入课程，或联系教师获取">
          <template #icon><el-icon size="40" color="#9ca3af"><Folder /></el-icon></template>
          <template #extra>
            <el-input
              v-model="joinCode"
              placeholder="输入6位课程码"
              class="w-48"
              maxlength="6"
            >
              <template #append>
                <el-button type="primary" @click="handleJoin">加入</el-button>
              </template>
            </el-input>
          </template>
        </el-result>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { studentApi } from '@/api/student'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import type { Course } from '@/types/course'
import { ElMessage } from 'element-plus'

const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const courses = ref<Course[]>([])
const loading = ref(false)
const joinCode = ref('')

// 将后端 snake_case 字段映射为前端 camelCase
function mapCourse(c: any): Course {
  return {
    ...c,
    courseCode: c.courseCode ?? c.course_code ?? '',
    nodeCount: c.nodeCount ?? c.node_count ?? 0,
    studentCount: c.studentCount ?? c.student_count ?? 0,
    progress: Math.max(0, Math.min(100, Number(c.progress ?? 0))),
    createdAt: c.createdAt ?? c.created_at ?? '',
  }
}

onMounted(async () => {
  loading.value = true
  try {
    const res = await studentApi.getCourses(authStore.userId!)
    courses.value = (res.data || []).map(mapCourse)
    courseStore.setCourses(courses.value)
  } finally {
    loading.value = false
  }
})

function enterCourse(course: Course) {
  courseStore.setCurrentCourse(course)
  router.push(`/student/course/${course.id}/home`)
}

async function handleJoin() {
  if (!joinCode.value.trim() || joinCode.value.length !== 6) return
  try {
    const res = await authApi.joinCourse(authStore.userId!, joinCode.value)
    ElMessage.success(`已加入课程：${res.data.course_name}`)
    joinCode.value = ''
    // 刷新列表
    const r = await studentApi.getCourses(authStore.userId!)
    courses.value = (r.data || []).map(mapCourse)
    courseStore.setCourses(courses.value)
  } catch { /* handled */ }
}
</script>
