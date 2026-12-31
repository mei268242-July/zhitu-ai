<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { quizApi } from '@/api/quiz'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, EditPen, Promotion, SwitchButton, Delete, View } from '@element-plus/icons-vue'
import ExamPreviewDialog from '@/components/quiz/ExamPreviewDialog.vue'

const route = useRoute()
const courseId = ref(Number(route.params.id) || Number(route.query.courseId) || 0)

interface ExamItem {
  exam_id: number
  id?: number
  title: string
  exam_type: string
  status: string
  total_score: number
  question_count?: number
  deadline?: string
  allow_redo?: number
  created_at?: string
}

const examList = ref<ExamItem[]>([])
const loading = ref(false)
const previewVisible = ref(false)
const previewExamId = ref<number | null>(null)

async function loadExamList() {
  if (!courseId.value) return
  loading.value = true
  try {
    const res = await quizApi.listExams(courseId.value, 'exam')
    const data = res.data || {}
    examList.value = (data.exams || []).map((e) => ({
      ...e,
      exam_id: e.id,
      exam_type: 'exam',
    }))
  } catch {
    ElMessage.error('加载考试列表失败')
  } finally {
    loading.value = false
  }
}

const publishedCount = computed(() => examList.value.filter((e) => e.status === 'published').length)

// 新建 / 编辑试卷统一跳转到出题工作台（QuizCreator）
function goCreator(examId?: number) {
  examId
    ? window.open(`/quiz-creator.html?courseId=${courseId.value}&from=exam&examId=${examId}`, '_blank', 'noopener')
    : window.open(`/quiz-creator.html?courseId=${courseId.value}&from=exam`, '_blank', 'noopener')
}

async function publishExam(exam: ExamItem) {
  try {
    await ElMessageBox.confirm(`确认发布「${exam.title}」？发布后学生可见。`, '发布考试', {
      confirmButtonText: '发布',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await quizApi.publishExam(exam.exam_id || exam.id!)
    ElMessage.success('发布成功')
    loadExamList()
  } catch {
    ElMessage.error('发布失败')
  }
}

async function closeExam(exam: ExamItem) {
  try {
    await quizApi.closeExam(exam.exam_id || exam.id!)
    ElMessage.success('考试已关闭')
    loadExamList()
  } catch {
    ElMessage.error('关闭失败')
  }
}

async function delExam(exam: ExamItem) {
  try {
    await ElMessageBox.confirm(`确认删除「${exam.title}」？该操作不可恢复。`, '删除考试', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await quizApi.deleteExam(exam.exam_id || exam.id!)
    ElMessage.success('删除成功')
    loadExamList()
  } catch {
    ElMessage.error('删除失败')
  }
}

function goToPreview(exam: ExamItem) {
  previewExamId.value = exam.exam_id || exam.id || null
  previewVisible.value = true
}

function formatDateTime(s?: string) {
  if (!s) return '-'
  return s.replace('T', ' ').slice(0, 19)
}

function statusTag(status: string) {
  if (status === 'published') return { type: 'success', text: '已发布' }
  if (status === 'closed') return { type: 'info', text: '已关闭' }
  return { type: 'warning', text: '草稿' }
}

onMounted(loadExamList)
</script>

<template>
  <div class="creator-page">
    <div class="creator-header">
      <div>
        <h2 class="creator-title">考试管理</h2>
        <p class="creator-sub">共 {{ examList.length }} 份试卷 · 已发布 {{ publishedCount }} 份</p>
      </div>
      <el-button type="primary" :icon="Plus" @click="goCreator()">新建试卷</el-button>
    </div>

    <el-table v-loading="loading" :data="examList" class="creator-table" empty-text="暂无考试">
      <el-table-column prop="title" label="试卷名称" min-width="200" />
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="statusTag(row.status).type" size="small">{{ statusTag(row.status).text }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="total_score" label="总分" width="80" />
      <el-table-column label="题量" width="80">
        <template #default="{ row }">{{ row.question_count ?? '-' }}</template>
      </el-table-column>
      <el-table-column label="截止时间" width="170">
        <template #default="{ row }">{{ formatDateTime(row.deadline) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="280" fixed="right">
        <template #default="{ row }">
          <el-button size="small" :icon="View" @click="goToPreview(row)">预览</el-button>
          <el-button size="small" :icon="EditPen" @click="goCreator(row.exam_id || row.id)">编辑</el-button>
          <el-button
            v-if="row.status !== 'published'"
            size="small"
            type="success"
            :icon="Promotion"
            @click="publishExam(row)"
          >发布</el-button>
          <el-button
            v-else
            size="small"
            :icon="SwitchButton"
            @click="closeExam(row)"
          >关闭</el-button>
          <el-button size="small" type="danger" :icon="Delete" @click="delExam(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <ExamPreviewDialog v-model="previewVisible" :exam-id="previewExamId" />
  </div>
</template>

<style scoped>
.creator-page {
  padding: 24px;
  max-width: 1100px;
  margin: 0 auto;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.55);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-radius: 14px;
  box-shadow: 0 8px 28px rgba(79, 70, 229, 0.1);
}
.creator-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.creator-title {
  margin: 0;
  font-size: 20px;
}
.creator-sub {
  margin: 4px 0 0;
  color: #888;
  font-size: 13px;
}
.creator-table {
  border-radius: 10px;
  overflow: hidden;
  background: transparent;
}
.creator-table :deep(.el-table),
.creator-table :deep(.el-table__expanded-cell),
.creator-table :deep(.el-table tr),
.creator-table :deep(.el-table th.el-table__cell),
.creator-table :deep(.el-table td.el-table__cell) {
  background: transparent !important;
}
.creator-table :deep(.el-table__row:hover > td.el-table__cell) {
  background: rgba(79, 70, 229, 0.06) !important;
}
.preview-tip {
  color: #888;
  font-size: 13px;
}
.status-tag { margin-left: 8px; }
:deep(.el-button--primary) {
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 100%);
  border: none;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.35);
}
:deep(.el-button--primary:hover) {
  filter: brightness(1.06);
}
</style>

