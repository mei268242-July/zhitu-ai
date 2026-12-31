/**
 * Vue Router 配置 + 导航守卫（角色鉴权重定向）
 */
import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'

const routes: RouteRecordRaw[] = [
  // ======================== 公共 ========================
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/pages/auth/LoginPage.vue'),
    meta: { guest: true },
  },
  {
    path: '/register',
    name: 'Register',
    component: () => import('@/pages/auth/RegisterPage.vue'),
    meta: { guest: true },
  },

  // ======================== 教师端 ========================
  {
    path: '/teacher',
    component: () => import('@/layouts/TeacherLayout.vue'),
    meta: { role: 'teacher' },
    children: [
      {
        path: 'courses',
        name: 'TeacherCourses',
        component: () => import('@/pages/teacher/CourseListPage.vue'),
      },
      {
        path: 'course/:id',
        name: 'TeacherGraphEditor',
        component: () => import('@/pages/teacher/GraphEditorPage.vue'),
      },
      {
        path: 'course/:id/analytics',
        name: 'TeacherAnalytics',
        component: () => import('@/pages/teacher/AnalyticsPage.vue'),
      },
      {
        path: 'course/:id/ask',
        name: 'TeacherAsk',
        component: () => import('@/pages/teacher/TeacherAskPage.vue'),
      },
      // 教师端题库与分析页面
      {
        path: 'course/:id/quiz',
        name: 'QuizManager',
        component: () => import('@/pages/teacher/QuizManager.vue'),
      },
      {
        path: 'course/:id/exam',
        name: 'ExamManager',
        component: () => import('@/pages/teacher/ExamCreator.vue'),
      },
      {
        path: 'course/:id/practice',
        name: 'PracticeManager',
        component: () => import('@/pages/teacher/PracticePlaceholder.vue'),
      },
      {
        path: 'course/:id/exam-analytics',
        name: 'ExamAnalytics',
        component: () => import('@/pages/teacher/ExamAnalyticsPage.vue'),
      },
      {
        path: 'course/:id/exam/create',
        name: 'ExamCreator',
        redirect: to => ({
          name: 'ExamManager',
          params: { id: to.params.id },
          query: { ...to.query },
        }),
      },
      {
        path: 'course/:id/quiz-creator',
        name: 'QuizCreator',
        component: () => import('@/pages/teacher/QuizCreator.vue'),
      },
      {
        path: 'course/:id/forum',
        name: 'ForumManager',
        component: () => import('@/pages/teacher/ForumManager.vue'),
      },
      {
        path: 'course/:id/forum/post/:pid',
        name: 'TeacherForumPost',
        component: () => import('@/pages/student/ForumPostPage.vue'),
      },
    ],
  },

  // ======================== 学生端 ========================
  {
    path: '/student',
    component: () => import('@/layouts/StudentLayout.vue'),
    meta: { role: 'student' },
    children: [
      {
        path: 'courses',
        name: 'StudentCourses',
        component: () => import('@/pages/student/MyCoursesPage.vue'),
      },
      {
        path: 'course/:id/home',
        name: 'StudentHome',
        component: () => import('@/pages/student/LearningHomePage.vue'),
      },
      {
        path: 'course/:id/graph',
        name: 'StudentGraph',
        component: () => import('@/pages/student/GraphBrowsePage.vue'),
      },
      {
        path: 'course/:id/chat',
        name: 'StudentChat',
        component: () => import('@/pages/student/ChatPage.vue'),
      },
      {
        path: 'course/:id/path',
        name: 'StudentPath',
        component: () => import('@/pages/student/LearningPathPage.vue'),
      },
      {
        path: 'course/:id/path/task',
        name: 'PathTask',
        component: () => import('@/pages/student/PathTaskPage.vue'),
      },
      {
        path: 'course/:id/path/reverse-teaching',
        name: 'ReverseTeaching',
        component: () => import('@/pages/student/ReverseTeachingPage.vue'),
      },
      {
        path: 'course/:id/dashboard',
        name: 'StudentDashboard',
        component: () => import('@/pages/student/DashboardPage.vue'),
      },
      // ── 实验模式（V2: 统一聊天界面，支持文件/截图/语音上传）──
      {
        path: 'course/:id/lab/chat',
        name: 'LabChat',
        component: () => import('@/pages/student/lab/LabChatPage.vue'),
      },
      // V2 新增学生端页面
      {
        path: 'course/:id/quiz',
        name: 'Quiz',
        component: () => import('@/pages/student/QuizPage.vue'),
      },
      {
        path: 'course/:id/exam/:eid',
        name: 'Exam',
        component: () => import('@/pages/student/ExamPage.vue'),
      },
      {
        path: 'course/:id/wrong-book',
        name: 'WrongBook',
        component: () => import('@/pages/student/WrongBookPage.vue'),
      },
      {
        path: 'course/:id/forum',
        name: 'Forum',
        component: () => import('@/pages/student/ForumPage.vue'),
      },
      {
        path: 'course/:id/forum/post/:pid',
        name: 'ForumPost',
        component: () => import('@/pages/student/ForumPostPage.vue'),
      },
      {
        path: 'course/:id/forum/create',
        name: 'ForumCreate',
        component: () => import('@/pages/student/ForumCreatePage.vue'),
      },
    ],
  },

  // ======================== 默认重定向 ========================
  { path: '/', redirect: '/login' },
  { path: '/:pathMatch(.*)*', redirect: '/login' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

function clearAuthStorage() {
  for (const key of ['token', 'userId', 'username', 'role', 'user']) {
    localStorage.removeItem(key)
  }
}

function isTokenExpired(token: string): boolean {
  try {
    const payload = JSON.parse(decodeURIComponent(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))
      .split('').map(char => `%${char.charCodeAt(0).toString(16).padStart(2, '0')}`).join('')))
    return typeof payload.exp !== 'number' || payload.exp * 1000 <= Date.now()
  } catch {
    return true
  }
}

// ======================== 导航守卫 ========================
router.beforeEach((to, _from, next) => {
  const token = localStorage.getItem('token')
  const role = localStorage.getItem('role')

  // 在页面组件发请求前拦截过期/损坏 Token，避免每个并行接口各报一次 401。
  if (token && isTokenExpired(token)) {
    clearAuthStorage()
    if (to.meta.guest) return next()
    return next('/login?reason=expired')
  }

  // 登录态数据不一致（有 token 但没有 role）→ 清理后去登录
  if (token && !role) {
    clearAuthStorage()
    if (to.meta.guest) return next()
    return next('/login')
  }

  // 未登录 → 只能去 guest 页面（登录/注册）
  if (!token) {
    if (to.meta.guest) return next()
    return next('/login')
  }

  // 已登录 → 不能去登录/注册页
  if (to.meta.guest) {
    return next(role === 'teacher' ? '/teacher/courses' : '/student/courses')
  }

  // 角色鉴权
  const requiredRole = to.meta.role
  if (requiredRole && requiredRole !== role) {
    // 角色不匹配 → 重定向到自己的首页
    return next(role === 'teacher' ? '/teacher/courses' : '/student/courses')
  }

  next()
})

export default router
