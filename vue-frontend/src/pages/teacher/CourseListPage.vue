<template>
  <div class="page-container">
    <!-- 顶部操作栏 -->
    <div class="flex items-center justify-between mb-6">
      <h1 class="text-xl font-bold text-gray-800">我的课程</h1>
      <div class="flex gap-3">
        <el-input
          v-model="joinCode"
          placeholder="输入课程码加入"
          class="w-40"
          size="default"
          clearable
        >
          <template #append>
            <el-button @click="handleJoin">加入</el-button>
          </template>
        </el-input>
        <el-button type="primary" @click="showCreateDialog = true">
          <el-icon><Plus /></el-icon> 创建课程
        </el-button>
      </div>
    </div>

    <!-- 课程卡片网格 -->
    <div v-loading="loading" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
      <div
        v-for="course in courses"
        :key="course.id"
        class="card-base cursor-pointer hover:shadow-md transition-shadow"
        @click="enterCourse(course)"
      >
        <div class="flex items-start justify-between mb-3">
          <h3 class="text-base font-semibold text-gray-800 truncate flex-1">{{ course.name }}</h3>
          <el-tag size="small" type="info">{{ course.courseCode }}</el-tag>
        </div>
        <p v-if="course.description" class="text-sm text-gray-500 mb-3 line-clamp-2">
          {{ course.description }}
        </p>
        <div class="flex items-center gap-4 text-xs text-gray-400">
          <span><el-icon><Document /></el-icon> {{ course.nodeCount }} 个知识点</span>
          <span><el-icon><User /></el-icon> {{ course.studentCount }} 名学生</span>
        </div>
      </div>

      <!-- 空状态 -->
      <div v-if="!loading && courses.length === 0" class="col-span-full flex-center py-16">
        <el-result icon="info" title="暂无课程" sub-title="点击上方按钮创建第一门课程">
          <template #icon><el-icon size="40" color="#9ca3af"><Folder /></el-icon></template>
          <template #extra>
            <el-button type="primary" @click="showCreateDialog = true">创建课程</el-button>
          </template>
        </el-result>
      </div>
    </div>

    <!-- 创建课程对话框 -->
    <el-dialog v-model="showCreateDialog" title="创建新课程" width="480px" :close-on-click-modal="false">
      <el-form ref="createFormRef" :model="createForm" :rules="createRules" label-position="top">
        <el-form-item label="课程名称" prop="name">
          <el-input v-model="createForm.name" placeholder="例如：计算机网络" />
        </el-form-item>
        <el-form-item label="课程描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" placeholder="课程简介（可选）" />
        </el-form-item>
        <el-form-item label="Dify 知识库 ID">
          <el-input v-model="createForm.difyKbId" placeholder="对应 Dify 知识库 ID（可选）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleCreate">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { teacherApi } from '@/api/teacher'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { courseNameRules } from '@/utils/validators'
import type { Course } from '@/types/course'
import { ElMessage, type FormInstance } from 'element-plus'

const router = useRouter()
const authStore = useAuthStore()
const courseStore = useCourseStore()

const courses = ref<Course[]>([])
const loading = ref(false)
const showCreateDialog = ref(false)
const creating = ref(false)
const joinCode = ref('')
const createFormRef = ref<FormInstance>()

// 将后端 snake_case 字段映射为前端 camelCase
function mapCourse(c: any): Course {
  return {
    ...c,
    courseCode: c.courseCode ?? c.course_code ?? '',
    nodeCount: c.nodeCount ?? c.node_count ?? 0,
    studentCount: c.studentCount ?? c.student_count ?? 0,
    createdAt: c.createdAt ?? c.created_at ?? '',
  }
}

const createForm = reactive({
  name: '',
  description: '',
  difyKbId: '',
})

const createRules = {
  name: courseNameRules,
}

// 加载课程列表
onMounted(() => {
  fetchCourses()
})

async function fetchCourses() {
  loading.value = true
  try {
    const res = await teacherApi.getCourses(authStore.userId!)
    courses.value = (res.data || []).map(mapCourse)
    courseStore.setCourses(courses.value)
  } finally {
    loading.value = false
  }
}

// 进入课程 → 图谱编辑器
function enterCourse(course: Course) {
  courseStore.setCurrentCourse(course)
  router.push(`/teacher/course/${course.id}`)
}

// 创建课程
async function handleCreate() {
  if (!createFormRef.value) return
  const valid = await createFormRef.value.validate().catch(() => false)
  if (!valid) return

  creating.value = true
  try {
    await teacherApi.createCourse(
      createForm.name, authStore.userId!, createForm.description, createForm.difyKbId
    )
    showCreateDialog.value = false
    createForm.name = ''
    createForm.description = ''
    createForm.difyKbId = ''
    await fetchCourses()
  } finally {
    creating.value = false
  }
}

// 加入课程（输入课程码）
async function handleJoin() {
  if (!joinCode.value.trim()) return
  try {
    const res = await authApi.joinCourse(authStore.userId!, joinCode.value)
    ElMessage.success(`已加入课程：${res.data.course_name}`)
    joinCode.value = ''
    await fetchCourses()
  } catch { /* handled */ }
}
</script>
