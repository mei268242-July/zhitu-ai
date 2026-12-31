/**
 * useMarking —— 知识点标记 Composable
 *
 * 负责：
 * 1. 调后端 API 双写 Neo4j + MySQL
 * 2. 乐观更新 Pinia Graph Store（立即变色）
 * 3. 失败回滚 + Toast 提示
 */
import { useGraphStore } from '@/stores/graph'
import { useAuthStore } from '@/stores/auth'
import { useCourseStore } from '@/stores/course'
import { studentApi } from '@/api/student'
import { ElMessage } from 'element-plus'

export function useMarking(onColorChanged?: (nodeId: string) => void) {
  const graphStore = useGraphStore()
  const authStore = useAuthStore()
  const courseStore = useCourseStore()

  /**
   * 标记单个知识点
   */
  async function markNode(
    nodeId: string,
    status: 'mastered' | 'proficient' | 'basic' | 'aware' | 'learning' | 'unfamiliar',
    examScope: boolean
  ) {
    const userId = authStore.userId!
    const courseId = courseStore.currentCourseId!

    // 1. 乐观更新（立即变色）
    const rollback = graphStore.updateNodeMarking(nodeId, status, examScope)

    // 2. 通知图谱画布刷新该节点颜色
    onColorChanged?.(nodeId)

    // 3. 异步调后端
    try {
      const res = await studentApi.markKnowledge(userId, courseId, nodeId, status, examScope)
      if (!res.data?.success) {
        throw new Error('后端返回失败')
      }
      ElMessage.success('标记已保存')
    } catch (err) {
      // 4. 失败回滚
      rollback?.()
      onColorChanged?.(nodeId)
      ElMessage.error('标记保存失败，已恢复原状态')
    }
  }

  /**
   * 批量标记
   */
  async function batchMark(
    markings: Array<{ nodeId: string; status: string; examScope: boolean }>
  ) {
    const userId = authStore.userId!
    const courseId = courseStore.currentCourseId!

    const rollbacks: Array<(() => void) | undefined> = []

    // 1. 乐观更新所有
    for (const m of markings) {
      rollbacks.push(
        graphStore.updateNodeMarking(m.nodeId, m.status as any, m.examScope)
      )
      onColorChanged?.(m.nodeId)
    }

    // 2. 异步调后端
    try {
      await studentApi.batchMark(userId, courseId, markings)
      ElMessage.success(`已保存 ${markings.length} 个标记`)
    } catch {
      // 3. 回滚所有
      rollbacks.forEach(r => r?.())
      markings.forEach(m => onColorChanged?.(m.nodeId))
      ElMessage.error('批量标记保存失败，已恢复原状态')
    }
  }

  return { markNode, batchMark }
}
