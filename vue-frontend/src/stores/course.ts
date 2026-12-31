/**
 * 课程上下文 Store
 * 管理当前课程切换、课程列表缓存
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Course } from '@/types/course'

export const useCourseStore = defineStore('course', () => {
  // ======== State ========
  const currentCourseId = ref<number | null>(Number(localStorage.getItem('currentCourseId')) || null)
  const currentCourseName = ref<string>(localStorage.getItem('currentCourseName') || '')
  const courses = ref<Course[]>([])

  // ======== Getters ========
  const currentCourse = computed(() =>
    courses.value.find(c => c.id === currentCourseId.value) || null
  )
  const hasCourses = computed(() => courses.value.length > 0)

  // ======== Actions ========
  function setCurrentCourse(course: Course) {
    currentCourseId.value = course.id
    currentCourseName.value = course.name
    localStorage.setItem('currentCourseId', String(course.id))
    localStorage.setItem('currentCourseName', course.name)
  }

  /**
   * 只按 id 设定当前课程。
   *
   * 用于「课程列表尚未加载完」的场景：此时拿不到完整 Course 对象，
   * setCurrentCourse 会被跳过，currentCourseId 一直是 null —— 凡是依赖它拼请求的
   * 接口就会带上 `course_id=null`（后端 422），例如图谱页点「更新我的掌握状态」
   * 会提示「标记保存失败，已恢复原状态」。课程名待列表到达后由 currentCourseName 补上。
   */
  function ensureCourseId(id: number | null | undefined) {
    const numeric = Number(id)
    if (!Number.isFinite(numeric) || numeric <= 0) return
    if (currentCourseId.value === numeric) return
    currentCourseId.value = numeric
    localStorage.setItem('currentCourseId', String(numeric))
  }

  function clearCurrentCourse() {
    currentCourseId.value = null
    currentCourseName.value = ''
    localStorage.removeItem('currentCourseId')
    localStorage.removeItem('currentCourseName')
  }

  function setCourses(list: Course[]) {
    courses.value = list
  }

  return {
    currentCourseId, currentCourseName, courses,
    currentCourse, hasCourses,
    setCurrentCourse, ensureCourseId, clearCurrentCourse, setCourses,
  }
})
