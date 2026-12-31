/** 课程信息 */
export interface Course {
  id: number
  name: string
  description?: string
  courseCode: string
  nodeCount: number
  studentCount: number
  progress?: number
  createdAt: string
}

/** 创建课程表单 */
export interface CourseCreateForm {
  name: string
  teacherId: number
  description: string
  difyKbId: string
}
