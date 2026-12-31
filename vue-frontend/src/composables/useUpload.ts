/**
 * useUpload —— 文件上传 Composable
 * 进度追踪、拖拽上传、类型校验
 */
import { ref } from 'vue'
import { ElMessage } from 'element-plus'

const ALLOWED_TYPES = ['.pdf', '.docx', '.doc', '.txt', '.md']
const LAB_ALLOWED_TYPES = ['.pkt', '.pka', '.topo']
const IMAGE_ALLOWED_TYPES = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp']
const MAX_SIZE = 50 * 1024 * 1024 // 50MB

export function useUpload() {
  const isUploading = ref(false)
  const progress = ref(0)
  const isDragOver = ref(false)

  function validateFile(file: File, allowedTypes: string[] = ALLOWED_TYPES): boolean {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase()
    if (!allowedTypes.includes(ext)) {
      ElMessage.error(`不支持的文件格式: ${ext}，支持: ${allowedTypes.join(', ')}`)
      return false
    }
    if (file.size > MAX_SIZE) {
      ElMessage.error(`文件过大: ${(file.size / 1024 / 1024).toFixed(1)}MB，限制 ${MAX_SIZE / 1024 / 1024}MB`)
      return false
    }
    return true
  }

  function getFileExtension(filename: string): string {
    return '.' + (filename.split('.').pop()?.toLowerCase() || '')
  }

  function formatFileSize(bytes: number): string {
    if (bytes < 1024) return bytes + 'B'
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + 'KB'
    return (bytes / 1024 / 1024).toFixed(1) + 'MB'
  }

  return {
    isUploading, progress, isDragOver,
    validateFile, getFileExtension, formatFileSize,
    ALLOWED_TYPES, LAB_ALLOWED_TYPES, IMAGE_ALLOWED_TYPES,
  }
}
