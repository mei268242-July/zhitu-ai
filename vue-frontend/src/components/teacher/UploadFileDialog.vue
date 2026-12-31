<template>
  <Teleport to="body">
    <Transition name="dialog-fade">
      <div v-if="visible" class="dialog-overlay" @click.self="closeOnOverlay ? $emit('close') : null">
        <div class="dialog-card" @click.stop>
          <!-- 头部 -->
          <div class="dialog-header">
            <h3 class="dialog-title">{{ chapterTitle ? `上传到「${chapterTitle}」` : '上传教材文件' }}</h3>
            <button class="dialog-close" @click="$emit('close')">
              <el-icon :size="18"><Close /></el-icon>
            </button>
          </div>

          <!-- 内容 -->
          <div class="dialog-body">
            <!-- 拖拽区域 -->
            <div
              class="dropzone"
              :class="{ dragOver: isDragOver, uploading: uploading }"
              @dragover.prevent="isDragOver = true"
              @dragleave.prevent="isDragOver = false"
              @drop.prevent="handleDrop"
              @click="triggerFileInput"
            >
              <input
                ref="fileInput"
                type="file"
                accept=".pdf,.docx,.pptx,.xlsx,.txt,.md,.markdown,.html,.htm,.rtf,.epub,.csv,.json,.xml,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff"
                class="hidden"
                @change="onFileChange"
              />

              <template v-if="!selectedFile">
                <el-icon :size="48" class="dropzone-icon"><UploadFilled /></el-icon>
                <p class="dropzone-text">拖拽文件到此处，或<span class="link">点击选择</span></p>
                <p class="dropzone-hint">支持 PDF、Word、PPTX、文本、网页与结构化文本</p>
              </template>

              <template v-else>
                <div class="file-preview">
                  <el-icon :size="32" class="file-icon"><Document /></el-icon>
                  <p class="file-name">{{ selectedFile.name }}</p>
                  <p class="file-size">{{ formatSize(selectedFile.size) }}</p>

                  <!-- 进度条 -->
                  <div v-if="uploading" class="progress-wrap">
                    <div class="progress-bar">
                      <div class="progress-fill" :style="{ width: progress + '%' }" />
                    </div>
                    <span class="progress-text">
                      <template v-if="progress < 100">{{ stageMessage }} · {{ progress }}%</template>
                      <template v-else>处理完成</template>
                    </span>
                  </div>

                  <!-- 替换 / 移除 -->
                  <div v-if="!uploading" class="file-actions">
                    <button class="btn-sm" @click.stop="triggerFileInput">替换</button>
                    <button class="btn-sm btn-danger" @click.stop="clearFile">移除</button>
                  </div>
                </div>
              </template>
            </div>

            <!-- 成功提示 -->
            <div v-if="result" class="result-card success">
              <el-icon :size="20"><CircleCheckFilled /></el-icon>
              <span>图谱已生成：<strong>{{ result.node_count }}</strong> 个知识点，<strong>{{ result.relation_count }}</strong> 条关系</span>
            </div>

            <div v-if="uploading" class="stage-list" aria-label="文件处理进度">
              <div
                v-for="(item, index) in uploadStages"
                :key="item.key"
                class="stage-item"
                :class="{ active: index === currentStageIndex, done: index < currentStageIndex }"
              >
                <span>{{ index < currentStageIndex ? '✓' : index + 1 }}</span>
                <b>{{ item.label }}</b>
              </div>
            </div>
            <div
              v-if="result?.quality_report"
              class="result-card"
              :class="result.review_required ? 'error' : (result.review_recommended ? 'warning' : 'success')"
            >
              <span>结构质量 {{ result.quality_report.score }} 分；节点原文核验 {{ Math.round((result.quality_report.citation_rate || 0) * 100) }}%；关系原文核验 {{ Math.round((result.quality_report.relation_evidence_rate || 0) * 100) }}%；规则修复 {{ Math.round((result.quality_report.curated_relation_rate || 0) * 100) }}%</span>
              <strong v-if="result.review_required">质量门禁未通过，必须人工审核</strong>
              <strong v-else-if="result.review_recommended">
                质量已通过，建议抽查{{ result.review_reasons?.length ? `：${result.review_reasons.join('；')}` : '' }}
              </strong>
            </div>

            <!-- 错误提示 -->
            <div v-if="errorMsg" class="result-card error">
              <el-icon :size="20"><CircleCloseFilled /></el-icon>
              <span>{{ errorMsg }}</span>
            </div>
          </div>

          <!-- 底部操作 -->
          <div class="dialog-footer">
            <el-button @click="$emit('close')" :disabled="uploading">取消</el-button>
            <el-button
              type="primary"
              :disabled="!selectedFile || uploading"
              :loading="uploading"
              @click="startUpload"
            >
              {{ uploading ? '正在生成图谱…' : '上传并生成图谱' }}
            </el-button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Close, UploadFilled, Document, CircleCheckFilled, CircleCloseFilled } from '@element-plus/icons-vue'
import { teacherApi } from '@/api/teacher'
import { createJobId } from '@/utils/id'

const props = defineProps<{
  visible: boolean
  courseId: number
  teacherId: number
  chapterId?: number | null
  chapterTitle?: string
  closeOnOverlay?: boolean
}>()

const emit = defineEmits<{
  close: []
  uploaded: [result: any]
}>()

const fileInput = ref<HTMLInputElement>()
const selectedFile = ref<File | null>(null)
const isDragOver = ref(false)
const uploading = ref(false)
const progress = ref(0)
const stageMessage = ref('准备上传')
const stageKey = ref('upload')
const result = ref<any>(null)
const errorMsg = ref('')
const uploadStages = [
  { key: 'upload', label: '发送文件' },
  { key: 'parse', label: '解析内容' },
  { key: 'extract', label: 'AI 抽取' },
  { key: 'write', label: '写入图谱' },
]
const currentStageIndex = computed(() => {
  const mapping: Record<string, number> = {
    waiting: 0, upload: 0, saved: 1, parsed: 1,
    extracting: 2, fusing: 2, writing: 3, completed: 4,
  }
  return mapping[stageKey.value] ?? 0
})

// 重置弹窗
watch(() => props.visible, (v) => {
  if (v) {
    selectedFile.value = null
    uploading.value = false
    progress.value = 0
    stageMessage.value = '准备上传'
    stageKey.value = 'upload'
    result.value = null
    errorMsg.value = ''
  }
})

function triggerFileInput() {
  fileInput.value?.click()
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files?.length) {
    setFile(input.files[0])
  }
}

function handleDrop(e: DragEvent) {
  isDragOver.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) setFile(file)
}

function setFile(file: File) {
  const allowed = ['.pdf', '.docx', '.pptx', '.xlsx', '.txt', '.md', '.markdown', '.html', '.htm', '.rtf', '.epub', '.csv', '.json', '.xml', '.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff']
  const ext = '.' + file.name.split('.').pop()?.toLowerCase()
  if (!allowed.includes(ext)) {
    ElMessage.warning(`不支持 ${ext} 格式，请上传常见课程文档、表格、网页或电子书文件`)
    return
  }
  if (file.size > 50 * 1024 * 1024) {
    ElMessage.warning('文件大小不能超过 50 MB')
    return
  }
  selectedFile.value = file
  result.value = null
  errorMsg.value = ''
}

function clearFile() {
  selectedFile.value = null
  if (fileInput.value) fileInput.value.value = ''
}

async function startUpload() {
  if (!selectedFile.value || !props.courseId || !props.teacherId) return

  uploading.value = true
  progress.value = 0
  result.value = null
  errorMsg.value = ''

  const jobId = createJobId()
  let polling = false
  const progressTimer = setInterval(async () => {
    if (polling) return
    polling = true
    try {
      const status = await teacherApi.getUploadStatus(jobId)
      progress.value = Math.max(progress.value, Number(status.data.progress || 0))
      stageMessage.value = status.data.message || '服务器处理中'
      stageKey.value = status.data.stage || stageKey.value
    } catch {
      // 上传请求可能尚未被服务器接收，下一轮继续查询。
    } finally {
      polling = false
    }
  }, 500)

  try {
    const res = await teacherApi.uploadFile(
      selectedFile.value, props.courseId, props.teacherId, jobId,
      pct => {
        progress.value = Math.max(progress.value, pct)
        stageKey.value = 'upload'
        stageMessage.value = '正在发送文件'
      },
      props.chapterId,
    )
    clearInterval(progressTimer)
    progress.value = 100
    stageKey.value = 'completed'
    result.value = res.data
    const nodeCount = res.data.node_count ?? res.data.nodeCount
    const relationCount = res.data.relation_count ?? res.data.relationCount
    ElMessage.success(`图谱生成成功：${nodeCount} 个知识点，${relationCount} 条关系`)
    emit('uploaded', res.data)

    // 2 秒后自动关闭
    setTimeout(() => {
      if (props.visible) emit('close')
    }, 2000)
  } catch (err: any) {
    clearInterval(progressTimer)
    const detail = err?.response?.data?.detail || err?.message || '未知错误'
    errorMsg.value = `上传失败：${detail}`
    ElMessage.error(errorMsg.value)
  } finally {
    uploading.value = false
  }
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}
</script>

<style scoped>
/* ====== 遮罩层 ====== */
.dialog-overlay {
  position: fixed;
  inset: 0;
  z-index: 2000;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(4px);
}

/* ====== 卡片 ====== */
.dialog-card {
  width: 420px;
  max-width: 90vw;
  background: #ffffff;
  border-radius: 16px;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.15), 0 0 0 1px rgba(0, 0, 0, 0.05);
  overflow: hidden;
}

.dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 24px 0;
}

.dialog-title {
  font-size: 17px;
  font-weight: 600;
  color: #1e293b;
  margin: 0;
}

.dialog-close {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  transition: all 0.15s;
}

.dialog-close:hover {
  background: #f1f5f9;
  color: #475569;
}

.dialog-body {
  padding: 20px 24px;
}

/* ====== 拖拽区 ====== */
.dropzone {
  border: 2px dashed #cbd5e1;
  border-radius: 12px;
  padding: 32px 24px;
  text-align: center;
  cursor: pointer;
  transition: all 0.2s;
  background: #f8fafc;
}

.dropzone:hover,
.dropzone.dragOver {
  border-color: #818cf8;
  background: #eef2ff;
}

.dropzone.uploading {
  cursor: default;
  border-color: #cbd5e1;
  background: #f8fafc;
}

.dropzone-icon {
  color: #cbd5e1;
  margin-bottom: 8px;
}

.dropzone-text {
  font-size: 14px;
  color: #475569;
  margin: 0 0 4px;
}

.link {
  color: #6366f1;
  text-decoration: underline;
}

.dropzone-hint {
  font-size: 12px;
  color: #94a3b8;
  margin: 0;
}

.hidden {
  display: none;
}

/* ====== 文件预览 ====== */
.file-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.file-icon {
  color: #6366f1;
}

.file-name {
  font-size: 14px;
  font-weight: 500;
  color: #1e293b;
  margin: 0;
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-size {
  font-size: 12px;
  color: #94a3b8;
  margin: 0;
}

.file-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}

.btn-sm {
  padding: 4px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
  font-size: 12px;
  color: #475569;
  cursor: pointer;
  transition: all 0.15s;
}

.btn-sm:hover {
  background: #f1f5f9;
}

.btn-danger {
  color: #ef4444;
  border-color: #fecaca;
}

.btn-danger:hover {
  background: #fef2f2;
}

/* ====== 进度条 ====== */
.progress-wrap {
  width: 100%;
  margin-top: 4px;
}

.progress-bar {
  height: 6px;
  background: #e2e8f0;
  border-radius: 3px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, #6366f1, #818cf8);
  border-radius: 3px;
  transition: width 0.3s ease;
}

.progress-text {
  display: block;
  font-size: 11px;
  color: #64748b;
  margin-top: 4px;
}

.stage-list {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  margin-top: 14px;
}

.stage-item {
  display: flex;
  min-width: 0;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  color: #94a3b8;
  font-size: 10px;
}

.stage-item span {
  display: grid;
  width: 22px;
  height: 22px;
  place-items: center;
  border: 1px solid #dbe1ea;
  border-radius: 50%;
  background: #fff;
  font-size: 10px;
  font-weight: 700;
}

.stage-item b { overflow: hidden; max-width: 100%; white-space: nowrap; text-overflow: ellipsis; }
.stage-item.active { color: #4f46e5; }
.stage-item.active span { border-color: #818cf8; color: #fff; background: #6366f1; box-shadow: 0 0 0 4px #eef2ff; }
.stage-item.done { color: #15803d; }
.stage-item.done span { border-color: #86efac; color: #fff; background: #22c55e; }

/* ====== 结果卡片 ====== */
.result-card {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 13px;
}

.result-card.success {
  background: #f0fdf4;
  color: #166534;
}

.result-card.error {
  background: #fef2f2;
  color: #991b1b;
}

.result-card.warning {
  background: #fffbeb;
  color: #92400e;
}

/* ====== 底部 ====== */
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 16px 24px 20px;
  border-top: 1px solid #f1f5f9;
}

/* ====== 过渡动画 ====== */
.dialog-fade-enter-active,
.dialog-fade-leave-active {
  transition: opacity 0.25s ease;
}

.dialog-fade-enter-active .dialog-card,
.dialog-fade-leave-active .dialog-card {
  transition: transform 0.25s ease, opacity 0.25s ease;
}

.dialog-fade-enter-from,
.dialog-fade-leave-to {
  opacity: 0;
}

.dialog-fade-enter-from .dialog-card {
  transform: scale(0.95) translateY(10px);
  opacity: 0;
}

.dialog-fade-leave-to .dialog-card {
  transform: scale(0.95) translateY(10px);
  opacity: 0;
}
</style>
