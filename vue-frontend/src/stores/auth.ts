/**
 * 用户认证 Store
 * 管理登录态、Token、用户信息，持久化到 localStorage
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { UserRole } from '@/types/user'

export const useAuthStore = defineStore('auth', () => {
  // ======== State ========
  const token = ref<string | null>(localStorage.getItem('token'))
  const userId = ref<number | null>(Number(localStorage.getItem('userId')) || null)
  const username = ref<string>(localStorage.getItem('username') || '')
  const role = ref<UserRole | null>((localStorage.getItem('role') as UserRole) || null)

  // ======== Getters ========
  const isLoggedIn = computed(() => !!token.value)
  const isTeacher = computed(() => role.value === 'teacher')
  const isStudent = computed(() => role.value === 'student')

  // ======== Actions ========
  function setAuth(data: { token: string; userId: number; username: string; role: UserRole }) {
    token.value = data.token
    userId.value = data.userId
    username.value = data.username
    role.value = data.role

    localStorage.setItem('token', data.token)
    localStorage.setItem('userId', String(data.userId))
    localStorage.setItem('username', data.username)
    localStorage.setItem('role', data.role)
  }

  function logout() {
    token.value = null
    userId.value = null
    username.value = ''
    role.value = null

    localStorage.removeItem('token')
    localStorage.removeItem('userId')
    localStorage.removeItem('username')
    localStorage.removeItem('role')
  }

  return {
    token, userId, username, role,
    isLoggedIn, isTeacher, isStudent,
    setAuth, logout,
  }
})
