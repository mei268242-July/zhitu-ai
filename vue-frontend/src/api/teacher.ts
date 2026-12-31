/**
 * 教师端 API
 * - 文件上传 + 图谱生成（P0 核心）
 * - 图谱 CRUD
 * - 课程管理
 */
import request from './index'
import type { GraphData, NodeDetail } from '@/types/graph'
import type { Course } from '@/types/course'
import type { UploadResponse } from '@/types/api'

export interface GraphQualityReport {
  ready: boolean
  score: number
  node_count: number
  edge_count: number
  relation_types: string[]
  citation_rate: number
  relation_evidence_rate: number
  curated_relation_rate?: number
  curated_relation_count?: number
  component_count: number
  isolated_rate?: number
  hierarchy_depth?: number
  edge_node_ratio?: number
  isolated_node_count: number
  duplicate_groups: string[][]
  has_prerequisite_cycle: boolean
  prerequisite_cycle_edges?: Array<{ source: string; target: string; relation: string }>
  blockers: string[]
  warnings: string[]
}

export const teacherApi = {
  // ── 文件上传 + 图谱自动生成（P0）──
  uploadFile(file: File, courseId: number, teacherId: number, jobId: string, onProgress?: (percent: number) => void, chapterId?: number | null) {
    const form = new FormData()
    form.append('file', file)
    form.append('course_id', String(courseId))
    form.append('teacher_id', String(teacherId))
    form.append('job_id', jobId)
    if (chapterId !== undefined && chapterId !== null) form.append('chapter_id', String(chapterId))
    return request.post<UploadResponse>('/api/teacher/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 90000, // 与后端 60s 全流程预算对齐（含抽取/校验/写库余量），超过则提示前端稍后查询任务状态
      onUploadProgress: (e) => {
        if (e.total) {
          const pct = Math.round((e.loaded / e.total) * 100)
          onProgress?.(Math.min(15, Math.round(pct * 0.15)))
        }
      },
    })
  },

  getUploadStatus(jobId: string) {
    return request.get(`/api/teacher/upload/status/${jobId}`)
  },

  // ── 图谱查询 ──
  getGraph(courseId: number) {
    return request.get<GraphData>(`/api/teacher/graph/${courseId}`)
  },

  clearGraph(courseId: number) {
    return request.delete<{
      success: boolean
      deleted_nodes: number
      deleted_documents: number
      deleted_chapters: number
      deleted_files: number
      published_unchanged: boolean
    }>(`/api/teacher/graph/${courseId}/clear`)
  },

  regenerateGraph(courseId: number, mode: 'merge' | 'replace', jobId: string) {
    const form = new FormData()
    form.append('mode', mode)
    form.append('job_id', jobId)
    return request.post<{
      success: boolean
      mode: 'merge' | 'replace'
      documents_processed: number
      node_count: number
      relation_count: number
      published_unchanged: boolean
      graph_data: GraphData
    }>(`/api/teacher/graph/${courseId}/regenerate`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 600000,
    })
  },

  getGraphStats(courseId: number) {
    return request.get(`/api/teacher/graph/${courseId}/stats`)
  },

  // ── 节点 CRUD ──
  addNode(courseId: number, name: string, nodeType: string, description: string, chapterId?: number) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('name', name)
    form.append('node_type', nodeType)
    form.append('description', description)
    if (chapterId !== undefined) form.append('chapter_id', String(chapterId))
    return request.post('/api/teacher/graph/node', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  editNode(courseId: number, nodeId: string, props: Partial<NodeDetail> & { chapter_id?: number }) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('node_id', nodeId)
    if (props.name) form.append('name', props.name)
    if (props.type) form.append('node_type', props.type)
    if (props.description !== undefined) form.append('description', props.description)
    if (props.definition !== undefined) form.append('definition', props.definition)
    if (props.examples !== undefined) form.append('examples_json', JSON.stringify(props.examples))
    if (props.resources !== undefined) form.append('resources_json', JSON.stringify(props.resources))
    if (props.chapter_id !== undefined) form.append('chapter_id', String(props.chapter_id))
    return request.put('/api/teacher/graph/node', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteNode(courseId: number, nodeId: string) {
    return request.delete(`/api/teacher/graph/node/${courseId}/${nodeId}`)
  },

  // ── 关系 CRUD ──
  addRelation(courseId: number, sourceId: string, targetId: string, relType: string) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('source_id', sourceId)
    form.append('target_id', targetId)
    form.append('rel_type', relType)
    return request.post('/api/teacher/graph/relation', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteRelation(courseId: number, sourceId: string, targetId: string, relType: string) {
    const form = new FormData()
    form.append('source_id', sourceId)
    form.append('target_id', targetId)
    form.append('rel_type', relType)
    return request.delete(`/api/teacher/graph/relation/${courseId}`, {
      data: form,
    })
  },

  editRelation(courseId: number, oldEdge: { source: string; target: string; relation: string }, nextEdge: { source: string; target: string; relation: string }) {
    const form = new FormData()
    form.append('old_source', oldEdge.source)
    form.append('old_target', oldEdge.target)
    form.append('old_rel_type', oldEdge.relation)
    form.append('new_source', nextEdge.source)
    form.append('new_target', nextEdge.target)
    form.append('new_rel_type', nextEdge.relation)
    return request.put(`/api/teacher/graph/relation/${courseId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 课程管理 ──
  listStudents(courseId: number) {
    return request.get<{ user_id: number; username: string }[]>(`/api/teacher/course/${courseId}/students`)
  },

  createCourse(name: string, teacherId: number, description: string, difyKbId: string) {
    const form = new FormData()
    form.append('name', name)
    form.append('teacher_id', String(teacherId))
    form.append('description', description)
    form.append('dify_kb_id', difyKbId)
    return request.post('/api/teacher/course/create', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getCourses(teacherId: number) {
    return request.get<Course[]>(`/api/teacher/courses/${teacherId}`)
  },

  // ── 章节树（章→节，供题库/组卷复用，保留）──
  getChaptersWithNodes(courseId: number) {
    return request.get(`/api/teacher/chapter/${courseId}/with-nodes`)
  },

  createChapter(courseId: number, title: string, parentId?: number) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('title', title)
    if (parentId !== undefined) form.append('parent_id', String(parentId))
    return request.post('/api/teacher/chapter', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  renameChapter(chapterId: number, courseId: number, title: string) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    form.append('title', title)
    return request.put(`/api/teacher/chapter/${chapterId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  deleteChapter(chapterId: number, courseId: number) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    return request.delete(`/api/teacher/chapter/${chapterId}`, {
      data: form,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 文档记录（历史版本）──
  getDocuments(courseId: number) {
    return request.get(`/api/teacher/documents/${courseId}`)
  },

  /** 获取文档列表并附带文件名解析结果 */
  getDocumentsParsed(courseId: number) {
    return request.get(`/api/teacher/documents/${courseId}/parsed-list`)
  },

  deleteDocument(docId: number) {
    return request.delete(`/api/teacher/documents/${docId}`)
  },

  getDocumentQuality(docId: number) {
    return request.get(`/api/teacher/documents/${docId}/quality`)
  },

  validateExtractedNode(docId: number, nodeId: string, isCorrect: boolean, notes = '') {
    const form = new FormData()
    form.append('node_id', nodeId)
    form.append('is_correct', String(isCorrect))
    form.append('notes', notes)
    return request.post(`/api/teacher/documents/${docId}/validation`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  /** 根据文档文件名自动解析章节并绑定节点 */
  parseDocumentChapter(docId: number, courseId: number) {
    const form = new FormData()
    form.append('course_id', String(courseId))
    return request.post(`/api/teacher/documents/${docId}/parse-chapter`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  // ── 图谱发布管理 ──
  getPublishStatus(courseId: number) {
    return request.get<{
      version: string | null
      published_at: string | null
      draft_updated_at: string | null
      dirty: boolean
      published: boolean
      quality: GraphQualityReport
    }>(`/api/teacher/graph/${courseId}/publish-status`)
  },

  saveGraphLayout(courseId: number, positions: Record<string, { x: number; y: number }>,
                  layoutMode?: string) {
    const form = new FormData()
    form.append('layout_json', JSON.stringify(positions))
    // 记录保存时所处的布局形态，发布后学生端据此把默认布局对齐到教师端
    if (layoutMode) form.append('layout_mode', layoutMode)
    return request.post<{ success: boolean; saved_count: number }>(
      `/api/teacher/graph/${courseId}/layout`,
      form,
      { headers: { 'Content-Type': 'multipart/form-data' } },
    )
  },

  publishGraph(courseId: number, positions: Record<string, { x: number; y: number }> = {},
               layoutMode?: string) {
    const form = new FormData()
    form.append('layout_json', JSON.stringify(positions))
    if (layoutMode) form.append('layout_mode', layoutMode)
    return request.post<{
      success: boolean
      version: string
      published: boolean
      dirty: boolean
      node_count: number
      relation_count: number
      quality: GraphQualityReport
    }>(`/api/teacher/graph/${courseId}/publish`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getGraphQuality(courseId: number) {
    return request.get<GraphQualityReport>(`/api/teacher/graph/${courseId}/quality`)
  },

  repairPrerequisiteCycles(courseId: number) {
    return request.post<{
      success: boolean
      removed_count: number
      removed_edges: Array<{
        source: string
        target: string
        relation: string
        source_label: string
        target_label: string
      }>
      quality: GraphQualityReport
    }>(`/api/teacher/graph/${courseId}/repair-prerequisite-cycles`)
  },

  // ── 考试范围管理（教师设置，学生只读）──
  setNodeExamScope(courseId: number, nodeId: string, examScope: boolean) {
    const form = new FormData()
    form.append('exam_scope', String(examScope))
    return request.put<{
      success: boolean
      node_id: string
      exam_scope: boolean
    }>(`/api/teacher/graph/${courseId}/node/${nodeId}/exam-scope`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
}
